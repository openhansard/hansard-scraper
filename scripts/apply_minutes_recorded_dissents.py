import argparse
from collections import Counter
from pathlib import Path

from sqlmodel import Session

from crud.minutes import CRUDMinutes
from crud.minutes_recorded_dissent import CRUDMinutesRecordedDissent
from database.init import engine
from database.minutes_recorded_dissent import MinutesRecordedDissent
from database.recorded_dissent import RecordedDissent
from database.recorded_dissent_member import RecordedDissentMember
from exceptions import HansardWriteCheckError
from logs import logger
from populate.minutes_recorded_dissents import (
    get_choice_status_and_pairing_counts,
    get_minutes_member_link_counts,
    get_minutes_recorded_dissent_plan,
    write_minutes_recorded_dissent_plan,
)
from populate.written_tables import vacuum_analyze_written_tables
from schemas.minutes_recorded_dissent_plan import MinutesRecordedDissentPlan
from settings import settings
from utils.row_counts import format_row_counts
from utils.write_target import validate_can_write

_LIST_SEPARATOR = ", "
_NONE_TEXT = "none"
_LINKED_LABEL = "linked"
_UNLINKED_LABEL = "unlinked"


def _log_plan(session: Session, plan: MinutesRecordedDissentPlan) -> None:
    logger.info(
        f"Plan: {len(plan.minutes_recorded_dissents):,} minutes recorded dissents in {len({planned.minutes_id for planned in plan.minutes_recorded_dissents}):,} of {len(plan.minutes_ids):,} minutes files, {len(plan.unread_mentions):,} mentions not read"
    )
    year_and_choice_to_count = Counter(
        (planned.sitting_date.year, planned.choice)
        for planned in plan.minutes_recorded_dissents
    )
    logger.info(
        f"Minutes recorded dissents by year and choice: {_LIST_SEPARATOR.join(f'{year} {choice} {count:,}' for (year, choice), count in sorted(year_and_choice_to_count.items())) or _NONE_TEXT}"
    )
    logger.info(
        f"Minutes recorded dissents by choice, list status and pairing: {_LIST_SEPARATOR.join(f'{choice} {list_status} {pairing} {count:,}' for (choice, list_status, pairing), count in sorted(get_choice_status_and_pairing_counts(plan.minutes_recorded_dissents).items())) or _NONE_TEXT}"
    )
    logger.info(
        f"Minutes recorded dissents by question: {format_row_counts(Counter('quoted' if planned.question_text is not None else 'none' for planned in plan.minutes_recorded_dissents))}"
    )
    logger.info(
        f"Minutes dissent members by choice and link: {_LIST_SEPARATOR.join(f'{choice} {_LINKED_LABEL if is_linked else _UNLINKED_LABEL} {count:,}' for (choice, is_linked), count in sorted(get_minutes_member_link_counts(plan.minutes_recorded_dissents).items())) or _NONE_TEXT}"
    )
    for planned in plan.minutes_recorded_dissents:
        if planned.recorded_dissent_id is None:
            logger.info(
                f"Minutes-only recorded dissent: minutes {planned.minutes_id} ({planned.sitting_date}), list {planned.ordinal}, {planned.choice}: report {planned.sprs_report_id or _NONE_TEXT}"
            )
    for unread_mention in plan.unread_mentions:
        logger.info(
            f"Mention not read: minutes {unread_mention.minutes_id} ({unread_mention.sitting_date}): {unread_mention.printed_text[:200]!r}"
        )
    stored_rows = CRUDMinutesRecordedDissent(session).get_rows_by_minutes_ids(
        plan.minutes_ids
    )
    logger.info(
        f"Against stored: {len(stored_rows):,} minutes recorded dissents replaced, {sum(planned.recorded_dissent_id is None for planned in plan.minutes_recorded_dissents):,} minutes-only recorded dissents added"
    )


def apply_minutes_recorded_dissents(
    minutes_ids: list[int], plan_path: Path, is_commit: bool
) -> None:
    if is_commit:
        validate_can_write(settings.database_url)
    with Session(engine) as session:
        plan = get_minutes_recorded_dissent_plan(
            session,
            minutes_ids
            or [
                date_row.id
                for date_row in CRUDMinutes(
                    session
                ).get_date_rows_by_extracted_text_not_null()
            ],
        )
        if is_commit:
            reviewed_plan = MinutesRecordedDissentPlan.model_validate_json(
                plan_path.read_text()
            )
            if plan != reviewed_plan:
                raise HansardWriteCheckError("The plan differs from the reviewed plan")
        _log_plan(session, plan)
        if not is_commit:
            plan_path.write_text(plan.model_dump_json(indent=1))
            logger.info("Dry run: nothing written")
            return

        write_minutes_recorded_dissent_plan(session, plan)
        session.commit()
        logger.info("Committed")
        vacuum_analyze_written_tables(
            session,
            [
                MinutesRecordedDissent.__tablename__,
                RecordedDissent.__tablename__,
                RecordedDissentMember.__tablename__,
            ],
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Store the dissent and abstention lists each minutes file prints and pair them with the Hansard's recorded dissents, checked against a reviewed plan"
    )
    parser.add_argument(
        "--minutes-id",
        type=int,
        nargs="+",
        action="extend",
        default=[],
        help="only these minutes files (minutes.id); without it every minutes file with text",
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
        help="check the plan is unchanged, then replace the stored minutes rows of these files, check them by choice, list status, pairing and link against the plan, and commit",
    )
    arguments = parser.parse_args()
    apply_minutes_recorded_dissents(
        arguments.minutes_id, arguments.plan_file, arguments.commit
    )
