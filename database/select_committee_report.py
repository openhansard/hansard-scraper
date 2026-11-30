from datetime import date
from typing import Optional

from sqlmodel import Field, SQLModel


class SelectCommitteeReport(SQLModel, table=True):
    __tablename__ = "select_committee_report"

    id: Optional[int] = Field(default=None, primary_key=True)

    parliament_report_id: int = Field(unique=True)
    printed_title: str
    presentation_date: date
    printed_parliament: str
    printed_session: str
