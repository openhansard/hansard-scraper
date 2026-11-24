from enum import StrEnum
from typing import Optional

from pydantic import BaseModel, ConfigDict


class ParliamentaryQuestionRolesRoundOneKind(StrEnum):
    QUESTION = "question"
    STATE = "state"
    PARTICIPANT = "participant"


class ParliamentaryQuestionRolesRoundOneRow(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: ParliamentaryQuestionRolesRoundOneKind
    report_id: int
    role: Optional[str] = None
    speaker_id: Optional[int] = None
    printed_name: Optional[str] = None
    state: Optional[str] = None
    answerer_rank: Optional[int] = None
