import re
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from difflib import SequenceMatcher
from typing import Optional

from crud.bill import BillRow
from crud.report import ReportPlacementRow, ReportSittingDateTitleRow
from enums import (
    ActNumberSource,
    BillClass,
    BillLeftOutReason,
    BillNumberSource,
    RepealedActUrlSource,
)
from exceptions import HansardHandKeptEntryError
from services.hand_kept_report import (
    ResolvedBillTitleCorrection,
    ResolvedHandKeptBill,
)
from utils.title_key import (
    THE_KEY_PREFIX,
    get_bill_title_key,
    get_loose_title_key,
    get_title_key,
)

FIRST_READING_PATTERN = r"\yread (a|the|for the) first time"
FIRST_READING_PHRASE = "first time"
NOT_FIRST_READING_PATTERNS = (
    "brought up",
    r"\y(was|were|been|is)\y[^.;]{0,40}\yread (a|the|for the) first time",
)
THIRD_READING_PATTERN = (
    r'^\W*[^"]{0,150}\ybill\y[^"]{0,120}\yread\W+((a|the)\W+)?third time'
)
THIRD_READING_PHRASE = "third time"
NOT_THIRD_READING_PATTERNS = ("be now read", r"^\W*(I|now|sir|mr)\y")
SECOND_READING_PATTERN = r"\yorder for second reading read\y"
SECOND_READING_PHRASE = "order for second reading read"
THIRD_READING_ORDER_PATTERN = r"^[\W_]*order for third reading read\y"
SECOND_READING_AGREED_PATTERN = r"\ybill accordingly read a second time"
BILL_TITLE_END_PATTERN = r"bill[^a-z]*$"

_MAX_DAYS_BETWEEN_REPORTS = 366
_BILL_WORD_PATTERN = re.compile(r"\bbill\b", re.IGNORECASE)
_BILL_TITLE_END = re.compile(BILL_TITLE_END_PATTERN, re.IGNORECASE)
_PUBLICATION_ERA_START_YEAR_TO_MAX_DAYS_AFTER_FIRST_READING = (
    (2011, 4),
    (1990, 9),
    (1967, 18),
)
_EARLIEST_ERA_MAX_DAYS_AFTER_FIRST_READING = 35
_MAX_DAYS_FROM_EGAZETTE_FIRST_READING = 1
_MAX_DAYS_FROM_THIRD_READING_TO_ACT_PUBLICATION = 120
_MAX_DAYS_FROM_ACT_PUBLICATION_TO_THIRD_READING = 1
_MAX_DAYS_BETWEEN_SPLIT_HALVES = 800
_MIN_SPLIT_TITLE_SIMILARITY = 0.85
_SUPPLY_TITLE_KEY_PATTERN = re.compile(
    r"^(?:the)?(?:final|further|revised|second|third|fourth|supplementary)*"
    r"(?:supply|appropriation)(?:andbudgetadjustments)?"
    r"(?:no\d+|fy\d{2,4}|\d{4})*bill$"
)
_MAIN_SUPPLY_TITLE_KEY_PATTERN = re.compile(
    r"^(?:the)?(?:supply|appropriation)(?:no\d+|fy\d{2,4}|\d{4})*bill$"
)
_SUPPLEMENTARY_BUDGET_TITLE_PATTERN = re.compile(
    r"\b(?:supplementary|excess|final)\b", re.IGNORECASE
)
_SUPPLEMENTARY_PROVISION_TITLE_PATTERN = re.compile(
    r"\bsupplementary provision\b", re.IGNORECASE
)
_MAX_DAYS_BEFORE_SUPPLY_BILL = 45
_MAX_DAYS_AFTER_SUPPLY_BILL = 30
_REPEAL_KEY_PART = "repeal"
_AMENDMENT_KEY_PART = "amendment"
_SSO_ORIGIN = "https://sso.agc.gov.sg"
_ALTERNATION_SEPARATOR = "|"
_REPEALED_ACT_STATUS_WORDS = frozenset(
    {"Repealed", "Spent", "Expired", "Omitted", "Replaced", "Renamed"}
)
_REPEALED_ACT_STATUS_PATTERN = re.compile(
    r"(?:\s*\((?:"
    + _ALTERNATION_SEPARATOR.join(sorted(_REPEALED_ACT_STATUS_WORDS))
    + r")\))+\s*$"
)
_BILL_NUMBER_SEPARATOR = "/"
_PUBLICATION_GRACE_MONTH = 1
_PUBLICATION_GRACE_DAY = 31
_FIRST_LEGISLATIVE_ASSEMBLY_YEAR = 1955
_TWO_DIGIT_YEAR_LENGTH = 2
_TWO_DIGIT_YEAR_CENTURY = 1900


@dataclass(frozen=True)
class BillNumberCandidate:
    bill_number: str
    title_key: str
    source: BillNumberSource
    earliest_first_reading_date: date
    latest_first_reading_date: date
    url: str


@dataclass(frozen=True)
class ActNumberCandidate:
    act_number: str
    title_key: str
    source: ActNumberSource
    earliest_third_reading_date: date
    latest_third_reading_date: date


@dataclass(frozen=True)
class RepealedActCandidate:
    sso_code: str
    title_key: str
    enactment_year: int
    repeal_date: date
    url: str
    source: RepealedActUrlSource


@dataclass(frozen=True)
class PrintedBillNumber:
    bill_index: int
    printed_bill_number: str


@dataclass(frozen=True)
class SupplementBillNumber:
    bill_number: str
    title_key: str
    url: str


