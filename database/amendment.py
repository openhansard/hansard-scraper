from typing import Optional

from sqlalchemy import UniqueConstraint
from sqlmodel import Field, SQLModel

import database.report  # noqa: F401 registers Report so the foreign key resolves
import database.speaker  # noqa: F401 registers Speaker so the foreign key resolves
from enums import AmendmentOutcome, AmendmentTarget, PutForwardRule


class Amendment(SQLModel, table=True):
    __tablename__ = "amendment"
    __table_args__ = (
        UniqueConstraint(
            "sprs_report_id",
            "ordinal",
            "change_number",
            name="uq_amendment_sprs_report_id_ordinal_change_number",
        ),
    )

    id: Optional[int] = Field(default=None, primary_key=True)

    target: AmendmentTarget
    target_motion: Optional[str] = None
    ordinal: int
    change_number: int
    printed_text: Optional[str] = None
    outcome: Optional[AmendmentOutcome] = None
    outcome_text: Optional[str] = None
    outcome_ordinal: Optional[int] = None
    implied_outcome: Optional[AmendmentOutcome] = None
    implied_outcome_text: Optional[str] = None
    implied_outcome_ordinal: Optional[int] = None
    motion_ordinal: Optional[int] = None
    printed_name: Optional[str] = None
    rule: Optional[PutForwardRule] = None
    on_behalf_of: Optional[str] = None

    sprs_report_id: str = Field(foreign_key="report.report_id")
    outcome_sprs_report_id: Optional[str] = Field(
        default=None, foreign_key="report.report_id", index=True
    )
    motion_sprs_report_id: Optional[str] = Field(
        default=None, foreign_key="report.report_id", index=True
    )
    speaker_id: Optional[int] = Field(
        default=None, foreign_key="speaker.id", index=True
    )
    amends_id: Optional[int] = Field(
        default=None, foreign_key="amendment.id", index=True
    )
