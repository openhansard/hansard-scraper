from typing import Optional

from sqlalchemy import UniqueConstraint
from sqlmodel import Field, SQLModel

import database.minutes  # noqa: F401 registers Minutes so the foreign key resolves
import database.recorded_dissent  # noqa: F401 registers RecordedDissent so the foreign key resolves
from enums import (
    DivisionListStatus,
    MinutesRecordedDissentPairing,
    RecordedDissentChoice,
)


class MinutesRecordedDissent(SQLModel, table=True):
    __tablename__ = "minutes_recorded_dissent"
    __table_args__ = (
        UniqueConstraint(
            "minutes_id",
            "ordinal",
            name="uq_minutes_recorded_dissent_minutes_id_ordinal",
        ),
    )

    id: Optional[int] = Field(default=None, primary_key=True)

    ordinal: int
    choice: RecordedDissentChoice
    printed_decision: str
    question_text: Optional[str] = None
    printed_count: Optional[int] = None
    printed_list: str

    list_status: DivisionListStatus
    pairing: MinutesRecordedDissentPairing

    minutes_id: int = Field(foreign_key="minutes.id", index=True)
    recorded_dissent_id: int = Field(foreign_key="recorded_dissent.id", index=True)
