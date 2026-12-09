import argparse
from collections import Counter
from pathlib import Path

from sqlmodel import Session

from database.bill import Bill, BillReport
from database.init import engine
from exceptions import HansardWriteCheckError
from logs import logger
from populate.bill_fixes import get_bill_fix_plan, write_bill_fix_plan
from populate.written_tables import vacuum_analyze_written_tables
from schemas.bill_fix_plan import BillFixPlan
from settings import settings
from utils.data_files import (
    get_bill_title_corrections,
    get_hand_kept_bills,
    get_hand_kept_budget_debates,
    get_hand_kept_passed_bills,
)
from utils.row_counts import format_row_counts
from utils.write_target import validate_can_write


def _log_plan(plan: BillFixPlan) -> None:
    logger.info(
        f"Bills to fix: {len(plan.bill_fixes):,}, {sum(bool(planned_bill_fix.added_report_ids) for planned_bill_fix in plan.bill_fixes):,} of them joining a report"
    )
    logger.info(
        f"Fields changed: {format_row_counts(Counter(field_name for planned_bill_fix in plan.bill_fixes for field_name in planned_bill_fix.changed_fields))}"
    )
    logger.info(
        f"Bill number sources set: {format_row_counts(Counter(planned_bill_fix.bill_number_source.value for planned_bill_fix in plan.bill_fixes if 'bill_number' in planned_bill_fix.changed_fields and planned_bill_fix.bill_number_source is not None))}"
    )
    for planned_bill_fix in plan.bill_fixes:
        logger.info(
            f"Bill {planned_bill_fix.bill_id} {planned_bill_fix.title!r}: {', '.join(planned_bill_fix.changed_fields)}; number {planned_bill_fix.bill_number} ({None if planned_bill_fix.bill_number_source is None else planned_bill_fix.bill_number_source.value}), passed {planned_bill_fix.is_passed}, reports added {planned_bill_fix.added_report_ids}"
        )
    logger.info(
        f"Bills to retire: {len(plan.retired_bills):,}, {sum(planned_retirement.into_bill_id is not None for planned_retirement in plan.retired_bills):,} of them into another bill and {sum(planned_retirement.into_bill_id is None for planned_retirement in plan.retired_bills):,} with every report left out of the bills"
    )
    for planned_retirement in plan.retired_bills:
        logger.info(
            f"Retire bill {planned_retirement.bill_id}: reports {planned_retirement.report_ids}, into {planned_retirement.into_bill_id}"
        )
    logger.info(
        f"Planned bills that regroup stored reports: {len(plan.regrouped_report_ids):,}; stored bills matching no planned bill: {len(plan.unmatched_stored_bill_ids):,}"
    )
    for report_ids in plan.regrouped_report_ids:
        logger.info(f"Regrouped reports: {report_ids}")


def apply_bill_fixes(plan_path: Path, is_commit: bool) -> None:
    if not is_commit:
        with Session(engine) as session:
            plan = get_bill_fix_plan(
                session,
                get_bill_title_corrections(),
                get_hand_kept_bills(),
                get_hand_kept_budget_debates(),
                get_hand_kept_passed_bills(),
            )
        _log_plan(plan)
        plan_path.write_text(plan.model_dump_json(indent=1))
        logger.info("Dry run: nothing written")
        return

    validate_can_write(settings.database_url)
    reviewed_plan = BillFixPlan.model_validate_json(plan_path.read_text())
    with Session(engine) as session:
        plan = get_bill_fix_plan(
            session,
            get_bill_title_corrections(),
            get_hand_kept_bills(),
            get_hand_kept_budget_debates(),
            get_hand_kept_passed_bills(),
        )
        if plan != reviewed_plan:
            raise HansardWriteCheckError("The plan differs from the reviewed plan")
        _log_plan(plan)
        write_bill_fix_plan(session, plan)
        session.commit()
        logger.info("Committed")
        vacuum_analyze_written_tables(
            session, [Bill.__tablename__, BillReport.__tablename__]
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Bring stored bills to what the grouping rules and their fixes plan (cut-off first readings joined, headings and select committee motions joined to their Bills, bills the rules leave out retired, numbers the Acts' histories print, numbers by title and year, and passed bills the grouping misses), checked against a reviewed plan"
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
        help="check the plan is unchanged, then write the bill fixes it lists",
    )
    arguments = parser.parse_args()
    apply_bill_fixes(arguments.plan_file, arguments.commit)
