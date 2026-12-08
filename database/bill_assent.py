from datetime import date
from typing import Optional

from sqlmodel import Field, SQLModel

import database.bill  # noqa: F401 registers Bill and Report so the foreign keys resolve
from enums import BillAssentDateKind, BillAssentSource


class BillAssent(SQLModel, table=True):
    __tablename__ = "bill_assent"

    id: Optional[int] = Field(default=None, primary_key=True)

    printed_title: str
    printed_date: str
    assent_date: date
    assent_date_kind: BillAssentDateKind
    source: BillAssentSource

    bill_id: int = Field(foreign_key="bill.id", unique=True)
    report_id: int = Field(foreign_key="report.id", index=True)