@dataclass(frozen=True)
class BillGroup:
    title: str
    title_key: str
    first_sitting_date: datetime
    last_sitting_date: datetime
    is_passed: bool
    report_ids: list[int]
    bill_number: Optional[str]
    bill_number_source: Optional[BillNumberSource]
    bill_class: Optional[BillClass]
    act_number: Optional[str]
    act_number_source: Optional[ActNumberSource]
    repealed_act_url: Optional[str]
    repealed_act_url_source: Optional[RepealedActUrlSource]
    bill_text_url: Optional[str]


@dataclass(frozen=True)
class SupplyBillWindow:
    bill_index: int
    is_main: bool
    first_sitting_date: datetime
    last_sitting_date: datetime


@dataclass(frozen=True)
class SplitMerge:
    head_report_ids: list[int]
    tail_report_ids: list[int]
    head_title_key: str


@dataclass(frozen=True)
class LeftOutBill:
    title: str
    report_ids: list[int]


@dataclass(frozen=True)
class BillGrouping:
    bill_groups: list[BillGroup]
    skipped_report_rows: list[ReportSittingDateTitleRow]
    split_merges: list[SplitMerge]
    left_out_bills: list[LeftOutBill]


@dataclass(frozen=True)
class LeftOutReport:
    report_row: ReportPlacementRow
    reason: BillLeftOutReason


@dataclass(frozen=True)
class PlacedBill:
    bill_id: Optional[int]
    title: str
    title_key: str
    first_sitting_date: datetime
    last_sitting_date: datetime
    is_passed: bool
    report_rows: list[ReportPlacementRow]


@dataclass(frozen=True)
class BillPlacement:
    placed_bills: list[PlacedBill]
    left_out_reports: list[LeftOutReport]


@dataclass
class _RuleBill:
    title: str
    title_key: str
    first_sitting_date: datetime
    last_sitting_date: datetime
    is_passed: bool
    report_ids: list[int]
    first_reading_dates: list[date]
    printed_title_keys: list[str]


@dataclass(frozen=True)
class _MergedRuleBills:
    rule_bills: list[_RuleBill]
    split_merges: list[SplitMerge]


def is_other_type_bill_reading(
    title: str,
    is_first_reading: bool,
    is_second_reading: bool,
    is_third_reading: bool,
) -> bool:
    return _BILL_TITLE_END.search(title) is not None and (
        is_first_reading or is_second_reading or is_third_reading
    )


def get_bill_class(title_key: str) -> Optional[BillClass]:
    if _SUPPLY_TITLE_KEY_PATTERN.match(title_key) is not None:
        return BillClass.SUPPLY
    if _REPEAL_KEY_PART in title_key and _AMENDMENT_KEY_PART not in title_key:
        return BillClass.REPEAL
    return None


def is_main_supply_title_key(title_key: str) -> bool:
    return _MAIN_SUPPLY_TITLE_KEY_PATTERN.match(title_key) is not None


def is_supplementary_budget_title(title: str) -> bool:
    return _SUPPLEMENTARY_BUDGET_TITLE_PATTERN.search(title) is not None


def is_supplementary_provision_title(title: str) -> bool:
    return _SUPPLEMENTARY_PROVISION_TITLE_PATTERN.search(title) is not None


def build_supply_bill_windows(bill_groups: list[BillGroup]) -> list[SupplyBillWindow]:
    return [
        SupplyBillWindow(
            bill_index,
            is_main_supply_title_key(bill_group.title_key),
            bill_group.first_sitting_date,
            bill_group.last_sitting_date,
        )
        for bill_index, bill_group in enumerate(bill_groups)
        if bill_group.bill_class == BillClass.SUPPLY
    ]


def get_supply_bill_indexes_for_budget_report(
    title: str, sitting_date: datetime, windows: list[SupplyBillWindow]
) -> list[int]:
    if is_supplementary_provision_title(title):
        return []
    is_main = not is_supplementary_budget_title(title)
    return [
        window.bill_index
        for window in windows
        if window.is_main == is_main
        and window.first_sitting_date - timedelta(days=_MAX_DAYS_BEFORE_SUPPLY_BILL)
        <= sitting_date
        <= window.last_sitting_date + timedelta(days=_MAX_DAYS_AFTER_SUPPLY_BILL)
    ]


def get_single_supply_bill_index(bill_indexes: list[int]) -> Optional[int]:
    if len(bill_indexes) != 1:
        return None
    return bill_indexes[0]


def _get_max_days_after_first_reading(publication_date: date) -> int:
    for (
        era_start_year,
        max_days,
    ) in _PUBLICATION_ERA_START_YEAR_TO_MAX_DAYS_AFTER_FIRST_READING:
        if publication_date.year >= era_start_year:
            return max_days
    return _EARLIEST_ERA_MAX_DAYS_AFTER_FIRST_READING


def is_publication_date_misprinted(bill_number: str, publication_date: date) -> bool:
    year = int(bill_number.split(_BILL_NUMBER_SEPARATOR)[1])
    if publication_date < date(year, month=1, day=1):
        return True
    return publication_date > date(
        year + 1, _PUBLICATION_GRACE_MONTH, _PUBLICATION_GRACE_DAY
    )


def build_listing_bill_number_candidate(
    printed_title: str, bill_number: str, publication_date: date, link: str
) -> BillNumberCandidate:
    return BillNumberCandidate(
        bill_number,
        get_bill_title_key(printed_title),
        BillNumberSource.BILLS_SUPPLEMENT_LISTING,
        publication_date
        - timedelta(days=_get_max_days_after_first_reading(publication_date)),
        publication_date,
        _SSO_ORIGIN + link,
    )


def build_egazette_bill_number_candidate(
    printed_title: str, bill_number: str, first_reading_date: date, url: str
) -> BillNumberCandidate:
    return BillNumberCandidate(
        bill_number,
        get_bill_title_key(printed_title),
        BillNumberSource.EGAZETTE_BILLS_SUPPLEMENT,
        first_reading_date - timedelta(days=_MAX_DAYS_FROM_EGAZETTE_FIRST_READING),
        first_reading_date + timedelta(days=_MAX_DAYS_FROM_EGAZETTE_FIRST_READING),
        url,
    )


