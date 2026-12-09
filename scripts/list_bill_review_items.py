import argparse
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
from difflib import SequenceMatcher
from pathlib import Path
from typing import Optional

from sqlmodel import Session

from crud.act import CRUDAct
from crud.act_history_entry import ActHistoryEntryRow, CRUDActHistoryEntry
from crud.acts_supplement_entry import ActsSupplementEntryRow, CRUDActsSupplementEntry
from crud.bill import BillRow, CRUDBill
from crud.bill_assent import CRUDBillAssent
from crud.bill_report import CRUDBillReport
from crud.bills_supplement_entry import (
    BillsSupplementEntryRow,
    CRUDBillsSupplementEntry,
)
from crud.minutes import CRUDMinutes, MinutesTextRow
from crud.repealed_act_entry import CRUDRepealedActEntry
from crud.report import (
    CRUDReport,
    ReportMarkdownRow,
    ReportSittingDateTitleRow,
    ReportTitleRow,
)
from crud.select_committee_report_bill import (
    CRUDSelectCommitteeReportBill,
    SelectCommitteeReportBillRow,
)
from database.init import build_repeatable_read_engine
from enums import (
    ActHistoryEntryKind,
    BillClass,
    BillEra,
    BillNumberSeries,
    BillNumberSource,
    BillReportRole,
    BillResidueKind,
    BillResidueReason,
    BillResidueStatus,
    BillReviewItemKind,
    BillSeriesCheckpointMissKind,
    EgazetteSupplementKind,
    ReportType,
)
from exceptions import HansardHandKeptEntryError
from logs import logger
from populate.act_links import (
    BillGroupingContext,
    build_bill_lookups_from_context,
    get_bill_grouping_context,
    get_budget_report_bill_indexes,
)
from populate.bill_assents import get_bill_assent_plan
from populate.bill_fixes import get_fixed_bill_grouping_context
from populate.hand_kept_reports import get_report_id_to_row_id
from schemas.bill_assent_plan import PlannedBillAssent, RefusedBillAssent
from schemas.bill_review_list import (
    BillEraDoneTests,
    BillResidueRow,
    BillReviewItem,
    BillReviewList,
    BillSeriesCheckpoint,
    BillSeriesCheckpointMiss,
    ThirdReadingDateMiss,
)
from schemas.bill_review_ruling import BillReviewRuling
from schemas.bill_title_correction import BillTitleCorrection
from schemas.hand_kept_bill import HandKeptBill
from schemas.hand_kept_budget_debate import HandKeptBudgetDebate
from schemas.hand_kept_passed_bill import HandKeptPassedBill
from services.act_link import BillLookups, get_bill_number_link_index
from services.bill import (
    ActNumberCandidate,
    BillGroup,
    BillNumberCandidate,
    RepealedActCandidate,
    SplitMerge,
    build_acts_supplement_act_number_candidate,
    build_egazette_bill_number_candidate,
    build_listing_bill_number_candidate,
    build_repealed_acts_listing_candidate,
    get_act_number_candidates_in_window,
    get_bill_number_of_printed_bill_number,
    get_repealed_act_candidates_of_bill,
    get_repealed_act_title,
    is_publication_date_misprinted,
)
from services.bill_assent import UNDATED_ASSENT_REFUSAL_REASONS
from services.bill_series_checkpoint import (
    KnownBillNumber,
    get_bill_series_checkpoints,
)
from services.hand_kept_report import (
    ResolvedHandKeptBill,
    build_report_id_to_row_id,
    resolve_bill_title_corrections,
    resolve_hand_kept_bills,
)
from services.minutes_bill_reading import (
    MinutesBillReading,
    get_minutes_bill_readings,
)
from settings import settings
from utils.data_files import (
    get_bill_review_rulings,
    get_bill_title_corrections,
    get_hand_kept_bills,
    get_hand_kept_budget_debates,
    get_hand_kept_passed_bills,
)
from utils.row_counts import format_row_counts
from utils.title_key import (
    THE_KEY_PREFIX,
    get_bill_title_key,
    get_loose_title_key,
)

_SECOND_ERA_START_YEAR = 1961
_THIRD_ERA_START_YEAR = 2006
_FIRST_ANNUAL_NUMBERING_YEAR = 1966
_JANUARY_1961_SERIES_YEAR = 1961
_OCTOBER_1963_SERIES_YEAR = 1963
_LAST_ORDINAL_BEFORE_THE_LISTING = 123
_FIRST_COMPLETE_SUPPLEMENT_YEAR = 1961
_MIN_TITLE_SIMILARITY = 0.85
_MAX_DAYS_FROM_READING = 1
_MAX_DAYS_TO_NEAREST_SUPPLY_BILL = 120
_PRINTED_ACT_NUMBER = re.compile(r"^Act (?P<ordinal>\d+) of (?P<year>\d{4})$")
_BILL_NUMBER_SEPARATOR = "/"
_LISTING_PLACED_SOURCES = frozenset(
    {
        BillNumberSource.BILLS_SUPPLEMENT_LISTING,
        BillNumberSource.LEGISLATIVE_HISTORY,
        BillNumberSource.BILLS_SUPPLEMENT_TITLE_AND_YEAR,
    }
)
_MAX_DAYS_FROM_THIRD_READING_TO_ASSENT = 200
_MAX_DAYS_FROM_THIRD_READING_TO_ACTS_SUPPLEMENT = 120
_CHANGED_TO_TITLE = re.compile(
    r"\(?\s*changed to\s+(?P<printed_title>.+?\bBill)\b\s*\)?", re.IGNORECASE
)
_ORDINANCE_BEFORE_BILL = re.compile(r"\s+Ordinance(?=\s+Bill\s*$)", re.IGNORECASE)
_HEADING_TITLE = re.compile(
    r"^(?:APPENDIX|SELECT COMMITTEE ON|INTRODUCTION OF)\b|\bBILL AND\b", re.IGNORECASE
)
_PRINTED_DATE = re.compile(
    r"\b\d{1,2}(?:st|nd|rd|th)?\s+(?:day\s+of\s+)?[A-Z][a-z]+,?\s+\d{4}\b"
)
_NON_WORD = re.compile(r"[\W_]+")
_THE_WORD = "the"
_SUPPLEMENTARY_PROVISION_TITLE_PATTERN = "supplementary provision"
_UNTITLED_LINE_TITLE_KEY = "bill"
_BILL_WORD = "bill"
_MIN_TITLE_WORD_COUNT = 2
_MIN_TITLE_CONTENT_WORD_COUNT = 2
_TITLE_FUNCTION_WORDS = frozenset({"the", "of", "and", "bill", "amendment", "no"})
_DATE_FIELD_COUNT = 3
_CLAUSE_SEPARATOR = "; "
_LIST_SEPARATOR = ", "
_LINE_SEPARATOR = "\n"
_SPACE = " "


@dataclass(frozen=True)
class _ReviewBill:
    bill_index: int
    bill_group: BillGroup
    first_reading_dates: list[date]
    report_dates: list[date]


@dataclass(frozen=True)
class _ReviewInputs:
    review_bills: list[_ReviewBill]
    context: BillGroupingContext
    bill_lookups: BillLookups
    bills_supplement_entry_rows: list[BillsSupplementEntryRow]
    acts_supplement_entry_rows: list[ActsSupplementEntryRow]
    act_number_candidates: list[ActNumberCandidate]
    repealed_act_candidates: list[RepealedActCandidate]
    act_history_entry_rows: list[ActHistoryEntryRow]
    stored_bill_rows: list[BillRow]
    stored_bill_id_to_bill_index: dict[int, int]
    stored_budget_report_ids: frozenset[int]
    hand_kept_bills: list[ResolvedHandKeptBill]
    assent_stored_bill_ids: frozenset[int]
    assent_refusals: list[RefusedBillAssent]
    supplementary_provision_motion_rows: list[ReportSittingDateTitleRow]


def get_bill_era(year: int) -> BillEra:
    if year >= _THIRD_ERA_START_YEAR:
        return BillEra.YEARS_2006_ON
    if year >= _SECOND_ERA_START_YEAR:
        return BillEra.YEARS_1961_TO_2005
    return BillEra.YEARS_1955_TO_1960


def _get_bill_number_ordinal(bill_number: str) -> int:
    return int(bill_number.split(_BILL_NUMBER_SEPARATOR)[0])


def _get_bill_number_year(bill_number: str) -> int:
    return int(bill_number.split(_BILL_NUMBER_SEPARATOR)[1])


def _get_bill_number_series_year(bill_number: str) -> int:
    year = _get_bill_number_year(bill_number)
    if year >= _FIRST_ANNUAL_NUMBERING_YEAR:
        return year
    if _get_bill_number_ordinal(bill_number) > _LAST_ORDINAL_BEFORE_THE_LISTING:
        return _JANUARY_1961_SERIES_YEAR
    return _OCTOBER_1963_SERIES_YEAR


def get_supplement_bill_number_count(bill_numbers: list[str], era: BillEra) -> int:
    series_year_to_highest_ordinal: dict[int, int] = defaultdict(int)
    for bill_number in bill_numbers:
        series_year = _get_bill_number_series_year(bill_number)
        series_year_to_highest_ordinal[series_year] = max(
            series_year_to_highest_ordinal[series_year],
            _get_bill_number_ordinal(bill_number),
        )
    return sum(
        highest_ordinal - _LAST_ORDINAL_BEFORE_THE_LISTING
        if series_year == _JANUARY_1961_SERIES_YEAR
        else highest_ordinal
        for series_year, highest_ordinal in series_year_to_highest_ordinal.items()
        if get_bill_era(series_year) == era
    )


def _build_review_bills(context: BillGroupingContext) -> list[_ReviewBill]:
    return [
        _ReviewBill(
            bill_index,
            bill_group,
            sorted(
                context.report_id_to_sitting_date[report_id]
                for report_id in bill_group.report_ids
                if report_id in context.first_reading_report_ids
            ),
            sorted(
                context.report_id_to_sitting_date[report_id]
                for report_id in bill_group.report_ids
            ),
        )
        for bill_index, bill_group in enumerate(context.bill_grouping.bill_groups)
    ]


def _is_read_in_window(
    review_bill: _ReviewBill, candidate: BillNumberCandidate
) -> bool:
    return any(
        candidate.earliest_first_reading_date
        <= first_reading_date
        <= candidate.latest_first_reading_date
        for first_reading_date in review_bill.first_reading_dates
    )


def _is_exact_title(review_bill: _ReviewBill, title_key: str) -> bool:
    if review_bill.bill_group.title_key == title_key:
        return True
    return review_bill.bill_group.title_key == f"{THE_KEY_PREFIX}{title_key}"


def _is_similar_title_key(title_key: str, other_title_key: str) -> bool:
    if get_loose_title_key(title_key) == get_loose_title_key(other_title_key):
        return True
    return (
        SequenceMatcher(None, title_key, other_title_key).ratio()
        >= _MIN_TITLE_SIMILARITY
    )


def _is_title_match(review_bill: _ReviewBill, title_key: str) -> bool:
    return _is_similar_title_key(review_bill.bill_group.title_key, title_key)


def _format_bills(review_bills: list[_ReviewBill]) -> str:
    return _CLAUSE_SEPARATOR.join(
        f"{review_bill.bill_group.title} (reports {review_bill.bill_group.report_ids})"
        for review_bill in review_bills
    )


def _get_neighbour_first_reading(
    numbered_bills: dict[str, _ReviewBill], bill_number: str, is_lower: bool
) -> Optional[date]:
    ordinal = _get_bill_number_ordinal(bill_number)
    year = _get_bill_number_year(bill_number)
    neighbour_ordinals = [
        _get_bill_number_ordinal(numbered_bill_number)
        for numbered_bill_number, review_bill in numbered_bills.items()
        if _get_bill_number_year(numbered_bill_number) == year
        and review_bill.first_reading_dates
        and (
            _get_bill_number_ordinal(numbered_bill_number) < ordinal
            if is_lower
            else _get_bill_number_ordinal(numbered_bill_number) > ordinal
        )
    ]
    if not neighbour_ordinals:
        return None
    neighbour_ordinal = max(neighbour_ordinals) if is_lower else min(neighbour_ordinals)
    return numbered_bills[
        f"{neighbour_ordinal}{_BILL_NUMBER_SEPARATOR}{year}"
    ].first_reading_dates[0]


def _build_unplaced_entry_item(
    entry_row: BillsSupplementEntryRow,
    candidate: BillNumberCandidate,
    inputs: _ReviewInputs,
    numbered_bills: dict[str, _ReviewBill],
) -> BillReviewItem:
    era = get_bill_era(_get_bill_number_year(entry_row.bill_number))
    lower_bound = _get_neighbour_first_reading(
        numbered_bills, entry_row.bill_number, is_lower=True
    )
    upper_bound = _get_neighbour_first_reading(
        numbered_bills, entry_row.bill_number, is_lower=False
    )
    if lower_bound is None or upper_bound is None:
        return BillReviewItem(
            kind=BillReviewItemKind.SUPPLEMENT_ENTRY_UNPLACED,
            era=era,
            bill_number=entry_row.bill_number,
            printed_title=entry_row.printed_title,
            bill_title=None,
            report_ids=[],
            detail=f"No bill read within {candidate.earliest_first_reading_date} to {candidate.latest_first_reading_date}; R1b has no numbered neighbour on one side",
        )
    proposed_bills = [
        review_bill
        for review_bill in inputs.review_bills
        if _is_exact_title(review_bill, candidate.title_key)
        and any(
            lower_bound <= first_reading_date <= upper_bound
            for first_reading_date in review_bill.first_reading_dates
        )
    ]
    if len(proposed_bills) != 1:
        return BillReviewItem(
            kind=BillReviewItemKind.SUPPLEMENT_ENTRY_UNPLACED,
            era=era,
            bill_number=entry_row.bill_number,
            printed_title=entry_row.printed_title,
            bill_title=None,
            report_ids=[],
            detail=f"No bill read within {candidate.earliest_first_reading_date} to {candidate.latest_first_reading_date}; R1b finds {len(proposed_bills)} same-title bills read between {lower_bound} and {upper_bound}",
        )
    (proposed_bill,) = proposed_bills
    return BillReviewItem(
        kind=BillReviewItemKind.SUPPLEMENT_ENTRY_UNPLACED,
        era=era,
        bill_number=entry_row.bill_number,
        printed_title=entry_row.printed_title,
        bill_title=proposed_bill.bill_group.title,
        report_ids=proposed_bill.bill_group.report_ids,
        detail=f"No bill read within {candidate.earliest_first_reading_date} to {candidate.latest_first_reading_date}; R1b proposes the bill read on {proposed_bill.first_reading_dates[0]}, between the neighbours read on {lower_bound} and {upper_bound}",
    )


def _build_supplement_entry_items(
    entry_row: BillsSupplementEntryRow,
    inputs: _ReviewInputs,
    numbered_bills: dict[str, _ReviewBill],
) -> list[BillReviewItem]:
    items: list[BillReviewItem] = []
    year = _get_bill_number_year(entry_row.bill_number)
    era = get_bill_era(year)
    if is_publication_date_misprinted(
        entry_row.bill_number, entry_row.publication_date
    ):
        items.append(
            BillReviewItem(
                kind=BillReviewItemKind.MISPRINTED_PUBLICATION_DATE,
                era=era,
                bill_number=entry_row.bill_number,
                printed_title=entry_row.printed_title,
                bill_title=None,
                report_ids=[],
                detail=f"Published {entry_row.publication_date}, outside {year}",
            )
        )
    placed_bill = numbered_bills.get(entry_row.bill_number)
    if (
        placed_bill is not None
        and placed_bill.bill_group.bill_number_source in _LISTING_PLACED_SOURCES
    ):
        return items
    candidate = build_listing_bill_number_candidate(
        entry_row.printed_title,
        entry_row.bill_number,
        entry_row.publication_date,
        entry_row.link,
    )
    exact_bills = [
        review_bill
        for review_bill in inputs.review_bills
        if _is_exact_title(review_bill, candidate.title_key)
        and _is_read_in_window(review_bill, candidate)
    ]
    if len(exact_bills) > 1:
        items.append(
            BillReviewItem(
                kind=BillReviewItemKind.SUPPLEMENT_ENTRY_WITH_TWO_CANDIDATES,
                era=era,
                bill_number=entry_row.bill_number,
                printed_title=entry_row.printed_title,
                bill_title=None,
                report_ids=[],
                detail=f"Same-title bills read within the window: {_format_bills(exact_bills)}",
            )
        )
        return items
    if len(exact_bills) == 1:
        (exact_bill,) = exact_bills
        items.append(
            BillReviewItem(
                kind=BillReviewItemKind.SUPPLEMENT_ENTRY_UNPLACED,
                era=era,
                bill_number=entry_row.bill_number,
                printed_title=entry_row.printed_title,
                bill_title=exact_bill.bill_group.title,
                report_ids=exact_bill.bill_group.report_ids,
                detail=f"The one same-title bill read within the window holds bill number {exact_bill.bill_group.bill_number}",
            )
        )
        return items
    loose_bills = [
        review_bill
        for review_bill in inputs.review_bills
        if _is_title_match(review_bill, candidate.title_key)
        and _is_read_in_window(review_bill, candidate)
    ]
    if loose_bills:
        items.append(
            BillReviewItem(
                kind=BillReviewItemKind.SUPPLEMENT_LINK_BY_LOOSE_OR_SIMILAR_TITLE,
                era=era,
                bill_number=entry_row.bill_number,
                printed_title=entry_row.printed_title,
                bill_title=loose_bills[0].bill_group.title,
                report_ids=loose_bills[0].bill_group.report_ids,
                detail=f"Bills of a loose or similar title read within the window: {_format_bills(loose_bills)}",
            )
        )
        return items
    items.append(
        _build_unplaced_entry_item(entry_row, candidate, inputs, numbered_bills)
    )
    return items


def _build_split_merge_items(inputs: _ReviewInputs) -> list[BillReviewItem]:
    report_id_to_review_bill = {
        report_id: review_bill
        for review_bill in inputs.review_bills
        for report_id in review_bill.bill_group.report_ids
    }
    hand_kept_report_id_sets = [
        frozenset(hand_kept_bill.report_ids)
        for hand_kept_bill in inputs.hand_kept_bills
    ]
    items: list[BillReviewItem] = []
    for split_merge in inputs.context.bill_grouping.split_merges:
        report_ids = split_merge.head_report_ids + split_merge.tail_report_ids
        review_bill = report_id_to_review_bill[report_ids[0]]
        hand_kept_note = (
            "; equals a hand-kept bill"
            if frozenset(review_bill.bill_group.report_ids) in hand_kept_report_id_sets
            else ""
        )
        items.append(
            BillReviewItem(
                kind=BillReviewItemKind.SPLIT_BILL_MERGE,
                era=get_bill_era(review_bill.report_dates[0].year),
                bill_number=review_bill.bill_group.bill_number,
                printed_title=None,
                bill_title=review_bill.bill_group.title,
                report_ids=report_ids,
                detail=f"Head reports {split_merge.head_report_ids} merged with tail reports {split_merge.tail_report_ids}{hand_kept_note}",
            )
        )
    return items


def _is_near_third_reading(review_bill: _ReviewBill, third_reading_date: date) -> bool:
    return any(
        abs((report_date - third_reading_date).days) <= _MAX_DAYS_FROM_READING
        for report_date in review_bill.report_dates
    )


def _get_entry_era(
    entry_row: ActHistoryEntryRow, review_bill: Optional[_ReviewBill]
) -> BillEra:
    if entry_row.first_reading_date is not None:
        return get_bill_era(entry_row.first_reading_date.year)
    if review_bill is not None:
        return get_bill_era(review_bill.report_dates[0].year)
    return get_bill_era(_get_bill_number_year(entry_row.printed_law_number))


