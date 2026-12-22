from datetime import date
from typing import Optional

from pydantic import BaseModel, ConfigDict

from enums import ActHistoryEntryKind, BillLinkSource


class PlannedRestoredActEntry(BaseModel):
    model_config = ConfigDict(frozen=True)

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
    bill_id: Optional[int]


class PlannedRestoredAct(BaseModel):
    model_config = ConfigDict(frozen=True)

    sso_code: str
    title: str
    repealed_act_entry_id: int
    entries: list[PlannedRestoredActEntry]


class RestoredActPlan(BaseModel):
    model_config = ConfigDict(frozen=True)

    acts: list[PlannedRestoredAct]
    stored_sso_codes: list[str]