def build_acts_supplement_act_number_candidate(
    printed_title: str, act_number: str, publication_date: date
) -> ActNumberCandidate:
    return ActNumberCandidate(
        act_number,
        get_bill_title_key(printed_title),
        ActNumberSource.ACTS_SUPPLEMENT_LISTING,
        publication_date
        - timedelta(days=_MAX_DAYS_FROM_THIRD_READING_TO_ACT_PUBLICATION),
        publication_date
        + timedelta(days=_MAX_DAYS_FROM_ACT_PUBLICATION_TO_THIRD_READING),
    )


def get_act_number_candidates_in_window(
    title_key: str,
    third_reading_date: date,
    act_number_candidates: list[ActNumberCandidate],
) -> list[ActNumberCandidate]:
    return [
        candidate
        for candidate in act_number_candidates
        if candidate.title_key == title_key
        and candidate.earliest_third_reading_date
        <= third_reading_date
        <= candidate.latest_third_reading_date
    ]


def get_single_act_number_candidate(
    candidates_in_window: list[ActNumberCandidate],
) -> Optional[ActNumberCandidate]:
    act_numbers = {candidate.act_number for candidate in candidates_in_window}
    if len(act_numbers) != 1:
        return None
    return candidates_in_window[0]


def _get_act_number_candidate(
    rule_bill: _RuleBill, act_number_candidates: list[ActNumberCandidate]
) -> Optional[ActNumberCandidate]:
    if not rule_bill.is_passed:
        return None
    return get_single_act_number_candidate(
        get_act_number_candidates_in_window(
            rule_bill.title_key,
            rule_bill.last_sitting_date.date(),
            act_number_candidates,
        )
    )


def get_repealed_act_title(printed_title: str) -> str:
    return _REPEALED_ACT_STATUS_PATTERN.sub("", printed_title)


def build_repealed_acts_listing_candidate(
    printed_title: str,
    sso_code: str,
    enactment_year: int,
    repeal_date: date,
    link: str,
) -> RepealedActCandidate:
    return RepealedActCandidate(
        sso_code,
        get_loose_title_key(
            get_bill_title_key(_REPEALED_ACT_STATUS_PATTERN.sub("", printed_title))
        ),
        enactment_year,
        repeal_date,
        _SSO_ORIGIN + link,
        RepealedActUrlSource.REPEALED_ACTS_LISTING,
    )


# NOTE: an Act the listing names by a later title, whose Bills print the name it was enacted under, matches them by that earlier name
def build_earlier_name_candidate(
    earlier_title: str, listing_candidate: RepealedActCandidate
) -> RepealedActCandidate:
    return replace(
        listing_candidate,
        title_key=get_loose_title_key(get_bill_title_key(earlier_title)),
        source=RepealedActUrlSource.HAND_KEPT_EARLIER_NAME,
    )


def get_repealed_act_candidates_of_bill(
    title_key: str,
    first_sitting_date: datetime,
    last_sitting_date: datetime,
    repealed_act_candidates: list[RepealedActCandidate],
) -> list[RepealedActCandidate]:
    loose_title_key = get_loose_title_key(title_key)
    title_candidates = [
        candidate
        for candidate in repealed_act_candidates
        if candidate.title_key == loose_title_key
    ]
    if _AMENDMENT_KEY_PART in title_key:
        return [
            candidate
            for candidate in title_candidates
            if candidate.enactment_year <= first_sitting_date.year
            and last_sitting_date.date() <= candidate.repeal_date
        ]
    return [
        candidate
        for candidate in title_candidates
        if candidate.enactment_year == first_sitting_date.year
        or candidate.enactment_year == last_sitting_date.year
    ]


def get_single_repealed_act_candidate(
    candidates: list[RepealedActCandidate],
) -> Optional[RepealedActCandidate]:
    sso_codes = {candidate.sso_code for candidate in candidates}
    if len(sso_codes) != 1:
        return None
    return candidates[0]


def _get_repealed_act_candidate(
    rule_bill: _RuleBill, repealed_act_candidates: list[RepealedActCandidate]
) -> Optional[RepealedActCandidate]:
    if not rule_bill.is_passed:
        return None
    return get_single_repealed_act_candidate(
        get_repealed_act_candidates_of_bill(
            rule_bill.title_key,
            rule_bill.first_sitting_date,
            rule_bill.last_sitting_date,
            repealed_act_candidates,
        )
    )


def _get_candidate_title_keys(printed_title_keys: list[str]) -> list[str]:
    candidate_title_keys = list(printed_title_keys)
    for title_key in printed_title_keys:
        if title_key.startswith(THE_KEY_PREFIX):
            candidate_title_keys.append(title_key[len(THE_KEY_PREFIX) :])
    return candidate_title_keys


def _get_matching_candidates(
    printed_title_keys: list[str],
    first_reading_dates: list[date],
    title_key_to_candidates: dict[str, list[BillNumberCandidate]],
) -> list[BillNumberCandidate]:
    return [
        candidate
        for title_key in _get_candidate_title_keys(printed_title_keys)
        for candidate in title_key_to_candidates.get(title_key, [])
        if any(
            candidate.earliest_first_reading_date
            <= first_reading_date
            <= candidate.latest_first_reading_date
            for first_reading_date in first_reading_dates
        )
    ]


def _build_title_key_to_candidates(
    bill_number_candidates: list[BillNumberCandidate],
) -> dict[str, list[BillNumberCandidate]]:
    title_key_to_candidates: dict[str, list[BillNumberCandidate]] = {}
    for candidate in bill_number_candidates:
        title_key_to_candidates.setdefault(candidate.title_key, []).append(candidate)
    return title_key_to_candidates


