from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict

from enums import ActNumberSource, BillClass, BillNumberSource, RepealedActUrlSource


class PlannedBillFix(BaseModel):
    model_config = ConfigDict(frozen=True)

    bill_id: int
    title: str
    title_key: str
    report_ids: list[int]
    added_report_ids: list[int]
    changed_fields: list[str]
    first_sitting_date: datetime
    last_sitting_date: datetime
    is_passed: bool
    bill_number: Optional[str]
    bill_number_source: Optional[BillNumberSource]
    bill_class: Optional[BillClass]
    act_number: Optional[str]
    act_number_source: Optional[ActNumberSource]
    repealed_act_url: Optional[str]
    repealed_act_url_source: Optional[RepealedActUrlSource]
    bill_text_url: Optional[str]


class PlannedBillRetirement(BaseModel):
    model_config = ConfigDict(frozen=True)

    bill_id: int
    into_bill_id: Optional[int]
    report_ids: list[int]


class BillFixPlan(BaseModel):
    model_config = ConfigDict(frozen=True)

    bill_fixes: list[PlannedBillFix]
    retired_bills: list[PlannedBillRetirement]
    regrouped_report_ids: list[list[int]]
    unmatched_stored_bill_ids: list[int]
