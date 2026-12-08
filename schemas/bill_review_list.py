from datetime import date
from typing import Optional

from pydantic import BaseModel, ConfigDict

from enums import (
    BillEra,
    BillResidueKind,
    BillResidueReason,
    BillResidueStatus,
    BillReviewItemKind,
)


class BillReviewItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: BillReviewItemKind
    era: BillEra
    bill_number: Optional[str]
    printed_title: Optional[str]
    bill_title: Optional[str]
    report_ids: list[int]
    detail: str


class BillResidueRow(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: BillResidueKind
    status: BillResidueStatus
    reason: BillResidueReason
    era: BillEra
    subject: str
    report_ids: list[int]
    detail: str


class ThirdReadingDateMiss(BaseModel):
    model_config = ConfigDict(frozen=True)

    era: BillEra
    bill_number: Optional[str]
    bill_title: str
    report_ids: list[int]
    printed_law_number: str
    third_reading_date: date
    report_dates: list[date]


class BillEraDoneTests(BaseModel):
    model_config = ConfigDict(frozen=True)

    era: BillEra
    hansard_bill_count: int
    supplement_bill_number_count: int
    numbered_bill_count: int
    debate_complete_bill_count: int
    third_reading_date_count: int
    third_reading_date_on_report_count: int
    passed_bill_count: int
    outcome_resolved_bill_count: int
    unclassed_passed_bill_count: int
    unclassed_outcome_resolved_bill_count: int
    repealed_act_linked_bill_count: int
    repealed_act_only_resolved_bill_count: int
    budget_report_count: int
    budget_report_linked_count: int
    review_item_count: int
    ruled_review_item_count: int


class BillReviewList(BaseModel):
    model_config = ConfigDict(frozen=True)

    items: list[BillReviewItem]
    done_tests: list[BillEraDoneTests]
    third_reading_date_misses: list[ThirdReadingDateMiss]
    residue_rows: list[BillResidueRow]
