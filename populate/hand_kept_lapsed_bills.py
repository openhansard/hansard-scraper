from sqlmodel import Session

from crud.bill import CRUDBill
from crud.bill_report import CRUDBillReport
from exceptions import HansardWriteCheckError
from schemas.hand_kept_lapsed_bill import HandKeptLapsedBill
from schemas.lapsed_bill_plan import LapsedBillPlan
from services.hand_kept_lapsed_bill import get_lapsed_bill_plan


def get_hand_kept_lapsed_bill_plan(
    session: Session, hand_kept_lapsed_bills: list[HandKeptLapsedBill]
) -> LapsedBillPlan:
    return get_lapsed_bill_plan(
        hand_kept_lapsed_bills,
        CRUDBill(session).get_rows(),
        CRUDBillReport(session).get_sitting_date_report_type_rows(),
        CRUDBill(session).get_passed_bill_id_rows(),
    )


def _validate_can_commit_lapsed_bill_plan(
    session: Session, plan: LapsedBillPlan
) -> None:
    stored_links = {
        passed_bill_id_row.id: passed_bill_id_row.passed_bill_id
        for passed_bill_id_row in CRUDBill(session).get_passed_bill_id_rows()
        if passed_bill_id_row.passed_bill_id is not None
    }
    planned_links = {link.lapsed_bill_id: link.passed_bill_id for link in plan.links}
    if stored_links != planned_links:
        raise HansardWriteCheckError(
            f"{len(stored_links)} Bills hold a passed Bill after the write, the plan has {len(planned_links)}"
        )


def write_lapsed_bill_plan(session: Session, plan: LapsedBillPlan) -> None:
    CRUDBill(session).set_passed_bill_ids(
        {
            **{link.lapsed_bill_id: link.passed_bill_id for link in plan.links},
            **{bill_id: None for bill_id in plan.unlisted_bill_ids},
        }
    )
    _validate_can_commit_lapsed_bill_plan(session, plan)
