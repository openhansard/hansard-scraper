import argparse
from collections import Counter
from pathlib import Path

from sqlmodel import Session

from crud.report import CRUDReport
from database.init import engine
from database.recorded_dissent import RecordedDissent
from database.recorded_dissent_member import RecordedDissentMember
from exceptions import HansardWriteCheckError
from logs import logger
from populate.recorded_dissents import (
    get_choice_and_link_counts,
    get_recorded_dissent_match,
    get_recorded_dissent_plan,
    write_recorded_dissent_plan,
)
from populate.written_tables import vacuum_analyze_written_tables
from schemas.recorded_dissent_plan import RecordedDissentPlan
from settings import settings
from utils.row_counts import format_row_counts
from utils.write_target import validate_can_write

_LIST_SEPARATOR = ", "
_NONE_TEXT = "none"
_LINKED_LABEL = "linked"
_UNLINKED_LABEL = "unlinked"


def _log_plan(session: Session, plan: RecordedDissentPlan) -> None:
    logger.info(
        f"Plan: {len(plan.recorded_dissents):,} recorded dissents in {len({recorded_dissent.sprs_report_id for recorded_dissent in plan.recorded_dissents}):,} of {len(plan.report_ids):,} reports, {len(plan.unread_rows):,} lines not read"
    )
    year_and_choice_to_count = Counter(
        (recorded_dissent.sitting_date.year, recorded_dissent.choice)
        for recorded_dissent in plan.recorded_dissents
    )
    logger.info(
        f"Recorded dissents by year and choice: {_LIST_SEPARATOR.join(f'{year} {choice} {count:,}' for (year, choice), count in sorted(year_and_choice_to_count.items())) or _NONE_TEXT}"
    )
    logger.info(
        f"Recorded dissents by list status: {format_row_counts(Counter(recorded_dissent.list_status for recorded_dissent in plan.recorded_dissents))}"
    )
    logger.info(
        f"Recorded dissents by question source: {format_row_counts(Counter(recorded_dissent.question_source for recorded_dissent in plan.recorded_dissents))}"
    )
    logger.info(
        f"Hansard dissent members by choice and link: {_LIST_SEPARATOR.join(f'{choice} {_LINKED_LABEL if is_linked else _UNLINKED_LABEL} {count:,}' for (choice, is_linked), count in sorted(get_choice_and_link_counts(plan.recorded_dissents).items())) or _NONE_TEXT}"
    )
    for unread_row in plan.unread_rows:
        logger.info(
            f"Line not read: report {unread_row.sprs_report_id}, row {unread_row.speech_ordinal}: {unread_row.printed_text[:200]!r}"
        )
    recorded_dissent_match = get_recorded_dissent_match(session, plan)
    updated_count = len(recorded_dissent_match.recorded_dissent_updates)
    added_count = len(recorded_dissent_match.recorded_dissents_to_add)
    logger.info(
        f"Against stored: {updated_count:,} kept or updated, {added_count:,} added, {len(recorded_dissent_match.recorded_dissent_ids_to_delete):,} deleted"
    )


def apply_recorded_dissents(
    report_ids: list[int], plan_path: Path, is_commit: bool
) -> None:
    if is_commit:
        validate_can_write(settings.database_url)
    with Session(engine) as session:
        plan = get_recorded_dissent_plan(
            session, report_ids or CRUDReport(session).get_ids()
        )
        if is_commit:
            reviewed_plan = RecordedDissentPlan.model_validate_json(
                plan_path.read_text()
            )
            if plan != reviewed_plan:
                raise HansardWriteCheckError("The plan differs from the reviewed plan")
        _log_plan(session, plan)
        if not is_commit:
            plan_path.write_text(plan.model_dump_json(indent=1))
            logger.info("Dry run: nothing written")
            return

        write_recorded_dissent_plan(session, plan)
        session.commit()
        logger.info("Committed")
        vacuum_analyze_written_tables(
            session,
            [RecordedDissent.__tablename__, RecordedDissentMember.__tablename__],
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Store the recorded dissents each report's Hansard prints, read from its speech rows, checked against a reviewed plan"
    )
    parser.add_argument(
        "--report-id",
        type=int,
        nargs="+",
        action="extend",
        default=[],
        help="only these reports (report.id); without it every report",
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
        help="check the plan is unchanged, then write it, check the stored rows by choice, list status and link against the plan, and commit",
    )
    arguments = parser.parse_args()
    apply_recorded_dissents(arguments.report_id, arguments.plan_file, arguments.commit)
