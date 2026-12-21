import argparse

from sqlmodel import Session

import database.speech  # noqa: F401 registers Speech so the Report relationship resolves
from crud.act import CRUDAct
from crud.act_history_entry import CRUDActHistoryEntry
from crud.repealed_act_entry import CRUDRepealedActEntry
from database.init import engine
from database.repealed_acts import RepealedActEntry
from exceptions import HansardWriteCheckError
from logs import logger
from populate.written_tables import vacuum_analyze_written_tables
from services.repealed_act_commencement import (
    build_commencement_rows,
    validate_can_apply_commencements,
)
from settings import settings
from utils.data_files import get_repealed_act_commencements
from utils.write_target import validate_can_write


def apply_repealed_act_commencements(is_commit: bool) -> None:
    if is_commit:
        validate_can_write(settings.database_url)
    commencements = get_repealed_act_commencements()
    with Session(engine) as session:
        stored_rows = CRUDRepealedActEntry(session).get_commencement_rows()
        validate_can_apply_commencements(
            commencements,
            stored_rows,
            CRUDAct(session).get_rows(),
            CRUDActHistoryEntry(session).get_rows(),
        )
        planned_rows = build_commencement_rows(commencements, stored_rows)
        rows_to_update = [
            planned_row
            for stored_row, planned_row in zip(stored_rows, planned_rows, strict=True)
            if planned_row != stored_row
        ]
        for row_to_update in rows_to_update:
            logger.info(
                f"{row_to_update.sso_code}: {row_to_update.commencement_law_number}, "
                f"{row_to_update.commencement_date}, {row_to_update.commencement_source}"
            )
        logger.info(
            f"Plan: {len(rows_to_update):,} of {len(stored_rows):,} entries to update; "
            f"{len(commencements):,} commencement dates are listed"
        )
        if not is_commit:
            logger.info("Dry run: nothing written")
            return

        CRUDRepealedActEntry(session).update_commencements(rows_to_update)
        session.expire_all()
        if CRUDRepealedActEntry(session).get_commencement_rows() != planned_rows:
            raise HansardWriteCheckError("The stored entries differ from the plan")
        session.commit()
        logger.info("Committed")
        vacuum_analyze_written_tables(session, [RepealedActEntry.__tablename__])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Store the commencement dates of data/repealed_act_commencements.json on the repealed Act entries, after checking each date taken from a Legislative History against the stored entry"
    )
    parser.add_argument(
        "--commit",
        action="store_true",
        help="write, and check that every stored entry matches the plan; without it the script only logs the changes",
    )
    arguments = parser.parse_args()
    apply_repealed_act_commencements(arguments.commit)
