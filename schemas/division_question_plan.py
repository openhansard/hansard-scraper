from typing import Optional

from pydantic import BaseModel, ConfigDict

from enums import DivisionQuestionSource


class PlannedDivisionQuestion(BaseModel):
    model_config = ConfigDict(frozen=True)

    division_id: int
    question_text: Optional[str]
    question_speech_ordinal: Optional[int]
    question_source: DivisionQuestionSource
    question_referred_text: Optional[str]
    question_referred_speech_ordinal: Optional[int]


class DivisionQuestionPlan(BaseModel):
    model_config = ConfigDict(frozen=True)

    division_questions: list[PlannedDivisionQuestion]
    unmatched_division_ids: list[int]
