from typing import Optional

from sqlalchemy import UniqueConstraint
from sqlmodel import Field, SQLModel

import database.report  # noqa: F401 registers Report so the foreign key resolves
from enums import BudgetLineFlag, BudgetLineKind, BudgetReportKind, BudgetSide


class BudgetReport(SQLModel, table=True):
    __tablename__ = "budget_report"

    id: Optional[int] = Field(default=None, primary_key=True)

    financial_year: int
    kind: BudgetReportKind
    body_printed: Optional[str] = None
    head_code: Optional[str] = None
    is_on_account: bool
    period_printed: Optional[str] = None

    sprs_report_id: str = Field(foreign_key="report.report_id", unique=True)


class BudgetLine(SQLModel, table=True):
    __tablename__ = "budget_line"
    __table_args__ = (
        UniqueConstraint(
            "sprs_report_id",
            "ordinal",
            "position",
            name="uq_budget_line_sprs_report_id_ordinal_position",
        ),
    )

    id: Optional[int] = Field(default=None, primary_key=True)

    ordinal: int
    position: int
    kind: BudgetLineKind
    side: Optional[BudgetSide] = None
    head_printed: Optional[str] = None
    head_code: Optional[str] = None
    amount_printed: Optional[str] = None
    flag: Optional[BudgetLineFlag] = None
    paper_printed: Optional[str] = None
    period_printed: Optional[str] = None
    wording_printed: Optional[str] = None

    sprs_report_id: str = Field(foreign_key="report.report_id")
