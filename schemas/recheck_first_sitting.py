from datetime import date

from pydantic import BaseModel, ConfigDict, RootModel


class RecheckFirstSitting(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    sitting_date: date
    recheck_from: date
    reason: str


class RecheckFirstSittings(RootModel[list[RecheckFirstSitting]]):
    model_config = ConfigDict(frozen=True)