def _get_single_bill_number_candidate(
    matching_candidates: list[BillNumberCandidate],
) -> Optional[BillNumberCandidate]:
    bill_numbers = {candidate.bill_number for candidate in matching_candidates}
    if len(bill_numbers) != 1:
        return None
    return min(
        matching_candidates,
        key=lambda candidate: list(BillNumberSource).index(candidate.source),
    )


def _assign_bill_numbers(
    rule_bills: list[_RuleBill],
    title_key_to_candidates: dict[str, list[BillNumberCandidate]],
) -> list[Optional[BillNumberCandidate]]:
    single_candidates = [
        _get_single_bill_number_candidate(
            _get_matching_candidates(
                rule_bill.printed_title_keys,
                rule_bill.first_reading_dates,
                title_key_to_candidates,
            )
        )
        for rule_bill in rule_bills
    ]
    bill_number_to_count = Counter(
        candidate.bill_number
        for candidate in single_candidates
        if candidate is not None
    )
    return [
        candidate
        if candidate is not None and bill_number_to_count[candidate.bill_number] == 1
        else None
        for candidate in single_candidates
    ]


def _is_split_tail_of(head: _RuleBill, tail: _RuleBill) -> bool:
    gap = tail.first_sitting_date - head.last_sitting_date
    return (
        timedelta(days=0) < gap <= timedelta(days=_MAX_DAYS_BETWEEN_SPLIT_HALVES)
        and SequenceMatcher(None, head.title_key, tail.title_key).ratio()
        >= _MIN_SPLIT_TITLE_SIMILARITY
    )


def _is_number_conflict(
    head: _RuleBill,
    tail: _RuleBill,
    head_candidate: Optional[BillNumberCandidate],
    title_key_to_candidates: dict[str, list[BillNumberCandidate]],
) -> bool:
    if head_candidate is None:
        return False
    span_start = head.last_sitting_date.date()
    span_end = tail.first_sitting_date.date()
    return any(
        candidate.bill_number != head_candidate.bill_number
        for title_key in _get_candidate_title_keys(tail.printed_title_keys)
        for candidate in title_key_to_candidates.get(title_key, [])
        if candidate.latest_first_reading_date > span_start
        and candidate.earliest_first_reading_date <= span_end
    )


def _merge_split_halves(head: _RuleBill, tail: _RuleBill) -> _RuleBill:
    return _RuleBill(
        tail.title,
        tail.title_key,
        head.first_sitting_date,
        tail.last_sitting_date,
        True,
        head.report_ids + tail.report_ids,
        head.first_reading_dates,
        head.printed_title_keys + tail.printed_title_keys,
    )


def _merge_split_bills(
    rule_bills: list[_RuleBill],
    title_key_to_candidates: dict[str, list[BillNumberCandidate]],
) -> _MergedRuleBills:
    head_candidates = _assign_bill_numbers(rule_bills, title_key_to_candidates)
    head_indexes = [
        index
        for index, rule_bill in enumerate(rule_bills)
        if not rule_bill.is_passed and rule_bill.first_reading_dates
    ]
    tail_indexes = [
        index
        for index, rule_bill in enumerate(rule_bills)
        if rule_bill.is_passed and not rule_bill.first_reading_dates
    ]
    head_index_to_tail_indexes = {
        head_index: [
            tail_index
            for tail_index in tail_indexes
            if _is_split_tail_of(rule_bills[head_index], rule_bills[tail_index])
        ]
        for head_index in head_indexes
    }
    tail_index_to_claim_count = Counter(
        tail_indexes[0]
        for tail_indexes in head_index_to_tail_indexes.values()
        if len(tail_indexes) == 1
    )
    head_index_to_tail_index = {
        head_index: tail_indexes[0]
        for head_index, tail_indexes in head_index_to_tail_indexes.items()
        if len(tail_indexes) == 1
        and tail_index_to_claim_count[tail_indexes[0]] == 1
        and not _is_number_conflict(
            rule_bills[head_index],
            rule_bills[tail_indexes[0]],
            head_candidates[head_index],
            title_key_to_candidates,
        )
    }
    merged_tail_indexes = set(head_index_to_tail_index.values())
    merged_rule_bills = [
        _merge_split_halves(rule_bill, rule_bills[head_index_to_tail_index[index]])
        if index in head_index_to_tail_index
        else rule_bill
        for index, rule_bill in enumerate(rule_bills)
        if index not in merged_tail_indexes
    ]
    split_merges = [
        SplitMerge(
            rule_bills[head_index].report_ids,
            rule_bills[tail_index].report_ids,
            rule_bills[head_index].title_key,
        )
        for head_index, tail_index in head_index_to_tail_index.items()
    ]
    return _MergedRuleBills(merged_rule_bills, split_merges)


def should_start_new_bill(
    is_passed: bool,
    last_sitting_date: datetime,
    sitting_date: datetime,
    is_first_reading: bool,
) -> bool:
    if (is_passed or is_first_reading) and sitting_date > last_sitting_date:
        return True
    return sitting_date - last_sitting_date > timedelta(days=_MAX_DAYS_BETWEEN_REPORTS)


