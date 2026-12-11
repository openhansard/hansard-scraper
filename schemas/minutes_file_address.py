from datetime import date

from pydantic import BaseModel, ConfigDict, RootModel


class MinutesFileAddress(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    sitting_date: date
    replaced_file_url: str
    file_url: str
    size_bytes: int


class MinutesFileAddresses(RootModel[list[MinutesFileAddress]]):
    model_config = ConfigDict(frozen=True)
