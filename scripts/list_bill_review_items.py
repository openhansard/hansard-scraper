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
from crud.repealed_act_entry import CRUDRepealedActEntry
from crud.report import CRUDReport
from database.init import build_repeatable_read_engine
from enums import (
    ActHistoryEntryKind,
    BillClass,
    BillEra,
    BillNumberSource,
    BillReportRole,
    BillResidueKind,
    BillResidueReason,
    BillResidueStatus,
    BillReviewItemKind,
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
    ThirdReadingDateMiss,
)
from schemas.bill_review_ruling import BillReviewRuling
from schemas.bill_title_correction import BillTitleCorrection
from schemas.hand_kept_bill import HandKeptBill
from schemas.hand_kept_passed_bill import HandKeptPassedBill
from services.act_link import BillLookups, get_bill_number_link_index
from services.bill import (
    ActNumberCandidate,
    BillGroup,
    BillNumberCandidate,
    RepealedActCandidate,
    SplitMerge,
    build_acts_supplement_act_number_candidate,
    build_listing_bill_number_candidate,
    build_repealed_acts_listing_candidate,
    get_act_number_candidates_in_window,
    get_bill_number_of_printed_bill_number,
    get_repealed_act_candidates_of_bill,
    get_repealed_act_title,
    is_publication_date_misprinted,
)
from services.hand_kept_report import (
    ResolvedHandKeptBill,
    build_report_id_to_row_id,
    resolve_bill_title_corrections,
    resolve_hand_kept_bills,
)
from settings import settings
from utils.data_files import (
    get_bill_review_rulings,
    get_bill_title_corrections,
    get_hand_kept_bills,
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
_FIRST_COMPLETE_SUPPLEMENT_YEAR = 1966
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
_DATE_FIELD_COUNT = 3
_CLAUSE_SEPARATOR = "; "
_LIST_SEPARATOR = ", "
_LINE_SEPARATOR = "\n"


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


def _is_title_match(review_bill: _ReviewBill, title_key: str) -> bool:
    if get_loose_title_key(review_bill.bill_group.title_key) == get_loose_title_key(
        title_key
    ):
        return True
    return (
        SequenceMatcher(None, review_bill.bill_group.title_key, title_key).ratio()
        >= _MIN_TITLE_SIMILARITY
    )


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


def _build_assent_refusal_items(inputs: _ReviewInputs) -> list[BillReviewItem]:
    return [
        BillReviewItem(
            kind=BillReviewItemKind.ASSENT_LINE_REFUSED,
            era=get_bill_era(refusal.assent_date.year),
            bill_number=None,
            printed_title=refusal.printed_title,
            bill_title=None,
            report_ids=[refusal.report_id],
            detail=f"Refused {refusal.reason.value}, assented {refusal.assent_date}; bills taking the line: {refusal.bill_ids}; bills of its title key stored as not passed: {refusal.not_passed_bill_ids}",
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
        + _build_assent_refusal_items(inputs)
    )


def _is_debate_complete(review_bill: _ReviewBill, context: BillGroupingContext) -> bool:
    if not review_bill.first_reading_dates:
        return False
    if not review_bill.bill_group.is_passed:
        return True
    return any(
        report_id in context.third_reading_report_ids
        for report_id in review_bill.bill_group.report_ids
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


def _build_third_reading_date_misses(
    checks: list[_ThirdReadingDateCheck],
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
        )
        for check in checks
        if not check.is_on_report
    ]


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


def _build_done_tests(
    inputs: _ReviewInputs,
    items: list[BillReviewItem],
    third_reading_date_checks: list[_ThirdReadingDateCheck],
    residue_rows: list[BillResidueRow],
) -> list[BillEraDoneTests]:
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
                review_item_count=sum(item.era == era for item in items)
                - sum(
                    residue_row.era == era
                    and residue_row.status == BillResidueStatus.RULED
                    for residue_row in residue_rows
                ),
                ruled_review_item_count=sum(
                    residue_row.era == era
                    and residue_row.status == BillResidueStatus.RULED
                    for residue_row in residue_rows
                ),
            )
        )
    return done_tests


