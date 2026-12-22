from datetime import date
from typing import Optional

from pydantic import BaseModel, ConfigDict, RootModel

from enums import ActHistoryEntryKind, BillLinkSource


class RestoredActEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    ordinal: int
    printed_text: str
    printed_law_number: str
    printed_title: str
    printed_bill_number: Optional[str]
    first_reading_date: Optional[date]
    second_reading_date: Optional[date]
    third_reading_date: Optional[date]
    commencement_date: Optional[date]
    kind: ActHistoryEntryKind
    bill_link_source: Optional[BillLinkSource]
    bill_report_ids: list[str]


class RestoredAct(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    sso_code: str
    title: str
    entries: list[RestoredActEntry]


class RestoredActs(RootModel[list[RestoredAct]]):
    model_config = ConfigDict(frozen=True)
