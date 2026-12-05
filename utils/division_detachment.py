from dataclasses import dataclass
from typing import Optional

from enums import DivisionCountSource, DivisionListStatus, DivisionQuestionSource


@dataclass(frozen=True)
class DivisionDetachment:
    division_id: int
    printed_counts: str
    ayes: int
    noes: int
    abstentions: Optional[int]
    sprs_report_id: Optional[str]
    report_division_number: Optional[int]
    speech_ordinal: Optional[int]
    count_source: DivisionCountSource
    absent: Optional[int]
    paired: Optional[int]
    list_status: DivisionListStatus
    printed_list: Optional[str]
    question_text: Optional[str]
    question_speech_ordinal: Optional[int]
    question_source: DivisionQuestionSource
    question_referred_text: Optional[str]
    question_referred_speech_ordinal: Optional[int]
