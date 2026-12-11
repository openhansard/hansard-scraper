import argparse
import hashlib
import json
from pathlib import Path

from sqlmodel import Session

from crud.attached_file import CRUDAttachedFile
from crud.attached_file_pointer import CRUDAttachedFilePointer
from crud.hansard_sitting_date_response import CRUDHansardSittingDateResponse
from crud.sitting import CRUDSitting
from database.attached_file import AttachedFile
from database.attached_file_pointer import AttachedFilePointer
from database.hansard_sitting_date_response import HansardSittingDateResponse
from database.init import engine
from database.sitting import Sitting
from enums import AttachedFileKind
from exceptions import HansardGatewayError, HansardWriteCheckError
from gateway.hansard_report import (
    build_hansard_report_response,
    get_hansard_report_status_response,
)
from logs import logger
from populate.attached_files import get_attached_file_plan, write_attached_file_plan
from populate.written_tables import vacuum_analyze_written_tables
from schemas.hansard_report_response import HansardReportNewResponse
from schemas.sitting_vernacular_plan import (
    PlannedAttachedFile,
    PlannedSittingVernaculars,
    SittingVernacularPlan,
)
from services.attached_file import (
    build_attached_files,
    get_file_tie_count,
    get_vernacular_entries,
)
from services.hansard_sitting_date_response import (
    build_new_hansard_sitting_date_response,
)
from settings import settings
from utils.sitting_dates import get_zero_padded_sitting_date
from utils.write_target import validate_can_write

_HTTP_OK = 200
_NO_RETRIES = 0
_DAY_DOCUMENT_SUFFIX = ".json"
_LIST_SEPARATOR = ", "


def _get_day_document_path(files_directory: Path, sitting_date: str) -> Path:
    return (
        files_directory
        / f"{get_zero_padded_sitting_date(sitting_date)}{_DAY_DOCUMENT_SUFFIX}"
    )


def _fetch_day_documents(sitting_dates: list[str], files_directory: Path) -> None:
    files_directory.mkdir(parents=True, exist_ok=True)
    for sitting_date in sitting_dates:
        hansard_report_status_response = get_hansard_report_status_response(
            sitting_date, _NO_RETRIES
        )
        if hansard_report_status_response.status_code != _HTTP_OK:
            raise HansardGatewayError(
                f"The day document of {sitting_date} answered {hansard_report_status_response.status_code}"
                f" (x-amzn-waf-action: {hansard_report_status_response.waf_action})"
            )
        if hansard_report_status_response.waf_action is not None:
            raise HansardGatewayError(
                f"The day document of {sitting_date} answered with x-amzn-waf-action: {hansard_report_status_response.waf_action}"
            )
        content = hansard_report_status_response.content
        _get_day_document_path(files_directory, sitting_date).write_bytes(content)
        logger.info(
            f"Fetched the day document of {sitting_date}: {len(content):,} bytes, SHA-256 {hashlib.sha256(content).hexdigest()}"
        )


def _get_fetched_sitting_date_response(
    content: bytes, sitting_date: str
) -> HansardSittingDateResponse:
    hansard_report_response = build_hansard_report_response(json.loads(content))
    if not isinstance(hansard_report_response, HansardReportNewResponse):
        raise HansardWriteCheckError(
            f"The day document of {sitting_date} is not the newer format"
        )
    return build_new_hansard_sitting_date_response(
        hansard_report_response, sitting_date
    )


def _get_file_key(attached_file: AttachedFile) -> tuple[AttachedFileKind, int]:
    return (attached_file.kind, attached_file.sprs_file_id)


