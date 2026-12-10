from dataclasses import dataclass
from datetime import date
from typing import Optional

from enums import DivisionListStatus, DivisionQuestionSource, RecordedDissentChoice


@dataclass(frozen=True)
class RecordedDissentUpdate:
    id: int
    sitting_date: date
    parliament_number: int
    speech_ordinal: int
    choice: RecordedDissentChoice
    list_status: DivisionListStatus
    printed_list: str
    question_text: Optional[str]
    question_speech_ordinal: Optional[int]
    question_source: DivisionQuestionSource
    question_referred_text: Optional[str]
    question_referred_speech_ordinal: Optional[int]