def _build_bill_group(
    rule_bill: _RuleBill,
    bill_number_candidate: Optional[BillNumberCandidate],
    act_number_candidate: Optional[ActNumberCandidate],
    repealed_act_candidate: Optional[RepealedActCandidate],
) -> BillGroup:
    return BillGroup(
        rule_bill.title,
        rule_bill.title_key,
        rule_bill.first_sitting_date,
        rule_bill.last_sitting_date,
        rule_bill.is_passed,
        rule_bill.report_ids,
        None if bill_number_candidate is None else bill_number_candidate.bill_number,
        None if bill_number_candidate is None else bill_number_candidate.source,
        get_bill_class(rule_bill.title_key),
        None if act_number_candidate is None else act_number_candidate.act_number,
        None if act_number_candidate is None else act_number_candidate.source,
        None if repealed_act_candidate is None else repealed_act_candidate.url,
        None if repealed_act_candidate is None else repealed_act_candidate.source,
        None if bill_number_candidate is None else bill_number_candidate.url,
    )


def _build_corrected_report_rows(
    report_rows: list[ReportSittingDateTitleRow],
    title_corrections: list[ResolvedBillTitleCorrection],
) -> list[ReportSittingDateTitleRow]:
    report_id_to_title = {report_row.id: report_row.title for report_row in report_rows}
    report_id_to_corrected_title: dict[int, str] = {}
    for title_correction in title_corrections:
        printed_title = report_id_to_title.get(title_correction.report_id)
        if printed_title is None:
            raise HansardHandKeptEntryError(
                f"bill_title_corrections.json: report {title_correction.report_id} "
                "is not a bill report"
            )
        if printed_title != title_correction.printed_title:
            raise HansardHandKeptEntryError(
                f"bill_title_corrections.json: report {title_correction.report_id} "
                f"prints {printed_title!r}, not {title_correction.printed_title!r}"
            )
        report_id_to_corrected_title[title_correction.report_id] = (
            title_correction.corrected_title
        )
    return [
        ReportSittingDateTitleRow(
            report_row.id,
            report_row.sitting_date,
            report_id_to_corrected_title.get(report_row.id, report_row.title),
        )
        for report_row in report_rows
    ]


def _build_hand_kept_rule_bill(
    hand_kept_bill: ResolvedHandKeptBill,
    report_id_to_row: dict[int, ReportSittingDateTitleRow],
    first_reading_report_ids: frozenset[int],
    third_reading_report_ids: frozenset[int],
) -> _RuleBill:
    hand_kept_rows: list[ReportSittingDateTitleRow] = []
    for report_id in hand_kept_bill.report_ids:
        report_row = report_id_to_row.get(report_id)
        if report_row is None:
            raise HansardHandKeptEntryError(
                f"hand_kept_bills.json: {hand_kept_bill.title!r} lists report "
                f"{report_id}, which is not stored"
            )
        hand_kept_rows.append(report_row)
    hand_kept_rows.sort(key=lambda report_row: (report_row.sitting_date, report_row.id))
    return _RuleBill(
        hand_kept_bill.title,
        get_title_key(hand_kept_bill.title),
        hand_kept_rows[0].sitting_date,
        hand_kept_rows[-1].sitting_date,
        any(report_row.id in third_reading_report_ids for report_row in hand_kept_rows),
        [report_row.id for report_row in hand_kept_rows],
        [
            report_row.sitting_date.date()
            for report_row in hand_kept_rows
            if report_row.id in first_reading_report_ids
        ],
        sorted({get_title_key(report_row.title) for report_row in hand_kept_rows}),
    )


def _validate_can_replace_rule_bills(
    hand_kept_bill: ResolvedHandKeptBill, rule_bills: list[_RuleBill]
) -> None:
    hand_kept_report_ids = set(hand_kept_bill.report_ids)
    for rule_bill in rule_bills:
        group_report_ids = set(rule_bill.report_ids)
        if group_report_ids & hand_kept_report_ids and not (
            group_report_ids <= hand_kept_report_ids
        ):
            raise HansardHandKeptEntryError(
                f"hand_kept_bills.json: {hand_kept_bill.title!r} splits the bill "
                f"{rule_bill.title!r} of reports {rule_bill.report_ids}"
            )


def _group_rule_bills(
    report_rows: list[ReportSittingDateTitleRow],
    first_reading_report_ids: frozenset[int],
    third_reading_report_ids: frozenset[int],
) -> list[_RuleBill]:
    title_key_to_open_bill: dict[str, _RuleBill] = {}
    rule_bills: list[_RuleBill] = []
    for report_row in report_rows:
        if _BILL_WORD_PATTERN.search(report_row.title) is None:
            continue
        title_key = get_title_key(report_row.title)
        is_first_reading = report_row.id in first_reading_report_ids
        previous_bill = title_key_to_open_bill.get(title_key)
        if previous_bill is not None and should_start_new_bill(
            previous_bill.is_passed,
            previous_bill.last_sitting_date,
            report_row.sitting_date,
            is_first_reading,
        ):
            rule_bills.append(previous_bill)
            del title_key_to_open_bill[title_key]
        open_bill = title_key_to_open_bill.setdefault(
            title_key,
            _RuleBill(
                report_row.title,
                title_key,
                report_row.sitting_date,
                report_row.sitting_date,
                False,
                [],
                [],
                [title_key],
            ),
        )
        open_bill.title = report_row.title
        open_bill.last_sitting_date = report_row.sitting_date
        open_bill.is_passed = (
            open_bill.is_passed or report_row.id in third_reading_report_ids
        )
        open_bill.report_ids.append(report_row.id)
        if is_first_reading:
            open_bill.first_reading_dates.append(report_row.sitting_date.date())
    rule_bills.extend(title_key_to_open_bill.values())
    return rule_bills


