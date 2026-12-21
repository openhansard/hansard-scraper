import argparse
from pathlib import Path

from sqlmodel import Session

import database.speech  # noqa: F401 registers Speech so the Report relationship resolves
from database.init import engine
from exceptions import HansardWriteCheckError
from logs import logger
from populate.hand_kept_lapsed_bills import (
    get_hand_kept_lapsed_bill_plan,
    write_lapsed_bill_plan,
)
from populate.written_tables import vacuum_analyze_written_tables
from schemas.lapsed_bill_plan import LapsedBillPlan
from settings import settings
from utils.data_files import get_hand_kept_lapsed_bills
from utils.write_target import validate_can_write


def _log_plan(plan: LapsedBillPlan) -> None:
    changed_links = [
        link for link in plan.links if link.stored_passed_bill_id != link.passed_bill_id
    ]
    for link in changed_links:
        logger.info(
            f"Bill {link.lapsed_bill_id}: passed Bill {link.stored_passed_bill_id} -> {link.passed_bill_id}"
        )
    for bill_id in plan.unlisted_bill_ids:
        logger.info(f"Bill {bill_id}: passed Bill cleared, no entry lists it")
    logger.info(
        f"Plan: {len(plan.links):,} listed pairs, {len(changed_links):,} to set or change, "
        f"{len(plan.links) - len(changed_links):,} already stored, {len(plan.unlisted_bill_ids):,} stored links to clear"
    )


def apply_hand_kept_lapsed_bills(plan_path: Path, is_commit: bool) -> None:
    if not is_commit:
        with Session(engine) as session:
            plan = get_hand_kept_lapsed_bill_plan(session, get_hand_kept_lapsed_bills())
        _log_plan(plan)
        plan_path.write_text(plan.model_dump_json(indent=1))
        logger.info("Dry run: nothing written")
        return

    validate_can_write(settings.database_url)
    reviewed_plan = LapsedBillPlan.model_validate_json(plan_path.read_text())
    with Session(engine) as session:
        plan = get_hand_kept_lapsed_bill_plan(session, get_hand_kept_lapsed_bills())
        if plan != reviewed_plan:
            raise HansardWriteCheckError("The plan differs from the reviewed plan")
        _log_plan(plan)
        write_lapsed_bill_plan(session, plan)
        session.commit()
        logger.info("Committed")
        vacuum_analyze_written_tables(session, ["bill"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Store the passed Bill of each lapsed Bill in data/hand_kept_lapsed_bills.json in bill.passed_bill_id, after checking that each side names one stored Bill, the lapsed one is not passed, the passed one is, and the passed one starts after the lapsed one ends"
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
        help="check the plan is unchanged, then write the links it lists and clear any stored link the file does not list",
    )
    arguments = parser.parse_args()
    apply_hand_kept_lapsed_bills(arguments.plan_file, arguments.commit)
