from pydantic import BaseModel, ConfigDict, Field, RootModel

from enums import MinistrySeeAlsoKind

_HTTPS_URL_PATTERN = r"^https://"
_EFFECTIVE_DATE_PATTERN = r"^\d{4}(-\d{2}(-\d{2})?)?$"


class MinistryNames(RootModel[list[str]]):
    model_config = ConfigDict(frozen=True)


class OfficeTitleMinistryEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    office_printed: str
    ministry_names: list[str]
    reason: str


class OfficeTitleMinistryEntries(RootModel[list[OfficeTitleMinistryEntry]]):
    model_config = ConfigDict(frozen=True)


class MinistrySeeAlsoEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    ministry_name: str
    see_also_ministry_name: str
    note: str
    source_url: str = Field(pattern=_HTTPS_URL_PATTERN)
    source_title: str
    effective_date_printed: str = Field(pattern=_EFFECTIVE_DATE_PATTERN)
    kind: MinistrySeeAlsoKind


class MinistrySeeAlsoEntries(RootModel[list[MinistrySeeAlsoEntry]]):
    model_config = ConfigDict(frozen=True)