def group_bills(
    report_rows: list[ReportSittingDateTitleRow],
    first_reading_report_ids: frozenset[int],
    second_reading_report_ids: frozenset[int],
    third_reading_report_ids: frozenset[int],
    title_corrections: list[ResolvedBillTitleCorrection],
    hand_kept_bills: list[ResolvedHandKeptBill],
    hand_kept_report_rows: list[ReportSittingDateTitleRow],
    bill_number_candidates: list[BillNumberCandidate],
    act_number_candidates: list[ActNumberCandidate],
    repealed_act_candidates: list[RepealedActCandidate],
) -> BillGrouping:
    corrected_report_rows = _build_corrected_report_rows(report_rows, title_corrections)
    skipped_report_rows = [
        report_row
        for report_row in corrected_report_rows
        if _BILL_WORD_PATTERN.search(report_row.title) is None
    ]
    title_key_to_candidates = _build_title_key_to_candidates(bill_number_candidates)
    reading_report_ids = (
        first_reading_report_ids | second_reading_report_ids | third_reading_report_ids
    )
    grouped_rule_bills = _group_rule_bills(
        corrected_report_rows, first_reading_report_ids, third_reading_report_ids
    )
    read_rule_bills = [
        rule_bill
        for rule_bill in grouped_rule_bills
        if not reading_report_ids.isdisjoint(rule_bill.report_ids)
    ]
    unread_rule_bills = [
        rule_bill
        for rule_bill in grouped_rule_bills
        if reading_report_ids.isdisjoint(rule_bill.report_ids)
    ]
    merged_rule_bills = _merge_split_bills(read_rule_bills, title_key_to_candidates)
    rule_bills = merged_rule_bills.rule_bills
    split_merges = merged_rule_bills.split_merges
    report_id_to_row = {
        report_row.id: report_row for report_row in hand_kept_report_rows
    }
    hand_kept_report_ids = {
        report_id
        for hand_kept_bill in hand_kept_bills
        for report_id in hand_kept_bill.report_ids
    }
    for hand_kept_bill in hand_kept_bills:
        _validate_can_replace_rule_bills(hand_kept_bill, rule_bills)
    rule_bills = [
        rule_bill
        for rule_bill in rule_bills
        if hand_kept_report_ids.isdisjoint(rule_bill.report_ids)
    ] + [
        _build_hand_kept_rule_bill(
            hand_kept_bill,
            report_id_to_row,
            first_reading_report_ids,
            third_reading_report_ids,
        )
        for hand_kept_bill in hand_kept_bills
    ]
    bill_number_candidates_by_bill = _assign_bill_numbers(
        rule_bills, title_key_to_candidates
    )
    bill_groups = [
        _build_bill_group(
            rule_bill,
            bill_number_candidate,
            _get_act_number_candidate(rule_bill, act_number_candidates),
            _get_repealed_act_candidate(rule_bill, repealed_act_candidates),
        )
        for rule_bill, bill_number_candidate in zip(
            rule_bills, bill_number_candidates_by_bill, strict=True
        )
    ]
    return BillGrouping(
        sorted(
            bill_groups,
            key=lambda bill_group: (
                bill_group.first_sitting_date,
                bill_group.report_ids[0],
            ),
        ),
        [
            report_row
            for report_row in skipped_report_rows
            if report_row.id not in hand_kept_report_ids
        ],
        split_merges,
        [
            LeftOutBill(rule_bill.title, rule_bill.report_ids)
            for rule_bill in unread_rule_bills
            if hand_kept_report_ids.isdisjoint(rule_bill.report_ids)
        ],
    )


def build_listing_supplement_bill_number(
    printed_title: str, bill_number: str, link: str
) -> SupplementBillNumber:
    return SupplementBillNumber(
        bill_number, get_bill_title_key(printed_title), _SSO_ORIGIN + link
    )


def build_egazette_supplement_bill_number(
    printed_title: str, bill_number: str, url: str
) -> SupplementBillNumber:
    return SupplementBillNumber(bill_number, get_bill_title_key(printed_title), url)


def get_bill_number_of_printed_bill_number(printed_bill_number: str) -> str:
    ordinal, year = printed_bill_number.split(_BILL_NUMBER_SEPARATOR)
    if len(year) == _TWO_DIGIT_YEAR_LENGTH:
        return f"{int(ordinal)}{_BILL_NUMBER_SEPARATOR}{_TWO_DIGIT_YEAR_CENTURY + int(year)}"
    return f"{int(ordinal)}{_BILL_NUMBER_SEPARATOR}{year}"


def _get_bill_number_year(bill_number: str) -> int:
    return int(bill_number.split(_BILL_NUMBER_SEPARATOR)[1])


def _is_same_title_key(title_key: str, other_title_key: str) -> bool:
    return (
        other_title_key
        in (
            title_key,
            f"{THE_KEY_PREFIX}{title_key}",
        )
        or title_key == f"{THE_KEY_PREFIX}{other_title_key}"
    )


def _build_passed_bill_group(
    bill_group: BillGroup,
    act_number_candidates: list[ActNumberCandidate],
    repealed_act_candidates: list[RepealedActCandidate],
) -> BillGroup:
    act_number_candidate = get_single_act_number_candidate(
        get_act_number_candidates_in_window(
            bill_group.title_key,
            bill_group.last_sitting_date.date(),
            act_number_candidates,
        )
    )
    repealed_act_candidate = get_single_repealed_act_candidate(
        get_repealed_act_candidates_of_bill(
            bill_group.title_key,
            bill_group.first_sitting_date,
            bill_group.last_sitting_date,
            repealed_act_candidates,
        )
    )
    return replace(
        bill_group,
        is_passed=True,
        act_number=None
        if act_number_candidate is None
        else act_number_candidate.act_number,
        act_number_source=None
        if act_number_candidate is None
        else act_number_candidate.source,
        repealed_act_url=None
        if repealed_act_candidate is None
        else repealed_act_candidate.url,
        repealed_act_url_source=None
        if repealed_act_candidate is None
        else repealed_act_candidate.source,
    )


