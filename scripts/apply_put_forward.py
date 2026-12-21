import argparse
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Optional, Union

from sqlmodel import Session

from crud.put_forward import CRUDPutForward, PutForwardRow
from database.init import engine
from database.put_forward import PutForward
from logs import logger
from populate.put_forward import (
    PutForwardCounts,
    get_put_forward_counts,
    get_put_forward_plan,
    get_report_put_forward_plan,
    write_put_forward_plan,
    write_report_put_forward_plan,
)
from populate.written_tables import vacuum_analyze_written_tables
from settings import settings
from utils.write_target import validate_can_write

_LOGGED_INVOLVED_LIMIT = 20
_KEY_TO_VALUE = dict[tuple[object, ...], object]
_LIST_SEPARATOR = ", "
_NONE_TEXT = "none"


@dataclass(frozen=True)
class _TableDifference:
    added_count: int
    removed_count: int
    changed_count: int
    involved_ids: list[str]


def _build_table_difference(
    stored_key_to_value: _KEY_TO_VALUE, planned_key_to_value: _KEY_TO_VALUE
) -> _TableDifference:
    added_keys = planned_key_to_value.keys() - stored_key_to_value.keys()
    removed_keys = stored_key_to_value.keys() - planned_key_to_value.keys()
    changed_keys = {
        key
        for key in planned_key_to_value.keys() & stored_key_to_value.keys()
        if planned_key_to_value[key] != stored_key_to_value[key]
    }
    return _TableDifference(
        len(added_keys),
        len(removed_keys),
        len(changed_keys),
        sorted(
            {
                str(involved_id)
                for involved_id, *_ in added_keys | removed_keys | changed_keys
            }
        ),
    )


def _log_table_difference(label: str, difference: _TableDifference) -> None:
    shown_ids = difference.involved_ids[:_LOGGED_INVOLVED_LIMIT]
    hidden_count = len(difference.involved_ids) - len(shown_ids)
    involved = _LIST_SEPARATOR.join(shown_ids) or _NONE_TEXT
    if hidden_count > 0:
        involved = f"{involved} and {hidden_count:,} more"
    logger.info(
        f"{label}: {difference.added_count:,} to add, {difference.removed_count:,} to remove, {difference.changed_count:,} to change; involved: {involved}"
    )


@dataclass(frozen=True)
class _PutForwardValue:
    rule: str
    on_behalf_of: Optional[str]
    extract: Optional[str]
    speaker_id: Optional[int]


def _get_put_forward_map(
    put_forwards: Sequence[Union[PutForward, PutForwardRow]],
) -> _KEY_TO_VALUE:
    return {
        (
            put_forward.sprs_report_id,
            put_forward.kind,
            put_forward.role,
            put_forward.ordinal,
            put_forward.printed_name,
        ): _PutForwardValue(
            put_forward.rule,
            put_forward.on_behalf_of,
            put_forward.extract,
            put_forward.speaker_id,
        )
        for put_forward in put_forwards
    }


def _log_counts(counts: PutForwardCounts, put_forwards: Sequence[PutForward]) -> None:
    for (kind, role, rule), row_count in sorted(counts.kind_role_rule_to_count.items()):
        logger.info(f"{kind} {role} {rule}: {row_count:,} put forwards")
    logger.info(
        f"Put forwards with no speaker: {sum(1 for put_forward in put_forwards if put_forward.speaker_id is None):,}"
    )


def _apply_corpus_plan(session: Session, is_commit: bool) -> None:
    plan = get_put_forward_plan(session)
    _log_counts(get_put_forward_counts(plan.put_forwards), plan.put_forwards)
    logger.info(
        f"Plan: {len(plan.put_forwards):,} put forwards for {len(plan.sprs_report_ids):,} reports"
    )
    _log_table_difference(
        "Put forwards",
        _build_table_difference(
            _get_put_forward_map(CRUDPutForward(session).get_rows()),
            _get_put_forward_map(plan.put_forwards),
        ),
    )
    if not is_commit:
        logger.info("Dry run: nothing written")
        return

    write_put_forward_plan(session, plan)
    session.commit()
    logger.info("Committed")
    vacuum_analyze_written_tables(session, [PutForward.__tablename__])


def _apply_report_plan(
    session: Session, report_ids: list[int], is_commit: bool
) -> None:
    plan = get_report_put_forward_plan(session, report_ids)
    _log_counts(get_put_forward_counts(plan.put_forwards), plan.put_forwards)
    logger.info(
        f"Plan: {len(plan.put_forwards):,} put forwards for {len(plan.sprs_report_ids):,} reports"
    )
    _log_table_difference(
        "Put forwards",
        _build_table_difference(
            _get_put_forward_map(
                CRUDPutForward(session).get_rows_by_sprs_report_ids(
                    plan.sprs_report_ids
                )
            ),
            _get_put_forward_map(plan.put_forwards),
        ),
    )
    if not is_commit:
        logger.info("Dry run: nothing written")
        return

    write_report_put_forward_plan(session, plan)
    session.commit()
    logger.info("Committed")
    vacuum_analyze_written_tables(session, [PutForward.__tablename__])


def apply_put_forward(report_ids: list[int], is_commit: bool) -> None:
    if is_commit:
        validate_can_write(settings.database_url)
    with Session(engine) as session:
        if report_ids:
            _apply_report_plan(session, report_ids, is_commit)
            return

        _apply_corpus_plan(session, is_commit)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Store what each member put forward: the Bills presented, the motions moved, the adjournment matters raised and the petitions presented"
    )
    parser.add_argument(
        "--report-id",
        type=int,
        nargs="+",
        action="extend",
        default=[],
        help="only the rows of these reports (report.id), including a report that credits no one, whose stale rows are removed; without it the whole table is rebuilt",
    )
    parser.add_argument(
        "--commit",
        action="store_true",
        help="write, and check the stored counts by kind, role and rule against the plan; without it the script only reports the plan and the rows it would add, remove and change",
    )
    arguments = parser.parse_args()
    apply_put_forward(arguments.report_id, arguments.commit)
