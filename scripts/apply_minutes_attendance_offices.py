import argparse
from collections import Counter
from pathlib import Path

from sqlmodel import Session

from crud.minutes import CRUDMinutes
from database.init import engine
from database.minutes_attendance_office import MinutesAttendanceOffice
from exceptions import HansardWriteCheckError
from logs import logger
from populate.minutes_attendance_offices import (
    get_minutes_attendance_office_plan,
    write_minutes_attendance_office_plan,
)
from populate.written_tables import vacuum_analyze_written_tables
from schemas.minutes_attendance_office_plan import MinutesAttendanceOfficePlan
from settings import settings
from utils.row_counts import format_row_counts
from utils.sitting_dates import get_decade_label
from utils.write_target import validate_can_write


def _log_plan(plan: MinutesAttendanceOfficePlan) -> None:
    logger.info(
        f"Plan: {len(plan.minutes_attendance_offices):,} titled entries in {len(plan.minutes_ids):,} minutes files"
    )
    decade_to_count = Counter(
        get_decade_label(planned.sitting_date)
        for planned in plan.minutes_attendance_offices
    )
    logger.info(f"Rows by decade: {format_row_counts(decade_to_count)}")
    no_member_count = sum(
        planned.speaker_id is None for planned in plan.minutes_attendance_offices
    )
    logger.info(f"Rows with no Member: {no_member_count:,}")
    reason_to_count = Counter(skipped.reason for skipped in plan.skipped_entries)
    logger.info(f"Skipped entries by reason: {format_row_counts(reason_to_count)}")
    for skipped in plan.skipped_entries:
        logger.info(
            f"Skipped {skipped.sitting_date.isoformat()} {skipped.entry_line_printed!r}: {skipped.reason}"
        )


def apply_minutes_attendance_offices(
    minutes_ids: list[int], plan_path: Path, is_commit: bool
) -> None:
    if is_commit:
        validate_can_write(settings.database_url)
    with Session(engine) as session:
        plan = get_minutes_attendance_office_plan(
            session,
            minutes_ids
            or [
                minutes_date_row.id
                for minutes_date_row in CRUDMinutes(
                    session
                ).get_date_rows_by_extracted_text_not_null()
            ],
        )
        if is_commit:
            reviewed_plan = MinutesAttendanceOfficePlan.model_validate_json(
                plan_path.read_text()
            )
            if plan != reviewed_plan:
                raise HansardWriteCheckError("The plan differs from the reviewed plan")
        _log_plan(plan)
        if not is_commit:
            plan_path.write_text(plan.model_dump_json(indent=1))
            logger.info("Dry run: nothing written")
            return

        write_minutes_attendance_office_plan(session, plan)
        logger.info("Committed")
        vacuum_analyze_written_tables(session, [MinutesAttendanceOffice.__tablename__])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Store the office each minutes attendance entry prints, with the Member it names, checked against a reviewed plan"
    )
    parser.add_argument(
        "--minutes-id",
        type=int,
        nargs="+",
        action="extend",
        default=[],
        help="only these minutes; without it every file with text",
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
        help="check the plan is unchanged, then rewrite each batch of files, check the stored rows against the plan, and commit per batch",
    )
    arguments = parser.parse_args()
    apply_minutes_attendance_offices(
        arguments.minutes_id, arguments.plan_file, arguments.commit
    )