def _build_history_entry_items(
    entry_row: ActHistoryEntryRow, inputs: _ReviewInputs
) -> list[BillReviewItem]:
    if (
        entry_row.kind != ActHistoryEntryKind.ACT
        and entry_row.kind != ActHistoryEntryKind.ORDINANCE
    ):
        return []
    number_bill_index = get_bill_number_link_index(
        entry_row.printed_bill_number,
        entry_row.first_reading_date,
        inputs.bill_lookups.bill_number_to_linkable_bills,
    )
    title_bill_index = (
        None
        if entry_row.bill_id is None
        else inputs.stored_bill_id_to_bill_index.get(entry_row.bill_id)
    )
    number_bill = (
        None if number_bill_index is None else inputs.review_bills[number_bill_index]
    )
    title_bill = (
        None if title_bill_index is None else inputs.review_bills[title_bill_index]
    )
    items: list[BillReviewItem] = []
    if number_bill is not None and title_bill is None:
        items.append(
            BillReviewItem(
                kind=BillReviewItemKind.HISTORY_LINK_BY_NUMBER_ONLY,
                era=_get_entry_era(entry_row, number_bill),
                bill_number=number_bill.bill_group.bill_number,
                printed_title=entry_row.printed_title,
                bill_title=number_bill.bill_group.title,
                report_ids=number_bill.bill_group.report_ids,
                detail=f"{entry_row.printed_law_number}: bill number {entry_row.printed_bill_number} names a bill the title rules do not link",
            )
        )
    if (
        number_bill is not None
        and title_bill is not None
        and number_bill is not title_bill
    ):
        items.append(
            BillReviewItem(
                kind=BillReviewItemKind.HISTORY_LINK_RULES_DISAGREE,
                era=_get_entry_era(entry_row, number_bill),
                bill_number=number_bill.bill_group.bill_number,
                printed_title=entry_row.printed_title,
                bill_title=title_bill.bill_group.title,
                report_ids=title_bill.bill_group.report_ids,
                detail=f"{entry_row.printed_law_number}: bill number {entry_row.printed_bill_number} names {_format_bills([number_bill])}, the stored link is {_format_bills([title_bill])}",
            )
        )
    if (
        title_bill is not None
        and entry_row.third_reading_date is not None
        and not _is_near_third_reading(title_bill, entry_row.third_reading_date)
    ):
        items.append(
            BillReviewItem(
                kind=BillReviewItemKind.HISTORY_LINK_WITHOUT_THIRD_READING_REPORT,
                era=_get_entry_era(entry_row, title_bill),
                bill_number=title_bill.bill_group.bill_number,
                printed_title=entry_row.printed_title,
                bill_title=title_bill.bill_group.title,
                report_ids=title_bill.bill_group.report_ids,
                detail=f"{entry_row.printed_law_number}: third reading {entry_row.third_reading_date}, the linked bill's reports fall on {title_bill.report_dates}",
            )
        )
    return items


def _is_passed_without_supplement_entry(review_bill: _ReviewBill) -> bool:
    return (
        review_bill.bill_group.is_passed
        and review_bill.report_dates[0].year >= _FIRST_COMPLETE_SUPPLEMENT_YEAR
        and review_bill.bill_group.bill_number is None
    )


def _build_passed_bill_items(inputs: _ReviewInputs) -> list[BillReviewItem]:
    return [
        BillReviewItem(
            kind=BillReviewItemKind.PASSED_BILL_WITHOUT_SUPPLEMENT_ENTRY,
            era=get_bill_era(review_bill.report_dates[0].year),
            bill_number=None,
            printed_title=None,
            bill_title=review_bill.bill_group.title,
            report_ids=review_bill.bill_group.report_ids,
            detail=f"Passed on {review_bill.report_dates[-1]} with no Supplement entry",
        )
        for review_bill in inputs.review_bills
        if _is_passed_without_supplement_entry(review_bill)
    ]


def _get_act_numbers_in_window(
    review_bill: _ReviewBill, inputs: _ReviewInputs
) -> list[str]:
    return sorted(
        {
            candidate.act_number
            for candidate in get_act_number_candidates_in_window(
                review_bill.bill_group.title_key,
                review_bill.report_dates[-1],
                inputs.act_number_candidates,
            )
        }
    )


def _build_two_act_number_items(inputs: _ReviewInputs) -> list[BillReviewItem]:
    items: list[BillReviewItem] = []
    for review_bill in inputs.review_bills:
        if not review_bill.bill_group.is_passed:
            continue
        act_numbers = _get_act_numbers_in_window(review_bill, inputs)
        if len(act_numbers) <= 1:
            continue
        items.append(
            BillReviewItem(
                kind=BillReviewItemKind.ACTS_SUPPLEMENT_BILL_WITH_TWO_ACT_NUMBERS,
                era=get_bill_era(review_bill.report_dates[0].year),
                bill_number=review_bill.bill_group.bill_number,
                printed_title=None,
                bill_title=review_bill.bill_group.title,
                report_ids=review_bill.bill_group.report_ids,
                detail=f"Last debated {review_bill.report_dates[-1]}; Acts Supplement entries of the title within the window: {_LIST_SEPARATOR.join(act_numbers)}",
            )
        )
    return items


def _get_repealed_act_candidates(
    review_bill: _ReviewBill, inputs: _ReviewInputs
) -> list[RepealedActCandidate]:
    return get_repealed_act_candidates_of_bill(
        review_bill.bill_group.title_key,
        review_bill.bill_group.first_sitting_date,
        review_bill.bill_group.last_sitting_date,
        inputs.repealed_act_candidates,
    )


def _build_two_repealed_act_items(inputs: _ReviewInputs) -> list[BillReviewItem]:
    items: list[BillReviewItem] = []
    for review_bill in inputs.review_bills:
        if not review_bill.bill_group.is_passed:
            continue
        sso_codes = sorted(
            {
                candidate.sso_code
                for candidate in _get_repealed_act_candidates(review_bill, inputs)
            }
        )
        if len(sso_codes) <= 1:
            continue
        items.append(
            BillReviewItem(
                kind=BillReviewItemKind.REPEALED_ACT_BILL_WITH_TWO_ACTS,
                era=get_bill_era(review_bill.report_dates[0].year),
                bill_number=review_bill.bill_group.bill_number,
                printed_title=None,
                bill_title=review_bill.bill_group.title,
                report_ids=review_bill.bill_group.report_ids,
                detail=f"First debated {review_bill.report_dates[0]}, last {review_bill.report_dates[-1]}; repealed Acts of the title that fit: {_LIST_SEPARATOR.join(sso_codes)}",
            )
        )
    return items


def _get_nearest_passed_bill(
    title_key: str, publication_date: date, review_bills: list[_ReviewBill]
) -> Optional[_ReviewBill]:
    same_title_passed_bills = [
        review_bill
        for review_bill in review_bills
        if review_bill.bill_group.is_passed
        and review_bill.bill_group.title_key == title_key
    ]
    if not same_title_passed_bills:
        return None
    return min(
        same_title_passed_bills,
        key=lambda review_bill: abs(
            (review_bill.report_dates[-1] - publication_date).days
        ),
    )


def _build_unplaced_act_number_item(
    entry_row: ActsSupplementEntryRow, inputs: _ReviewInputs
) -> BillReviewItem:
    era = get_bill_era(_get_bill_number_year(entry_row.act_number))
    nearest_bill = _get_nearest_passed_bill(
        get_bill_title_key(entry_row.printed_title),
        entry_row.publication_date,
        inputs.review_bills,
    )
    if nearest_bill is None:
        return BillReviewItem(
            kind=BillReviewItemKind.ACTS_SUPPLEMENT_ENTRY_UNPLACED,
            era=era,
            bill_number=None,
            printed_title=entry_row.printed_title,
            bill_title=None,
            report_ids=[],
            detail=f"Act {entry_row.act_number} published {entry_row.publication_date}; no passed bill of this title",
        )
    return BillReviewItem(
        kind=BillReviewItemKind.ACTS_SUPPLEMENT_ENTRY_UNPLACED,
        era=era,
        bill_number=nearest_bill.bill_group.bill_number,
        printed_title=entry_row.printed_title,
        bill_title=nearest_bill.bill_group.title,
        report_ids=nearest_bill.bill_group.report_ids,
        detail=f"Act {entry_row.act_number} published {entry_row.publication_date}; the nearest passed bill of this title was last debated {nearest_bill.report_dates[-1]}, {(entry_row.publication_date - nearest_bill.report_dates[-1]).days} days before",
    )


def _get_printed_act_numbers(inputs: _ReviewInputs) -> set[str]:
    printed_act_numbers: set[str] = set()
    for entry_row in inputs.act_history_entry_rows:
        if entry_row.bill_id is None:
            continue
        printed_match = _PRINTED_ACT_NUMBER.match(entry_row.printed_law_number)
        if printed_match is not None:
            printed_act_numbers.add(
                f"{printed_match['ordinal']}{_BILL_NUMBER_SEPARATOR}{printed_match['year']}"
            )
    return printed_act_numbers


def _get_unplaced_act_entry_rows(
    inputs: _ReviewInputs,
) -> list[ActsSupplementEntryRow]:
    placed_act_numbers = {
        review_bill.bill_group.act_number
        for review_bill in inputs.review_bills
        if review_bill.bill_group.act_number is not None
    } | _get_printed_act_numbers(inputs)
    act_number_to_first_entry_row: dict[str, ActsSupplementEntryRow] = {}
    for entry_row in inputs.acts_supplement_entry_rows:
        if entry_row.act_number in placed_act_numbers:
            continue
        act_number_to_first_entry_row.setdefault(entry_row.act_number, entry_row)
    return list(act_number_to_first_entry_row.values())


def _build_unplaced_act_number_items(inputs: _ReviewInputs) -> list[BillReviewItem]:
    return [
        _build_unplaced_act_number_item(entry_row, inputs)
        for entry_row in _get_unplaced_act_entry_rows(inputs)
    ]


@dataclass(frozen=True)
class _NearestSupplyBill:
    review_bill: _ReviewBill
    day_gap: int


def _build_nearest_supply_bill(
    sitting_date: date, review_bills: list[_ReviewBill]
) -> Optional[_NearestSupplyBill]:
    near_supply_bills = [
        _NearestSupplyBill(
            review_bill,
            min(
                abs((sitting_date - report_date).days)
                for report_date in review_bill.report_dates
            ),
        )
        for review_bill in review_bills
        if review_bill.bill_group.bill_class == BillClass.SUPPLY
    ]
    near_supply_bills = [
        near_supply_bill
        for near_supply_bill in near_supply_bills
        if near_supply_bill.day_gap <= _MAX_DAYS_TO_NEAREST_SUPPLY_BILL
    ]
    if not near_supply_bills:
        return None
    return min(near_supply_bills, key=lambda near_supply_bill: near_supply_bill.day_gap)


def _build_budget_report_items(inputs: _ReviewInputs) -> list[BillReviewItem]:
    items: list[BillReviewItem] = []
    report_id_to_bill_indexes = get_budget_report_bill_indexes(inputs.context)
    for report_row in inputs.context.budget_report_rows:
        bill_indexes = report_id_to_bill_indexes[report_row.id]
        era = get_bill_era(report_row.sitting_date.year)
        if len(bill_indexes) > 1:
            items.append(
                BillReviewItem(
                    kind=BillReviewItemKind.BUDGET_REPORT_WITH_TWO_SUPPLY_BILLS,
                    era=era,
                    bill_number=None,
                    printed_title=report_row.title,
                    bill_title=None,
                    report_ids=[report_row.id],
                    detail=f"Debated {report_row.sitting_date.date()}; supply bills in its window: "
                    + _CLAUSE_SEPARATOR.join(
                        f"{inputs.review_bills[bill_index].bill_group.title} (first debated {inputs.review_bills[bill_index].bill_group.first_sitting_date.date()})"
                        for bill_index in bill_indexes
                    ),
                )
            )
            continue
        if bill_indexes:
            continue
        nearest = _build_nearest_supply_bill(
            report_row.sitting_date.date(), inputs.review_bills
        )
        if nearest is None:
            items.append(
                BillReviewItem(
                    kind=BillReviewItemKind.BUDGET_REPORT_WITHOUT_SUPPLY_BILL,
                    era=era,
                    bill_number=None,
                    printed_title=report_row.title,
                    bill_title=None,
                    report_ids=[report_row.id],
                    detail=f"Debated {report_row.sitting_date.date()}; no supply bill has a report within {_MAX_DAYS_TO_NEAREST_SUPPLY_BILL} days",
                )
            )
            continue
        items.append(
            BillReviewItem(
                kind=BillReviewItemKind.BUDGET_REPORT_WITHOUT_SUPPLY_BILL,
                era=era,
                bill_number=None,
                printed_title=report_row.title,
                bill_title=None,
                report_ids=[report_row.id],
                detail=f"Debated {report_row.sitting_date.date()}; the nearest supply bill is {nearest.review_bill.bill_group.title}, {nearest.day_gap} days from one of its reports",
            )
        )
    return items


def _build_supplementary_provision_motion_items(
    inputs: _ReviewInputs,
) -> list[BillReviewItem]:
    return [
        BillReviewItem(
            kind=BillReviewItemKind.SUPPLEMENTARY_PROVISION_REPORT_TYPED_MOTION,
            era=get_bill_era(report_row.sitting_date.year),
            bill_number=None,
            printed_title=report_row.title,
            bill_title=None,
            report_ids=[report_row.id],
            detail=f"Debated {report_row.sitting_date.date()}; typed motion, so the budget rule never reads it",
        )
        for report_row in inputs.supplementary_provision_motion_rows
    ]


def _is_fragment_bill(review_bill: _ReviewBill) -> bool:
    return (
        not review_bill.bill_group.is_passed
        and review_bill.bill_group.bill_number is None
        and not review_bill.first_reading_dates
    )


def _build_fragment_bill_items(inputs: _ReviewInputs) -> list[BillReviewItem]:
    return [
        BillReviewItem(
            kind=BillReviewItemKind.NOT_PASSED_BILL_WITHOUT_FIRST_READING,
            era=get_bill_era(review_bill.report_dates[0].year),
            bill_number=None,
            printed_title=None,
            bill_title=review_bill.bill_group.title,
            report_ids=review_bill.bill_group.report_ids,
            detail=f"Debated {_LIST_SEPARATOR.join(str(report_date) for report_date in review_bill.report_dates)}; not passed, no Supplement number and no first reading in its reports",
        )
        for review_bill in inputs.review_bills
        if _is_fragment_bill(review_bill)
    ]


def _build_left_out_bill_items(inputs: _ReviewInputs) -> list[BillReviewItem]:
    items: list[BillReviewItem] = []
    for left_out_bill in inputs.context.bill_grouping.left_out_bills:
        report_dates = sorted(
            inputs.context.report_id_to_sitting_date[report_id]
            for report_id in left_out_bill.report_ids
        )
        items.append(
            BillReviewItem(
                kind=BillReviewItemKind.NOT_PASSED_BILL_WITHOUT_FIRST_READING,
                era=get_bill_era(report_dates[0].year),
                bill_number=None,
                printed_title=None,
                bill_title=left_out_bill.title,
                report_ids=left_out_bill.report_ids,
                detail=f"Debated {_LIST_SEPARATOR.join(str(report_date) for report_date in report_dates)}; left out of the bills, because no report of it holds a first, second or third reading line",
            )
        )
    return items


def _describe_refused_assent_date(refusal: RefusedBillAssent) -> str:
    if refusal.reason in UNDATED_ASSENT_REFUSAL_REASONS:
        return f"assented on or before {refusal.assent_date}"
    return f"assented {refusal.assent_date}"


def _build_assent_refusal_items(inputs: _ReviewInputs) -> list[BillReviewItem]:
    return [
        BillReviewItem(
            kind=BillReviewItemKind.ASSENT_LINE_REFUSED,
            era=get_bill_era(refusal.assent_date.year),
            bill_number=None,
            printed_title=refusal.printed_title,
            bill_title=None,
            report_ids=[refusal.report_id],
            detail=f"Refused {refusal.reason.value}, {_describe_refused_assent_date(refusal)}; bills taking the line: {refusal.bill_ids}; bills of its title key stored as not passed: {refusal.not_passed_bill_ids}",
        )
        for refusal in inputs.assent_refusals
    ]


def _build_items(inputs: _ReviewInputs) -> list[BillReviewItem]:
    numbered_bills = {
        review_bill.bill_group.bill_number: review_bill
        for review_bill in inputs.review_bills
        if review_bill.bill_group.bill_number is not None
    }
    return (
        [
            item
            for entry_row in inputs.bills_supplement_entry_rows
            for item in _build_supplement_entry_items(entry_row, inputs, numbered_bills)
        ]
        + _build_split_merge_items(inputs)
        + [
            item
            for entry_row in inputs.act_history_entry_rows
            for item in _build_history_entry_items(entry_row, inputs)
        ]
        + _build_passed_bill_items(inputs)
        + _build_two_act_number_items(inputs)
        + _build_unplaced_act_number_items(inputs)
        + _build_two_repealed_act_items(inputs)
        + _build_budget_report_items(inputs)
        + _build_supplementary_provision_motion_items(inputs)
        + _build_assent_refusal_items(inputs)
        + _build_fragment_bill_items(inputs)
        + _build_left_out_bill_items(inputs)
    )


def _is_first_reading_missing(review_bill: _ReviewBill) -> bool:
    return not review_bill.first_reading_dates


def _is_third_reading_missing(
    review_bill: _ReviewBill, context: BillGroupingContext
) -> bool:
    return review_bill.bill_group.is_passed and not any(
        report_id in context.third_reading_report_ids
        for report_id in review_bill.bill_group.report_ids
    )


def _is_debate_complete(review_bill: _ReviewBill, context: BillGroupingContext) -> bool:
    return not (
        _is_first_reading_missing(review_bill)
        or _is_third_reading_missing(review_bill, context)
    )


@dataclass(frozen=True)
class _ThirdReadingDateCheck:
    review_bill: _ReviewBill
    printed_law_number: str
    third_reading_date: date
    era: BillEra

    @property
    def is_on_report(self) -> bool:
        return self.third_reading_date in self.review_bill.report_dates


def _get_third_reading_date_checks(
    inputs: _ReviewInputs,
) -> list[_ThirdReadingDateCheck]:
    bill_index_and_date_to_check: dict[tuple[int, date], _ThirdReadingDateCheck] = {}
    for entry_row in inputs.act_history_entry_rows:
        if (
            entry_row.kind != ActHistoryEntryKind.ACT
            and entry_row.kind != ActHistoryEntryKind.ORDINANCE
        ) or entry_row.third_reading_date is None:
            continue
        bill_index = (
            None
            if entry_row.bill_id is None
            else inputs.stored_bill_id_to_bill_index.get(entry_row.bill_id)
        )
        if bill_index is None:
            continue
        review_bill = inputs.review_bills[bill_index]
        bill_index_and_date_to_check.setdefault(
            (bill_index, entry_row.third_reading_date),
            _ThirdReadingDateCheck(
                review_bill,
                entry_row.printed_law_number,
                entry_row.third_reading_date,
                _get_entry_era(entry_row, review_bill),
            ),
        )
    return list(bill_index_and_date_to_check.values())


def _get_linked_bill_indexes(inputs: _ReviewInputs) -> frozenset[int]:
    linked_stored_bill_ids = (
        [
            entry_row.bill_id
            for entry_row in inputs.act_history_entry_rows
            if entry_row.bill_id is not None
        ]
        + [
            egazette_supplement_row.bill_id
            for egazette_supplement_row in inputs.context.egazette_supplement_rows
            if egazette_supplement_row.bill_id is not None
        ]
        + [
            stored_bill_row.id
            for stored_bill_row in inputs.stored_bill_rows
            if stored_bill_row.act_number is not None
        ]
        + list(inputs.assent_stored_bill_ids)
    )
    return frozenset(
        inputs.stored_bill_id_to_bill_index[stored_bill_id]
        for stored_bill_id in linked_stored_bill_ids
        if stored_bill_id in inputs.stored_bill_id_to_bill_index
    )


def _get_repealed_act_bill_indexes(inputs: _ReviewInputs) -> frozenset[int]:
    return frozenset(
        inputs.stored_bill_id_to_bill_index[stored_bill_row.id]
        for stored_bill_row in inputs.stored_bill_rows
        if stored_bill_row.repealed_act_url is not None
        and stored_bill_row.id in inputs.stored_bill_id_to_bill_index
    )


@dataclass(frozen=True)
class _ResidueFact:
    era: BillEra
    status: BillResidueStatus
    is_awaiting_the_gazette: bool


def _get_residue_fact_status(residue_rows: list[BillResidueRow]) -> BillResidueStatus:
    if any(
        residue_row.status == BillResidueStatus.OPEN for residue_row in residue_rows
    ):
        return BillResidueStatus.OPEN
    if any(
        residue_row.status == BillResidueStatus.RULED for residue_row in residue_rows
    ):
        return BillResidueStatus.RULED
    return BillResidueStatus.RESOLVED_BY_STORED_SOURCE


