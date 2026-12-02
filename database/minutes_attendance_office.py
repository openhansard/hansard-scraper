from datetime import datetime
from typing import Optional

from sqlalchemy import Column, DateTime, UniqueConstraint
from sqlmodel import Field, SQLModel

import database.minutes  # noqa: F401 registers Minutes so the foreign key resolves
import database.speaker  # noqa: F401 registers Speaker so the foreign key resolves


class MinutesAttendanceOffice(SQLModel, table=True):
    __tablename__ = "minutes_attendance_office"
    __table_args__ = (
        UniqueConstraint(
            "minutes_id",
            "speaker_id",
            name="uq_minutes_attendance_office_minutes_id_speaker_id",
        ),
    )

    id: Optional[int] = Field(default=None, primary_key=True)

    office_printed: str
    entry_line_printed: str

    extracted_at: datetime = Field(
        sa_column=Column(DateTime(timezone=True), nullable=False)
    )

    minutes_id: int = Field(foreign_key="minutes.id", index=True)
    speaker_id: Optional[int] = Field(
        default=None, foreign_key="speaker.id", index=True
    )
