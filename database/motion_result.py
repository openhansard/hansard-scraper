from typing import Optional

from sqlalchemy import UniqueConstraint
from sqlmodel import Field, SQLModel

import database.report  # noqa: F401 registers Report so the foreign key resolves
from enums import MotionResultKind


class MotionResult(SQLModel, table=True):
    __tablename__ = "motion_result"
    __table_args__ = (
        UniqueConstraint(
            "sprs_report_id",
            "ordinal",
            name="uq_motion_result_sprs_report_id_ordinal",
        ),
    )

    id: Optional[int] = Field(default=None, primary_key=True)

    ordinal: int
    result: MotionResultKind
    result_text: str
    result_ordinal: int

    sprs_report_id: str = Field(foreign_key="report.report_id")
    result_sprs_report_id: str = Field(foreign_key="report.report_id", index=True)