def _build_residue_fact(residue_rows: list[BillResidueRow]) -> _ResidueFact:
    open_rows = [
        residue_row
        for residue_row in residue_rows
        if residue_row.status == BillResidueStatus.OPEN
    ]
    return _ResidueFact(
        residue_rows[0].era,
        _get_residue_fact_status(residue_rows),
        bool(open_rows)
        and all(
            residue_row.reason == BillResidueReason.AWAITING_THE_GAZETTE
            for residue_row in open_rows
        ),
    )


def _get_residue_facts(residue_rows: list[BillResidueRow]) -> list[_ResidueFact]:
    fact_to_residue_rows: dict[str, list[BillResidueRow]] = defaultdict(list)
    for residue_row in residue_rows:
        fact_to_residue_rows[residue_row.fact].append(residue_row)
    return [
        _build_residue_fact(fact_residue_rows)
        for fact_residue_rows in fact_to_residue_rows.values()
    ]


def _build_done_tests(
    inputs: _ReviewInputs,
    third_reading_date_checks: list[_ThirdReadingDateCheck],
    third_reading_date_misses: list[ThirdReadingDateMiss],
    residue_rows: list[BillResidueRow],
) -> list[BillEraDoneTests]:
    residue_facts = _get_residue_facts(residue_rows)
    linked_bill_indexes = _get_linked_bill_indexes(inputs)
    repealed_act_bill_indexes = _get_repealed_act_bill_indexes(inputs)
    resolved_bill_indexes = linked_bill_indexes | repealed_act_bill_indexes
    numbered_bill_numbers = [
        entry_row.bill_number for entry_row in inputs.bills_supplement_entry_rows
    ] + [
        egazette_supplement_row.bill_number
        for egazette_supplement_row in inputs.context.egazette_supplement_rows
        if egazette_supplement_row.supplement_kind == EgazetteSupplementKind.BILLS
    ]
    done_tests: list[BillEraDoneTests] = []
    for era in BillEra:
        era_bills = [
            review_bill
            for review_bill in inputs.review_bills
            if get_bill_era(review_bill.report_dates[0].year) == era
        ]
        numbered_bills = [
            review_bill
            for review_bill in inputs.review_bills
            if review_bill.bill_group.bill_number is not None
            and get_bill_era(_get_bill_number_year(review_bill.bill_group.bill_number))
            == era
        ]
        passed_bills = [
            review_bill for review_bill in era_bills if review_bill.bill_group.is_passed
        ]
        unclassed_passed_bills = [
            review_bill
            for review_bill in passed_bills
            if review_bill.bill_group.bill_class is None
        ]
        era_budget_report_rows = [
            report_row
            for report_row in inputs.context.budget_report_rows
            if get_bill_era(report_row.sitting_date.year) == era
        ]
        done_tests.append(
            BillEraDoneTests(
                era=era,
                hansard_bill_count=len(era_bills),
                supplement_bill_number_count=get_supplement_bill_number_count(
                    numbered_bill_numbers, era
                ),
                numbered_bill_count=len(numbered_bills),
                ruled_bill_number_count=sum(
                    residue_row.kind == BillResidueKind.SUPPLEMENT_NUMBER_WITHOUT_BILL
                    and residue_row.status == BillResidueStatus.RULED
                    and residue_row.era == era
                    for residue_row in residue_rows
                ),
                debate_complete_bill_count=sum(
                    _is_debate_complete(review_bill, inputs.context)
                    for review_bill in numbered_bills
                ),
                third_reading_date_count=sum(
                    check.era == era for check in third_reading_date_checks
                ),
                third_reading_date_on_report_count=sum(
                    check.era == era and check.is_on_report
                    for check in third_reading_date_checks
                ),
                third_reading_date_settled_count=sum(
                    miss.era == era and miss.settled_by is not None
                    for miss in third_reading_date_misses
                ),
                passed_bill_count=len(passed_bills),
                outcome_resolved_bill_count=sum(
                    review_bill.bill_index in resolved_bill_indexes
                    or review_bill.bill_group.bill_class is not None
                    for review_bill in passed_bills
                ),
                unclassed_passed_bill_count=len(unclassed_passed_bills),
                unclassed_outcome_resolved_bill_count=sum(
                    review_bill.bill_index in resolved_bill_indexes
                    for review_bill in unclassed_passed_bills
                ),
                repealed_act_linked_bill_count=sum(
                    review_bill.bill_index in repealed_act_bill_indexes
                    for review_bill in passed_bills
                ),
                repealed_act_only_resolved_bill_count=sum(
                    review_bill.bill_index in repealed_act_bill_indexes
                    and review_bill.bill_index not in linked_bill_indexes
                    and review_bill.bill_group.bill_class is None
                    for review_bill in passed_bills
                ),
                budget_report_count=len(era_budget_report_rows),
                budget_report_linked_count=sum(
                    report_row.id in inputs.stored_budget_report_ids
                    for report_row in era_budget_report_rows
                ),
                residue_row_count=sum(
                    residue_row.era == era for residue_row in residue_rows
                ),
                open_fact_count=sum(
                    residue_fact.era == era
                    and residue_fact.status == BillResidueStatus.OPEN
                    for residue_fact in residue_facts
                ),
                awaiting_gazette_fact_count=sum(
                    residue_fact.era == era and residue_fact.is_awaiting_the_gazette
                    for residue_fact in residue_facts
                ),
                resolved_fact_count=sum(
                    residue_fact.era == era
                    and residue_fact.status
                    == BillResidueStatus.RESOLVED_BY_STORED_SOURCE
                    for residue_fact in residue_facts
                ),
                ruled_fact_count=sum(
                    residue_fact.era == era
                    and residue_fact.status == BillResidueStatus.RULED
                    for residue_fact in residue_facts
                ),
            )
        )
    return done_tests


@dataclass(frozen=True)
class _ResidueInputs:
    act_id_to_sso_code: dict[int, str]
    notice_rows: list[ReportMarkdownRow]
    notice_id_to_word_line: dict[int, str]
    notice_id_to_sitting_date: dict[int, date]
    planned_assents: list[PlannedBillAssent]
    planned_assent_stored_bill_ids: frozenset[int]
    hand_kept_bill_index_to_third_reading_date: dict[int, date]
    hand_kept_third_reading_row_id_to_bill_index: dict[int, int]
    repealed_act_sso_code_to_title_key: dict[str, str]
    report_row_id_to_ruling: dict[int, BillReviewRuling]
    series_number_to_urgent_ruling: dict[tuple[int, int], BillReviewRuling]
    report_row_id_to_urgent_series_number: dict[int, tuple[int, int]]
    history_entry_key_to_ruling: dict[tuple[str, int], BillReviewRuling]
    bill_index_to_printed_titles: dict[int, frozenset[str]]
    sitting_date_to_minutes_bill_readings: dict[date, list[MinutesBillReading]]
    bill_index_to_select_committee_bill_indexes: dict[int, frozenset[int]]
    latest_egazette_fetch_date: Optional[date]


def _get_word_line(text: str) -> str:
    return f"{_SPACE}{_NON_WORD.sub(_SPACE, text.lower()).strip()}{_SPACE}"


def _get_title_word_line(printed_title: str) -> str:
    title_words = _get_word_line(printed_title).split()
    words_after_the = title_words[1:] if title_words[:1] == [_THE_WORD] else title_words
    return f"{_SPACE}{_SPACE.join(words_after_the)}{_SPACE}"


def _is_bill_title_word_line(title_word_line: str) -> bool:
    title_words = title_word_line.split()
    return len(title_words) >= _MIN_TITLE_WORD_COUNT and title_words[-1] == _BILL_WORD


def _get_title_word_lines(
    review_bill: _ReviewBill, residue_inputs: _ResidueInputs
) -> frozenset[str]:
    title_word_lines = [
        _get_title_word_line(printed_title)
        for printed_title in residue_inputs.bill_index_to_printed_titles[
            review_bill.bill_index
        ]
    ]
    return frozenset(
        title_word_line
        for title_word_line in title_word_lines
        if _is_bill_title_word_line(title_word_line)
    )


def _get_bill_title_keys(
    review_bill: _ReviewBill, residue_inputs: _ResidueInputs
) -> frozenset[str]:
    return frozenset(
        get_bill_title_key(printed_title)
        for printed_title in residue_inputs.bill_index_to_printed_titles[
            review_bill.bill_index
        ]
    )


def _get_minutes_bill_readings_of_titles(
    sitting_date: date, title_keys: frozenset[str], residue_inputs: _ResidueInputs
) -> list[MinutesBillReading]:
    return [
        minutes_bill_reading
        for minutes_bill_reading in residue_inputs.sitting_date_to_minutes_bill_readings.get(
            sitting_date, []
        )
        if minutes_bill_reading.title_key in title_keys
    ]


def _get_minutes_third_reading_dates(
    review_bill: _ReviewBill, residue_inputs: _ResidueInputs
) -> list[date]:
    title_keys = _get_bill_title_keys(review_bill, residue_inputs)
    return [
        report_date
        for report_date in sorted(set(review_bill.report_dates))
        if any(
            minutes_bill_reading.is_third_reading
            for minutes_bill_reading in _get_minutes_bill_readings_of_titles(
                report_date, title_keys, residue_inputs
            )
        )
    ]


def _get_minutes_first_reading_dates(
    review_bill: _ReviewBill, residue_inputs: _ResidueInputs
) -> list[date]:
    title_keys = _get_bill_title_keys(review_bill, residue_inputs)
    return [
        report_date
        for report_date in sorted(set(review_bill.report_dates))
        if any(
            minutes_bill_reading.is_first_reading
            for minutes_bill_reading in _get_minutes_bill_readings_of_titles(
                report_date, title_keys, residue_inputs
            )
        )
    ]


def _get_printed_series_year(bill_number: str) -> Optional[int]:
    year = _get_bill_number_year(bill_number)
    if year >= _FIRST_ANNUAL_NUMBERING_YEAR:
        return year
    if year < _SECOND_ERA_START_YEAR:
        return None
    if _get_bill_number_ordinal(bill_number) > _LAST_ORDINAL_BEFORE_THE_LISTING:
        return _JANUARY_1961_SERIES_YEAR if year <= _OCTOBER_1963_SERIES_YEAR else None
    return _OCTOBER_1963_SERIES_YEAR if year >= _OCTOBER_1963_SERIES_YEAR else None


def _get_series_number(bill_number: str) -> Optional[tuple[int, int]]:
    series_year = _get_printed_series_year(bill_number)
    if series_year is None:
        return None
    return (series_year, _get_bill_number_ordinal(bill_number))


def _get_held_series_numbers(inputs: _ReviewInputs) -> frozenset[tuple[int, int]]:
    series_numbers = [
        _get_series_number(review_bill.bill_group.bill_number)
        for review_bill in inputs.review_bills
        if review_bill.bill_group.bill_number is not None
    ]
    return frozenset(
        series_number for series_number in series_numbers if series_number is not None
    )


def _get_history_entry_bill_numbers(entry_row: ActHistoryEntryRow) -> list[str]:
    if (
        entry_row.kind != ActHistoryEntryKind.ACT
        and entry_row.kind != ActHistoryEntryKind.ORDINANCE
    ) or entry_row.printed_bill_number is None:
        return []
    return [get_bill_number_of_printed_bill_number(entry_row.printed_bill_number)]


def _get_missing_series_numbers(inputs: _ReviewInputs) -> list[tuple[int, int]]:
    held_series_numbers = _get_held_series_numbers(inputs)
    series_year_to_highest_ordinal: dict[int, int] = defaultdict(int)
    for bill_number in [
        entry_row.bill_number for entry_row in inputs.bills_supplement_entry_rows
    ] + [
        egazette_supplement_row.bill_number
        for egazette_supplement_row in inputs.context.egazette_supplement_rows
        if egazette_supplement_row.supplement_kind == EgazetteSupplementKind.BILLS
    ]:
        series_year = _get_bill_number_series_year(bill_number)
        series_year_to_highest_ordinal[series_year] = max(
            series_year_to_highest_ordinal[series_year],
            _get_bill_number_ordinal(bill_number),
        )
    return [
        (series_year, ordinal)
        for series_year, highest_ordinal in sorted(
            series_year_to_highest_ordinal.items()
        )
        if get_bill_era(series_year) != BillEra.YEARS_1955_TO_1960
        for ordinal in range(
            _LAST_ORDINAL_BEFORE_THE_LISTING + 1
            if series_year == _JANUARY_1961_SERIES_YEAR
            else 1,
            highest_ordinal + 1,
        )
        if (series_year, ordinal) not in held_series_numbers
    ]


def _get_series_number_to_number_candidates(
    inputs: _ReviewInputs,
) -> dict[tuple[int, int], list[BillNumberCandidate]]:
    series_number_to_number_candidates: dict[
        tuple[int, int], list[BillNumberCandidate]
    ] = defaultdict(list)
    for number_candidate in [
        build_listing_bill_number_candidate(
            _ORDINANCE_BEFORE_BILL.sub("", entry_row.printed_title),
            entry_row.bill_number,
            entry_row.publication_date,
            entry_row.link,
        )
        for entry_row in inputs.bills_supplement_entry_rows
    ] + [
        build_egazette_bill_number_candidate(
            egazette_supplement_row.printed_title,
            egazette_supplement_row.bill_number,
            egazette_supplement_row.first_reading_date,
            egazette_supplement_row.url,
        )
        for egazette_supplement_row in inputs.context.egazette_supplement_rows
        if egazette_supplement_row.supplement_kind == EgazetteSupplementKind.BILLS
    ]:
        series_number = _get_series_number(number_candidate.bill_number)
        if series_number is not None:
            series_number_to_number_candidates[series_number].append(number_candidate)
    return series_number_to_number_candidates


def _is_listing_fit(review_bill: _ReviewBill, candidate: BillNumberCandidate) -> bool:
    return (
        _is_exact_title(review_bill, candidate.title_key)
        or _is_title_match(review_bill, candidate.title_key)
    ) and _is_read_in_window(review_bill, candidate)


def _get_series_number_to_listing_fit_bills(
    inputs: _ReviewInputs,
) -> dict[tuple[int, int], list[_ReviewBill]]:
    series_number_to_number_candidates = _get_series_number_to_number_candidates(inputs)
    unnumbered_bills = [
        review_bill
        for review_bill in inputs.review_bills
        if review_bill.bill_group.bill_number is None
    ]
    return {
        series_number: [
            review_bill
            for review_bill in unnumbered_bills
            if any(
                _is_listing_fit(review_bill, candidate)
                for candidate in series_number_to_number_candidates[series_number]
            )
        ]
        for series_number in _get_missing_series_numbers(inputs)
        if series_number in series_number_to_number_candidates
    }


def _get_series_number_to_listing_bill(
    series_number_to_listing_fit_bills: dict[tuple[int, int], list[_ReviewBill]],
) -> dict[tuple[int, int], _ReviewBill]:
    bill_index_to_fit_count = Counter(
        review_bill.bill_index
        for fit_bills in series_number_to_listing_fit_bills.values()
        for review_bill in fit_bills
    )
    return {
        series_number: fit_bills[0]
        for series_number, fit_bills in series_number_to_listing_fit_bills.items()
        if len(fit_bills) == 1 and bill_index_to_fit_count[fit_bills[0].bill_index] == 1
    }


def _get_gap_first_reading_dates(
    series_number: tuple[int, int], inputs: _ReviewInputs
) -> Optional[tuple[date, date]]:
    series_year, ordinal = series_number
    series_ordinal_to_first_reading_date = {
        held_series_number[1]: review_bill.first_reading_dates[0]
        for review_bill in inputs.review_bills
        if review_bill.bill_group.bill_number is not None
        and review_bill.first_reading_dates
        for held_series_number in [
            _get_series_number(review_bill.bill_group.bill_number)
        ]
        if held_series_number is not None and held_series_number[0] == series_year
    }
    lower_ordinals = [
        held_ordinal
        for held_ordinal in series_ordinal_to_first_reading_date
        if held_ordinal < ordinal
    ]
    upper_ordinals = [
        held_ordinal
        for held_ordinal in series_ordinal_to_first_reading_date
        if held_ordinal > ordinal
    ]
    if not lower_ordinals or not upper_ordinals:
        return None
    return (
        series_ordinal_to_first_reading_date[max(lower_ordinals)],
        series_ordinal_to_first_reading_date[min(upper_ordinals)],
    )


def _get_series_number_to_gap_bills(
    inputs: _ReviewInputs,
) -> dict[tuple[int, int], list[_ReviewBill]]:
    series_number_to_gap_bills: dict[tuple[int, int], list[_ReviewBill]] = {}
    for series_number in _get_missing_series_numbers(inputs):
        gap_dates = _get_gap_first_reading_dates(series_number, inputs)
        series_number_to_gap_bills[series_number] = (
            []
            if gap_dates is None
            else [
                review_bill
                for review_bill in inputs.review_bills
                if review_bill.bill_group.bill_number is None
                and review_bill.first_reading_dates
                and gap_dates[0] <= review_bill.first_reading_dates[0] <= gap_dates[1]
            ]
        )
    return series_number_to_gap_bills


def _format_series_number(series_number: tuple[int, int]) -> str:
    return f"{series_number[1]} of the {series_number[0]} series"


def _get_number_fact(series_number: tuple[int, int]) -> str:
    return f"Supplement number {_format_series_number(series_number)}"


def _get_outcome_fact(review_bill: _ReviewBill) -> str:
    return f"Outcome of {_format_bills([review_bill])}"


def _get_hand_kept_owner_fact(review_bill: _ReviewBill) -> str:
    return f"Owner of the reports of {_format_bills([review_bill])}"


def _build_listed_number_row(
    bill_number: str,
    printed_titles: list[str],
    series_number: tuple[int, int],
    series_number_to_listing_fit_bills: dict[tuple[int, int], list[_ReviewBill]],
    series_number_to_listing_bill: dict[tuple[int, int], _ReviewBill],
    era: BillEra,
) -> BillResidueRow:
    printed = f"Printed as {_LIST_SEPARATOR.join(sorted(set(printed_titles)))}"
    listing_bill = series_number_to_listing_bill.get(series_number)
    if listing_bill is not None:
        return BillResidueRow(
            kind=BillResidueKind.SUPPLEMENT_NUMBER_WITHOUT_BILL,
            fact=_get_number_fact(series_number),
            status=BillResidueStatus.RESOLVED_BY_STORED_SOURCE,
            reason=BillResidueReason.LISTING_NAMES_ONE_UNNUMBERED_BILL_READ_IN_ITS_WINDOW,
            era=era,
            subject=bill_number,
            report_ids=listing_bill.bill_group.report_ids,
            detail=f"{printed}; the one unnumbered bill of this or a loose title first read in the entry's window is {_format_bills([listing_bill])}, and it fits no other missing number",
        )
    fit_bills = series_number_to_listing_fit_bills[series_number]
    if len(fit_bills) > 1:
        return BillResidueRow(
            kind=BillResidueKind.SUPPLEMENT_NUMBER_WITHOUT_BILL,
            fact=_get_number_fact(series_number),
            status=BillResidueStatus.OPEN,
            reason=BillResidueReason.LISTING_TITLE_FITS_SEVERAL_UNNUMBERED_BILLS_IN_ITS_WINDOW,
            era=era,
            subject=bill_number,
            report_ids=[],
            detail=f"{printed}; unnumbered bills of this or a loose title first read in the entry's window: {_format_bills(fit_bills)}",
        )
    if fit_bills:
        return BillResidueRow(
            kind=BillResidueKind.SUPPLEMENT_NUMBER_WITHOUT_BILL,
            fact=_get_number_fact(series_number),
            status=BillResidueStatus.OPEN,
            reason=BillResidueReason.LISTING_TITLE_FITS_A_BILL_ANOTHER_NUMBER_ALSO_FITS,
            era=era,
            subject=bill_number,
            report_ids=fit_bills[0].bill_group.report_ids,
            detail=f"{printed}; {_format_bills(fit_bills)} fits the entry and another missing number",
        )
    return BillResidueRow(
        kind=BillResidueKind.SUPPLEMENT_NUMBER_WITHOUT_BILL,
        fact=_get_number_fact(series_number),
        status=BillResidueStatus.OPEN,
        reason=BillResidueReason.LISTING_TITLE_FITS_NO_UNNUMBERED_BILL_IN_ITS_WINDOW,
        era=era,
        subject=bill_number,
        report_ids=[],
        detail=f"{printed}; no unnumbered bill of this or a loose title was first read in the entry's window",
    )