@dataclass(frozen=True)
class _ResidueInputs:
    act_id_to_sso_code: dict[int, str]
    notice_dates: list[date]
    planned_assent_stored_bill_ids: frozenset[int]
    hand_kept_bill_index_to_third_reading_date: dict[int, date]
    repealed_act_sso_code_to_title_key: dict[str, str]
    budget_report_id_to_ruling: dict[int, BillReviewRuling]
    history_entry_key_to_ruling: dict[tuple[str, int], BillReviewRuling]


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


def _get_unnumbered_bills_of_titles_in_year(
    inputs: _ReviewInputs, title_keys: set[str], year: int, is_exact: bool
) -> list[_ReviewBill]:
    return [
        review_bill
        for review_bill in inputs.review_bills
        if review_bill.bill_group.bill_number is None
        and review_bill.bill_group.first_sitting_date.year == year
        and any(
            _is_exact_title(review_bill, title_key)
            if is_exact
            else _is_title_match(review_bill, title_key)
            for title_key in title_keys
        )
    ]


def _build_listed_number_row(
    bill_number: str, printed_titles: list[str], inputs: _ReviewInputs, era: BillEra
) -> BillResidueRow:
    title_keys = {get_bill_title_key(printed_title) for printed_title in printed_titles}
    year = _get_bill_number_year(bill_number)
    exact_bills = _get_unnumbered_bills_of_titles_in_year(
        inputs, title_keys, year, is_exact=True
    )
    printed = f"Printed as {_LIST_SEPARATOR.join(sorted(set(printed_titles)))}"
    if len(exact_bills) > 1:
        return BillResidueRow(
            kind=BillResidueKind.SUPPLEMENT_NUMBER_WITHOUT_BILL,
            status=BillResidueStatus.OPEN,
            reason=BillResidueReason.LISTING_TITLE_HAS_SEVERAL_UNNUMBERED_BILLS_IN_THE_YEAR,
            era=era,
            subject=bill_number,
            report_ids=[],
            detail=f"{printed}; unnumbered bills of the title first read in {year}: {_format_bills(exact_bills)}",
        )
    if exact_bills:
        return BillResidueRow(
            kind=BillResidueKind.SUPPLEMENT_NUMBER_WITHOUT_BILL,
            status=BillResidueStatus.OPEN,
            reason=BillResidueReason.LISTING_TITLE_HAS_ONE_UNNUMBERED_BILL_IN_THE_YEAR,
            era=era,
            subject=bill_number,
            report_ids=exact_bills[0].bill_group.report_ids,
            detail=f"{printed}; the one unnumbered bill of the title first read in {year} is {_format_bills(exact_bills)}, and another unplaced entry of {year} shares the title",
        )
    loose_bills = _get_unnumbered_bills_of_titles_in_year(
        inputs, title_keys, year, is_exact=False
    )
    if loose_bills:
        return BillResidueRow(
            kind=BillResidueKind.SUPPLEMENT_NUMBER_WITHOUT_BILL,
            status=BillResidueStatus.OPEN,
            reason=BillResidueReason.LISTING_TITLE_MATCHES_A_BILL_ONLY_LOOSELY,
            era=era,
            subject=bill_number,
            report_ids=loose_bills[0].bill_group.report_ids,
            detail=f"{printed}; unnumbered bills of a loose or similar title first read in {year}: {_format_bills(loose_bills)}",
        )
    return BillResidueRow(
        kind=BillResidueKind.SUPPLEMENT_NUMBER_WITHOUT_BILL,
        status=BillResidueStatus.OPEN,
        reason=BillResidueReason.LISTING_TITLE_MATCHES_NO_UNNUMBERED_BILL,
        era=era,
        subject=bill_number,
        report_ids=[],
        detail=f"{printed}; no unnumbered bill of this or a loose title was first read in {year}",
    )


