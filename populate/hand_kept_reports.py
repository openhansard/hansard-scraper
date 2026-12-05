from sqlmodel import Session

from crud.report import CRUDReport
from schemas.bill_title_correction import BillTitleCorrection
from schemas.hand_kept_act_link import HandKeptActLink
from schemas.hand_kept_bill import HandKeptBill
from services.hand_kept_report import (
    build_report_id_to_row_id,
    get_cited_report_ids,
)


def get_report_id_to_row_id(
    session: Session,
    bill_title_corrections: list[BillTitleCorrection],
    hand_kept_bills: list[HandKeptBill],
    hand_kept_act_links: list[HandKeptActLink],
) -> dict[str, int]:
    cited_report_ids = get_cited_report_ids(
        bill_title_corrections, hand_kept_bills, hand_kept_act_links
    )
    return build_report_id_to_row_id(
        cited_report_ids, CRUDReport(session).get_by_report_ids(cited_report_ids)
    )