def _build_missing_number_row(
    series_number: tuple[int, int],
    inputs: _ReviewInputs,
    series_number_to_listed_titles: dict[tuple[int, int], list[str]],
    series_number_to_listed_bill_number: dict[tuple[int, int], str],
    series_number_to_history_entry_rows: dict[
        tuple[int, int], list[ActHistoryEntryRow]
    ],
    series_number_to_listing_fit_bills: dict[tuple[int, int], list[_ReviewBill]],
    series_number_to_listing_bill: dict[tuple[int, int], _ReviewBill],
    series_number_to_gap_bills: dict[tuple[int, int], list[_ReviewBill]],
) -> BillResidueRow:
    era = get_bill_era(series_number[0])
    history_entry_rows = series_number_to_history_entry_rows.get(series_number, [])
    linked_entry_rows = [
        entry_row
        for entry_row in history_entry_rows
        if entry_row.bill_id in inputs.stored_bill_id_to_bill_index
        and inputs.review_bills[
            inputs.stored_bill_id_to_bill_index[entry_row.bill_id]
        ].bill_group.bill_number
        is None
    ]
    if linked_entry_rows:
        linked_entry_row = linked_entry_rows[0]
        linked_bill = inputs.review_bills[
            inputs.stored_bill_id_to_bill_index[linked_entry_row.bill_id or 0]
        ]
        return BillResidueRow(
            kind=BillResidueKind.SUPPLEMENT_NUMBER_WITHOUT_BILL,
            fact=_get_number_fact(series_number),
            status=BillResidueStatus.RESOLVED_BY_STORED_SOURCE,
            reason=BillResidueReason.HISTORY_PRINTS_THE_NUMBER_ON_AN_UNNUMBERED_BILL,
            era=era,
            subject=get_bill_number_of_printed_bill_number(
                linked_entry_row.printed_bill_number or ""
            ),
            report_ids=linked_bill.bill_group.report_ids,
            detail=f"{linked_entry_row.printed_law_number} prints bill number {linked_entry_row.printed_bill_number} and links to {_format_bills([linked_bill])}, which holds no number; the history number rule refuses it",
        )
    listed_bill_number = series_number_to_listed_bill_number.get(series_number)
    if listed_bill_number is not None:
        return _build_listed_number_row(
            listed_bill_number,
            series_number_to_listed_titles[series_number],
            series_number,
            series_number_to_listing_fit_bills,
            series_number_to_listing_bill,
            era,
        )
    if history_entry_rows:
        return BillResidueRow(
            kind=BillResidueKind.SUPPLEMENT_NUMBER_WITHOUT_BILL,
            fact=_get_number_fact(series_number),
            status=BillResidueStatus.OPEN,
            reason=BillResidueReason.PRINTED_ONLY_IN_A_HISTORY_ENTRY,
            era=era,
            subject=get_bill_number_of_printed_bill_number(
                history_entry_rows[0].printed_bill_number or ""
            ),
            report_ids=[],
            detail="No listing or eGazette row prints it; "
            + _CLAUSE_SEPARATOR.join(
                f"{entry_row.printed_law_number} ({entry_row.printed_title}) prints it and links to no unnumbered bill"
                for entry_row in history_entry_rows
            ),
        )
    gap_bills = series_number_to_gap_bills[series_number]
    return BillResidueRow(
        kind=BillResidueKind.SUPPLEMENT_NUMBER_WITHOUT_BILL,
        fact=_get_number_fact(series_number),
        status=BillResidueStatus.OPEN,
        reason=BillResidueReason.PRINTED_BY_NO_STORED_SOURCE,
        era=era,
        subject=_format_series_number(series_number),
        report_ids=[],
        detail="No Bills Supplement listing entry, eGazette Bills Supplement or Act history entry prints this number; the series runs past it; "
        + (
            f"unnumbered bills first read between its numbered neighbours: {_format_bills(gap_bills)}"
            if gap_bills
            else "no unnumbered bill was first read between its numbered neighbours"
        ),
    )


def _build_missing_number_rows(inputs: _ReviewInputs) -> list[BillResidueRow]:
    series_number_to_listed_titles: dict[tuple[int, int], list[str]] = defaultdict(list)
    series_number_to_listed_bill_number: dict[tuple[int, int], str] = {}
    for bill_number, printed_title in [
        (entry_row.bill_number, entry_row.printed_title)
        for entry_row in inputs.bills_supplement_entry_rows
    ] + [
        (egazette_supplement_row.bill_number, egazette_supplement_row.printed_title)
        for egazette_supplement_row in inputs.context.egazette_supplement_rows
        if egazette_supplement_row.supplement_kind == EgazetteSupplementKind.BILLS
    ]:
        series_number = _get_series_number(bill_number)
        if series_number is None:
            continue
        series_number_to_listed_titles[series_number].append(printed_title)
        series_number_to_listed_bill_number.setdefault(series_number, bill_number)
    series_number_to_history_entry_rows: dict[
        tuple[int, int], list[ActHistoryEntryRow]
    ] = defaultdict(list)
    for entry_row in inputs.act_history_entry_rows:
        for bill_number in _get_history_entry_bill_numbers(entry_row):
            series_number = _get_series_number(bill_number)
            if series_number is not None:
                series_number_to_history_entry_rows[series_number].append(entry_row)
    series_number_to_listing_fit_bills = _get_series_number_to_listing_fit_bills(inputs)
    series_number_to_listing_bill = _get_series_number_to_listing_bill(
        series_number_to_listing_fit_bills
    )
    series_number_to_gap_bills = _get_series_number_to_gap_bills(inputs)
    return [
        _build_missing_number_row(
            series_number,
            inputs,
            series_number_to_listed_titles,
            series_number_to_listed_bill_number,
            series_number_to_history_entry_rows,
            series_number_to_listing_fit_bills,
            series_number_to_listing_bill,
            series_number_to_gap_bills,
        )
        for series_number in _get_missing_series_numbers(inputs)
    ]


@dataclass(frozen=True)
class _ResidueVerdict:
    status: BillResidueStatus
    reason: BillResidueReason
    detail: str


def _is_law_entry(entry_row: ActHistoryEntryRow) -> bool:
    return (
        entry_row.kind == ActHistoryEntryKind.ACT
        or entry_row.kind == ActHistoryEntryKind.ORDINANCE
    )


def _is_unlinked_entry_naming_bill(
    entry_row: ActHistoryEntryRow, review_bill: _ReviewBill
) -> bool:
    if entry_row.bill_id is not None or not _is_law_entry(entry_row):
        return False
    if review_bill.bill_group.bill_number is not None and (
        review_bill.bill_group.bill_number in _get_history_entry_bill_numbers(entry_row)
    ):
        return True
    return (
        entry_row.third_reading_date is not None
        and entry_row.third_reading_date in review_bill.report_dates
        and get_loose_title_key(get_bill_title_key(entry_row.printed_title))
        == get_loose_title_key(review_bill.bill_group.title_key)
    )


def _get_latest_stored_act_date(inputs: _ReviewInputs) -> Optional[date]:
    return max(
        [entry_row.publication_date for entry_row in inputs.acts_supplement_entry_rows]
        + [
            egazette_supplement_row.passing_date
            for egazette_supplement_row in inputs.context.egazette_supplement_rows
            if egazette_supplement_row.supplement_kind == EgazetteSupplementKind.ACTS
            and egazette_supplement_row.passing_date is not None
        ],
        default=None,
    )


def _get_covering_sources(
    last_reading_date: date, inputs: _ReviewInputs, residue_inputs: _ResidueInputs
) -> list[str]:
    notice_dates = sorted(
        notice_row.sitting_date.date()
        for notice_row in residue_inputs.notice_rows
        if 0
        <= (notice_row.sitting_date.date() - last_reading_date).days
        <= _MAX_DAYS_FROM_THIRD_READING_TO_ASSENT
    )
    acts_listing_years = sorted(
        {
            entry_row.publication_date.year
            for entry_row in inputs.acts_supplement_entry_rows
            if last_reading_date.year
            <= entry_row.publication_date.year
            <= last_reading_date.year + 1
        }
    )
    egazette_act_count = sum(
        egazette_supplement_row.supplement_kind == EgazetteSupplementKind.ACTS
        and egazette_supplement_row.passing_date is not None
        and egazette_supplement_row.passing_date.year == last_reading_date.year
        for egazette_supplement_row in inputs.context.egazette_supplement_rows
    )
    return (
        (
            [f"{len(notice_dates)} assent notices from {notice_dates[0]}"]
            if notice_dates
            else []
        )
        + (
            [
                f"Acts Supplement listing entries published in {_LIST_SEPARATOR.join(str(year) for year in acts_listing_years)}"
            ]
            if acts_listing_years
            else []
        )
        + (
            [f"{egazette_act_count} eGazette Acts passed in {last_reading_date.year}"]
            if egazette_act_count
            else []
        )
    )


def _get_hand_kept_owner_bill_index(
    review_bill: _ReviewBill, residue_inputs: _ResidueInputs
) -> Optional[int]:
    owner_bill_indexes = {
        residue_inputs.hand_kept_third_reading_row_id_to_bill_index.get(report_id)
        for report_id in review_bill.bill_group.report_ids
    }
    if len(owner_bill_indexes) != 1:
        return None
    (owner_bill_index,) = owner_bill_indexes
    if owner_bill_index == review_bill.bill_index:
        return None
    return owner_bill_index


def _build_hand_kept_owner_verdict(
    owner_bill_index: int, inputs: _ReviewInputs
) -> _ResidueVerdict:
    return _ResidueVerdict(
        BillResidueStatus.RESOLVED_BY_STORED_SOURCE,
        BillResidueReason.HAND_KEPT_LIST_GIVES_ITS_REPORTS_TO_ANOTHER_BILL,
        f"the hand-kept passed bills list gives each of its reports to {_format_bills([inputs.review_bills[owner_bill_index]])} as its third reading",
    )


def _is_title_printed_by_another_bill(
    title_word_line: str,
    review_bill: _ReviewBill,
    notice_date: date,
    passed_bills: list[_ReviewBill],
    residue_inputs: _ResidueInputs,
) -> bool:
    return any(
        other_bill.bill_index != review_bill.bill_index
        and 0
        <= (notice_date - other_bill.report_dates[-1]).days
        <= _MAX_DAYS_FROM_THIRD_READING_TO_ASSENT
        and any(
            title_word_line in other_title_word_line
            for other_title_word_line in _get_title_word_lines(
                other_bill, residue_inputs
            )
        )
        for other_bill in passed_bills
    )


def _get_notice_title_print(
    review_bill: _ReviewBill,
    passed_bills: list[_ReviewBill],
    residue_inputs: _ResidueInputs,
) -> Optional[str]:
    title_word_lines = sorted(_get_title_word_lines(review_bill, residue_inputs))
    for notice_row in residue_inputs.notice_rows:
        notice_date = notice_row.sitting_date.date()
        if (
            not 0
            <= (notice_date - review_bill.report_dates[-1]).days
            <= _MAX_DAYS_FROM_THIRD_READING_TO_ASSENT
        ):
            continue
        notice_word_line = residue_inputs.notice_id_to_word_line[notice_row.id]
        for title_word_line in title_word_lines:
            if title_word_line in notice_word_line and not (
                _is_title_printed_by_another_bill(
                    title_word_line,
                    review_bill,
                    notice_date,
                    passed_bills,
                    residue_inputs,
                )
            ):
                return f"assent notice {notice_row.id} of {notice_date} prints {title_word_line.strip()!r}, and no other bill last read in the {_MAX_DAYS_FROM_THIRD_READING_TO_ASSENT} days before it has a title holding those words"
    return None


def _get_passed_bill_source_verdict(
    review_bill: _ReviewBill,
    inputs: _ReviewInputs,
    residue_inputs: _ResidueInputs,
    stored_bill_ids: list[int],
    unplaced_act_numbers: frozenset[str],
    passed_bills: list[_ReviewBill],
) -> Optional[_ResidueVerdict]:
    if any(
        stored_bill_id in residue_inputs.planned_assent_stored_bill_ids
        for stored_bill_id in stored_bill_ids
    ):
        return _ResidueVerdict(
            BillResidueStatus.RESOLVED_BY_STORED_SOURCE,
            BillResidueReason.ASSENT_PLANNED_FROM_A_NOTICE,
            "an assent notice names it under the assent rule; the assent is planned, not stored",
        )
    owner_bill_index = _get_hand_kept_owner_bill_index(review_bill, residue_inputs)
    if owner_bill_index is not None:
        return _build_hand_kept_owner_verdict(owner_bill_index, inputs)
    naming_entry_rows = [
        entry_row
        for entry_row in inputs.act_history_entry_rows
        if _is_unlinked_entry_naming_bill(entry_row, review_bill)
    ]
    if naming_entry_rows:
        return _ResidueVerdict(
            BillResidueStatus.RESOLVED_BY_STORED_SOURCE,
            BillResidueReason.UNLINKED_HISTORY_ENTRY_NAMES_THE_BILL,
            f"{naming_entry_rows[0].printed_law_number} ({naming_entry_rows[0].printed_title}) prints its number, or its title and a third reading on one of its report dates, and links to no bill",
        )
    act_numbers = [
        act_number
        for act_number in _get_act_numbers_in_window(review_bill, inputs)
        if act_number in unplaced_act_numbers
    ]
    if act_numbers:
        return _ResidueVerdict(
            BillResidueStatus.RESOLVED_BY_STORED_SOURCE,
            BillResidueReason.ACTS_LISTING_PRINTS_AN_ACT_OF_THE_TITLE,
            f"the Acts Supplement listing prints unplaced Acts of its title in the window: {_LIST_SEPARATOR.join(act_numbers)}",
        )
    repealed_act_candidates = _get_repealed_act_candidates(review_bill, inputs)
    if repealed_act_candidates:
        return _ResidueVerdict(
            BillResidueStatus.RESOLVED_BY_STORED_SOURCE,
            BillResidueReason.REPEALED_LIST_PRINTS_AN_ACT_OF_THE_TITLE,
            "the repealed Acts list prints "
            + _LIST_SEPARATOR.join(
                sorted({candidate.sso_code for candidate in repealed_act_candidates})
            ),
        )
    egazette_act_rows = [
        egazette_supplement_row
        for egazette_supplement_row in inputs.context.egazette_supplement_rows
        if egazette_supplement_row.supplement_kind == EgazetteSupplementKind.ACTS
        and egazette_supplement_row.bill_number == review_bill.bill_group.bill_number
    ]
    if egazette_act_rows:
        return _ResidueVerdict(
            BillResidueStatus.RESOLVED_BY_STORED_SOURCE,
            BillResidueReason.EGAZETTE_PRINTS_THE_ACT,
            f"the eGazette Acts Supplement {egazette_act_rows[0].url} prints its bill number",
        )
    notice_title_print = _get_notice_title_print(
        review_bill, passed_bills, residue_inputs
    )
    if notice_title_print is not None:
        return _ResidueVerdict(
            BillResidueStatus.RESOLVED_BY_STORED_SOURCE,
            BillResidueReason.ASSENT_NOTICE_PRINTS_ITS_TITLE,
            notice_title_print,
        )
    return None


@dataclass(frozen=True)
class _RefusalReading:
    refusal: RefusedBillAssent
    verdict: _ResidueVerdict
    candidate_bill_indexes: frozenset[int]
    named_bill_index: Optional[int]


def _is_title_tail_printed_in_notice(
    line_word_line: str, title_word_line: str, notice_word_line: str
) -> bool:
    return (
        _is_bill_title_word_line(line_word_line)
        and title_word_line.endswith(line_word_line)
        and title_word_line in notice_word_line
    )


def _are_title_words_in_line(title_word_line: str, line_word_line: str) -> bool:
    title_content_words = set(title_word_line.split()) - _TITLE_FUNCTION_WORDS
    return len(title_content_words) >= _MIN_TITLE_CONTENT_WORD_COUNT and (
        title_content_words <= set(line_word_line.split())
    )


def _get_refusal_candidates(
    refusal: RefusedBillAssent,
    inputs: _ReviewInputs,
    residue_inputs: _ResidueInputs,
    passed_bills: list[_ReviewBill],
) -> list[_ReviewBill]:
    line_title_key = get_bill_title_key(refusal.printed_title)
    line_bill_indexes = {
        inputs.stored_bill_id_to_bill_index[stored_bill_id]
        for stored_bill_id in refusal.bill_ids
        if stored_bill_id in inputs.stored_bill_id_to_bill_index
    }
    window_end_dates = (
        refusal.assent_date,
        residue_inputs.notice_id_to_sitting_date[refusal.report_id],
    )
    line_word_line = _get_title_word_line(refusal.printed_title)
    notice_word_line = residue_inputs.notice_id_to_word_line[refusal.report_id]
    return [
        review_bill
        for review_bill in passed_bills
        if review_bill.bill_index in line_bill_indexes
        or (
            any(
                0
                <= (window_end_date - review_bill.report_dates[-1]).days
                <= _MAX_DAYS_FROM_THIRD_READING_TO_ASSENT
                for window_end_date in window_end_dates
            )
            and (
                any(
                    _is_similar_title_key(line_title_key, title_key)
                    for title_key in _get_bill_title_keys(review_bill, residue_inputs)
                )
                or any(
                    _is_title_tail_printed_in_notice(
                        line_word_line, title_word_line, notice_word_line
                    )
                    or _are_title_words_in_line(title_word_line, line_word_line)
                    for title_word_line in _get_title_word_lines(
                        review_bill, residue_inputs
                    )
                )
            )
        )
    ]


def _has_titled_line_of_the_same_notice(
    refusal: RefusedBillAssent, inputs: _ReviewInputs, residue_inputs: _ResidueInputs
) -> bool:
    return any(
        planned_assent.report_id == refusal.report_id
        and planned_assent.assent_date == refusal.assent_date
        for planned_assent in residue_inputs.planned_assents
    ) or any(
        other_refusal.report_id == refusal.report_id
        and other_refusal.assent_date == refusal.assent_date
        and get_bill_title_key(other_refusal.printed_title) != _UNTITLED_LINE_TITLE_KEY
        for other_refusal in inputs.assent_refusals
    )


def _get_refusal_reading(
    refusal: RefusedBillAssent,
    inputs: _ReviewInputs,
    residue_inputs: _ResidueInputs,
    passed_bills: list[_ReviewBill],
    outcome_bill_indexes: frozenset[int],
) -> _RefusalReading:
    if get_bill_title_key(
        refusal.printed_title
    ) == _UNTITLED_LINE_TITLE_KEY and _has_titled_line_of_the_same_notice(
        refusal, inputs, residue_inputs
    ):
        return _RefusalReading(
            refusal,
            _ResidueVerdict(
                BillResidueStatus.RESOLVED_BY_STORED_SOURCE,
                BillResidueReason.UNTITLED_LINE_HAS_A_TITLED_LINE_OF_THE_SAME_NOTICE_AND_DATE,
                "The line prints no title, and the same notice prints a titled line with the same assent date",
            ),
            frozenset(),
            None,
        )
    candidates = _get_refusal_candidates(refusal, inputs, residue_inputs, passed_bills)
    candidate_bill_indexes = frozenset(
        review_bill.bill_index for review_bill in candidates
    )
    if not candidates:
        return _RefusalReading(
            refusal,
            _ResidueVerdict(
                BillResidueStatus.OPEN,
                BillResidueReason.REFUSED_LINE_FITS_NO_PASSED_BILL_IN_ITS_WINDOW,
                f"No passed bill last read within {_MAX_DAYS_FROM_THIRD_READING_TO_ASSENT} days before the assent or the notice has the line's bill id, a similar title, its title words or its title's end",
            ),
            candidate_bill_indexes,
            None,
        )
    bills_without_outcome = [
        review_bill
        for review_bill in candidates
        if review_bill.bill_index not in outcome_bill_indexes
    ]
    if not bills_without_outcome:
        return _RefusalReading(
            refusal,
            _ResidueVerdict(
                BillResidueStatus.RESOLVED_BY_STORED_SOURCE,
                BillResidueReason.REFUSED_LINE_FITS_ONLY_BILLS_WITH_AN_OUTCOME,
                f"Every passed bill with the line's bill id, a similar title, its title words or its title's end, last read within {_MAX_DAYS_FROM_THIRD_READING_TO_ASSENT} days before the assent or the notice has an outcome: {_format_bills(candidates)}",
            ),
            candidate_bill_indexes,
            None,
        )
    if len(bills_without_outcome) == 1:
        (named_bill,) = bills_without_outcome
        return _RefusalReading(
            refusal,
            _ResidueVerdict(
                BillResidueStatus.RESOLVED_BY_STORED_SOURCE,
                BillResidueReason.REFUSED_LINE_FITS_ONE_BILL_WITHOUT_AN_OUTCOME,
                f"Of the passed bills with the line's bill id, a similar title, its title words or its title's end, last read within {_MAX_DAYS_FROM_THIRD_READING_TO_ASSENT} days before the assent or the notice, only {_format_bills([named_bill])} has no outcome; the line fits it and links nothing",
            ),
            candidate_bill_indexes,
            named_bill.bill_index,
        )
    return _RefusalReading(
        refusal,
        _ResidueVerdict(
            BillResidueStatus.OPEN,
            BillResidueReason.REFUSED_LINE_FITS_SEVERAL_BILLS_WITHOUT_AN_OUTCOME,
            f"Passed bills the line fits with no outcome: {_format_bills(bills_without_outcome)}",
        ),
        candidate_bill_indexes,
        None,
    )


