import argparse
from collections import Counter
from datetime import date
from pathlib import Path

from sqlmodel import Session

from crud.bills_supplement_capture import CRUDBillsSupplementCapture
from crud.bills_supplement_entry import CRUDBillsSupplementEntry
from database.bills_supplement import BillsSupplementCapture, BillsSupplementEntry
from database.init import engine
from exceptions import HansardWriteCheckError
from logs import logger
from populate.bills_supplements import (
    get_bills_supplement_plan,
    get_publication_date_corrections,
    write_bills_supplement_plan,
)
from populate.written_tables import vacuum_analyze_written_tables
from schemas.bills_supplement_plan import BillsSupplementPlan
from settings import settings
from utils.sitting_dates import get_decade_label
from utils.write_target import validate_can_write

_LIST_SEPARATOR = ", "
_NUMBER_SEPARATOR = "/"


def _log_plan(session: Session, plan: BillsSupplementPlan) -> None:
    logger.info(f"Captures: {len(plan.captures):,}")
    for planned_capture in plan.captures:
        logger.info(
            f"Capture {planned_capture.file_name}: {planned_capture.row_count:,} rows"
        )
    logger.info(
        f"Entries: {len(plan.entries):,} distinct, {plan.duplicate_count:,} duplicates dropped"
    )
    decade_to_count = Counter(
        get_decade_label(
            date(
                int(planned_entry.bill_number.split(_NUMBER_SEPARATOR)[1]),
                month=1,
                day=1,
            )
        )
        for planned_entry in plan.entries
    )
    logger.info(
        f"Entries by decade of bill number: {_LIST_SEPARATOR.join(f'{decade} {count:,}' for decade, count in sorted(decade_to_count.items()))}"
    )
    stored_capture_urls = {
        capture_row.capture_url
        for capture_row in CRUDBillsSupplementCapture(session).get_rows()
    }
    stored_bill_numbers_and_links = {
        (entry_row.bill_number, entry_row.link)
        for entry_row in CRUDBillsSupplementEntry(session).get_rows()
    }
    logger.info(
        f"Already stored: {sum(planned_capture.capture_url in stored_capture_urls for planned_capture in plan.captures):,} captures, {sum((planned_entry.bill_number, planned_entry.link) in stored_bill_numbers_and_links for planned_entry in plan.entries):,} entries"
    )
    logger.info(
        f"Stored entries whose publication date the plan corrects: {len(get_publication_date_corrections(session, plan)):,}"
    )


def _validate_can_commit_bills_supplement(
    session: Session, plan: BillsSupplementPlan
) -> None:
    label_to_stored_and_planned_counts = {
        "captures": (
            CRUDBillsSupplementCapture(session).get_count(),
            len(plan.captures),
        ),
        "entries": (CRUDBillsSupplementEntry(session).get_count(), len(plan.entries)),
    }
    for label, (
        stored_count,
        planned_count,
    ) in label_to_stored_and_planned_counts.items():
        if stored_count != planned_count:
            raise HansardWriteCheckError(
                f"{stored_count} {label} are stored, the plan has {planned_count}"
            )
    if get_publication_date_corrections(session, plan):
        raise HansardWriteCheckError(
            "A stored entry's publication date differs from the plan"
        )


def apply_bills_supplement(
    captures_directory: Path, plan_path: Path, is_commit: bool
) -> None:
    if not is_commit:
        plan = get_bills_supplement_plan(captures_directory)
        with Session(engine) as session:
            _log_plan(session, plan)
        plan_path.write_text(plan.model_dump_json(indent=1))
        logger.info("Dry run: nothing written")
        return

    validate_can_write(settings.database_url)
    reviewed_plan = BillsSupplementPlan.model_validate_json(plan_path.read_text())
    plan = get_bills_supplement_plan(captures_directory)
    if plan != reviewed_plan:
        raise HansardWriteCheckError("The plan differs from the reviewed plan")
    with Session(engine) as session:
        _log_plan(session, plan)
        write_bills_supplement_plan(session, plan, captures_directory)
        _validate_can_commit_bills_supplement(session, plan)
        session.commit()
        logger.info("Committed")
        vacuum_analyze_written_tables(
            session,
            [BillsSupplementCapture.__tablename__, BillsSupplementEntry.__tablename__],
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Store the Internet Archive captures of the SSO Bills Supplement listing and the entries parsed from them, checked against a reviewed plan"
    )
    parser.add_argument(
        "--captures-directory",
        type=Path,
        required=True,
        help="captures.json and the HTML file of each capture",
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
        help="check the plan is unchanged, then store the captures and entries it lists",
    )
    arguments = parser.parse_args()
    apply_bills_supplement(
        arguments.captures_directory, arguments.plan_file, arguments.commit
    )
