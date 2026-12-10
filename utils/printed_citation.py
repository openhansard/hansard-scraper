from dataclasses import dataclass
from datetime import date
from typing import Optional


@dataclass(frozen=True)
class PrintedCitation:
    report_id: int
    ordinal: int
    printed_citation: str
    printed_title: Optional[str]
    printed_date: Optional[date]
    paragraph: str


@dataclass(frozen=True)
class ColumnCitation:
    report_id: int
    ordinal: int
    printed_citation: str
    printed_date: Optional[date]
    is_date_in_citation: bool
    is_other_body_named: bool
    column_start: int
    column_end: int
    paragraph: str


@dataclass(frozen=True)
class ResumptionHeading:
    report_id: int
    ordinal: int
    printed_citation: str
    printed_date: Optional[date]
    paragraph: str