def _get_unsourced_passed_bill_verdict(
    review_bill: _ReviewBill,
    inputs: _ReviewInputs,
    residue_inputs: _ResidueInputs,
    refusal_readings: list[_RefusalReading],
    latest_stored_act_date: Optional[date],
) -> _ResidueVerdict:
    last_reading_date = review_bill.report_dates[-1]
    naming_readings = [
        refusal_reading
        for refusal_reading in refusal_readings
        if refusal_reading.named_bill_index == review_bill.bill_index
    ]
    if naming_readings:
        return _ResidueVerdict(
            BillResidueStatus.RESOLVED_BY_STORED_SOURCE,
            BillResidueReason.REFUSED_ASSENT_LINE_FITS_IT_ALONE,
            f"the refused assent line {naming_readings[0].refusal.printed_title!r} of {naming_readings[0].refusal.assent_date} fits it, and no other bill the line fits in the window lacks an outcome",
        )
    sharing_readings = [
        refusal_reading
        for refusal_reading in refusal_readings
        if review_bill.bill_index in refusal_reading.candidate_bill_indexes
        and refusal_reading.verdict.status == BillResidueStatus.OPEN
    ]
    if sharing_readings:
        return _ResidueVerdict(
            BillResidueStatus.OPEN,
            BillResidueReason.REFUSED_ASSENT_LINE_FITS_IT_AND_ANOTHER_BILL_WITHOUT_AN_OUTCOME,
            f"the refused assent line {sharing_readings[0].refusal.printed_title!r} of {sharing_readings[0].refusal.assent_date} fits it and another bill with no outcome",
        )
    if (
        residue_inputs.latest_egazette_fetch_date is not None
        and (residue_inputs.latest_egazette_fetch_date - last_reading_date).days
        <= _MAX_DAYS_FROM_THIRD_READING_TO_ACTS_SUPPLEMENT
    ):
        return _ResidueVerdict(
            BillResidueStatus.OPEN,
            BillResidueReason.AWAITING_THE_GAZETTE,
            f"the eGazette Acts were last fetched {residue_inputs.latest_egazette_fetch_date}, {(residue_inputs.latest_egazette_fetch_date - last_reading_date).days} days after it; from 2006 every Act reached the Acts Supplement within {_MAX_DAYS_FROM_THIRD_READING_TO_ACTS_SUPPLEMENT} days of its last reading",
        )
    if (
        latest_stored_act_date is not None
        and last_reading_date > latest_stored_act_date
    ):
        return _ResidueVerdict(
            BillResidueStatus.OPEN,
            BillResidueReason.PASSED_AFTER_THE_LATEST_STORED_ACT,
            f"the latest Act any stored list prints is dated {latest_stored_act_date}",
        )
    covering_sources = _get_covering_sources(last_reading_date, inputs, residue_inputs)
    if not covering_sources:
        return _ResidueVerdict(
            BillResidueStatus.OPEN,
            BillResidueReason.NO_STORED_SOURCE_COVERS_ITS_DATE,
            f"no assent notice falls within {_MAX_DAYS_FROM_THIRD_READING_TO_ASSENT} days after it, no Acts Supplement entry is published that year or the next and no eGazette Act passed that year; no history entry, listing or repealed Act names it",
        )
    return _ResidueVerdict(
        BillResidueStatus.OPEN,
        BillResidueReason.NO_TEST_FINDS_IT_IN_THE_SOURCES_COVERING_ITS_DATE,
        f"{_CLAUSE_SEPARATOR.join(covering_sources)} cover its date; no notice prints its title, no refused assent line fits it alone, and no history entry, listing or repealed Act names it",
    )


def _build_passed_bill_row(
    review_bill: _ReviewBill, verdict: _ResidueVerdict
) -> BillResidueRow:
    return BillResidueRow(
        kind=BillResidueKind.PASSED_BILL_WITHOUT_OUTCOME,
        fact=_get_hand_kept_owner_fact(review_bill)
        if verdict.reason
        == BillResidueReason.HAND_KEPT_LIST_GIVES_ITS_REPORTS_TO_ANOTHER_BILL
        else _get_outcome_fact(review_bill),
        status=verdict.status,
        reason=verdict.reason,
        era=get_bill_era(review_bill.report_dates[0].year),
        subject=review_bill.bill_group.title,
        report_ids=review_bill.bill_group.report_ids,
        detail=f"Last read {review_bill.report_dates[-1]}, bill number {review_bill.bill_group.bill_number}; {verdict.detail}",
    )


@dataclass(frozen=True)
class _PassedBillReadings:
    open_bills: list[_ReviewBill]
    bill_index_to_source_verdict: dict[int, _ResidueVerdict]
    refusal_readings: list[_RefusalReading]


def _get_passed_bill_readings(
    inputs: _ReviewInputs, residue_inputs: _ResidueInputs
) -> _PassedBillReadings:
    resolved_bill_indexes = _get_linked_bill_indexes(
        inputs
    ) | _get_repealed_act_bill_indexes(inputs)
    passed_bills = [
        review_bill
        for review_bill in inputs.review_bills
        if review_bill.bill_group.is_passed
    ]
    open_bills = [
        review_bill
        for review_bill in passed_bills
        if review_bill.bill_group.bill_class is None
        and review_bill.bill_index not in resolved_bill_indexes
    ]
    bill_index_to_stored_bill_ids: dict[int, list[int]] = defaultdict(list)
    for stored_bill_id, bill_index in inputs.stored_bill_id_to_bill_index.items():
        bill_index_to_stored_bill_ids[bill_index].append(stored_bill_id)
    unplaced_act_numbers = frozenset(
        entry_row.act_number for entry_row in _get_unplaced_act_entry_rows(inputs)
    )
    bill_index_to_source_verdict = {
        review_bill.bill_index: source_verdict
        for review_bill in open_bills
        for source_verdict in [
            _get_passed_bill_source_verdict(
                review_bill,
                inputs,
                residue_inputs,
                bill_index_to_stored_bill_ids[review_bill.bill_index],
                unplaced_act_numbers,
                passed_bills,
            )
        ]
        if source_verdict is not None
    }
    outcome_bill_indexes = frozenset(
        review_bill.bill_index
        for review_bill in passed_bills
        if review_bill.bill_index in resolved_bill_indexes
        or review_bill.bill_group.bill_class is not None
        or review_bill.bill_index in bill_index_to_source_verdict
    )
    return _PassedBillReadings(
        open_bills,
        bill_index_to_source_verdict,
        [
            _get_refusal_reading(
                refusal, inputs, residue_inputs, passed_bills, outcome_bill_indexes
            )
            for refusal in inputs.assent_refusals
        ],
    )


def _build_passed_bill_rows(
    inputs: _ReviewInputs,
    residue_inputs: _ResidueInputs,
    passed_bill_readings: _PassedBillReadings,
) -> list[BillResidueRow]:
    latest_stored_act_date = _get_latest_stored_act_date(inputs)
    return [
        _build_passed_bill_row(
            review_bill,
            passed_bill_readings.bill_index_to_source_verdict.get(
                review_bill.bill_index
            )
            or _get_unsourced_passed_bill_verdict(
                review_bill,
                inputs,
                residue_inputs,
                passed_bill_readings.refusal_readings,
                latest_stored_act_date,
            ),
        )
        for review_bill in passed_bill_readings.open_bills
    ]


def _build_item_row(
    item: BillReviewItem, verdict: _ResidueVerdict, fact: str
) -> BillResidueRow:
    return BillResidueRow(
        kind=BillResidueKind.REVIEW_ITEM,
        fact=fact,
        status=verdict.status,
        reason=verdict.reason,
        era=item.era,
        subject=f"{item.kind.value}: {item.printed_title or item.bill_title}",
        report_ids=item.report_ids,
        detail=f"{item.detail}. {verdict.detail}",
    )


def _build_ruled_verdict(ruling: BillReviewRuling) -> _ResidueVerdict:
    return _ResidueVerdict(
        BillResidueStatus.RULED,
        BillResidueReason.RULING_IN_THE_RULINGS_FILE,
        f"Ruled {ruling.ruling_date}: {ruling.ruling}",
    )


def _get_supplement_item_verdict(
    item: BillReviewItem,
    held_series_numbers: frozenset[tuple[int, int]],
    series_number_to_number_row: dict[tuple[int, int], BillResidueRow],
) -> _ResidueVerdict:
    series_number = _get_series_number(item.bill_number or "")
    if series_number in held_series_numbers:
        return _ResidueVerdict(
            BillResidueStatus.RESOLVED_BY_STORED_SOURCE,
            BillResidueReason.NUMBER_HELD_BY_A_BILL,
            f"A bill holds {item.bill_number} by another rule",
        )
    number_row = (
        None if series_number is None else series_number_to_number_row[series_number]
    )
    if (
        number_row is not None
        and number_row.status == BillResidueStatus.RESOLVED_BY_STORED_SOURCE
    ):
        return _ResidueVerdict(
            BillResidueStatus.RESOLVED_BY_STORED_SOURCE,
            number_row.reason,
            f"No bill holds {item.bill_number}; its Supplement number row is resolved: {number_row.detail}",
        )
    return _ResidueVerdict(
        BillResidueStatus.OPEN,
        BillResidueReason.NUMBER_HAS_NO_BILL,
        f"No bill holds {item.bill_number}; its Supplement number row gives the reason",
    )


def _get_supplement_item_fact(item: BillReviewItem) -> str:
    series_number = _get_series_number(item.bill_number or "")
    if series_number is None:
        return f"Supplement entry {item.bill_number}"
    return _get_number_fact(series_number)


def _build_supplement_item_rows(
    inputs: _ReviewInputs,
    series_number_to_number_row: dict[tuple[int, int], BillResidueRow],
) -> list[BillResidueRow]:
    numbered_bills = {
        review_bill.bill_group.bill_number: review_bill
        for review_bill in inputs.review_bills
        if review_bill.bill_group.bill_number is not None
    }
    held_series_numbers = _get_held_series_numbers(inputs)
    return [
        _build_item_row(
            item,
            _get_supplement_item_verdict(
                item, held_series_numbers, series_number_to_number_row
            ),
            _get_supplement_item_fact(item),
        )
        for entry_row in inputs.bills_supplement_entry_rows
        for item in _build_supplement_entry_items(entry_row, inputs, numbered_bills)
    ]


def _is_merge_confirmed_by_history(
    head_dates: frozenset[date],
    tail_dates: frozenset[date],
    entry_rows: list[ActHistoryEntryRow],
) -> bool:
    return any(
        any(printed_date in head_dates for printed_date in printed_dates)
        and any(printed_date in tail_dates for printed_date in printed_dates)
        for printed_dates in (
            [
                printed_date
                for printed_date in (
                    entry_row.first_reading_date,
                    entry_row.second_reading_date,
                    entry_row.third_reading_date,
                )
                if printed_date is not None
            ]
            for entry_row in entry_rows
        )
    )


def _is_named_in_minutes_on_any(
    sitting_dates: frozenset[date],
    title_keys: frozenset[str],
    residue_inputs: _ResidueInputs,
) -> bool:
    return any(
        _get_minutes_bill_readings_of_titles(sitting_date, title_keys, residue_inputs)
        for sitting_date in sitting_dates
    )


def _get_split_merge_verdict(
    split_merge: SplitMerge,
    review_bill: _ReviewBill,
    inputs: _ReviewInputs,
    residue_inputs: _ResidueInputs,
    entry_rows: list[ActHistoryEntryRow],
) -> _ResidueVerdict:
    if frozenset(review_bill.bill_group.report_ids) in [
        frozenset(hand_kept_bill.report_ids)
        for hand_kept_bill in inputs.hand_kept_bills
    ]:
        return _ResidueVerdict(
            BillResidueStatus.RESOLVED_BY_STORED_SOURCE,
            BillResidueReason.MERGE_IS_A_HAND_KEPT_BILL,
            "The hand-kept bills list holds this group",
        )
    head_dates = frozenset(
        inputs.context.report_id_to_sitting_date[report_id]
        for report_id in split_merge.head_report_ids
    )
    tail_dates = frozenset(
        inputs.context.report_id_to_sitting_date[report_id]
        for report_id in split_merge.tail_report_ids
    )
    if _is_merge_confirmed_by_history(head_dates, tail_dates, entry_rows):
        return _ResidueVerdict(
            BillResidueStatus.RESOLVED_BY_STORED_SOURCE,
            BillResidueReason.HISTORY_DATES_FALL_ON_BOTH_PARTS_OF_THE_MERGE,
            "A linked Act history entry prints reading dates on both the head and the tail reports",
        )
    title_keys = _get_bill_title_keys(review_bill, residue_inputs)
    if _is_named_in_minutes_on_any(
        head_dates, title_keys, residue_inputs
    ) and _is_named_in_minutes_on_any(tail_dates, title_keys, residue_inputs):
        return _ResidueVerdict(
            BillResidueStatus.RESOLVED_BY_STORED_SOURCE,
            BillResidueReason.MINUTES_NAME_THE_BILL_ON_BOTH_PARTS,
            "The Votes and Proceedings name a bill of the group's title on a head report date and on a tail report date",
        )
    return _ResidueVerdict(
        BillResidueStatus.OPEN,
        BillResidueReason.MERGE_CONFIRMED_BY_NO_STORED_SOURCE,
        "No hand-kept bill holds the group, no linked Act history entry prints reading dates on both parts, and the Votes and Proceedings do not name it on both",
    )


def _build_split_merge_rows(
    inputs: _ReviewInputs, residue_inputs: _ResidueInputs
) -> list[BillResidueRow]:
    report_id_to_review_bill = {
        report_id: review_bill
        for review_bill in inputs.review_bills
        for report_id in review_bill.bill_group.report_ids
    }
    bill_index_to_entry_rows: dict[int, list[ActHistoryEntryRow]] = defaultdict(list)
    for entry_row in inputs.act_history_entry_rows:
        if entry_row.bill_id in inputs.stored_bill_id_to_bill_index:
            bill_index_to_entry_rows[
                inputs.stored_bill_id_to_bill_index[entry_row.bill_id]
            ].append(entry_row)
    return [
        _build_item_row(
            item,
            _get_split_merge_verdict(
                split_merge,
                report_id_to_review_bill[split_merge.head_report_ids[0]],
                inputs,
                residue_inputs,
                bill_index_to_entry_rows[
                    report_id_to_review_bill[split_merge.head_report_ids[0]].bill_index
                ],
            ),
            f"Merge of reports {split_merge.head_report_ids} and {split_merge.tail_report_ids}",
        )
        for split_merge, item in zip(
            inputs.context.bill_grouping.split_merges,
            _build_split_merge_items(inputs),
            strict=True,
        )
    ]


def _is_one_field_from(printed_date: date, report_date: date) -> bool:
    return (
        sum(
            (
                printed_date.year == report_date.year,
                printed_date.month == report_date.month,
                printed_date.day == report_date.day,
            )
        )
        == _DATE_FIELD_COUNT - 1
    )


def _get_history_item_test_verdict(
    item: BillReviewItem,
    entry_row: ActHistoryEntryRow,
    inputs: _ReviewInputs,
    residue_inputs: _ResidueInputs,
) -> _ResidueVerdict:
    number_bill_index = get_bill_number_link_index(
        entry_row.printed_bill_number,
        entry_row.first_reading_date,
        inputs.bill_lookups.bill_number_to_linkable_bills,
    )
    number_bill_dates = (
        []
        if number_bill_index is None
        else inputs.review_bills[number_bill_index].report_dates
    )
    title_bill_index = inputs.stored_bill_id_to_bill_index.get(entry_row.bill_id or 0)
    title_bill_dates = (
        []
        if title_bill_index is None
        else inputs.review_bills[title_bill_index].report_dates
    )
    if item.kind == BillReviewItemKind.HISTORY_LINK_BY_NUMBER_ONLY:
        if (
            entry_row.first_reading_date in number_bill_dates
            or entry_row.third_reading_date in number_bill_dates
        ):
            return _ResidueVerdict(
                BillResidueStatus.RESOLVED_BY_STORED_SOURCE,
                BillResidueReason.PRINTED_DATES_FALL_ON_THE_NUMBERED_BILL,
                "The entry's printed first or third reading date falls on a report of the bill its number names",
            )
        return _ResidueVerdict(
            BillResidueStatus.OPEN,
            BillResidueReason.PRINTED_DATES_MISS_THE_NUMBERED_BILL,
            "Neither printed reading date falls on a report of the bill its number names",
        )
    if item.kind == BillReviewItemKind.HISTORY_LINK_RULES_DISAGREE:
        if (
            entry_row.third_reading_date in title_bill_dates
            and entry_row.third_reading_date not in number_bill_dates
        ):
            return _ResidueVerdict(
                BillResidueStatus.RESOLVED_BY_STORED_SOURCE,
                BillResidueReason.PRINTED_THIRD_READING_PICKS_THE_LINKED_BILL,
                f"The printed third reading {entry_row.third_reading_date} falls on a report of the linked bill and on none of the numbered bill",
            )
        return _ResidueVerdict(
            BillResidueStatus.OPEN,
            BillResidueReason.PRINTED_DATES_DO_NOT_SETTLE_THE_LINK,
            f"The printed third reading {entry_row.third_reading_date} does not pick one of the two bills",
        )
    if title_bill_index is None:
        return _ResidueVerdict(
            BillResidueStatus.OPEN,
            BillResidueReason.PRINTED_DATE_ON_NO_REPORT_OF_THE_BILL,
            "The printed date is no report date of the bill, and no hand-kept third reading falls on it",
        )
    if (
        residue_inputs.hand_kept_bill_index_to_third_reading_date.get(title_bill_index)
        == entry_row.third_reading_date
    ):
        return _ResidueVerdict(
            BillResidueStatus.RESOLVED_BY_STORED_SOURCE,
            BillResidueReason.HAND_KEPT_THIRD_READING_ON_THE_PRINTED_DATE,
            "The hand-kept passed bills list puts the bill's third reading in another report dated the printed day",
        )
    minutes_third_reading_dates = _get_minutes_third_reading_dates(
        inputs.review_bills[title_bill_index], residue_inputs
    )
    if minutes_third_reading_dates:
        return _ResidueVerdict(
            BillResidueStatus.RESOLVED_BY_STORED_SOURCE,
            BillResidueReason.MINUTES_READ_THE_BILL_A_THIRD_TIME_ON_A_REPORT_DATE,
            f"The Votes and Proceedings of {minutes_third_reading_dates[0]}, a report date of the bill, read it a third time; the history prints {entry_row.third_reading_date}",
        )
    near_dates = [
        report_date
        for report_date in title_bill_dates
        if entry_row.third_reading_date is not None
        and _is_one_field_from(entry_row.third_reading_date, report_date)
    ]
    if near_dates:
        return _ResidueVerdict(
            BillResidueStatus.OPEN,
            BillResidueReason.PRINTED_DATE_ONE_FIELD_FROM_A_REPORT,
            f"The printed date differs in one of year, month or day from the report of {near_dates[0]}",
        )
    return _ResidueVerdict(
        BillResidueStatus.OPEN,
        BillResidueReason.PRINTED_DATE_ON_NO_REPORT_OF_THE_BILL,
        "The printed date is no report date of the bill, and no hand-kept third reading or Votes and Proceedings third reading falls on a report of it",
    )


