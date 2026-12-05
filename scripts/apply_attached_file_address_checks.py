import argparse
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional

from pydantic import AwareDatetime, TypeAdapter
from sqlmodel import Session

from crud.attached_file import CRUDAttachedFile
from crud.attached_file_address_check import (
    AttachedFileAddressCheckKeyRow,
    CRUDAttachedFileAddressCheck,
)
from crud.attached_file_pointer import CRUDAttachedFilePointer
from database.attached_file_address_check import AttachedFileAddressCheck
from database.init import engine
from enums import AttachedFileAddressFinding, AttachedFileAddressGroup
from exceptions import HansardWriteCheckError
from logs import logger
from populate.written_tables import vacuum_analyze_written_tables
from schemas.attached_file_address_check_plan import (
    AttachedFileAddressCheckPlan,
    PlannedAttachedFileAddressCheck,
)
from schemas.attached_file_check import (
    AttachedFileAddressResults,
    AttachedFileAddressRunResult,
)
from schemas.sprs_file_response import SprsFileResponse
from settings import settings
from utils.row_counts import format_row_counts
from utils.write_target import validate_can_write

_EMPTY_BODY_TEXT = "empty body"
_BODY_TEXT = "body"
_LIST_SEPARATOR = ", "
_NONE_TEXT = "none"


@dataclass(frozen=True)
class _AddressCheckResult:
    value: str
    group: AttachedFileAddressGroup
    finding: AttachedFileAddressFinding
    answer: SprsFileResponse
    checked_at: datetime


def _read_check_results(
    results_path: Path, checked_at: Optional[datetime]
) -> list[_AddressCheckResult]:
    results_text = results_path.read_text(encoding="utf-8")
    if checked_at is None:
        return [
            _AddressCheckResult(
                run_result.value,
                run_result.group,
                run_result.finding,
                run_result.answer,
                run_result.asked_at,
            )
            for run_result in (
                AttachedFileAddressRunResult.model_validate_json(line)
                for line in results_text.splitlines()
            )
        ]
    return [
        _AddressCheckResult(
            address_result.value,
            address_result.group,
            address_result.finding,
            address_result.answer,
            checked_at,
        )
        for address_result in AttachedFileAddressResults.model_validate_json(
            results_text
        ).root
    ]


def _get_plan(
    session: Session, check_results: list[_AddressCheckResult]
) -> AttachedFileAddressCheckPlan:
    stored_values = {
        attached_file_row.download_value
        for attached_file_row in CRUDAttachedFile(session).get_rows_by_download_values(
            [check_result.value for check_result in check_results]
        )
    } | {
        address_row.download_value
        for address_row in CRUDAttachedFilePointer(
            session
        ).get_address_rows_by_download_value_not_null()
    }
    return AttachedFileAddressCheckPlan(
        address_checks=[
            PlannedAttachedFileAddressCheck(
                download_value=check_result.value,
                status_code=check_result.answer.status_code,
                content_type=check_result.answer.content_type,
                content_disposition=check_result.answer.content_disposition,
                checked_at=check_result.checked_at,
                is_body_empty=check_result.answer.is_body_empty,
                finding=check_result.finding,
            )
            for check_result in check_results
            if check_result.value in stored_values
        ],
        left_out_values=sorted(
            check_result.value
            for check_result in check_results
            if check_result.value not in stored_values
        ),
    )


def _build_key_row(
    planned_address_check: PlannedAttachedFileAddressCheck,
) -> AttachedFileAddressCheckKeyRow:
    return AttachedFileAddressCheckKeyRow(
        planned_address_check.download_value, planned_address_check.checked_at
    )


def _get_planned_download_values(plan: AttachedFileAddressCheckPlan) -> list[str]:
    return sorted(
        {
            planned_address_check.download_value
            for planned_address_check in plan.address_checks
        }
    )


def _get_stored_key_rows(
    session: Session, plan: AttachedFileAddressCheckPlan
) -> set[AttachedFileAddressCheckKeyRow]:
    return set(
        CRUDAttachedFileAddressCheck(session).get_key_rows_by_download_values(
            _get_planned_download_values(plan)
        )
    )


def _get_address_checks_to_add(
    session: Session, plan: AttachedFileAddressCheckPlan
) -> list[PlannedAttachedFileAddressCheck]:
    stored_key_rows = _get_stored_key_rows(session, plan)
    return [
        planned_address_check
        for planned_address_check in plan.address_checks
        if _build_key_row(planned_address_check) not in stored_key_rows
    ]


