from datetime import date

from pydantic import BaseModel, ConfigDict, RootModel


class ActsSupplementCommencement(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    act_number: str
    printed_title: str
    commencement_date: date
    source_url: str


class ActsSupplementCommencements(RootModel[list[ActsSupplementCommencement]]):
    model_config = ConfigDict(frozen=True)