def _get_history_item_verdict(
    item: BillReviewItem,
    entry_row: ActHistoryEntryRow,
    inputs: _ReviewInputs,
    residue_inputs: _ResidueInputs,
) -> _ResidueVerdict:
    test_verdict = _get_history_item_test_verdict(
        item, entry_row, inputs, residue_inputs
    )
    ruling = residue_inputs.history_entry_key_to_ruling.get(
        (residue_inputs.act_id_to_sso_code[entry_row.act_id], entry_row.ordinal)
    )
    # NOTE: a ruling settles only what no stored source resolves, so a ruling the sources overtake goes stale
    if (
        test_verdict.status == BillResidueStatus.OPEN
        and ruling is not None
        and ruling.kind == item.kind
    ):
        return _build_ruled_verdict(ruling)
    return test_verdict


def _build_history_item_rows(
    inputs: _ReviewInputs, residue_inputs: _ResidueInputs
) -> list[BillResidueRow]:
    return [
        _build_item_row(
            item,
            _get_history_item_verdict(item, entry_row, inputs, residue_inputs),
            f"{item.kind.value}: {entry_row.printed_law_number}, {item.bill_title}",
        )
        for entry_row in inputs.act_history_entry_rows
        for item in _build_history_entry_items(entry_row, inputs)
    ]


def _get_urgent_series_number_of_bill(
    review_bill: _ReviewBill, residue_inputs: _ResidueInputs
) -> Optional[tuple[int, int]]:
    for report_id in review_bill.bill_group.report_ids:
        series_number = residue_inputs.report_row_id_to_urgent_series_number.get(
            report_id
        )
        if series_number is not None:
            return series_number
    return None


def _build_urgent_placed_verdict(
    ruling: BillReviewRuling, series_number: tuple[int, int]
) -> _ResidueVerdict:
    return _ResidueVerdict(
        BillResidueStatus.RULED,
        BillResidueReason.NUMBER_PLACED_BY_RULING,
        f"Ruled {ruling.ruling_date} to hold {_format_series_number(series_number)}: {ruling.ruling}",
    )


def _get_passed_bill_item_verdict(
    review_bill: _ReviewBill,
    inputs: _ReviewInputs,
    residue_inputs: _ResidueInputs,
    report_ids_to_number_row: dict[frozenset[int], BillResidueRow],
    series_number_to_gap_bills: dict[tuple[int, int], list[_ReviewBill]],
) -> _ResidueVerdict:
    number_row = report_ids_to_number_row.get(
        frozenset(review_bill.bill_group.report_ids)
    )
    if number_row is not None:
        return _ResidueVerdict(
            BillResidueStatus.RESOLVED_BY_STORED_SOURCE,
            number_row.reason,
            f"The Supplement number row for {number_row.subject} names it: {number_row.detail}",
        )
    numbered_committee_bills = [
        inputs.review_bills[bill_index]
        for bill_index in sorted(
            residue_inputs.bill_index_to_select_committee_bill_indexes.get(
                review_bill.bill_index, frozenset()
            )
        )
        if inputs.review_bills[bill_index].bill_group.bill_number is not None
    ]
    if numbered_committee_bills:
        return _ResidueVerdict(
            BillResidueStatus.RESOLVED_BY_STORED_SOURCE,
            BillResidueReason.SELECT_COMMITTEE_REPORT_LINKS_IT_TO_A_NUMBERED_BILL,
            f"A select committee report links it to {numbered_committee_bills[0].bill_group.bill_number}, {_format_bills(numbered_committee_bills[:1])}",
        )
    owner_bill_index = _get_hand_kept_owner_bill_index(review_bill, residue_inputs)
    if owner_bill_index is not None:
        return _build_hand_kept_owner_verdict(owner_bill_index, inputs)
    urgent_series_number = _get_urgent_series_number_of_bill(
        review_bill, residue_inputs
    )
    if urgent_series_number is not None:
        return _build_urgent_placed_verdict(
            residue_inputs.series_number_to_urgent_ruling[urgent_series_number],
            urgent_series_number,
        )
    gap_series_numbers = [
        series_number
        for series_number, gap_bills in series_number_to_gap_bills.items()
        if review_bill in gap_bills
    ]
    if gap_series_numbers:
        return _ResidueVerdict(
            BillResidueStatus.OPEN,
            BillResidueReason.FIRST_READ_IN_THE_GAP_OF_A_MISSING_NUMBER,
            "First read between the numbered neighbours of missing number "
            + _LIST_SEPARATOR.join(
                _format_series_number(series_number)
                for series_number in gap_series_numbers
            ),
        )
    return _ResidueVerdict(
        BillResidueStatus.OPEN,
        BillResidueReason.FIRST_READ_IN_NO_GAP_OF_A_MISSING_NUMBER,
        "First read between the numbered neighbours of no missing number",
    )


def _get_gap_bill_index_to_number_fact(
    gap_item_bills: list[_ReviewBill],
    series_number_to_gap_bills: dict[tuple[int, int], list[_ReviewBill]],
    open_series_numbers: frozenset[tuple[int, int]],
) -> dict[int, str]:
    gap_bill_indexes_to_series_numbers: dict[frozenset[int], list[tuple[int, int]]] = (
        defaultdict(list)
    )
    for series_number, gap_bills in series_number_to_gap_bills.items():
        if gap_bills and series_number in open_series_numbers:
            gap_bill_indexes_to_series_numbers[
                frozenset(review_bill.bill_index for review_bill in gap_bills)
            ].append(series_number)
    return {
        review_bill.bill_index: _get_number_fact(series_number)
        for gap_bill_indexes, series_numbers in gap_bill_indexes_to_series_numbers.items()
        for series_number, review_bill in zip(
            sorted(series_numbers),
            sorted(
                (
                    review_bill
                    for review_bill in gap_item_bills
                    if review_bill.bill_index in gap_bill_indexes
                ),
                key=lambda review_bill: review_bill.first_reading_dates[0],
            ),
        )
    }


def _get_passed_bill_item_fact(
    review_bill: _ReviewBill,
    verdict: _ResidueVerdict,
    residue_inputs: _ResidueInputs,
    report_ids_to_number_row: dict[frozenset[int], BillResidueRow],
    gap_bill_index_to_number_fact: dict[int, str],
) -> str:
    number_row = report_ids_to_number_row.get(
        frozenset(review_bill.bill_group.report_ids)
    )
    if number_row is not None:
        return number_row.fact
    if (
        verdict.reason
        == BillResidueReason.HAND_KEPT_LIST_GIVES_ITS_REPORTS_TO_ANOTHER_BILL
    ):
        return _get_hand_kept_owner_fact(review_bill)
    urgent_series_number = _get_urgent_series_number_of_bill(
        review_bill, residue_inputs
    )
    if (
        verdict.reason == BillResidueReason.NUMBER_PLACED_BY_RULING
        and urgent_series_number is not None
    ):
        return _get_number_fact(urgent_series_number)
    return gap_bill_index_to_number_fact.get(
        review_bill.bill_index, f"Supplement number of {_format_bills([review_bill])}"
    )


def _build_passed_bill_item_rows(
    inputs: _ReviewInputs,
    residue_inputs: _ResidueInputs,
    series_number_to_number_row: dict[tuple[int, int], BillResidueRow],
) -> list[BillResidueRow]:
    report_ids_to_number_row = {
        frozenset(number_row.report_ids): number_row
        for number_row in series_number_to_number_row.values()
        if number_row.status == BillResidueStatus.RESOLVED_BY_STORED_SOURCE
    }
    series_number_to_gap_bills = _get_series_number_to_gap_bills(inputs)
    item_bills = [
        review_bill
        for review_bill in inputs.review_bills
        if _is_passed_without_supplement_entry(review_bill)
    ]
    verdicts = [
        _get_passed_bill_item_verdict(
            review_bill,
            inputs,
            residue_inputs,
            report_ids_to_number_row,
            series_number_to_gap_bills,
        )
        for review_bill in item_bills
    ]
    gap_bill_index_to_number_fact = _get_gap_bill_index_to_number_fact(
        [
            review_bill
            for review_bill, verdict in zip(item_bills, verdicts, strict=True)
            if verdict.reason
            == BillResidueReason.FIRST_READ_IN_THE_GAP_OF_A_MISSING_NUMBER
        ],
        series_number_to_gap_bills,
        frozenset(
            series_number
            for series_number, number_row in series_number_to_number_row.items()
            if number_row.status == BillResidueStatus.OPEN
        ),
    )
    return [
        _build_item_row(
            item,
            verdict,
            _get_passed_bill_item_fact(
                review_bill,
                verdict,
                residue_inputs,
                report_ids_to_number_row,
                gap_bill_index_to_number_fact,
            ),
        )
        for review_bill, verdict, item in zip(
            item_bills, verdicts, _build_passed_bill_items(inputs), strict=True
        )
    ]


def _get_two_act_number_verdict(
    review_bill: _ReviewBill, inputs: _ReviewInputs
) -> _ResidueVerdict:
    same_year_act_numbers = [
        act_number
        for act_number in _get_act_numbers_in_window(review_bill, inputs)
        if _get_bill_number_year(act_number) == review_bill.report_dates[-1].year
    ]
    if len(same_year_act_numbers) == 1:
        return _ResidueVerdict(
            BillResidueStatus.RESOLVED_BY_STORED_SOURCE,
            BillResidueReason.ONE_ACT_NUMBER_OF_THE_LAST_READING_YEAR,
            f"Only {same_year_act_numbers[0]} carries the year of the last reading",
        )
    if not same_year_act_numbers:
        return _ResidueVerdict(
            BillResidueStatus.OPEN,
            BillResidueReason.NO_ACT_NUMBER_OF_THE_LAST_READING_YEAR,
            "None of the Act numbers carries the year of the last reading",
        )
    return _ResidueVerdict(
        BillResidueStatus.OPEN,
        BillResidueReason.SEVERAL_ACT_NUMBERS_OF_THE_LAST_READING_YEAR,
        f"{len(same_year_act_numbers)} of the Act numbers carry the year of the last reading",
    )


def _build_two_act_number_rows(inputs: _ReviewInputs) -> list[BillResidueRow]:
    return [
        _build_item_row(
            item,
            _get_two_act_number_verdict(review_bill, inputs),
            f"Act number of {_format_bills([review_bill])}",
        )
        for review_bill, item in zip(
            [
                review_bill
                for review_bill in inputs.review_bills
                if review_bill.bill_group.is_passed
                and len(_get_act_numbers_in_window(review_bill, inputs)) > 1
            ],
            _build_two_act_number_items(inputs),
            strict=True,
        )
    ]


def _is_exact_printed_title(
    review_bill: _ReviewBill, title_key: str, residue_inputs: _ResidueInputs
) -> bool:
    return _is_exact_title(review_bill, title_key) or title_key in (
        _get_bill_title_keys(review_bill, residue_inputs)
    )


def _get_unplaced_act_verdict(
    entry_row: ActsSupplementEntryRow,
    inputs: _ReviewInputs,
    residue_inputs: _ResidueInputs,
    unplaced_act_entry_rows: list[ActsSupplementEntryRow],
) -> _ResidueVerdict:
    title_key = get_bill_title_key(entry_row.printed_title)
    year = _get_bill_number_year(entry_row.act_number)
    same_year_bills = [
        review_bill
        for review_bill in inputs.review_bills
        if review_bill.bill_group.is_passed
        and review_bill.report_dates[-1].year == year
        and _is_exact_printed_title(review_bill, title_key, residue_inputs)
    ]
    rival_act_count = sum(
        get_bill_title_key(other_entry_row.printed_title) == title_key
        and _get_bill_number_year(other_entry_row.act_number) == year
        for other_entry_row in unplaced_act_entry_rows
    )
    if len(same_year_bills) == 1 and rival_act_count == 1:
        return _ResidueVerdict(
            BillResidueStatus.RESOLVED_BY_STORED_SOURCE,
            BillResidueReason.ONE_PASSED_BILL_OF_THE_TITLE_IN_THE_ACT_YEAR,
            f"The one passed bill last read in {year} with a report of the title is {_format_bills(same_year_bills)}, and no other unplaced Act of {year} has the title",
        )
    if same_year_bills:
        return _ResidueVerdict(
            BillResidueStatus.OPEN,
            BillResidueReason.SEVERAL_PASSED_BILLS_OR_ACTS_OF_THE_TITLE_IN_THE_ACT_YEAR,
            f"{len(same_year_bills)} passed bills last read in {year} with a report of the title and {rival_act_count} unplaced Acts of the title in {year}",
        )
    loose_bills = [
        review_bill
        for review_bill in inputs.review_bills
        if review_bill.bill_group.is_passed
        and review_bill.report_dates[-1].year == year
        and _is_title_match(review_bill, title_key)
    ]
    if loose_bills:
        return _ResidueVerdict(
            BillResidueStatus.OPEN,
            BillResidueReason.PASSED_BILL_OF_A_LOOSE_TITLE_IN_THE_ACT_YEAR,
            f"Passed bills of a loose or similar title last read in {year}: {_format_bills(loose_bills)}",
        )
    return _ResidueVerdict(
        BillResidueStatus.OPEN,
        BillResidueReason.NO_PASSED_BILL_OF_THE_TITLE_IN_THE_ACT_YEAR,
        f"No passed bill of this or a loose title was last read in {year}",
    )


def _build_unplaced_act_rows(
    inputs: _ReviewInputs, residue_inputs: _ResidueInputs
) -> list[BillResidueRow]:
    unplaced_act_entry_rows = _get_unplaced_act_entry_rows(inputs)
    return [
        _build_item_row(
            _build_unplaced_act_number_item(entry_row, inputs),
            _get_unplaced_act_verdict(
                entry_row, inputs, residue_inputs, unplaced_act_entry_rows
            ),
            f"Bill of Act {entry_row.act_number}",
        )
        for entry_row in unplaced_act_entry_rows
    ]


def _get_two_repealed_act_verdict(
    review_bill: _ReviewBill, inputs: _ReviewInputs, residue_inputs: _ResidueInputs
) -> _ResidueVerdict:
    exact_candidates = [
        candidate
        for candidate in _get_repealed_act_candidates(review_bill, inputs)
        if _is_exact_title(
            review_bill,
            residue_inputs.repealed_act_sso_code_to_title_key[candidate.sso_code],
        )
    ]
    exact_sso_codes = sorted({candidate.sso_code for candidate in exact_candidates})
    if len(exact_sso_codes) == 1:
        return _ResidueVerdict(
            BillResidueStatus.RESOLVED_BY_STORED_SOURCE,
            BillResidueReason.ONE_REPEALED_ACT_UNDER_THE_EXACT_TITLE,
            f"Only {exact_sso_codes[0]} has the bill's exact title",
        )
    if not exact_sso_codes:
        return _ResidueVerdict(
            BillResidueStatus.OPEN,
            BillResidueReason.NO_REPEALED_ACT_UNDER_THE_EXACT_TITLE,
            "None of the repealed Acts has the bill's exact title",
        )
    enactment_years = {candidate.enactment_year for candidate in exact_candidates}
    if len(enactment_years) == 1:
        return _ResidueVerdict(
            BillResidueStatus.RESOLVED_BY_STORED_SOURCE,
            BillResidueReason.REPEALED_LIST_PRINTS_ONE_TITLE_TWICE,
            f"The repealed Acts list prints {_LIST_SEPARATOR.join(exact_sso_codes)} under the bill's exact title, all enacted in {enactment_years.pop()}, so it lists one Act twice",
        )
    return _ResidueVerdict(
        BillResidueStatus.OPEN,
        BillResidueReason.SEVERAL_REPEALED_ACTS_UNDER_THE_EXACT_TITLE,
        f"{len(exact_sso_codes)} of the repealed Acts have the bill's exact title",
    )


def _build_two_repealed_act_rows(
    inputs: _ReviewInputs, residue_inputs: _ResidueInputs
) -> list[BillResidueRow]:
    return [
        _build_item_row(
            item,
            _get_two_repealed_act_verdict(review_bill, inputs, residue_inputs),
            f"Repealed Act of {_format_bills([review_bill])}",
        )
        for review_bill, item in zip(
            [
                review_bill
                for review_bill in inputs.review_bills
                if review_bill.bill_group.is_passed
                and len(
                    {
                        candidate.sso_code
                        for candidate in _get_repealed_act_candidates(
                            review_bill, inputs
                        )
                    }
                )
                > 1
            ],
            _build_two_repealed_act_items(inputs),
            strict=True,
        )
    ]


def _get_report_item_ruling(
    item: BillReviewItem, residue_inputs: _ResidueInputs
) -> Optional[BillReviewRuling]:
    ruling = residue_inputs.report_row_id_to_ruling.get(item.report_ids[0])
    if ruling is not None and ruling.kind == item.kind:
        return ruling
    return None


def _get_budget_item_verdict(
    item: BillReviewItem, residue_inputs: _ResidueInputs
) -> _ResidueVerdict:
    ruling = _get_report_item_ruling(item, residue_inputs)
    if ruling is not None:
        return _build_ruled_verdict(ruling)
    if item.kind == BillReviewItemKind.BUDGET_REPORT_WITH_TWO_SUPPLY_BILLS:
        return _ResidueVerdict(
            BillResidueStatus.OPEN,
            BillResidueReason.TWO_SUPPLY_BILL_WINDOWS_HOLD_THE_DEBATE,
            "Two Supply Bill windows hold the debate and no ruling covers it",
        )
    return _ResidueVerdict(
        BillResidueStatus.OPEN,
        BillResidueReason.NO_SUPPLY_BILL_WINDOW_HOLDS_THE_DEBATE,
        "No Supply Bill window holds the debate and no ruling covers it",
    )


def _get_budget_report_fact(item: BillReviewItem) -> str:
    return f"Supply Bill of budget report {item.report_ids[0]}"


def _build_budget_item_rows(
    inputs: _ReviewInputs, residue_inputs: _ResidueInputs
) -> list[BillResidueRow]:
    return [
        _build_item_row(
            item,
            _get_budget_item_verdict(item, residue_inputs),
            _get_budget_report_fact(item),
        )
        for item in _build_budget_report_items(inputs)
    ]


def _get_supplementary_provision_motion_verdict(
    item: BillReviewItem, residue_inputs: _ResidueInputs
) -> _ResidueVerdict:
    ruling = _get_report_item_ruling(item, residue_inputs)
    if ruling is not None:
        return _build_ruled_verdict(ruling)
    return _ResidueVerdict(
        BillResidueStatus.OPEN,
        BillResidueReason.TYPED_MOTION_SO_THE_BUDGET_RULE_NEVER_READS_IT,
        "The budget rule reads only reports typed budget",
    )


def _build_supplementary_provision_motion_rows(
    inputs: _ReviewInputs, residue_inputs: _ResidueInputs
) -> list[BillResidueRow]:
    return [
        _build_item_row(
            item,
            _get_supplementary_provision_motion_verdict(item, residue_inputs),
            _get_budget_report_fact(item),
        )
        for item in _build_supplementary_provision_motion_items(inputs)
    ]


def _get_fragment_bill_verdict(item: BillReviewItem) -> _ResidueVerdict:
    if _HEADING_TITLE.search(item.bill_title or "") is not None:
        return _ResidueVerdict(
            BillResidueStatus.OPEN,
            BillResidueReason.TITLE_IS_A_HEADING_NOT_A_BILL_TITLE,
            "The title is a heading of the record, not the title of one bill; taking it out of the bill table waits on a ruling",
        )
    return _ResidueVerdict(
        BillResidueStatus.OPEN,
        BillResidueReason.NO_REPORT_OF_IT_HOLDS_A_FIRST_READING,
        "The title reads as a bill's, but no report of it holds a first reading",
    )