def _validate_can_commit_address_checks(
    session: Session, plan: AttachedFileAddressCheckPlan
) -> None:
    planned_key_rows = {
        _build_key_row(planned_address_check)
        for planned_address_check in plan.address_checks
    }
    stored_planned_count = len(planned_key_rows & _get_stored_key_rows(session, plan))
    if stored_planned_count != len(planned_key_rows):
        raise HansardWriteCheckError(
            f"{stored_planned_count:,} of the {len(planned_key_rows):,} planned address checks are stored after the write"
        )


def _log_plan(
    check_results: list[_AddressCheckResult],
    plan: AttachedFileAddressCheckPlan,
    address_checks_to_add_count: int,
) -> None:
    left_out_values = set(plan.left_out_values)
    kept_check_results = [
        check_result
        for check_result in check_results
        if check_result.value not in left_out_values
    ]
    logger.info(f"Results read: {len(check_results):,}")
    logger.info(
        f"Left out, held by no stored file or pointer: {len(plan.left_out_values):,}: {_LIST_SEPARATOR.join(plan.left_out_values) or _NONE_TEXT}"
    )
    logger.info(
        f"Checks by finding: {format_row_counts(Counter(check_result.finding.value for check_result in kept_check_results))}"
    )
    logger.info(
        f"Checks by group and finding: {format_row_counts(Counter(f'{check_result.group.value} {check_result.finding.value}' for check_result in kept_check_results))}"
    )
    for check_result in kept_check_results:
        if check_result.finding == AttachedFileAddressFinding.FAILED:
            logger.info(
                f"FAILED: {check_result.value} ({check_result.group.value}, status {check_result.answer.status_code}, {_EMPTY_BODY_TEXT if check_result.answer.is_body_empty else _BODY_TEXT})"
            )
    logger.info(f"Plan: {len(plan.address_checks):,} address checks")
    logger.info(f"Against stored: {address_checks_to_add_count:,} to add")


def apply_attached_file_address_checks(
    results_path: Path,
    checked_at: Optional[datetime],
    plan_path: Path,
    is_commit: bool,
) -> None:
    if is_commit:
        validate_can_write(settings.database_url)
    check_results = _read_check_results(results_path, checked_at)
    with Session(engine) as session:
        plan = _get_plan(session, check_results)
        if is_commit:
            reviewed_plan = AttachedFileAddressCheckPlan.model_validate_json(
                plan_path.read_text()
            )
            if plan != reviewed_plan:
                raise HansardWriteCheckError("The plan differs from the reviewed plan")
        address_checks_to_add = _get_address_checks_to_add(session, plan)
        _log_plan(check_results, plan, len(address_checks_to_add))
        if not is_commit:
            plan_path.write_text(plan.model_dump_json(indent=1))
            logger.info("Dry run: nothing written")
            return

        CRUDAttachedFileAddressCheck(session).add_many(
            [
                AttachedFileAddressCheck(**planned_address_check.model_dump())
                for planned_address_check in address_checks_to_add
            ]
        )
        _validate_can_commit_address_checks(session, plan)
        session.commit()
        logger.info(f"Committed: {len(address_checks_to_add):,} address checks added")
        latest_address_checks = CRUDAttachedFileAddressCheck(
            session
        ).get_latest_by_download_values(_get_planned_download_values(plan))
        failed_count = sum(
            latest_address_check.finding == AttachedFileAddressFinding.FAILED
            for latest_address_check in latest_address_checks
        )
        logger.info(f"Addresses whose latest check failed: {failed_count:,}")
        vacuum_analyze_written_tables(session, [AttachedFileAddressCheck.__tablename__])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Store what SPRS answered for each stored attached file address, read from an address check's results file, checked against a reviewed plan; only adds rows"
    )
    parser.add_argument(
        "--results",
        type=Path,
        required=True,
        help="the results file of an address check run, one JSON object per line",
    )
    parser.add_argument(
        "--checked-at",
        type=TypeAdapter(AwareDatetime).validate_python,
        help="the check time of every result, with its time zone, for a results file that is one JSON array with no time per result (the 9 Nov 2026 sample); without it the file is one JSON object per line",
    )
    parser.add_argument(
        "--plan-file",
        type=Path,
        required=True,
        help="the plan file: written by a dry run, read by --commit",
    )
    parser.add_argument(
        "--commit",
        action="store_true",
        help="check the plan is unchanged, then add the checks not yet stored, check every planned check is stored, and commit",
    )
    arguments = parser.parse_args()
    apply_attached_file_address_checks(
        arguments.results,
        arguments.checked_at,
        arguments.plan_file,
        arguments.commit,
    )
