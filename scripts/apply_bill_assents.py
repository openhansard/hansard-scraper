import argparse
from collections import Counter
from pathlib import Path

from sqlmodel import Session

from crud.bill_assent import CRUDBillAssent
from database.bill_assent import BillAssent
from database.init import engine
from exceptions import HansardWriteCheckError
from logs import logger
from populate.bill_assents import get_bill_assent_plan, write_bill_assent_plan
from populate.written_tables import vacuum_analyze_written_tables
from schemas.bill_assent_plan import BillAssentPlan
from settings import settings
from utils.row_counts import format_row_counts
from utils.sitting_dates import get_decade_label
from utils.write_target import validate_can_write


def _log_plan(session: Session, plan: BillAssentPlan) -> None:
    logger.info(
        f"Assent notices with text: {plan.notice_count:,}, {plan.notice_without_assent_count:,} with no bill line read"
    )
    logger.info(
        f"Bill lines read: {plan.printed_assent_count:,}, {plan.duplicate_printing_count:,} of them a second printing of the same assent"
    )
    logger.info(f"Long-title lines read: {plan.printed_long_title_count:,}")
    logger.info(
        f"Sittings with an a2b list: {plan.a2b_sitting_count:,}, {plan.printed_a2b_count:,} lines read"
    )
    logger.info(
        f"Assents by decade of assent: {format_row_counts(Counter(get_decade_label(planned_assent.assent_date) for planned_assent in plan.assents))}"
    )
    logger.info(
        f"Assents by date kind: {format_row_counts(Counter(planned_assent.assent_date_kind.value for planned_assent in plan.assents))}"
    )
    logger.info(
        f"Lines refused: {format_row_counts(Counter(refusal.reason.value for refusal in plan.refusals))}"
    )
    for refusal in plan.refusals:
        if refusal.bill_ids:
            logger.info(
                f"Refused {refusal.reason.value}: {refusal.printed_title!r} assented {refusal.assent_date}, report {refusal.report_id}, bills {refusal.bill_ids}"
            )
    refusals_naming_not_passed_bills = [
        refusal for refusal in plan.refusals if refusal.not_passed_bill_ids
    ]
    logger.info(
        f"Refused lines whose title key names a bill stored as not passed: {len(refusals_naming_not_passed_bills):,}, bills {[bill_id for refusal in refusals_naming_not_passed_bills for bill_id in refusal.not_passed_bill_ids]}"
    )
    stored_assents = {
        (bill_assent_row.bill_id, bill_assent_row.report_id)
        for bill_assent_row in CRUDBillAssent(session).get_rows()
    }
    logger.info(
        f"Assents: {len(plan.assents):,} planned, {sum((planned_assent.bill_id, planned_assent.report_id) in stored_assents for planned_assent in plan.assents):,} already stored, {len(stored_assents):,} stored"
    )


def _validate_can_commit_bill_assents(session: Session, plan: BillAssentPlan) -> None:
    stored_count = CRUDBillAssent(session).get_count()
    if stored_count != len(plan.assents):
        raise HansardWriteCheckError(
            f"{stored_count} bill assents are stored, the plan has {len(plan.assents)}"
        )


def apply_bill_assents(plan_path: Path, is_commit: bool) -> None:
    if not is_commit:
        with Session(engine) as session:
            plan = get_bill_assent_plan(session)
            _log_plan(session, plan)
        plan_path.write_text(plan.model_dump_json(indent=1))
        logger.info("Dry run: nothing written")
        return

    validate_can_write(settings.database_url)
    reviewed_plan = BillAssentPlan.model_validate_json(plan_path.read_text())
    with Session(engine) as session:
        plan = get_bill_assent_plan(session)
        if plan != reviewed_plan:
            raise HansardWriteCheckError("The plan differs from the reviewed plan")
        _log_plan(session, plan)
        write_bill_assent_plan(session, plan)
        _validate_can_commit_bill_assents(session, plan)
        session.commit()
        logger.info("Committed")
        vacuum_analyze_written_tables(session, [BillAssent.__tablename__])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Store each bill's assent as Hansard's Assents to Bills Passed notices print it, when one passed bill takes the line, checked against a reviewed plan"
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
        help="check the plan is unchanged, then store the assents it lists",
    )
    arguments = parser.parse_args()
    apply_bill_assents(arguments.plan_file, arguments.commit)