def _get_left_out_bill_verdict(
    item: BillReviewItem, residue_inputs: _ResidueInputs
) -> _ResidueVerdict:
    ruling = _get_report_item_ruling(item, residue_inputs)
    if ruling is not None:
        return _build_ruled_verdict(ruling)
    return _ResidueVerdict(
        BillResidueStatus.OPEN,
        BillResidueReason.LEFT_OUT_OF_BILLS_FOR_NO_READING_LINE,
        "The grouping leaves it out of the bill table and no ruling covers it",
    )


def _build_fragment_bill_rows(
    inputs: _ReviewInputs, residue_inputs: _ResidueInputs
) -> list[BillResidueRow]:
    return [
        _build_item_row(
            item,
            _get_fragment_bill_verdict(item),
            f"Whether {item.bill_title} (reports {item.report_ids}) is a bill",
        )
        for item in _build_fragment_bill_items(inputs)
    ] + [
        _build_item_row(
            item,
            _get_left_out_bill_verdict(item, residue_inputs),
            f"Whether {item.bill_title} (reports {item.report_ids}) is a bill",
        )
        for item in _build_left_out_bill_items(inputs)
    ]


def _get_refusal_fact(refusal_reading: _RefusalReading, inputs: _ReviewInputs) -> str:
    if refusal_reading.named_bill_index is not None:
        return _get_outcome_fact(inputs.review_bills[refusal_reading.named_bill_index])
    if len(refusal_reading.candidate_bill_indexes) == 1:
        (candidate_bill_index,) = refusal_reading.candidate_bill_indexes
        return _get_outcome_fact(inputs.review_bills[candidate_bill_index])
    return f"Bill of the assent line {refusal_reading.refusal.printed_title!r} of {refusal_reading.refusal.assent_date} in notice {refusal_reading.refusal.report_id}"


def _build_refusal_rows(
    inputs: _ReviewInputs, refusal_readings: list[_RefusalReading]
) -> list[BillResidueRow]:
    return [
        _build_item_row(
            item, refusal_reading.verdict, _get_refusal_fact(refusal_reading, inputs)
        )
        for refusal_reading, item in zip(
            refusal_readings, _build_assent_refusal_items(inputs), strict=True
        )
    ]


def _get_miss_ruling(
    kind: BillReviewItemKind, review_bill: _ReviewBill, residue_inputs: _ResidueInputs
) -> Optional[BillReviewRuling]:
    for report_id in review_bill.bill_group.report_ids:
        ruling = residue_inputs.report_row_id_to_ruling.get(report_id)
        if ruling is not None and ruling.kind == kind:
            return ruling
    return None


def _build_series_checkpoint_miss_row(
    miss: BillSeriesCheckpointMiss,
    review_bill: _ReviewBill,
    residue_inputs: _ResidueInputs,
) -> BillResidueRow:
    ruling = _get_miss_ruling(
        BillReviewItemKind.SERIES_CHECKPOINT_MISS, review_bill, residue_inputs
    )
    if ruling is not None:
        verdict = _build_ruled_verdict(ruling)
    elif miss.kind == BillSeriesCheckpointMissKind.MORE_BILLS_THAN_NUMBERS:
        verdict = _ResidueVerdict(
            BillResidueStatus.OPEN,
            BillResidueReason.MORE_BILLS_FIRST_READ_BEFORE_IT_THAN_ITS_NUMBER_ALLOWS,
            "No stored source settles it and no ruling covers it",
        )
    else:
        verdict = _ResidueVerdict(
            BillResidueStatus.OPEN,
            BillResidueReason.FEWER_BILLS_FIRST_READ_BY_ITS_DATE_THAN_ITS_NUMBER_NEEDS,
            "No stored source settles it and no ruling covers it",
        )
    return BillResidueRow(
        kind=BillResidueKind.SERIES_CHECKPOINT_MISS,
        fact=f"Series checkpoint of {_format_bills([review_bill])}",
        status=verdict.status,
        reason=verdict.reason,
        era=BillEra.YEARS_1955_TO_1960,
        subject=f"{miss.title} (number {miss.ordinal})",
        report_ids=review_bill.bill_group.report_ids,
        detail=f"{_describe_series_checkpoint_miss(miss)}. {verdict.detail}",
    )


def _build_series_checkpoint_miss_rows(
    inputs: _ReviewInputs,
    residue_inputs: _ResidueInputs,
    series_checkpoints: list[BillSeriesCheckpoint],
) -> list[BillResidueRow]:
    known_number_to_review_bill = {
        KnownBillNumber(
            review_bill.report_dates[0],
            _get_bill_number_ordinal(review_bill.bill_group.bill_number),
            review_bill.bill_group.title,
        ): review_bill
        for review_bill in _get_series_review_bills(inputs)
        if _is_known_series_bill(review_bill)
        and review_bill.bill_group.bill_number is not None
    }
    return [
        _build_series_checkpoint_miss_row(
            miss,
            known_number_to_review_bill[
                KnownBillNumber(miss.first_sitting_date, miss.ordinal, miss.title)
            ],
            residue_inputs,
        )
        for checkpoint in series_checkpoints
        for miss in checkpoint.misses
    ]


def _get_linked_law_entry_rows(
    review_bill: _ReviewBill, inputs: _ReviewInputs
) -> list[ActHistoryEntryRow]:
    return [
        entry_row
        for entry_row in inputs.act_history_entry_rows
        if _is_law_entry(entry_row)
        and entry_row.bill_id is not None
        and inputs.stored_bill_id_to_bill_index.get(entry_row.bill_id)
        == review_bill.bill_index
    ]


def _get_missing_first_reading_verdict(
    review_bill: _ReviewBill, inputs: _ReviewInputs, residue_inputs: _ResidueInputs
) -> _ResidueVerdict:
    printed_dates = {
        entry_row.first_reading_date
        for entry_row in _get_linked_law_entry_rows(review_bill, inputs)
    }
    history_dates = [
        report_date
        for report_date in sorted(set(review_bill.report_dates))
        if report_date in printed_dates
    ]
    if history_dates:
        return _ResidueVerdict(
            BillResidueStatus.RESOLVED_BY_STORED_SOURCE,
            BillResidueReason.HISTORY_PRINTS_THE_READING_ON_A_REPORT_DATE,
            f"A linked Act history entry prints a first reading on {history_dates[0]}, a report date of the bill",
        )
    minutes_dates = _get_minutes_first_reading_dates(review_bill, residue_inputs)
    if minutes_dates:
        return _ResidueVerdict(
            BillResidueStatus.RESOLVED_BY_STORED_SOURCE,
            BillResidueReason.MINUTES_READ_THE_BILL_A_FIRST_TIME_ON_A_REPORT_DATE,
            f"The Votes and Proceedings of {minutes_dates[0]}, a report date of the bill, read it a first time",
        )
    return _ResidueVerdict(
        BillResidueStatus.OPEN,
        BillResidueReason.NO_STORED_SOURCE_PLACES_THE_FIRST_READING_ON_A_REPORT_DATE,
        "No report of the bill holds a first reading, and no linked Act history entry or Votes and Proceedings places one on a report date",
    )


def _get_missing_third_reading_verdict(
    review_bill: _ReviewBill, inputs: _ReviewInputs, residue_inputs: _ResidueInputs
) -> _ResidueVerdict:
    if (
        review_bill.bill_index
        in residue_inputs.hand_kept_bill_index_to_third_reading_date
    ):
        return _ResidueVerdict(
            BillResidueStatus.RESOLVED_BY_STORED_SOURCE,
            BillResidueReason.HAND_KEPT_LIST_NAMES_THE_THIRD_READING_REPORT,
            "The hand-kept passed bills list names a report holding the bill's third reading",
        )
    printed_dates = {
        entry_row.third_reading_date
        for entry_row in _get_linked_law_entry_rows(review_bill, inputs)
    }
    history_dates = [
        report_date
        for report_date in sorted(set(review_bill.report_dates))
        if report_date in printed_dates
    ]
    if history_dates:
        return _ResidueVerdict(
            BillResidueStatus.RESOLVED_BY_STORED_SOURCE,
            BillResidueReason.HISTORY_PRINTS_THE_READING_ON_A_REPORT_DATE,
            f"A linked Act history entry prints a third reading on {history_dates[0]}, a report date of the bill",
        )
    minutes_dates = _get_minutes_third_reading_dates(review_bill, residue_inputs)
    if minutes_dates:
        return _ResidueVerdict(
            BillResidueStatus.RESOLVED_BY_STORED_SOURCE,
            BillResidueReason.MINUTES_READ_THE_BILL_A_THIRD_TIME_ON_A_REPORT_DATE,
            f"The Votes and Proceedings of {minutes_dates[0]}, a report date of the bill, read it a third time",
        )
    return _ResidueVerdict(
        BillResidueStatus.OPEN,
        BillResidueReason.NO_STORED_SOURCE_PLACES_THE_THIRD_READING_ON_A_REPORT_DATE,
        "No report of the bill holds a third reading, and no hand-kept list, linked Act history entry or Votes and Proceedings places one on a report date",
    )


def _get_missing_reading_verdict(
    review_bill: _ReviewBill, inputs: _ReviewInputs, residue_inputs: _ResidueInputs
) -> _ResidueVerdict:
    verdicts: list[_ResidueVerdict] = []
    if _is_first_reading_missing(review_bill):
        verdicts.append(
            _get_missing_first_reading_verdict(review_bill, inputs, residue_inputs)
        )
    if _is_third_reading_missing(review_bill, inputs.context):
        verdicts.append(
            _get_missing_third_reading_verdict(review_bill, inputs, residue_inputs)
        )
    detail = _CLAUSE_SEPARATOR.join(verdict.detail for verdict in verdicts)
    open_verdicts = [
        verdict for verdict in verdicts if verdict.status == BillResidueStatus.OPEN
    ]
    if not open_verdicts:
        return _ResidueVerdict(verdicts[0].status, verdicts[0].reason, detail)
    # NOTE: a ruling settles only what no stored source resolves, so a ruling the sources overtake goes stale
    ruling = _get_miss_ruling(
        BillReviewItemKind.NUMBERED_BILL_WITHOUT_A_READING, review_bill, residue_inputs
    )
    if ruling is not None:
        ruled_verdict = _build_ruled_verdict(ruling)
        return _ResidueVerdict(
            ruled_verdict.status,
            ruled_verdict.reason,
            f"{detail}{_CLAUSE_SEPARATOR}{ruled_verdict.detail}",
        )
    return _ResidueVerdict(open_verdicts[0].status, open_verdicts[0].reason, detail)


def _build_numbered_bill_without_a_reading_rows(
    inputs: _ReviewInputs, residue_inputs: _ResidueInputs
) -> list[BillResidueRow]:
    rows: list[BillResidueRow] = []
    for review_bill in inputs.review_bills:
        bill_number = review_bill.bill_group.bill_number
        if bill_number is None or _is_debate_complete(review_bill, inputs.context):
            continue
        verdict = _get_missing_reading_verdict(review_bill, inputs, residue_inputs)
        rows.append(
            BillResidueRow(
                kind=BillResidueKind.NUMBERED_BILL_WITHOUT_A_READING,
                fact=f"Readings of {_format_bills([review_bill])}",
                status=verdict.status,
                reason=verdict.reason,
                era=get_bill_era(_get_bill_number_year(bill_number)),
                subject=bill_number,
                report_ids=review_bill.bill_group.report_ids,
                detail=f"Bill number {bill_number}, {'passed' if review_bill.bill_group.is_passed else 'not passed'}, read {_LIST_SEPARATOR.join(str(report_date) for report_date in review_bill.report_dates)}; {verdict.detail}",
            )
        )
    return rows


def _get_number_row_after_urgent_ruling(
    series_number: tuple[int, int],
    number_row: BillResidueRow,
    residue_inputs: _ResidueInputs,
) -> BillResidueRow:
    ruling = residue_inputs.series_number_to_urgent_ruling.get(series_number)
    # NOTE: a ruling settles only what no stored source resolves, so a ruling the sources overtake goes stale
    if (
        ruling is None
        or number_row.reason != BillResidueReason.PRINTED_BY_NO_STORED_SOURCE
    ):
        return number_row
    ruled_verdict = _build_ruled_verdict(ruling)
    return number_row.model_copy(
        update={
            "status": ruled_verdict.status,
            "reason": ruled_verdict.reason,
            "detail": f"{number_row.detail}. {ruled_verdict.detail}",
        }
    )


def _build_residue_rows(
    inputs: _ReviewInputs,
    residue_inputs: _ResidueInputs,
    series_checkpoints: list[BillSeriesCheckpoint],
) -> list[BillResidueRow]:
    missing_series_numbers = _get_missing_series_numbers(inputs)
    number_rows = [
        _get_number_row_after_urgent_ruling(series_number, number_row, residue_inputs)
        for series_number, number_row in zip(
            missing_series_numbers, _build_missing_number_rows(inputs), strict=True
        )
    ]
    series_number_to_number_row = dict(
        zip(missing_series_numbers, number_rows, strict=True)
    )
    passed_bill_readings = _get_passed_bill_readings(inputs, residue_inputs)
    return (
        number_rows
        + _build_passed_bill_rows(inputs, residue_inputs, passed_bill_readings)
        + _build_supplement_item_rows(inputs, series_number_to_number_row)
        + _build_split_merge_rows(inputs, residue_inputs)
        + _build_history_item_rows(inputs, residue_inputs)
        + _build_passed_bill_item_rows(
            inputs, residue_inputs, series_number_to_number_row
        )
        + _build_two_act_number_rows(inputs)
        + _build_unplaced_act_rows(inputs, residue_inputs)
        + _build_two_repealed_act_rows(inputs, residue_inputs)
        + _build_budget_item_rows(inputs, residue_inputs)
        + _build_supplementary_provision_motion_rows(inputs, residue_inputs)
        + _build_refusal_rows(inputs, passed_bill_readings.refusal_readings)
        + _build_fragment_bill_rows(inputs, residue_inputs)
        + _build_series_checkpoint_miss_rows(inputs, residue_inputs, series_checkpoints)
        + _build_numbered_bill_without_a_reading_rows(inputs, residue_inputs)
    )


@dataclass(frozen=True)
class _HandKeptThirdReadings:
    bill_index_to_third_reading_date: dict[int, date]
    third_reading_row_id_to_bill_index: dict[int, int]


def _get_hand_kept_third_readings(
    session: Session,
    review_bills: list[_ReviewBill],
    hand_kept_passed_bills: list[HandKeptPassedBill],
) -> _HandKeptThirdReadings:
    cited_report_ids = sorted(
        {
            hand_kept_passed_bill.report_id
            for hand_kept_passed_bill in hand_kept_passed_bills
        }
        | {
            hand_kept_passed_bill.third_reading_report_id
            for hand_kept_passed_bill in hand_kept_passed_bills
            if hand_kept_passed_bill.third_reading_report_id is not None
        }
    )
    reports = CRUDReport(session).get_by_report_ids(cited_report_ids)
    report_id_to_row_id = build_report_id_to_row_id(cited_report_ids, reports)
    report_id_to_sitting_date = {
        report.report_id: report.sitting_date.date() for report in reports
    }
    row_id_to_bill_index = {
        row_id: review_bill.bill_index
        for review_bill in review_bills
        for row_id in review_bill.bill_group.report_ids
    }
    third_reading_bills = [
        hand_kept_passed_bill
        for hand_kept_passed_bill in hand_kept_passed_bills
        if hand_kept_passed_bill.third_reading_report_id is not None
        and report_id_to_row_id[hand_kept_passed_bill.report_id] in row_id_to_bill_index
    ]
    return _HandKeptThirdReadings(
        {
            row_id_to_bill_index[
                report_id_to_row_id[hand_kept_passed_bill.report_id]
            ]: report_id_to_sitting_date[hand_kept_passed_bill.third_reading_report_id]
            for hand_kept_passed_bill in third_reading_bills
            if hand_kept_passed_bill.third_reading_report_id is not None
        },
        {
            report_id_to_row_id[
                hand_kept_passed_bill.third_reading_report_id
            ]: row_id_to_bill_index[
                report_id_to_row_id[hand_kept_passed_bill.report_id]
            ]
            for hand_kept_passed_bill in third_reading_bills
            if hand_kept_passed_bill.third_reading_report_id is not None
        },
    )


def _get_report_printed_titles(report_title_row: ReportTitleRow) -> list[str]:
    return [_CHANGED_TO_TITLE.sub("", report_title_row.title).strip()] + [
        changed_to_match["printed_title"]
        for printed_text in (report_title_row.title, report_title_row.subtitle or "")
        for changed_to_match in _CHANGED_TO_TITLE.finditer(printed_text)
    ]


def _get_bill_index_to_printed_titles(
    inputs: _ReviewInputs, report_title_rows: list[ReportTitleRow]
) -> dict[int, frozenset[str]]:
    report_id_to_title_row = {
        report_title_row.id: report_title_row for report_title_row in report_title_rows
    }
    bill_index_to_history_titles: dict[int, list[str]] = defaultdict(list)
    for entry_row in inputs.act_history_entry_rows:
        if entry_row.bill_id in inputs.stored_bill_id_to_bill_index:
            bill_index_to_history_titles[
                inputs.stored_bill_id_to_bill_index[entry_row.bill_id]
            ].append(entry_row.printed_title)
    return {
        review_bill.bill_index: frozenset(
            [review_bill.bill_group.title]
            + [
                printed_title
                for report_id in review_bill.bill_group.report_ids
                for printed_title in _get_report_printed_titles(
                    report_id_to_title_row[report_id]
                )
            ]
            + bill_index_to_history_titles[review_bill.bill_index]
        )
        for review_bill in inputs.review_bills
    }


def _get_bill_index_to_select_committee_bill_indexes(
    inputs: _ReviewInputs, select_committee_rows: list[SelectCommitteeReportBillRow]
) -> dict[int, frozenset[int]]:
    committee_id_to_bill_indexes: dict[int, set[int]] = defaultdict(set)
    for select_committee_row in select_committee_rows:
        if select_committee_row.bill_id in inputs.stored_bill_id_to_bill_index:
            committee_id_to_bill_indexes[
                select_committee_row.select_committee_report_id
            ].add(inputs.stored_bill_id_to_bill_index[select_committee_row.bill_id])
    bill_index_to_committee_bill_indexes: dict[int, set[int]] = defaultdict(set)
    for bill_indexes in committee_id_to_bill_indexes.values():
        for bill_index in bill_indexes:
            bill_index_to_committee_bill_indexes[bill_index] |= bill_indexes - {
                bill_index
            }
    return {
        bill_index: frozenset(committee_bill_indexes)
        for bill_index, committee_bill_indexes in bill_index_to_committee_bill_indexes.items()
    }


def _get_sitting_date_to_minutes_bill_readings(
    minutes_text_rows: list[MinutesTextRow],
) -> dict[date, list[MinutesBillReading]]:
    sitting_date_to_minutes_bill_readings: dict[date, list[MinutesBillReading]] = (
        defaultdict(list)
    )
    for minutes_text_row in minutes_text_rows:
        sitting_date_to_minutes_bill_readings[minutes_text_row.sitting_date].extend(
            get_minutes_bill_readings(minutes_text_row.extracted_text)
        )
    return dict(sitting_date_to_minutes_bill_readings)


def _get_urgent_ruling_series_number(ruling: BillReviewRuling) -> tuple[int, int]:
    if ruling.series_year is None:
        raise HansardHandKeptEntryError(
            f"The urgent number ruling of {ruling.report_id} names no series year"
        )
    if ruling.ordinal is None:
        raise HansardHandKeptEntryError(
            f"The urgent number ruling of {ruling.report_id} names no ordinal"
        )
    return (ruling.series_year, ruling.ordinal)


def _get_urgent_ruling_report_id(ruling: BillReviewRuling) -> str:
    if ruling.report_id is None:
        raise HansardHandKeptEntryError(
            f"The urgent number ruling of {ruling.ordinal} of the {ruling.series_year} series cites no report of its bill"
        )
    return ruling.report_id


