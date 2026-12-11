from datetime import date, datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict

from enums import MinutesFileFormat


class PlannedMinutesFileReplacement(BaseModel):
    model_config = ConfigDict(frozen=True)

    replaced_file_url: str
    replaced_sha256: str
    replaced_size_bytes: int
    file_url: str
    file_name: str
    file_format: MinutesFileFormat
    sha256: str
    size_bytes: int
    fetched_at: datetime
    extracted_character_count: int
    extracted_text_sha256: str


class PlannedEntryLineChange(BaseModel):
    model_config = ConfigDict(frozen=True)

    replaced_entry_line_printed: str
    entry_line_printed: str


class MinutesFileReplacementPlan(BaseModel):
    model_config = ConfigDict(frozen=True)

    minutes_id: int
    sitting_date: date
    replacement: Optional[PlannedMinutesFileReplacement]
    entry_line_changes: list[PlannedEntryLineChange]
    minutes_attendance_office_count: int
