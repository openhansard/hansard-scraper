from pydantic import BaseModel, ConfigDict, RootModel


class LeaveNameMisprint(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    printed: str
    reading: str
    reason: str


class LeaveNameMisprints(RootModel[list[LeaveNameMisprint]]):
    model_config = ConfigDict(frozen=True)
