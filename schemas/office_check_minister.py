from datetime import date

from pydantic import BaseModel, ConfigDict, Field, RootModel

_HTTPS_URL_PATTERN = r"^https://"


class OfficeCheckMinister(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    member_name: str
    person_canonical_name: str
    ministry_name: str
    start_date: date
    end_date: date
    source_url: str = Field(pattern=_HTTPS_URL_PATTERN)


class OfficeCheckMinisters(RootModel[list[OfficeCheckMinister]]):
    model_config = ConfigDict(frozen=True)
