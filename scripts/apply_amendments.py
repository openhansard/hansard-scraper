import argparse
from collections import Counter

from sqlmodel import Session

from crud.amendment import CRUDAmendment
from crud.motion_result import CRUDMotionResult
from database.amendment import Amendment
from database.amendment_person import AmendmentPerson
from database.init import engine
from database.motion_result import MotionResult
from logs import logger
from populate.amendments import (
    AmendmentPlan,
    get_amendment_plan,
    write_amendment_plan,
)
from populate.written_tables import vacuum_analyze_written_tables
from settings import settings
from utils.write_target import validate_can_write

_LOGGED_REPORT_LIMIT = 20
_LIST_SEPARATOR = ", "
_NONE_TEXT = "none"


def _log_counts(plan: AmendmentPlan) -> None:
    amendments = [
        planned_amendment.amendment for planned_amendment in plan.planned_amendments
    ]
    for (target, outcome), row_count in sorted(
        Counter(
            (amendment.target, amendment.outcome) for amendment in amendments
        ).items()
    ):
        logger.info(f"{target} amendments {outcome}: {row_count:,}")
    for result, row_count in sorted(
        Counter(motion_result.result for motion_result in plan.motion_results).items()
    ):
        logger.info(f"Motion results {result}: {row_count:,}")
    logger.info(
        f"Amendments with a printed mover: {sum(1 for amendment in amendments if amendment.printed_name is not None):,}, of them linked to no speaker: {sum(1 for amendment in amendments if amendment.printed_name is not None and amendment.speaker_id is None):,}"
    )
    unread_ids = [
        str(report_id) for report_id in plan.unread_report_ids[:_LOGGED_REPORT_LIMIT]
    ]
    logger.info(
        f"Reports the rules could not read: {len(plan.unread_report_ids):,}; first: {_LIST_SEPARATOR.join(unread_ids) or _NONE_TEXT}"
    )


def _log_difference(label: str, stored_keys: set, planned_keys: set) -> None:
    logger.info(
        f"{label}: {len(planned_keys - stored_keys):,} to add, {len(stored_keys - planned_keys):,} to remove, {len(planned_keys & stored_keys):,} unchanged"
    )


def apply_amendments(is_commit: bool) -> None:
    if is_commit:
        validate_can_write(settings.database_url)
    with Session(engine) as session:
        plan = get_amendment_plan(session)
        _log_counts(plan)
        _log_difference(
            "Amendments",
            {
                (
                    amendment_row.sprs_report_id,
                    amendment_row.ordinal,
                    amendment_row.change_number,
                    amendment_row.outcome,
                    amendment_row.outcome_text,
                    amendment_row.implied_outcome,
                    amendment_row.printed_text,
                    amendment_row.printed_name,
                    amendment_row.speaker_id,
                )
                for amendment_row in CRUDAmendment(session).get_rows()
            },
            {
                (
                    planned_amendment.amendment.sprs_report_id,
                    planned_amendment.amendment.ordinal,
                    planned_amendment.amendment.change_number,
                    planned_amendment.amendment.outcome,
                    planned_amendment.amendment.outcome_text,
                    planned_amendment.amendment.implied_outcome,
                    planned_amendment.amendment.printed_text,
                    planned_amendment.amendment.printed_name,
                    planned_amendment.amendment.speaker_id,
                )
                for planned_amendment in plan.planned_amendments
            },
        )
        _log_difference(
            "Motion results",
            {
                (
                    motion_result_row.sprs_report_id,
                    motion_result_row.ordinal,
                    motion_result_row.result,
                    motion_result_row.result_text,
                )
                for motion_result_row in CRUDMotionResult(session).get_rows()
            },
            {
                (
                    motion_result.sprs_report_id,
                    motion_result.ordinal,
                    motion_result.result,
                    motion_result.result_text,
                )
                for motion_result in plan.motion_results
            },
        )
        if not is_commit:
            logger.info("Dry run: nothing written")
            return

        write_amendment_plan(session, plan)
        session.commit()
        logger.info("Committed")
        vacuum_analyze_written_tables(
            session,
            [
                Amendment.__tablename__,
                AmendmentPerson.__tablename__,
                MotionResult.__tablename__,
            ],
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Rebuild the amendments to Bills and motions, and the result of each motion, from the hand-read data files and the nightly rules. Run it after apply_put_forward, because a motion's result is stored under the motion's row"
    )
    parser.add_argument(
        "--commit",
        action="store_true",
        help="write, and check the stored counts against the plan; without it the script only reports the plan and the rows it would add and remove",
    )
    arguments = parser.parse_args()
    apply_amendments(arguments.commit)