def _get_residue_inputs(
    session: Session,
    inputs: _ReviewInputs,
    hand_kept_passed_bills: list[HandKeptPassedBill],
    bill_review_rulings: list[BillReviewRuling],
    planned_assents: list[PlannedBillAssent],
) -> _ResidueInputs:
    report_id_to_ruling = {
        ruling.report_id: ruling
        for ruling in bill_review_rulings
        if ruling.report_id is not None
    }
    urgent_rulings = [
        ruling
        for ruling in bill_review_rulings
        if ruling.kind == BillReviewItemKind.SUPPLEMENT_NUMBER_OF_AN_URGENT_BILL
    ]
    cited_report_ids = sorted(report_id_to_ruling)
    report_id_to_row_id = build_report_id_to_row_id(
        cited_report_ids, CRUDReport(session).get_by_report_ids(cited_report_ids)
    )
    notice_rows = CRUDReport(
        session
    ).get_markdown_rows_by_report_type_and_markdown_content_not_null(
        ReportType.ATBP.value
    )
    # NOTE: from 10 Sep 2012 a notice prints no text and its sitting's a2b list holds the lines, so a refused a2b line sits on a textless notice
    textless_notice_rows = CRUDReport(
        session
    ).get_markdown_rows_by_report_type_and_markdown_content_null(ReportType.ATBP.value)
    assent_notice_rows = notice_rows + textless_notice_rows
    hand_kept_third_readings = _get_hand_kept_third_readings(
        session, inputs.review_bills, hand_kept_passed_bills
    )
    return _ResidueInputs(
        act_id_to_sso_code={
            act_row.id: act_row.sso_code for act_row in CRUDAct(session).get_rows()
        },
        notice_rows=notice_rows,
        notice_id_to_word_line={
            notice_row.id: _get_word_line(
                _PRINTED_DATE.sub(_SPACE, notice_row.markdown_content or "")
            )
            for notice_row in assent_notice_rows
        },
        notice_id_to_sitting_date={
            notice_row.id: notice_row.sitting_date.date()
            for notice_row in assent_notice_rows
        },
        planned_assents=planned_assents,
        planned_assent_stored_bill_ids=frozenset(
            planned_assent.bill_id for planned_assent in planned_assents
        ),
        hand_kept_bill_index_to_third_reading_date=hand_kept_third_readings.bill_index_to_third_reading_date,
        hand_kept_third_reading_row_id_to_bill_index=hand_kept_third_readings.third_reading_row_id_to_bill_index,
        repealed_act_sso_code_to_title_key={
            entry_row.sso_code: get_bill_title_key(
                get_repealed_act_title(entry_row.printed_title)
            )
            for entry_row in CRUDRepealedActEntry(session).get_rows()
        },
        report_row_id_to_ruling={
            report_id_to_row_id[report_id]: ruling
            for report_id, ruling in report_id_to_ruling.items()
        },
        series_number_to_urgent_ruling={
            _get_urgent_ruling_series_number(ruling): ruling
            for ruling in urgent_rulings
        },
        report_row_id_to_urgent_series_number={
            report_id_to_row_id[_get_urgent_ruling_report_id(ruling)]: (
                _get_urgent_ruling_series_number(ruling)
            )
            for ruling in urgent_rulings
        },
        history_entry_key_to_ruling={
            (ruling.sso_code, ruling.ordinal): ruling
            for ruling in bill_review_rulings
            if ruling.sso_code is not None and ruling.ordinal is not None
        },
        bill_index_to_printed_titles=_get_bill_index_to_printed_titles(
            inputs, CRUDReport(session).get_title_rows()
        ),
        sitting_date_to_minutes_bill_readings=_get_sitting_date_to_minutes_bill_readings(
            CRUDMinutes(session).get_text_rows_by_ids_and_extracted_text_not_null(
                [
                    minutes_date_row.id
                    for minutes_date_row in CRUDMinutes(
                        session
                    ).get_date_rows_by_extracted_text_not_null()
                ]
            )
        ),
        bill_index_to_select_committee_bill_indexes=_get_bill_index_to_select_committee_bill_indexes(
            inputs, CRUDSelectCommitteeReportBill(session).get_rows()
        ),
        latest_egazette_fetch_date=max(
            (
                egazette_supplement_row.fetched_at.date()
                for egazette_supplement_row in inputs.context.egazette_supplement_rows
                if egazette_supplement_row.supplement_kind
                == EgazetteSupplementKind.ACTS
            ),
            default=None,
        ),
    )


def _get_third_reading_miss_settled_by(
    check: _ThirdReadingDateCheck, residue_inputs: _ResidueInputs
) -> Optional[BillResidueReason]:
    if (
        residue_inputs.hand_kept_bill_index_to_third_reading_date.get(
            check.review_bill.bill_index
        )
        == check.third_reading_date
    ):
        return BillResidueReason.HAND_KEPT_THIRD_READING_ON_THE_PRINTED_DATE
    if _get_minutes_third_reading_dates(check.review_bill, residue_inputs):
        return BillResidueReason.MINUTES_READ_THE_BILL_A_THIRD_TIME_ON_A_REPORT_DATE
    return None


def _build_third_reading_date_misses(
    checks: list[_ThirdReadingDateCheck], residue_inputs: _ResidueInputs
) -> list[ThirdReadingDateMiss]:
    return [
        ThirdReadingDateMiss(
            era=check.era,
            bill_number=check.review_bill.bill_group.bill_number,
            bill_title=check.review_bill.bill_group.title,
            report_ids=check.review_bill.bill_group.report_ids,
            printed_law_number=check.printed_law_number,
            third_reading_date=check.third_reading_date,
            report_dates=check.review_bill.report_dates,
            settled_by=_get_third_reading_miss_settled_by(check, residue_inputs),
        )
        for check in checks
        if not check.is_on_report
    ]


def _get_series_review_bills(inputs: _ReviewInputs) -> list[_ReviewBill]:
    return [
        review_bill
        for review_bill in inputs.review_bills
        if get_bill_era(review_bill.report_dates[0].year) == BillEra.YEARS_1955_TO_1960
        and not _is_fragment_bill(review_bill)
    ]


def _is_known_series_bill(review_bill: _ReviewBill) -> bool:
    return (
        review_bill.bill_group.bill_number is not None
        and get_bill_era(_get_bill_number_year(review_bill.bill_group.bill_number))
        == BillEra.YEARS_1955_TO_1960
    )


def _get_series_checkpoints(inputs: _ReviewInputs) -> list[BillSeriesCheckpoint]:
    series_bills = _get_series_review_bills(inputs)
    return get_bill_series_checkpoints(
        [review_bill.report_dates[0] for review_bill in series_bills],
        [
            KnownBillNumber(
                review_bill.report_dates[0],
                _get_bill_number_ordinal(review_bill.bill_group.bill_number),
                review_bill.bill_group.title,
            )
            for review_bill in series_bills
            if review_bill.bill_group.bill_number is not None
            and _is_known_series_bill(review_bill)
        ],
    )


def _validate_can_apply_rulings(
    bill_review_rulings: list[BillReviewRuling], residue_rows: list[BillResidueRow]
) -> None:
    ruled_row_count = sum(
        residue_row.status == BillResidueStatus.RULED
        and residue_row.reason == BillResidueReason.RULING_IN_THE_RULINGS_FILE
        for residue_row in residue_rows
    )
    if ruled_row_count != len(bill_review_rulings):
        raise HansardHandKeptEntryError(
            f"The {len(bill_review_rulings)} rulings in data/bill_review_rulings.json settle {ruled_row_count} review items; each ruling must settle exactly one"
        )
    urgent_ruling_count = sum(
        ruling.kind == BillReviewItemKind.SUPPLEMENT_NUMBER_OF_AN_URGENT_BILL
        for ruling in bill_review_rulings
    )
    placed_bill_row_count = sum(
        residue_row.reason == BillResidueReason.NUMBER_PLACED_BY_RULING
        for residue_row in residue_rows
    )
    if placed_bill_row_count != urgent_ruling_count:
        raise HansardHandKeptEntryError(
            f"The {urgent_ruling_count} urgent number rulings in data/bill_review_rulings.json place {placed_bill_row_count} bills; each ruling must place exactly one"
        )


def get_bill_review_list(
    session: Session,
    bill_title_corrections: list[BillTitleCorrection],
    hand_kept_bills: list[HandKeptBill],
    hand_kept_budget_debates: list[HandKeptBudgetDebate],
    hand_kept_passed_bills: list[HandKeptPassedBill],
    bill_review_rulings: list[BillReviewRuling],
) -> BillReviewList:
    report_id_to_row_id = get_report_id_to_row_id(
        session, bill_title_corrections, hand_kept_bills, []
    )
    resolved_hand_kept_bills = resolve_hand_kept_bills(
        hand_kept_bills, report_id_to_row_id
    )
    context = get_bill_grouping_context(
        session,
        resolve_bill_title_corrections(bill_title_corrections, report_id_to_row_id),
        resolved_hand_kept_bills,
        hand_kept_budget_debates,
    )
    review_bills = _build_review_bills(context)
    report_ids_to_bill_index = {
        frozenset(review_bill.bill_group.report_ids): review_bill.bill_index
        for review_bill in review_bills
    }
    stored_bill_id_to_report_ids: dict[int, set[int]] = defaultdict(set)
    stored_budget_report_ids: set[int] = set()
    for bill_report_row in CRUDBillReport(session).get_rows():
        if bill_report_row.role == BillReportRole.BUDGET_DEBATE:
            stored_budget_report_ids.add(bill_report_row.report_id)
            continue
        stored_bill_id_to_report_ids[bill_report_row.bill_id].add(
            bill_report_row.report_id
        )
    stored_bill_id_to_bill_index = {
        stored_bill_id: report_ids_to_bill_index[frozenset(report_ids)]
        for stored_bill_id, report_ids in stored_bill_id_to_report_ids.items()
        if frozenset(report_ids) in report_ids_to_bill_index
    }
    logger.info(
        f"Stored bills: {len(stored_bill_id_to_report_ids):,}, {len(stored_bill_id_to_report_ids) - len(stored_bill_id_to_bill_index):,} not in the grouping"
    )
    context = get_fixed_bill_grouping_context(
        session, context, hand_kept_passed_bills, stored_bill_id_to_bill_index
    )
    review_bills = _build_review_bills(context)
    acts_supplement_entry_rows = CRUDActsSupplementEntry(session).get_rows()
    bill_assent_plan = get_bill_assent_plan(session)
    repealed_act_entry_rows = CRUDRepealedActEntry(session).get_rows()
    inputs = _ReviewInputs(
        review_bills,
        context,
        build_bill_lookups_from_context(context),
        CRUDBillsSupplementEntry(session).get_rows(),
        acts_supplement_entry_rows,
        [
            build_acts_supplement_act_number_candidate(
                entry_row.printed_title,
                entry_row.act_number,
                entry_row.publication_date,
            )
            for entry_row in acts_supplement_entry_rows
        ],
        [
            build_repealed_acts_listing_candidate(
                entry_row.printed_title,
                entry_row.sso_code,
                entry_row.enactment_year,
                entry_row.repeal_date,
                entry_row.link,
            )
            for entry_row in repealed_act_entry_rows
            if entry_row.enactment_year is not None
        ],
        CRUDActHistoryEntry(session).get_rows(),
        CRUDBill(session).get_rows(),
        stored_bill_id_to_bill_index,
        frozenset(stored_budget_report_ids),
        resolved_hand_kept_bills,
        frozenset(
            bill_assent_row.bill_id
            for bill_assent_row in CRUDBillAssent(session).get_rows()
        ),
        bill_assent_plan.refusals,
        CRUDReport(
            session
        ).get_sitting_date_title_rows_by_report_types_not_in_and_title_regex(
            (ReportType.BUDGET,), _SUPPLEMENTARY_PROVISION_TITLE_PATTERN
        ),
    )
    residue_inputs = _get_residue_inputs(
        session,
        inputs,
        hand_kept_passed_bills,
        bill_review_rulings,
        bill_assent_plan.assents,
    )
    series_checkpoints = _get_series_checkpoints(inputs)
    residue_rows = _build_residue_rows(inputs, residue_inputs, series_checkpoints)
    _validate_can_apply_rulings(bill_review_rulings, residue_rows)
    third_reading_date_checks = _get_third_reading_date_checks(inputs)
    third_reading_date_misses = _build_third_reading_date_misses(
        third_reading_date_checks, residue_inputs
    )
    return BillReviewList(
        items=_build_items(inputs),
        done_tests=_build_done_tests(
            inputs, third_reading_date_checks, third_reading_date_misses, residue_rows
        ),
        third_reading_date_misses=third_reading_date_misses,
        series_checkpoints=series_checkpoints,
        residue_rows=residue_rows,
    )


def _format_share(count: int, total: int) -> str:
    if total == 0:
        return f"{count:,} of 0"
    return f"{count:,} of {total:,} ({count / total:.1%})"


def _get_era_label(era: BillEra) -> str:
    if era == BillEra.YEARS_1955_TO_1960:
        return "1955 to 1960"
    if era == BillEra.YEARS_1961_TO_2005:
        return "1961 to 2005"
    return "2006 on"


def _get_series_label(series: BillNumberSeries) -> str:
    if series == BillNumberSeries.APRIL_1955_TO_MARCH_1959:
        return "April 1955 to March 1959"
    return "July 1959 to December 1960"


def _describe_series_numbers(checkpoint: BillSeriesCheckpoint) -> str:
    if checkpoint.series == BillNumberSeries.JULY_1959_TO_DECEMBER_1960:
        return f"{_LAST_ORDINAL_BEFORE_THE_LISTING:,} numbers, the Bills Supplement listing opening at {_LAST_ORDINAL_BEFORE_THE_LISTING + 1:,}"
    return f"numbers known up to {checkpoint.top_known_number:,}"


def _describe_series_checkpoint(checkpoint: BillSeriesCheckpoint) -> str:
    return f"{_get_series_label(checkpoint.series)}, {checkpoint.bill_count:,} bills against {_describe_series_numbers(checkpoint)}, {len(checkpoint.misses):,} of {checkpoint.known_number_count:,} known numbers miss the checkpoint"


def _describe_series_checkpoint_miss(miss: BillSeriesCheckpointMiss) -> str:
    printed = (
        f"{miss.title} (number {miss.ordinal}, first read {miss.first_sitting_date})"
    )
    if miss.kind == BillSeriesCheckpointMissKind.MORE_BILLS_THAN_NUMBERS:
        return f"more bills than the number, {printed}, {miss.bill_count:,} bills first read before it against at most {miss.ordinal - 1:,}"
    return f"fewer bills than the number, {printed}, {miss.bill_count:,} bills first read on or before it against at least {miss.ordinal:,}"


def _get_series_checkpoint_miss_lines(
    series_checkpoints: list[BillSeriesCheckpoint],
) -> list[str]:
    return [
        f"Test 1 series checkpoint missed, {_get_series_label(checkpoint.series)}: {_describe_series_checkpoint_miss(miss)}"
        for checkpoint in series_checkpoints
        for miss in checkpoint.misses
    ]


def get_summary_lines(review_list: BillReviewList) -> list[str]:
    lines = [
        f"Review items: {len(review_list.items):,}",
        "Review items by kind: "
        + format_row_counts(Counter(item.kind.value for item in review_list.items)),
    ]
    for done_tests in review_list.done_tests:
        era_label = _get_era_label(done_tests.era)
        if done_tests.era == BillEra.YEARS_1955_TO_1960:
            fragment_bill_count = done_tests.hansard_bill_count - sum(
                checkpoint.bill_count for checkpoint in review_list.series_checkpoints
            )
            lines.append(
                f"{era_label}, test 1 bill completeness: "
                + _CLAUSE_SEPARATOR.join(
                    _describe_series_checkpoint(checkpoint)
                    for checkpoint in review_list.series_checkpoints
                )
                + f"; {done_tests.hansard_bill_count:,} bills from Hansard; fragment bills left out of the checkpoint: {fragment_bill_count:,}"
            )
        else:
            lines.append(
                f"{era_label}, test 1 bill completeness: {_format_share(done_tests.numbered_bill_count + done_tests.ruled_bill_number_count, done_tests.supplement_bill_number_count)} Supplement numbers held, {done_tests.ruled_bill_number_count:,} of them by ruling; {done_tests.hansard_bill_count:,} bills from Hansard"
            )
        lines.append(
            f"{era_label}, test 2 debate completeness: {_format_share(done_tests.debate_complete_bill_count, done_tests.numbered_bill_count)} numbered bills hold their first reading and, when passed, their third"
        )
        lines.append(
            f"{era_label}, test 2 printed third reading: {_format_share(done_tests.third_reading_date_on_report_count, done_tests.third_reading_date_count)} bill and date pairs, where a linked history entry prints a third-reading date, sit on a report in the bill's group; a stored source settles {done_tests.third_reading_date_settled_count:,} of the {done_tests.third_reading_date_count - done_tests.third_reading_date_on_report_count:,} that miss"
        )
        lines.append(
            f"{era_label}, test 3 outcome resolved: {_format_share(done_tests.outcome_resolved_bill_count, done_tests.passed_bill_count)} passed bills link to an Act, an Act number, an assent notice or a repealed Act's page or carry a class; {_format_share(done_tests.unclassed_outcome_resolved_bill_count, done_tests.unclassed_passed_bill_count)} passed bills of no class link to an Act, an Act number, an assent notice or a repealed Act's page; {done_tests.repealed_act_linked_bill_count:,} passed bills link to a repealed Act's page, {done_tests.repealed_act_only_resolved_bill_count:,} of them resolved by that link alone"
        )
        lines.append(
            f"{era_label}, test 4 residue facts: {done_tests.open_fact_count:,} open, {done_tests.awaiting_gazette_fact_count:,} of them awaiting the Gazette; {done_tests.resolved_fact_count:,} resolved by a stored source and {done_tests.ruled_fact_count:,} ruled, apart; from {done_tests.residue_row_count:,} residue rows, where rows that restate one fact count once"
        )
        lines.append(
            f"{era_label}, budget debates attached: {_format_share(done_tests.budget_report_linked_count, done_tests.budget_report_count)} budget reports attach to a Supply Bill"
        )
    lines.append(
        f"Residue rows: {len(review_list.residue_rows):,}, "
        + format_row_counts(
            Counter(
                residue_row.status.value for residue_row in review_list.residue_rows
            )
        )
    )
    lines.extend(
        f"Residue {kind.value} {status.value}: "
        + format_row_counts(
            Counter(
                residue_row.reason.value
                for residue_row in review_list.residue_rows
                if residue_row.kind == kind and residue_row.status == status
            )
        )
        for kind in BillResidueKind
        for status in BillResidueStatus
        if any(
            residue_row.kind == kind and residue_row.status == status
            for residue_row in review_list.residue_rows
        )
    )
    lines.extend(_get_series_checkpoint_miss_lines(review_list.series_checkpoints))
    lines.extend(
        f"Test 2 printed third reading missed, {_get_era_label(miss.era)}: {miss.bill_title} (bill number {miss.bill_number}, reports {miss.report_ids}), {miss.printed_law_number} prints {miss.third_reading_date}, the group's reports fall on {[str(report_date) for report_date in miss.report_dates]}"
        for miss in review_list.third_reading_date_misses
        if miss.settled_by is None
    )
    lines.extend(
        f"Test 2 printed third reading missed and settled by {miss.settled_by.value}, {_get_era_label(miss.era)}: {miss.bill_title} (bill number {miss.bill_number}), {miss.printed_law_number} prints {miss.third_reading_date}"
        for miss in review_list.third_reading_date_misses
        if miss.settled_by is not None
    )
    return lines


def list_bill_review_items(review_path: Path, summary_path: Path) -> None:
    read_only_engine = build_repeatable_read_engine(settings.database_url)
    with Session(read_only_engine) as session:
        review_list = get_bill_review_list(
            session,
            get_bill_title_corrections(),
            get_hand_kept_bills(),
            get_hand_kept_budget_debates(),
            get_hand_kept_passed_bills(),
            get_bill_review_rulings(),
        )
    lines = get_summary_lines(review_list)
    for line in lines:
        logger.info(line)
    review_path.write_text(review_list.model_dump_json(indent=1))
    summary_path.write_text(_LINE_SEPARATOR.join(lines) + _LINE_SEPARATOR)
    logger.info(f"Wrote {review_path} and {summary_path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="List the bill links no rule settles, and the counts of objective 7's done tests 1 to 4 by era, read only"
    )
    parser.add_argument(
        "--review-file",
        type=Path,
        required=True,
        help="where to write the review items as JSON",
    )
    parser.add_argument(
        "--summary-file",
        type=Path,
        required=True,
        help="where to write the summary lines, such as docs/figures/2026-11-08-bill-review.txt",
    )
    arguments = parser.parse_args()
    list_bill_review_items(arguments.review_file, arguments.summary_file)
