from dataclasses import dataclass
from typing import Optional

from sqlmodel import Session, col, delete, select

from database.budget import BudgetLine
from enums import BudgetLineFlag, BudgetLineKind, BudgetSide


@dataclass(frozen=True)
class BudgetLineRow:
    ordinal: int
    position: int
    kind: BudgetLineKind
    side: Optional[BudgetSide]
    head_printed: Optional[str]
    head_code: Optional[str]
    amount_printed: Optional[str]
    flag: Optional[BudgetLineFlag]
    paper_printed: Optional[str]
    period_printed: Optional[str]
    wording_printed: Optional[str]
    sprs_report_id: str


class CRUDBudgetLine:
    def __init__(self, session: Session):
        self.session = session

    def add_many(self, budget_lines: list[BudgetLine]) -> None:
        self.session.add_all(budget_lines)
        self.session.flush()

    def get_rows(self) -> list[BudgetLineRow]:
        statement = select(
            BudgetLine.ordinal,
            BudgetLine.position,
            BudgetLine.kind,
            BudgetLine.side,
            BudgetLine.head_printed,
            BudgetLine.head_code,
            BudgetLine.amount_printed,
            BudgetLine.flag,
            BudgetLine.paper_printed,
            BudgetLine.period_printed,
            BudgetLine.wording_printed,
            BudgetLine.sprs_report_id,
        ).order_by(BudgetLine.sprs_report_id, BudgetLine.ordinal, BudgetLine.position)
        return [BudgetLineRow(*row) for row in self.session.exec(statement).all()]

    def get_rows_by_sprs_report_ids(
        self, sprs_report_ids: list[str]
    ) -> list[BudgetLineRow]:
        statement = (
            select(
                BudgetLine.ordinal,
                BudgetLine.position,
                BudgetLine.kind,
                BudgetLine.side,
                BudgetLine.head_printed,
                BudgetLine.head_code,
                BudgetLine.amount_printed,
                BudgetLine.flag,
                BudgetLine.paper_printed,
                BudgetLine.period_printed,
                BudgetLine.wording_printed,
                BudgetLine.sprs_report_id,
            )
            .where(col(BudgetLine.sprs_report_id).in_(sprs_report_ids))
            .order_by(
                BudgetLine.sprs_report_id, BudgetLine.ordinal, BudgetLine.position
            )
        )
        return [BudgetLineRow(*row) for row in self.session.exec(statement).all()]

    def delete_by_sprs_report_ids(self, sprs_report_ids: list[str]) -> int:
        statement = delete(BudgetLine).where(
            col(BudgetLine.sprs_report_id).in_(sprs_report_ids)
        )

        return self.session.exec(statement).rowcount

    def delete_all(self) -> int:
        statement = delete(BudgetLine)

        return self.session.exec(statement).rowcount