def _get_bill_number_to_text_url(
    supplement_bill_numbers: list[SupplementBillNumber],
) -> dict[str, str]:
    bill_number_to_text_url: dict[str, str] = {}
    for supplement_bill_number in supplement_bill_numbers:
        bill_number_to_text_url.setdefault(
            supplement_bill_number.bill_number, supplement_bill_number.url
        )
    return bill_number_to_text_url


def _get_held_bill_numbers(bill_groups: list[BillGroup]) -> set[str]:
    return {
        bill_group.bill_number
        for bill_group in bill_groups
        if bill_group.bill_number is not None
    }


def _is_history_bill_number_free(
    bill_group: BillGroup,
    bill_number: str,
    held_bill_numbers: set[str],
    printing_bill_count: int,
) -> bool:
    year = _get_bill_number_year(bill_number)
    return (
        bill_group.bill_number is None
        and bill_number not in held_bill_numbers
        and printing_bill_count == 1
        and year >= _FIRST_LEGISLATIVE_ASSEMBLY_YEAR
        and year == bill_group.first_sitting_date.year
    )


def _get_history_bill_numbers(
    bill_groups: list[BillGroup], printed_bill_numbers: list[PrintedBillNumber]
) -> dict[int, str]:
    held_bill_numbers = _get_held_bill_numbers(bill_groups)
    bill_index_to_bill_numbers: defaultdict[int, set[str]] = defaultdict(set)
    bill_number_to_bill_indexes: defaultdict[str, set[int]] = defaultdict(set)
    for printed_bill_number in printed_bill_numbers:
        bill_number = get_bill_number_of_printed_bill_number(
            printed_bill_number.printed_bill_number
        )
        bill_index_to_bill_numbers[printed_bill_number.bill_index].add(bill_number)
        bill_number_to_bill_indexes[bill_number].add(printed_bill_number.bill_index)
    bill_index_to_single_bill_number = {
        bill_index: next(iter(bill_numbers))
        for bill_index, bill_numbers in bill_index_to_bill_numbers.items()
        if len(bill_numbers) == 1
    }
    return {
        bill_index: bill_number
        for bill_index, bill_number in bill_index_to_single_bill_number.items()
        if _is_history_bill_number_free(
            bill_groups[bill_index],
            bill_number,
            held_bill_numbers,
            len(bill_number_to_bill_indexes[bill_number]),
        )
    }


def _get_title_and_year_bill_numbers(
    bill_groups: list[BillGroup],
    listing_bill_numbers: list[SupplementBillNumber],
) -> dict[int, SupplementBillNumber]:
    held_bill_numbers = _get_held_bill_numbers(bill_groups)
    bill_number_to_title_keys: defaultdict[str, set[str]] = defaultdict(set)
    bill_number_to_listing_bill_number: dict[str, SupplementBillNumber] = {}
    for listing_bill_number in listing_bill_numbers:
        if listing_bill_number.bill_number in held_bill_numbers:
            continue
        bill_number_to_title_keys[listing_bill_number.bill_number].add(
            listing_bill_number.title_key
        )
        bill_number_to_listing_bill_number.setdefault(
            listing_bill_number.bill_number, listing_bill_number
        )
    unplaced_bill_numbers = [
        bill_number_to_listing_bill_number[bill_number]
        for bill_number, title_keys in bill_number_to_title_keys.items()
        if len(title_keys) == 1
    ]
    bill_index_to_listing_bill_number: dict[int, SupplementBillNumber] = {}
    for unplaced_bill_number in unplaced_bill_numbers:
        year = _get_bill_number_year(unplaced_bill_number.bill_number)
        bill_indexes = [
            bill_index
            for bill_index, bill_group in enumerate(bill_groups)
            if bill_group.bill_number is None
            and bill_group.first_sitting_date.year == year
            and _is_same_title_key(unplaced_bill_number.title_key, bill_group.title_key)
        ]
        if len(bill_indexes) != 1:
            continue
        rival_count = sum(
            _get_bill_number_year(other_bill_number.bill_number) == year
            and _is_same_title_key(
                other_bill_number.title_key, bill_groups[bill_indexes[0]].title_key
            )
            for other_bill_number in unplaced_bill_numbers
        )
        if rival_count != 1:
            continue
        bill_index_to_listing_bill_number[bill_indexes[0]] = unplaced_bill_number
    return bill_index_to_listing_bill_number


def fix_bill_groups(
    bill_groups: list[BillGroup],
    passed_bill_indexes: frozenset[int],
    printed_bill_numbers: list[PrintedBillNumber],
    listing_bill_numbers: list[SupplementBillNumber],
    egazette_bill_numbers: list[SupplementBillNumber],
    act_number_candidates: list[ActNumberCandidate],
    repealed_act_candidates: list[RepealedActCandidate],
) -> list[BillGroup]:
    passed_bill_groups = [
        _build_passed_bill_group(
            bill_group, act_number_candidates, repealed_act_candidates
        )
        if bill_index in passed_bill_indexes and not bill_group.is_passed
        else bill_group
        for bill_index, bill_group in enumerate(bill_groups)
    ]
    bill_number_to_text_url = _get_bill_number_to_text_url(
        listing_bill_numbers + egazette_bill_numbers
    )
    history_bill_numbers = _get_history_bill_numbers(
        passed_bill_groups, printed_bill_numbers
    )
    history_numbered_bill_groups = [
        replace(
            bill_group,
            bill_number=history_bill_numbers[bill_index],
            bill_number_source=BillNumberSource.LEGISLATIVE_HISTORY,
            bill_text_url=bill_number_to_text_url.get(history_bill_numbers[bill_index]),
        )
        if bill_index in history_bill_numbers
        else bill_group
        for bill_index, bill_group in enumerate(passed_bill_groups)
    ]
    title_and_year_bill_numbers = _get_title_and_year_bill_numbers(
        history_numbered_bill_groups, listing_bill_numbers
    )
    return [
        replace(
            bill_group,
            bill_number=title_and_year_bill_numbers[bill_index].bill_number,
            bill_number_source=BillNumberSource.BILLS_SUPPLEMENT_TITLE_AND_YEAR,
            bill_text_url=title_and_year_bill_numbers[bill_index].url,
        )
        if bill_index in title_and_year_bill_numbers
        else bill_group
        for bill_index, bill_group in enumerate(history_numbered_bill_groups)
    ]


