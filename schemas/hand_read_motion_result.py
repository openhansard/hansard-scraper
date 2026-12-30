from pydantic import BaseModel, ConfigDict, RootModel

from enums import MotionResultKind


class HandReadMotionResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    sprs_report_id: str
    ordinal: int
    result: MotionResultKind
    result_text: str
    result_sprs_report_id: str
    result_ordinal: int


class HandReadMotionResults(RootModel[list[HandReadMotionResult]]):
    model_config = ConfigDict(frozen=True)
