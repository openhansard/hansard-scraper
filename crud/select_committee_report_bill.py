from dataclasses import dataclass

from sqlmodel import Session, col, delete, select

from database.select_committee_report_bill import SelectCommitteeReportBill
from enums import SelectCommitteeLinkRule


@dataclass(frozen=True)
class SelectCommitteeReportBillRow:
    id: int
    rule: SelectCommitteeLinkRule
    select_committee_report_id: int
    bill_id: int


class CRUDSelectCommitteeReportBill:
    def __init__(self, session: Session):
        self.session = session

    def add_many(
        self, select_committee_report_bills: list[SelectCommitteeReportBill]
    ) -> None:
        self.session.add_all(select_committee_report_bills)
        self.session.flush()

    def get_rows(self) -> list[SelectCommitteeReportBillRow]:
        statement = select(
            SelectCommitteeReportBill.id,
            SelectCommitteeReportBill.rule,
            SelectCommitteeReportBill.select_committee_report_id,
            SelectCommitteeReportBill.bill_id,
        ).order_by(
            SelectCommitteeReportBill.select_committee_report_id,
            SelectCommitteeReportBill.bill_id,
        )
        return [
            SelectCommitteeReportBillRow(*row)
            for row in self.session.exec(statement).all()
        ]

    def delete_by_bill_ids(self, bill_ids: list[int]) -> int:
        statement = delete(SelectCommitteeReportBill).where(
            col(SelectCommitteeReportBill.bill_id).in_(bill_ids)
        )

        return self.session.exec(statement).rowcount
