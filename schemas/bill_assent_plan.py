from datetime import date

from pydantic import BaseModel, ConfigDict

from enums import BillAssentDateKind, BillAssentRefusalReason, BillAssentSource


class PlannedBillAssent(BaseModel):
    model_config = ConfigDict(frozen=True)

    printed_title: str
    printed_date: str
    assent_date: date
    assent_date_kind: BillAssentDateKind
    source: BillAssentSource
    bill_id: int
    report_id: int


class RefusedBillAssent(BaseModel):
    model_config = ConfigDict(frozen=True)

    reason: BillAssentRefusalReason
    printed_title: str
    assent_date: date
    report_id: int
    bill_ids: list[int]
    not_passed_bill_ids: list[int]


class BillAssentPlan(BaseModel):
    model_config = ConfigDict(frozen=True)

    notice_count: int
    notice_without_assent_count: int
    printed_assent_count: int
    printed_long_title_count: int
    a2b_sitting_count: int
    printed_a2b_count: int
    duplicate_printing_count: int
    assents: list[PlannedBillAssent]
    refusals: list[RefusedBillAssent]
