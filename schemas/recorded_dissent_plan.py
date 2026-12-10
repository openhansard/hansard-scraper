from datetime import date
from typing import Optional

from pydantic import BaseModel, ConfigDict

from enums import (
    DivisionListStatus,
    DivisionQuestionSource,
    DivisionVoteNameRule,
    RecordedDissentChoice,
)


class PlannedRecordedDissentMember(BaseModel):
    model_config = ConfigDict(frozen=True)

    ordinal: int
    printed_name: str
    speaker_id: Optional[int]
    name_rule: Optional[DivisionVoteNameRule]


class PlannedRecordedDissent(BaseModel):
    model_config = ConfigDict(frozen=True)

    sprs_report_id: str
    sitting_date: date
    parliament_number: int
    report_dissent_number: int
    speech_ordinal: int
    choice: RecordedDissentChoice
    list_status: DivisionListStatus
    printed_list: str
    question_text: Optional[str]
    question_speech_ordinal: Optional[int]
    question_source: DivisionQuestionSource
    question_referred_text: Optional[str]
    question_referred_speech_ordinal: Optional[int]
    members: list[PlannedRecordedDissentMember]


class PlannedUnreadDissentRow(BaseModel):
    model_config = ConfigDict(frozen=True)

    report_id: int
    sprs_report_id: str
    speech_ordinal: int
    printed_text: str


class RecordedDissentPlan(BaseModel):
    model_config = ConfigDict(frozen=True)

    report_ids: list[int]
    sprs_report_ids: list[str]
    recorded_dissents: list[PlannedRecordedDissent]
    unread_rows: list[PlannedUnreadDissentRow]