def _build_planned_sitting(
    session: Session, sitting: Sitting, sitting_id: int, files_directory: Path
) -> PlannedSittingVernaculars:
    sitting_date = sitting.sitting_date
    hansard_sitting_date_response = CRUDHansardSittingDateResponse(
        session
    ).get_by_sitting_date(sitting_date)
    if hansard_sitting_date_response is None:
        raise HansardWriteCheckError(f"No raw sitting row is stored for {sitting_date}")
    if sitting.vernaculars is None:
        raise HansardWriteCheckError(
            f"The sitting of {sitting_date} holds no vernacular list"
        )
    if hansard_sitting_date_response.vernaculars != sitting.vernaculars:
        raise HansardWriteCheckError(
            f"The raw and sitting vernacular lists of {sitting_date} differ"
        )
    day_document_path = _get_day_document_path(files_directory, sitting_date)
    content = day_document_path.read_bytes()
    fetched_sitting_date_response = _get_fetched_sitting_date_response(
        content, sitting_date
    )
    if fetched_sitting_date_response.vernaculars is None:
        raise HansardWriteCheckError(
            f"The day document of {sitting_date} holds no vernacular list"
        )

    stored_file_keys = {
        _get_file_key(attached_file)
        for attached_file in CRUDAttachedFile(session).get_by_sitting_ids([sitting_id])
    }
    built_attached_files = build_attached_files(
        sitting_id, sitting.annexures, fetched_sitting_date_response.vernaculars
    )
    unlisted_file_keys = stored_file_keys - {
        _get_file_key(attached_file) for attached_file in built_attached_files
    }
    if unlisted_file_keys:
        raise HansardWriteCheckError(
            f"Stored files of {sitting_date} are not in the day document read: {sorted(unlisted_file_keys)}"
        )
    new_attached_files = [
        attached_file
        for attached_file in built_attached_files
        if _get_file_key(attached_file) not in stored_file_keys
    ]
    new_download_values = [
        attached_file.download_value
        for attached_file in new_attached_files
        if attached_file.download_value is not None
    ]
    untied_pointer_download_values = [
        attached_file_pointer_untied_row.download_value
        for attached_file_pointer_untied_row in CRUDAttachedFilePointer(
            session
        ).get_untied_rows_by_download_values_and_attached_file_id_null(
            new_download_values
        )
    ]
    stored_download_values = [
        attached_file_row.download_value
        for attached_file_row in CRUDAttachedFile(session).get_rows_by_download_values(
            new_download_values
        )
    ]
    return PlannedSittingVernaculars(
        sitting_id=sitting_id,
        sitting_date=sitting_date,
        file_name=day_document_path.name,
        sha256=hashlib.sha256(content).hexdigest(),
        stored_vernaculars=sitting.vernaculars,
        vernaculars=fetched_sitting_date_response.vernaculars,
        differing_list_columns=[
            column
            for column, is_differing in (
                (
                    "sections",
                    fetched_sitting_date_response.sections != sitting.sections,
                ),
                (
                    "annexures",
                    fetched_sitting_date_response.annexures != sitting.annexures,
                ),
                ("a2b", fetched_sitting_date_response.a2b != sitting.a2b),
            )
            if is_differing
        ],
        new_attached_files=[
            PlannedAttachedFile(
                kind=attached_file.kind,
                sprs_file_id=attached_file.sprs_file_id,
                printed_title=attached_file.printed_title,
                download_value=attached_file.download_value,
            )
            for attached_file in new_attached_files
        ],
        untied_pointer_count=len(untied_pointer_download_values),
        tied_pointer_count=get_file_tie_count(
            untied_pointer_download_values,
            stored_download_values + new_download_values,
        ),
    )


def _get_plan(
    session: Session, sitting_dates: list[str], files_directory: Path
) -> SittingVernacularPlan:
    sitting_date_to_sitting = {
        sitting.sitting_date: sitting
        for sitting in CRUDSitting(session).get_by_sitting_dates(sitting_dates)
    }
    planned_sittings = []
    for sitting_date in sitting_dates:
        sitting = sitting_date_to_sitting.get(sitting_date)
        if sitting is None:
            raise HansardWriteCheckError(f"No sitting is stored for {sitting_date}")
        if sitting.id is None:
            raise HansardWriteCheckError(f"The sitting of {sitting_date} has no id")
        planned_sittings.append(
            _build_planned_sitting(session, sitting, sitting.id, files_directory)
        )
    return SittingVernacularPlan(sittings=planned_sittings)


def _log_plan(plan: SittingVernacularPlan) -> None:
    for planned_sitting in plan.sittings:
        logger.info(
            f"{planned_sitting.sitting_date}: {len(get_vernacular_entries(planned_sitting.stored_vernaculars)):,} vernacular entries stored,"
            f" {len(get_vernacular_entries(planned_sitting.vernaculars)):,} in {planned_sitting.file_name} (SHA-256 {planned_sitting.sha256});"
            f" {len(planned_sitting.new_attached_files):,} files to add;"
            f" {planned_sitting.tied_pointer_count:,} of {planned_sitting.untied_pointer_count:,} untied pointers to their addresses would take a file"
        )
        if planned_sitting.differing_list_columns:
            logger.info(
                f"{planned_sitting.sitting_date}: lists that differ from the day document read, left as stored: {_LIST_SEPARATOR.join(planned_sitting.differing_list_columns)}"
            )
    logger.info(
        f"Plan: {sum(len(planned_sitting.new_attached_files) for planned_sitting in plan.sittings):,} files to add for {len(plan.sittings):,} sittings"
    )


def _get_attached_file_count(session: Session, plan: SittingVernacularPlan) -> int:
    return len(
        CRUDAttachedFile(session).get_by_sitting_ids(
            [planned_sitting.sitting_id for planned_sitting in plan.sittings]
        )
    )


