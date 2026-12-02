from datetime import date
from typing import Optional

from pydantic import BaseModel, ConfigDict


class PlannedMinutesAttendanceOffice(BaseModel):
    model_config = ConfigDict(frozen=True)

    minutes_id: int
    sitting_date: date
    office_printed: str
    entry_line_printed: str
    speaker_id: Optional[int]


class SkippedMinutesAttendanceEntry(BaseModel):
    model_config = ConfigDict(frozen=True)

    minutes_id: int
    sitting_date: date
    entry_line_printed: str
    reason: str


class MinutesAttendanceOfficePlan(BaseModel):
    model_config = ConfigDict(frozen=True)

    minutes_ids: list[int]
    minutes_attendance_offices: list[PlannedMinutesAttendanceOffice]
    skipped_entries: list[SkippedMinutesAttendanceEntry]