@dataclass
class _OpenBill:
    bill_id: Optional[int]
    title: str
    title_key: str
    first_sitting_date: datetime
    last_sitting_date: datetime
    is_passed: bool
    report_rows: list[ReportPlacementRow]


def _is_unread_new_bill(
    open_bill: _OpenBill, reading_report_ids: frozenset[int]
) -> bool:
    return open_bill.bill_id is None and reading_report_ids.isdisjoint(
        report_row.id for report_row in open_bill.report_rows
    )


def place_bill_reports(
    report_rows: list[ReportPlacementRow],
    first_reading_report_ids: frozenset[int],
    second_reading_report_ids: frozenset[int],
    third_reading_report_ids: frozenset[int],
    stored_bill_rows: list[BillRow],
    bill_id_to_bill_key: dict[int, str],
) -> BillPlacement:
    title_key_to_stored_bill_rows: defaultdict[str, list[BillRow]] = defaultdict(list)
    for stored_bill_row in stored_bill_rows:
        title_key_to_stored_bill_rows[stored_bill_row.title_key].append(stored_bill_row)
    title_key_to_open_bill: dict[str, _OpenBill] = {}
    open_bills: list[_OpenBill] = []
    left_out_reports: list[LeftOutReport] = []
    for report_row in sorted(
        report_rows,
        key=lambda report_row: (report_row.sitting_date, report_row.id),
    ):
        if _BILL_WORD_PATTERN.search(report_row.title) is None:
            left_out_reports.append(
                LeftOutReport(report_row, BillLeftOutReason.NO_BILL_WORD_IN_TITLE)
            )
            continue
        title_key = get_title_key(report_row.title)
        is_first_reading = report_row.id in first_reading_report_ids
        open_bill = title_key_to_open_bill.get(title_key)
        stored_bill_rows_of_title_key = title_key_to_stored_bill_rows.get(title_key)
        if open_bill is None and stored_bill_rows_of_title_key is not None:
            latest_last_sitting_date = max(
                stored_bill_row.last_sitting_date
                for stored_bill_row in stored_bill_rows_of_title_key
            )
            latest_bill_rows = [
                stored_bill_row
                for stored_bill_row in stored_bill_rows_of_title_key
                if stored_bill_row.last_sitting_date == latest_last_sitting_date
            ]
            if len(latest_bill_rows) > 1:
                left_out_reports.append(
                    LeftOutReport(
                        report_row, BillLeftOutReason.TWO_BILLS_SHARE_LATEST_DATE
                    )
                )
                continue
            open_bill = _OpenBill(
                latest_bill_rows[0].id,
                latest_bill_rows[0].title,
                title_key,
                latest_bill_rows[0].first_sitting_date,
                latest_bill_rows[0].last_sitting_date,
                latest_bill_rows[0].is_passed,
                [],
            )
            title_key_to_open_bill[title_key] = open_bill
            open_bills.append(open_bill)
        if (
            open_bill is not None
            and report_row.sitting_date < open_bill.last_sitting_date
        ):
            left_out_reports.append(
                LeftOutReport(report_row, BillLeftOutReason.DATED_BEFORE_OPEN_BILL)
            )
            continue
        if open_bill is None or should_start_new_bill(
            open_bill.is_passed,
            open_bill.last_sitting_date,
            report_row.sitting_date,
            is_first_reading,
        ):
            open_bill = _OpenBill(
                None,
                report_row.title,
                title_key,
                report_row.sitting_date,
                report_row.sitting_date,
                False,
                [],
            )
            title_key_to_open_bill[title_key] = open_bill
            open_bills.append(open_bill)
        else:
            stored_bill_key = (
                None
                if open_bill.bill_id is None
                else bill_id_to_bill_key.get(open_bill.bill_id)
            )
            if (
                stored_bill_key is not None
                and report_row.sitting_date == open_bill.first_sitting_date
                and report_row.report_id < stored_bill_key
            ):
                left_out_reports.append(
                    LeftOutReport(report_row, BillLeftOutReason.SORTS_BELOW_STORED_KEY)
                )
                continue
        open_bill.title = report_row.title
        open_bill.last_sitting_date = report_row.sitting_date
        open_bill.is_passed = (
            open_bill.is_passed or report_row.id in third_reading_report_ids
        )
        open_bill.report_rows.append(report_row)
    reading_report_ids = (
        first_reading_report_ids | second_reading_report_ids | third_reading_report_ids
    )
    left_out_reports.extend(
        LeftOutReport(report_row, BillLeftOutReason.NO_READING_LINE_IN_A_NEW_BILL)
        for open_bill in open_bills
        if _is_unread_new_bill(open_bill, reading_report_ids)
        for report_row in open_bill.report_rows
    )
    return BillPlacement(
        [
            PlacedBill(
                open_bill.bill_id,
                open_bill.title,
                open_bill.title_key,
                open_bill.first_sitting_date,
                open_bill.last_sitting_date,
                open_bill.is_passed,
                open_bill.report_rows,
            )
            for open_bill in open_bills
            if open_bill.report_rows
            and not _is_unread_new_bill(open_bill, reading_report_ids)
        ],
        left_out_reports,
    )