def _validate_can_commit_sitting_vernaculars(
    session: Session, plan: SittingVernacularPlan, attached_file_count_before: int
) -> None:
    session.expire_all()
    sitting_date_to_sitting = {
        sitting.sitting_date: sitting
        for sitting in CRUDSitting(session).get_by_sitting_dates(
            [planned_sitting.sitting_date for planned_sitting in plan.sittings]
        )
    }
    for planned_sitting in plan.sittings:
        sitting_date = planned_sitting.sitting_date
        if (
            sitting_date_to_sitting[sitting_date].vernaculars
            != planned_sitting.vernaculars
        ):
            raise HansardWriteCheckError(
                f"The sitting of {sitting_date} does not hold the planned vernacular list"
            )
        hansard_sitting_date_response = CRUDHansardSittingDateResponse(
            session
        ).get_by_sitting_date(sitting_date)
        if hansard_sitting_date_response is None:
            raise HansardWriteCheckError(
                f"No raw sitting row is stored for {sitting_date}"
            )
        if hansard_sitting_date_response.vernaculars != planned_sitting.vernaculars:
            raise HansardWriteCheckError(
                f"The raw sitting row of {sitting_date} does not hold the planned vernacular list"
            )
        untied_pointer_count = len(
            CRUDAttachedFilePointer(
                session
            ).get_untied_rows_by_download_values_and_attached_file_id_null(
                [
                    planned_attached_file.download_value
                    for planned_attached_file in planned_sitting.new_attached_files
                    if planned_attached_file.download_value is not None
                ]
            )
        )
        if (
            untied_pointer_count
            != planned_sitting.untied_pointer_count - planned_sitting.tied_pointer_count
        ):
            raise HansardWriteCheckError(
                f"{untied_pointer_count} pointers to the new files of {sitting_date} hold no file,"
                f" expected {planned_sitting.untied_pointer_count - planned_sitting.tied_pointer_count}"
            )
    attached_file_count = _get_attached_file_count(session, plan)
    new_attached_file_count = sum(
        len(planned_sitting.new_attached_files) for planned_sitting in plan.sittings
    )
    if attached_file_count != attached_file_count_before + new_attached_file_count:
        raise HansardWriteCheckError(
            f"{attached_file_count} files are stored for the planned sittings, expected {attached_file_count_before + new_attached_file_count}"
        )


def apply_sitting_vernaculars(
    sitting_dates: list[str], files_directory: Path, plan_path: Path, is_commit: bool
) -> None:
    if not is_commit:
        with Session(engine) as session:
            plan = _get_plan(session, sitting_dates, files_directory)
        _log_plan(plan)
        plan_path.write_text(plan.model_dump_json(indent=1))
        logger.info("Dry run: nothing written")
        return

    validate_can_write(settings.database_url)
    reviewed_plan = SittingVernacularPlan.model_validate_json(plan_path.read_text())
    with Session(engine) as session:
        plan = _get_plan(session, sitting_dates, files_directory)
        if plan != reviewed_plan:
            raise HansardWriteCheckError("The plan differs from the reviewed plan")
        _log_plan(plan)
        attached_file_count_before = _get_attached_file_count(session, plan)
        for planned_sitting in plan.sittings:
            if planned_sitting.vernaculars == planned_sitting.stored_vernaculars:
                continue
            CRUDSitting(session).set_vernaculars_by_id_and_vernaculars(
                planned_sitting.sitting_id,
                planned_sitting.stored_vernaculars,
                planned_sitting.vernaculars,
            )
            CRUDHansardSittingDateResponse(
                session
            ).set_vernaculars_by_sitting_date_and_vernaculars(
                planned_sitting.sitting_date,
                planned_sitting.stored_vernaculars,
                planned_sitting.vernaculars,
            )
        write_attached_file_plan(
            session,
            get_attached_file_plan(
                session,
                [],
                [planned_sitting.sitting_id for planned_sitting in plan.sittings],
            ),
            False,
        )
        _validate_can_commit_sitting_vernaculars(
            session, plan, attached_file_count_before
        )
        session.commit()
        logger.info("Committed")
        vacuum_analyze_written_tables(
            session,
            [
                str(Sitting.__tablename__),
                str(HansardSittingDateResponse.__tablename__),
                str(AttachedFile.__tablename__),
                str(AttachedFilePointer.__tablename__),
            ],
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Store the vernacular speech list each sitting's day document now gives, and the files it lists, checked against a reviewed plan"
    )
    parser.add_argument(
        "--sitting-date",
        nargs="+",
        action="extend",
        required=True,
        help="the sittings, as stored (6-11-2025)",
    )
    parser.add_argument(
        "--files-directory",
        type=Path,
        required=True,
        help="the day documents: written by --fetch, read by the dry run and --commit",
    )
    parser.add_argument(
        "--plan-file",
        type=Path,
        required=True,
        help="the plan file: written by a dry run, read by --commit",
    )
    parser.add_argument(
        "--fetch",
        action="store_true",
        help="read each sitting's day document from SPRS into the files directory, and nothing else",
    )
    parser.add_argument(
        "--commit",
        action="store_true",
        help="check the plan is unchanged, then store each new vernacular list and the files the sittings list",
    )
    arguments = parser.parse_args()
    if arguments.fetch:
        _fetch_day_documents(arguments.sitting_date, arguments.files_directory)
    else:
        apply_sitting_vernaculars(
            arguments.sitting_date,
            arguments.files_directory,
            arguments.plan_file,
            arguments.commit,
        )
