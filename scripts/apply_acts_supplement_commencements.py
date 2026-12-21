import argparse

from sqlmodel import Session

from crud.acts_supplement_entry import CRUDActsSupplementEntry
from database.acts_supplement import ActsSupplementEntry
from database.init import engine
from exceptions import HansardWriteCheckError
from logs import logger
from populate.written_tables import vacuum_analyze_written_tables
from services.acts_supplement_commencement import (
    build_commencement_rows,
    validate_can_apply_commencements,
)
from settings import settings
from utils.data_files import get_acts_supplement_commencements
from utils.write_target import validate_can_write


def apply_acts_supplement_commencements(is_commit: bool) -> None:
    if is_commit:
        validate_can_write(settings.database_url)
    commencements = get_acts_supplement_commencements()
    with Session(engine) as session:
        stored_rows = CRUDActsSupplementEntry(session).get_commencement_rows()
        validate_can_apply_commencements(commencements, stored_rows)
        planned_rows = build_commencement_rows(commencements, stored_rows)
        rows_to_update = [
            planned_row
            for stored_row, planned_row in zip(stored_rows, planned_rows, strict=True)
            if planned_row != stored_row
        ]
        for row_to_update in rows_to_update:
            logger.info(
                f"{row_to_update.act_number}: {row_to_update.printed_title}, "
                f"{row_to_update.commencement_date}"
            )
        logger.info(
            f"Plan: {len(rows_to_update):,} of {len(stored_rows):,} entries to update; "
            f"{len(commencements):,} commencement dates are listed"
        )
        if not is_commit:
            logger.info("Dry run: nothing written")
            return

        CRUDActsSupplementEntry(session).update_commencements(rows_to_update)
        session.expire_all()
        if CRUDActsSupplementEntry(session).get_commencement_rows() != planned_rows:
            raise HansardWriteCheckError("The stored entries differ from the plan")
        session.commit()
        logger.info("Committed")
        vacuum_analyze_written_tables(session, [ActsSupplementEntry.__tablename__])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Store the commencement dates of data/acts_supplement_commencements.json on the Acts Supplement entries, after checking that each Act number and title is a stored entry's"
    )
    parser.add_argument(
        "--commit",
        action="store_true",
        help="write, and check that every stored entry matches the plan; without it the script only logs the changes",
    )
    arguments = parser.parse_args()
    apply_acts_supplement_commencements(arguments.commit)
