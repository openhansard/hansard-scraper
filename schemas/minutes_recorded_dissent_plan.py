from datetime import date
from typing import Optional

from pydantic import BaseModel, ConfigDict

from enums import (
    DivisionListStatus,
    MinutesRecordedDissentPairing,
    RecordedDissentChoice,
)
from schemas.recorded_dissent_plan import PlannedRecordedDissentMember


class PlannedMinutesRecordedDissent(BaseModel):
    model_config = ConfigDict(frozen=True)

    minutes_id: int
    sitting_date: date
    parliament_number: int
    ordinal: int
    choice: RecordedDissentChoice
    printed_decision: str
    question_text: Optional[str]
    printed_count: Optional[int]
    printed_list: str
    list_status: DivisionListStatus
    pairing: MinutesRecordedDissentPairing
    # NOTE: the paired Hansard row; None means the write adds a minutes-only recorded dissent for this row
    recorded_dissent_id: Optional[int]
    # NOTE: the report the minutes' item heading names, for a minutes-only recorded dissent; a paired row keeps its Hansard row's report
    sprs_report_id: Optional[str]
    members: list[PlannedRecordedDissentMember]


class PlannedUnreadMinutesMention(BaseModel):
    model_config = ConfigDict(frozen=True)

    minutes_id: int
    sitting_date: date
    printed_text: str


class MinutesRecordedDissentPlan(BaseModel):
    model_config = ConfigDict(frozen=True)

    minutes_ids: list[int]
    minutes_recorded_dissents: list[PlannedMinutesRecordedDissent]
    unread_mentions: list[PlannedUnreadMinutesMention]
