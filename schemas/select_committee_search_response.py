from datetime import date, datetime
from typing import Annotated

from pydantic import BaseModel, BeforeValidator, ConfigDict
from pydantic.alias_generators import to_camel

_PRINTED_DATE_FORMAT = "%d-%m-%Y"


def _parse_printed_date(printed_date: str) -> date:
    return datetime.strptime(printed_date, _PRINTED_DATE_FORMAT).date()


class SelectCommitteeSearchRow(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel, populate_by_name=True, frozen=True
    )

    report_id: int
    report_title: str
    presentation_date: Annotated[date, BeforeValidator(_parse_printed_date)]
    parl_text: str
    session_text: str


class SelectCommitteeSearchResponse(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel, populate_by_name=True, frozen=True
    )

    search_result: list[SelectCommitteeSearchRow]
    last_page: int