def _build_missing_number_row(
    series_number: tuple[int, int],
    inputs: _ReviewInputs,
    series_number_to_listed_titles: dict[tuple[int, int], list[str]],
    series_number_to_listed_bill_number: dict[tuple[int, int], str],
    series_number_to_history_entry_rows: dict[
        tuple[int, int], list[ActHistoryEntryRow]
    ],
) -> BillResidueRow:
    series_year, ordinal = series_number
    era = get_bill_era(series_year)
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
            inputs,
            era,
        )
    if history_entry_rows:
        return BillResidueRow(
            kind=BillResidueKind.SUPPLEMENT_NUMBER_WITHOUT_BILL,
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
    return BillResidueRow(
        kind=BillResidueKind.SUPPLEMENT_NUMBER_WITHOUT_BILL,
        status=BillResidueStatus.OPEN,
        reason=BillResidueReason.PRINTED_BY_NO_STORED_SOURCE,
        era=era,
        subject=f"{ordinal} of the {series_year} series",
        report_ids=[],
        detail="No Bills Supplement listing entry, eGazette Bills Supplement or Act history entry prints this number; the series runs past it",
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
    return [
        _build_missing_number_row(
            series_number,
            inputs,
            series_number_to_listed_titles,
            series_number_to_listed_bill_number,
            series_number_to_history_entry_rows,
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
    notice_dates = [
        notice_date
        for notice_date in residue_inputs.notice_dates
        if 0
        <= (notice_date - last_reading_date).days
        <= _MAX_DAYS_FROM_THIRD_READING_TO_ASSENT
    ]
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


def _get_passed_bill_verdict(
    review_bill: _ReviewBill,
    inputs: _ReviewInputs,
    residue_inputs: _ResidueInputs,
    stored_bill_ids: list[int],
    unplaced_act_numbers: frozenset[str],
    latest_stored_act_date: Optional[date],
) -> _ResidueVerdict:
    last_reading_date = review_bill.report_dates[-1]
    if any(
        stored_bill_id in residue_inputs.planned_assent_stored_bill_ids
        for stored_bill_id in stored_bill_ids
    ):
        return _ResidueVerdict(
            BillResidueStatus.RESOLVED_BY_STORED_SOURCE,
            BillResidueReason.ASSENT_PLANNED_FROM_A_NOTICE,
            "an assent notice names it under the assent rule; the assent is planned, not stored",
        )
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
    refusals = [
        refusal
        for refusal in inputs.assent_refusals
        if any(
            stored_bill_id in refusal.bill_ids
            or stored_bill_id in refusal.not_passed_bill_ids
            for stored_bill_id in stored_bill_ids
        )
    ]
    if refusals:
        return _ResidueVerdict(
            BillResidueStatus.OPEN,
            BillResidueReason.ASSENT_LINE_REFUSED_FOR_THE_BILL,
            _CLAUSE_SEPARATOR.join(
                f"the assent line {refusal.printed_title} of {refusal.assent_date} names it and is refused {refusal.reason.value}"
                for refusal in refusals
            ),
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
        BillResidueReason.STORED_SOURCES_COVER_ITS_DATE_AND_OMIT_IT,
        f"{_CLAUSE_SEPARATOR.join(covering_sources)} cover its date and none names it; no history entry, listing or repealed Act names it",
    )


def _build_passed_bill_row(
    review_bill: _ReviewBill, verdict: _ResidueVerdict
) -> BillResidueRow:
    return BillResidueRow(
        kind=BillResidueKind.PASSED_BILL_WITHOUT_OUTCOME,
        status=verdict.status,
        reason=verdict.reason,
        era=get_bill_era(review_bill.report_dates[0].year),
        subject=review_bill.bill_group.title,
        report_ids=review_bill.bill_group.report_ids,
        detail=f"Last read {review_bill.report_dates[-1]}, bill number {review_bill.bill_group.bill_number}; {verdict.detail}",
    )


def _build_passed_bill_rows(
    inputs: _ReviewInputs, residue_inputs: _ResidueInputs
) -> list[BillResidueRow]:
    resolved_bill_indexes = _get_linked_bill_indexes(
        inputs
    ) | _get_repealed_act_bill_indexes(inputs)
    bill_index_to_stored_bill_ids: dict[int, list[int]] = defaultdict(list)
    for stored_bill_id, bill_index in inputs.stored_bill_id_to_bill_index.items():
        bill_index_to_stored_bill_ids[bill_index].append(stored_bill_id)
    unplaced_act_numbers = frozenset(
        entry_row.act_number for entry_row in _get_unplaced_act_entry_rows(inputs)
    )
    latest_stored_act_date = _get_latest_stored_act_date(inputs)
    return [
        _build_passed_bill_row(
            review_bill,
            _get_passed_bill_verdict(
                review_bill,
                inputs,
                residue_inputs,
                bill_index_to_stored_bill_ids[review_bill.bill_index],
                unplaced_act_numbers,
                latest_stored_act_date,
            ),
        )
        for review_bill in inputs.review_bills
        if review_bill.bill_group.is_passed
        and review_bill.bill_group.bill_class is None
        and review_bill.bill_index not in resolved_bill_indexes
    ]


def _build_item_row(item: BillReviewItem, verdict: _ResidueVerdict) -> BillResidueRow:
    return BillResidueRow(
        kind=BillResidueKind.REVIEW_ITEM,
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
    item: BillReviewItem, held_series_numbers: frozenset[tuple[int, int]]
) -> _ResidueVerdict:
    if _get_series_number(item.bill_number or "") in held_series_numbers:
        return _ResidueVerdict(
            BillResidueStatus.RESOLVED_BY_STORED_SOURCE,
            BillResidueReason.NUMBER_HELD_BY_A_BILL,
            f"A bill holds {item.bill_number} by another rule",
        )
    return _ResidueVerdict(
        BillResidueStatus.OPEN,
        BillResidueReason.NUMBER_HAS_NO_BILL,
        f"No bill holds {item.bill_number}; its Supplement number row gives the reason",
    )


def _build_supplement_item_rows(inputs: _ReviewInputs) -> list[BillResidueRow]:
    numbered_bills = {
        review_bill.bill_group.bill_number: review_bill
        for review_bill in inputs.review_bills
        if review_bill.bill_group.bill_number is not None
    }
    held_series_numbers = _get_held_series_numbers(inputs)
    return [
        _build_item_row(item, _get_supplement_item_verdict(item, held_series_numbers))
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


def _get_split_merge_verdict(
    split_merge: SplitMerge,
    review_bill: _ReviewBill,
    inputs: _ReviewInputs,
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
    if _is_merge_confirmed_by_history(
        frozenset(
            inputs.context.report_id_to_sitting_date[report_id]
            for report_id in split_merge.head_report_ids
        ),
        frozenset(
            inputs.context.report_id_to_sitting_date[report_id]
            for report_id in split_merge.tail_report_ids
        ),
        entry_rows,
    ):
        return _ResidueVerdict(
            BillResidueStatus.RESOLVED_BY_STORED_SOURCE,
            BillResidueReason.HISTORY_DATES_FALL_ON_BOTH_PARTS_OF_THE_MERGE,
            "A linked Act history entry prints reading dates on both the head and the tail reports",
        )
    return _ResidueVerdict(
        BillResidueStatus.OPEN,
        BillResidueReason.MERGE_CONFIRMED_BY_NO_STORED_SOURCE,
        "No hand-kept bill holds the group and no linked Act history entry prints reading dates on both parts",
    )


def _build_split_merge_rows(inputs: _ReviewInputs) -> list[BillResidueRow]:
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
                bill_index_to_entry_rows[
                    report_id_to_review_bill[split_merge.head_report_ids[0]].bill_index
                ],
            ),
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
    if (
        title_bill_index is not None
        and residue_inputs.hand_kept_bill_index_to_third_reading_date.get(
            title_bill_index
        )
        == entry_row.third_reading_date
    ):
        return _ResidueVerdict(
            BillResidueStatus.RESOLVED_BY_STORED_SOURCE,
            BillResidueReason.HAND_KEPT_THIRD_READING_ON_THE_PRINTED_DATE,
            "The hand-kept passed bills list puts the bill's third reading in another report dated the printed day",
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
        "The printed date is no report date of the bill, and no hand-kept third reading falls on it",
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
            item, _get_history_item_verdict(item, entry_row, inputs, residue_inputs)
        )
        for entry_row in inputs.act_history_entry_rows
        for item in _build_history_entry_items(entry_row, inputs)
    ]


def _build_passed_bill_item_rows(inputs: _ReviewInputs) -> list[BillResidueRow]:
    missing_number_years = {
        series_year for series_year, _ in _get_missing_series_numbers(inputs)
    }
    return [
        _build_item_row(
            item,
            _ResidueVerdict(
                BillResidueStatus.OPEN,
                BillResidueReason.UNNUMBERED_IN_A_YEAR_WITH_A_MISSING_NUMBER,
                f"{review_bill.report_dates[0].year} has a Supplement number with no bill",
            )
            if review_bill.report_dates[0].year in missing_number_years
            else _ResidueVerdict(
                BillResidueStatus.OPEN,
                BillResidueReason.NO_MISSING_NUMBER_IN_ITS_YEAR,
                f"Every Supplement number of {review_bill.report_dates[0].year} has a bill",
            ),
        )
        for review_bill, item in zip(
            [
                review_bill
                for review_bill in inputs.review_bills
                if _is_passed_without_supplement_entry(review_bill)
            ],
            _build_passed_bill_items(inputs),
            strict=True,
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
        _build_item_row(item, _get_two_act_number_verdict(review_bill, inputs))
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


def _get_unplaced_act_verdict(
    entry_row: ActsSupplementEntryRow,
    inputs: _ReviewInputs,
    unplaced_act_entry_rows: list[ActsSupplementEntryRow],
) -> _ResidueVerdict:
    title_key = get_bill_title_key(entry_row.printed_title)
    year = _get_bill_number_year(entry_row.act_number)
    same_year_bills = [
        review_bill
        for review_bill in inputs.review_bills
        if review_bill.bill_group.is_passed
        and review_bill.report_dates[-1].year == year
        and _is_exact_title(review_bill, title_key)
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
            f"The one passed bill of the title last read in {year} is {_format_bills(same_year_bills)}, and no other unplaced Act of {year} has the title",
        )
    if same_year_bills:
        return _ResidueVerdict(
            BillResidueStatus.OPEN,
            BillResidueReason.SEVERAL_PASSED_BILLS_OR_ACTS_OF_THE_TITLE_IN_THE_ACT_YEAR,
            f"{len(same_year_bills)} passed bills of the title last read in {year} and {rival_act_count} unplaced Acts of the title in {year}",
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


def _build_unplaced_act_rows(inputs: _ReviewInputs) -> list[BillResidueRow]:
    unplaced_act_entry_rows = _get_unplaced_act_entry_rows(inputs)
    return [
        _build_item_row(
            _build_unplaced_act_number_item(entry_row, inputs),
            _get_unplaced_act_verdict(entry_row, inputs, unplaced_act_entry_rows),
        )
        for entry_row in unplaced_act_entry_rows
    ]


def _get_two_repealed_act_verdict(
    review_bill: _ReviewBill, inputs: _ReviewInputs, residue_inputs: _ResidueInputs
) -> _ResidueVerdict:
    exact_sso_codes = sorted(
        {
            candidate.sso_code
            for candidate in _get_repealed_act_candidates(review_bill, inputs)
            if _is_exact_title(
                review_bill,
                residue_inputs.repealed_act_sso_code_to_title_key[candidate.sso_code],
            )
        }
    )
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
            item, _get_two_repealed_act_verdict(review_bill, inputs, residue_inputs)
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


def _get_budget_item_verdict(
    item: BillReviewItem, residue_inputs: _ResidueInputs
) -> _ResidueVerdict:
    ruling = residue_inputs.budget_report_id_to_ruling.get(item.report_ids[0])
    if ruling is not None and ruling.kind == item.kind:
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


def _build_budget_item_rows(
    inputs: _ReviewInputs, residue_inputs: _ResidueInputs
) -> list[BillResidueRow]:
    return [
        _build_item_row(item, _get_budget_item_verdict(item, residue_inputs))
        for item in _build_budget_report_items(inputs)
    ]


def _get_refusal_verdict(
    refusal: RefusedBillAssent,
    inputs: _ReviewInputs,
    resolved_bill_indexes: frozenset[int],
) -> _ResidueVerdict:
    title_key = get_loose_title_key(get_bill_title_key(refusal.printed_title))
    near_passed_bills = [
        review_bill
        for review_bill in inputs.review_bills
        if review_bill.bill_group.is_passed
        and get_loose_title_key(review_bill.bill_group.title_key) == title_key
        and 0
        <= (refusal.assent_date - review_bill.report_dates[-1]).days
        <= _MAX_DAYS_FROM_THIRD_READING_TO_ASSENT
    ]
    if len(near_passed_bills) == 1 and (
        near_passed_bills[0].bill_index in resolved_bill_indexes
        or near_passed_bills[0].bill_group.bill_class is not None
    ):
        return _ResidueVerdict(
            BillResidueStatus.RESOLVED_BY_STORED_SOURCE,
            BillResidueReason.REFUSED_LINE_BILL_HAS_AN_OUTCOME,
            f"The one passed bill of a loose title read within {_MAX_DAYS_FROM_THIRD_READING_TO_ASSENT} days before the assent, {_format_bills(near_passed_bills)}, already has an outcome",
        )
    return _ResidueVerdict(
        BillResidueStatus.OPEN,
        BillResidueReason.REFUSED_LINE_NAMES_NO_BILL_WITH_AN_OUTCOME,
        f"{len(near_passed_bills)} passed bills of a loose title read within {_MAX_DAYS_FROM_THIRD_READING_TO_ASSENT} days before the assent, and not one bill with an outcome",
    )


def _build_refusal_rows(inputs: _ReviewInputs) -> list[BillResidueRow]:
    resolved_bill_indexes = _get_linked_bill_indexes(
        inputs
    ) | _get_repealed_act_bill_indexes(inputs)
    return [
        _build_item_row(
            item, _get_refusal_verdict(refusal, inputs, resolved_bill_indexes)
        )
        for refusal, item in zip(
            inputs.assent_refusals, _build_assent_refusal_items(inputs), strict=True
        )
    ]


def _build_residue_rows(
    inputs: _ReviewInputs, residue_inputs: _ResidueInputs
) -> list[BillResidueRow]:
    return (
        _build_missing_number_rows(inputs)
        + _build_passed_bill_rows(inputs, residue_inputs)
        + _build_supplement_item_rows(inputs)
        + _build_split_merge_rows(inputs)
        + _build_history_item_rows(inputs, residue_inputs)
        + _build_passed_bill_item_rows(inputs)
        + _build_two_act_number_rows(inputs)
        + _build_unplaced_act_rows(inputs)
        + _build_two_repealed_act_rows(inputs, residue_inputs)
        + _build_budget_item_rows(inputs, residue_inputs)
        + _build_refusal_rows(inputs)
    )


def _get_hand_kept_bill_index_to_third_reading_date(
    session: Session,
    review_bills: list[_ReviewBill],
    hand_kept_passed_bills: list[HandKeptPassedBill],
) -> dict[int, date]:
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
    return {
        row_id_to_bill_index[
            report_id_to_row_id[hand_kept_passed_bill.report_id]
        ]: report_id_to_sitting_date[hand_kept_passed_bill.third_reading_report_id]
        for hand_kept_passed_bill in hand_kept_passed_bills
        if hand_kept_passed_bill.third_reading_report_id is not None
        and report_id_to_row_id[hand_kept_passed_bill.report_id] in row_id_to_bill_index
    }


def _get_residue_inputs(
    session: Session,
    inputs: _ReviewInputs,
    hand_kept_passed_bills: list[HandKeptPassedBill],
    bill_review_rulings: list[BillReviewRuling],
    planned_assents: list[PlannedBillAssent],
) -> _ResidueInputs:
    report_id_to_budget_ruling = {
        ruling.report_id: ruling
        for ruling in bill_review_rulings
        if ruling.report_id is not None
    }
    cited_report_ids = sorted(report_id_to_budget_ruling)
    report_id_to_row_id = build_report_id_to_row_id(
        cited_report_ids, CRUDReport(session).get_by_report_ids(cited_report_ids)
    )
    return _ResidueInputs(
        {act_row.id: act_row.sso_code for act_row in CRUDAct(session).get_rows()},
        [
            notice_row.sitting_date.date()
            for notice_row in CRUDReport(
                session
            ).get_markdown_rows_by_report_type_and_markdown_content_not_null(
                ReportType.ATBP.value
            )
        ],
        frozenset(planned_assent.bill_id for planned_assent in planned_assents),
        _get_hand_kept_bill_index_to_third_reading_date(
            session, inputs.review_bills, hand_kept_passed_bills
        ),
        {
            entry_row.sso_code: get_bill_title_key(
                get_repealed_act_title(entry_row.printed_title)
            )
            for entry_row in CRUDRepealedActEntry(session).get_rows()
        },
        {
            report_id_to_row_id[report_id]: ruling
            for report_id, ruling in report_id_to_budget_ruling.items()
        },
        {
            (ruling.sso_code, ruling.ordinal): ruling
            for ruling in bill_review_rulings
            if ruling.sso_code is not None and ruling.ordinal is not None
        },
    )


def _validate_can_apply_rulings(
    bill_review_rulings: list[BillReviewRuling], residue_rows: list[BillResidueRow]
) -> None:
    ruled_row_count = sum(
        residue_row.status == BillResidueStatus.RULED for residue_row in residue_rows
    )
    if ruled_row_count != len(bill_review_rulings):
        raise HansardHandKeptEntryError(
            f"The {len(bill_review_rulings)} rulings in data/bill_review_rulings.json settle {ruled_row_count} review items; each ruling must settle exactly one"
        )


def get_bill_review_list(
    session: Session,
    bill_title_corrections: list[BillTitleCorrection],
    hand_kept_bills: list[HandKeptBill],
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
    )
    items = _build_items(inputs)
    residue_rows = _build_residue_rows(
        inputs,
        _get_residue_inputs(
            session,
            inputs,
            hand_kept_passed_bills,
            bill_review_rulings,
            bill_assent_plan.assents,
        ),
    )
    _validate_can_apply_rulings(bill_review_rulings, residue_rows)
    third_reading_date_checks = _get_third_reading_date_checks(inputs)
    return BillReviewList(
        items=items,
        done_tests=_build_done_tests(
            inputs, items, third_reading_date_checks, residue_rows
        ),
        third_reading_date_misses=_build_third_reading_date_misses(
            third_reading_date_checks
        ),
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


def get_summary_lines(review_list: BillReviewList) -> list[str]:
    lines = [
        f"Review items: {len(review_list.items):,}",
        "Review items by kind: "
        + format_row_counts(Counter(item.kind.value for item in review_list.items)),
    ]
    for done_tests in review_list.done_tests:
        era_label = _get_era_label(done_tests.era)
        if done_tests.era == BillEra.YEARS_1955_TO_1960:
            lines.append(
                f"{era_label}, test 1 bill completeness: {done_tests.hansard_bill_count:,} bills from Hansard, no outside list"
            )
        else:
            lines.append(
                f"{era_label}, test 1 bill completeness: {_format_share(done_tests.numbered_bill_count, done_tests.supplement_bill_number_count)} Supplement numbers held; {done_tests.hansard_bill_count:,} bills from Hansard"
            )
        lines.append(
            f"{era_label}, test 2 debate completeness: {_format_share(done_tests.debate_complete_bill_count, done_tests.numbered_bill_count)} numbered bills hold their first reading and, when passed, their third"
        )
        lines.append(
            f"{era_label}, test 2 printed third reading: {_format_share(done_tests.third_reading_date_on_report_count, done_tests.third_reading_date_count)} bill and date pairs, where a linked history entry prints a third-reading date, sit on a report in the bill's group"
        )
        lines.append(
            f"{era_label}, test 3 outcome resolved: {_format_share(done_tests.outcome_resolved_bill_count, done_tests.passed_bill_count)} passed bills link to an Act, an Act number, an assent notice or a repealed Act's page or carry a class; {_format_share(done_tests.unclassed_outcome_resolved_bill_count, done_tests.unclassed_passed_bill_count)} passed bills of no class link to an Act, an Act number, an assent notice or a repealed Act's page; {done_tests.repealed_act_linked_bill_count:,} passed bills link to a repealed Act's page, {done_tests.repealed_act_only_resolved_bill_count:,} of them resolved by that link alone"
        )
        lines.append(
            f"{era_label}, test 4 review items: {done_tests.review_item_count:,} no ruling settles, {done_tests.ruled_review_item_count:,} ruled"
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
    lines.extend(
        f"Test 2 printed third reading missed, {_get_era_label(miss.era)}: {miss.bill_title} (bill number {miss.bill_number}, reports {miss.report_ids}), {miss.printed_law_number} prints {miss.third_reading_date}, the group's reports fall on {[str(report_date) for report_date in miss.report_dates]}"
        for miss in review_list.third_reading_date_misses
    )
    return lines


def list_bill_review_items(review_path: Path, summary_path: Path) -> None:
    read_only_engine = build_repeatable_read_engine(settings.database_url)
    with Session(read_only_engine) as session:
        review_list = get_bill_review_list(
            session,
            get_bill_title_corrections(),
            get_hand_kept_bills(),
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
