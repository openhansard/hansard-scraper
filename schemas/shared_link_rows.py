from datetime import date
from typing import Optional

from pydantic import BaseModel, ConfigDict, RootModel

from enums import SpeechKind


class StoredLinkRow(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: int
    ordinal: int
    speaker: Optional[str]
    transcript: str
    kept_id: Optional[int]


class PlannedLinkRow(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: Optional[int]
    ordinal: int
    speaker: Optional[str]
    transcript: str
    kind: Optional[SpeechKind]


class ReportLinkRows(BaseModel):
    model_config = ConfigDict(frozen=True)

    report_id: int
    sprs_report_id: str
    report_type: str
    sitting_date: date
    stored_rows: tuple[StoredLinkRow, ...]
    planned_rows: tuple[PlannedLinkRow, ...]


class SharedLinkRows(RootModel[list[ReportLinkRows]]):
    pass
