from dataclasses import dataclass
from typing import Optional

from sqlmodel import Session, col, delete, select

from database.budget import BudgetReport
from enums import BudgetReportKind


@dataclass(frozen=True)
class BudgetReportRow:
    financial_year: int
    kind: BudgetReportKind
    body_printed: Optional[str]
    head_code: Optional[str]
    is_on_account: bool
    period_printed: Optional[str]
    sprs_report_id: str


class CRUDBudgetReport:
    def __init__(self, session: Session):
        self.session = session

    def add_many(self, budget_reports: list[BudgetReport]) -> None:
        self.session.add_all(budget_reports)
        self.session.flush()

    def get_rows(self) -> list[BudgetReportRow]:
        statement = select(
            BudgetReport.financial_year,
            BudgetReport.kind,
            BudgetReport.body_printed,
            BudgetReport.head_code,
            BudgetReport.is_on_account,
            BudgetReport.period_printed,
            BudgetReport.sprs_report_id,
        ).order_by(BudgetReport.sprs_report_id)
        return [BudgetReportRow(*row) for row in self.session.exec(statement).all()]

    def get_rows_by_sprs_report_ids(
        self, sprs_report_ids: list[str]
    ) -> list[BudgetReportRow]:
        statement = (
            select(
                BudgetReport.financial_year,
                BudgetReport.kind,
                BudgetReport.body_printed,
                BudgetReport.head_code,
                BudgetReport.is_on_account,
                BudgetReport.period_printed,
                BudgetReport.sprs_report_id,
            )
            .where(col(BudgetReport.sprs_report_id).in_(sprs_report_ids))
            .order_by(BudgetReport.sprs_report_id)
        )
        return [BudgetReportRow(*row) for row in self.session.exec(statement).all()]

    def delete_by_sprs_report_ids(self, sprs_report_ids: list[str]) -> int:
        statement = delete(BudgetReport).where(
            col(BudgetReport.sprs_report_id).in_(sprs_report_ids)
        )

        return self.session.exec(statement).rowcount

    def delete_all(self) -> int:
        statement = delete(BudgetReport)

        return self.session.exec(statement).rowcount
