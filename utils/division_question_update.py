from dataclasses import dataclass
from typing import Optional

from enums import DivisionQuestionSource


@dataclass(frozen=True)
class DivisionQuestionUpdate:
    id: int
    question_text: Optional[str]
    question_speech_ordinal: Optional[int]
    question_source: DivisionQuestionSource
    question_referred_text: Optional[str]
    question_referred_speech_ordinal: Optional[int]
