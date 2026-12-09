from datetime import date
from typing import Optional

from pydantic import BaseModel, ConfigDict

from enums import (
    BillEra,
    BillNumberSeries,
    BillResidueKind,
    BillResidueReason,
    BillResidueStatus,
    BillReviewItemKind,
    BillSeriesCheckpointMissKind,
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
    fact: str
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
    settled_by: Optional[BillResidueReason]


class BillSeriesCheckpointMiss(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: BillSeriesCheckpointMissKind
    first_sitting_date: date
    ordinal: int
    bill_count: int
    title: str


class BillSeriesCheckpoint(BaseModel):
    model_config = ConfigDict(frozen=True)

    series: BillNumberSeries
    bill_count: int
    known_number_count: int
    top_known_number: int
    misses: list[BillSeriesCheckpointMiss]


class BillEraDoneTests(BaseModel):
    model_config = ConfigDict(frozen=True)

    era: BillEra
    hansard_bill_count: int
    supplement_bill_number_count: int
    numbered_bill_count: int
    ruled_bill_number_count: int
    debate_complete_bill_count: int
    third_reading_date_count: int
    third_reading_date_on_report_count: int
    third_reading_date_settled_count: int
    passed_bill_count: int
    outcome_resolved_bill_count: int
    unclassed_passed_bill_count: int
    unclassed_outcome_resolved_bill_count: int
    repealed_act_linked_bill_count: int
    repealed_act_only_resolved_bill_count: int
    budget_report_count: int
    budget_report_linked_count: int
    residue_row_count: int
    open_fact_count: int
    awaiting_gazette_fact_count: int
    resolved_fact_count: int
    ruled_fact_count: int


class BillReviewList(BaseModel):
    model_config = ConfigDict(frozen=True)

    items: list[BillReviewItem]
    done_tests: list[BillEraDoneTests]
    third_reading_date_misses: list[ThirdReadingDateMiss]
    series_checkpoints: list[BillSeriesCheckpoint]
    residue_rows: list[BillResidueRow]
