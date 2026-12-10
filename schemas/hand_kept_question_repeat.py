from pydantic import BaseModel, ConfigDict, RootModel


class HandKeptQuestionRepeat(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    person_id: int
    first_report_id: str
    first_question_position: int
    second_report_id: str
    second_question_position: int
    reason: str
    source: str


class HandKeptQuestionRepeats(RootModel[list[HandKeptQuestionRepeat]]):
    model_config = ConfigDict(frozen=True)
