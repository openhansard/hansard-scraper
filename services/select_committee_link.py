import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Optional

from enums import SelectCommitteeLinkRule
from exceptions import HansardHandKeptEntryError
from schemas.hand_kept_select_committee_report import HandKeptSelectCommitteeReport
from utils.bill_number import normalize_bill_number

_DAYS_BEFORE_FIRST_SITTING = 30
_DAYS_AFTER_LAST_SITTING = 400
_SPACE = " "
_PRINTED_BILL_NUMBER_RE = re.compile(r"BILL\s+NO\.?\s*(\d+)\s*/\s*(\d+)", re.IGNORECASE)
_NON_ALPHANUMERIC_RUN_RE = re.compile(r"[^A-Z0-9]+")
_REPORT_PREFIX_RE = re.compile(
    r"^(SPECIAL )?REPORT (FROM|OF) THE SELECT COMMITTEE ON (THE )?"
)
_WRITTEN_REPRESENTATIONS_PREFIX_RE = re.compile(
    r"^WRITTEN REPRESENTATIONS .*? TO THE SELECT COMMITTEE ON (THE )?"
)
_LEADING_THE_RE = re.compile(r"^THE ")


@dataclass(frozen=True)
class SelectCommitteeReportToLink:
    parliament_report_id: int
    printed_title: str
    presentation_date: date


@dataclass(frozen=True)
class CandidateBill:
    id: int
    title: str
    bill_number: Optional[str]
    first_sitting_date: date
    last_sitting_date: date


@dataclass(frozen=True)
class SelectCommitteeLink:
    parliament_report_id: int
    bill_id: int
    rule: SelectCommitteeLinkRule


@dataclass(frozen=True)
class SelectCommitteeLinkPlan:
    links: list[SelectCommitteeLink]
    unlinked_parliament_report_ids: list[int]


def _clean_title(title: str) -> str:
    without_bill_numbers = _PRINTED_BILL_NUMBER_RE.sub("", title.upper())
    return _NON_ALPHANUMERIC_RUN_RE.sub(_SPACE, without_bill_numbers).strip()


def _get_report_title_key(printed_title: str) -> str:
    title_key = _REPORT_PREFIX_RE.sub("", _clean_title(printed_title))
    return _WRITTEN_REPRESENTATIONS_PREFIX_RE.sub("", title_key).strip()


def _get_bill_title_key(title: str) -> str:
    return _LEADING_THE_RE.sub("", _clean_title(title))


def _is_in_bill_window(candidate_bill: CandidateBill, presentation_date: date) -> bool:
    return (
        candidate_bill.first_sitting_date - timedelta(days=_DAYS_BEFORE_FIRST_SITTING)
        <= presentation_date
        <= candidate_bill.last_sitting_date + timedelta(days=_DAYS_AFTER_LAST_SITTING)
    )


def _get_bill_ids_by_number(
    printed_title: str,
    presentation_date: date,
    bill_number_to_candidate_bills: dict[str, list[CandidateBill]],
) -> Optional[list[int]]:
    printed_numbers = _PRINTED_BILL_NUMBER_RE.findall(printed_title)
    if not printed_numbers:
        return None
    bill_ids: set[int] = set()
    for number, year in printed_numbers:
        bill_number = normalize_bill_number(f"{number}/{year}")
        if bill_number is None:
            return None
        window_bills = [
            candidate_bill
            for candidate_bill in bill_number_to_candidate_bills.get(bill_number, [])
            if _is_in_bill_window(candidate_bill, presentation_date)
        ]
        if len(window_bills) != 1:
            return None
        bill_ids.add(window_bills[0].id)
    return sorted(bill_ids)


def _get_bill_id_by_title(
    printed_title: str,
    presentation_date: date,
    title_key_to_candidate_bills: dict[str, list[CandidateBill]],
) -> Optional[int]:
    window_bills = [
        candidate_bill
        for candidate_bill in title_key_to_candidate_bills.get(
            _get_report_title_key(printed_title), []
        )
        if _is_in_bill_window(candidate_bill, presentation_date)
    ]
    if len(window_bills) != 1:
        return None
    return window_bills[0].id


def _get_hand_kept_bill_id(
    hand_kept_entry: HandKeptSelectCommitteeReport,
    candidate_bills: list[CandidateBill],
    bill_id_to_sprs_report_ids: dict[int, frozenset[str]],
) -> int:
    bill_ids = [
        candidate_bill.id
        for candidate_bill in candidate_bills
        if candidate_bill.title == hand_kept_entry.bill_title
        and hand_kept_entry.bill_first_report_id
        in bill_id_to_sprs_report_ids.get(candidate_bill.id, frozenset())
    ]
    if not bill_ids:
        raise HansardHandKeptEntryError(
            f"hand_kept_select_committee_reports.json: report {hand_kept_entry.select_committee_report_id} "
            f"names {hand_kept_entry.bill_title!r} with report {hand_kept_entry.bill_first_report_id}, which no Bill holds"
        )
    if len(bill_ids) != 1:
        raise HansardHandKeptEntryError(
            f"hand_kept_select_committee_reports.json: report {hand_kept_entry.select_committee_report_id} "
            f"names {hand_kept_entry.bill_title!r} with report {hand_kept_entry.bill_first_report_id}, which {len(bill_ids)} Bills hold"
        )
    return bill_ids[0]


def get_select_committee_links(
    reports_to_link: list[SelectCommitteeReportToLink],
    candidate_bills: list[CandidateBill],
    hand_kept_select_committee_reports: list[HandKeptSelectCommitteeReport],
    bill_id_to_sprs_report_ids: dict[int, frozenset[str]],
) -> SelectCommitteeLinkPlan:
    bill_number_to_candidate_bills: dict[str, list[CandidateBill]] = defaultdict(list)
    title_key_to_candidate_bills: dict[str, list[CandidateBill]] = defaultdict(list)
    for candidate_bill in candidate_bills:
        title_key_to_candidate_bills[_get_bill_title_key(candidate_bill.title)].append(
            candidate_bill
        )
        if candidate_bill.bill_number is not None:
            bill_number_to_candidate_bills[candidate_bill.bill_number].append(
                candidate_bill
            )
    parliament_report_id_to_hand_kept_entries: dict[
        int, list[HandKeptSelectCommitteeReport]
    ] = defaultdict(list)
    for hand_kept_entry in hand_kept_select_committee_reports:
        parliament_report_id_to_hand_kept_entries[
            hand_kept_entry.select_committee_report_id
        ].append(hand_kept_entry)

    links: list[SelectCommitteeLink] = []
    unlinked_parliament_report_ids: list[int] = []
    for report_to_link in reports_to_link:
        hand_kept_entries = parliament_report_id_to_hand_kept_entries.get(
            report_to_link.parliament_report_id
        )
        if hand_kept_entries is not None:
            hand_kept_bill_ids = [
                _get_hand_kept_bill_id(
                    hand_kept_entry, candidate_bills, bill_id_to_sprs_report_ids
                )
                for hand_kept_entry in hand_kept_entries
            ]
            if len(set(hand_kept_bill_ids)) != len(hand_kept_bill_ids):
                raise HansardHandKeptEntryError(
                    f"hand_kept_select_committee_reports.json: report {report_to_link.parliament_report_id} "
                    "has two entries that name the same Bill"
                )
            links.extend(
                SelectCommitteeLink(
                    report_to_link.parliament_report_id,
                    bill_id,
                    SelectCommitteeLinkRule.HAND_KEPT,
                )
                for bill_id in hand_kept_bill_ids
            )
            continue
        number_bill_ids = _get_bill_ids_by_number(
            report_to_link.printed_title,
            report_to_link.presentation_date,
            bill_number_to_candidate_bills,
        )
        if number_bill_ids is not None:
            links.extend(
                SelectCommitteeLink(
                    report_to_link.parliament_report_id,
                    bill_id,
                    SelectCommitteeLinkRule.BILL_NUMBER,
                )
                for bill_id in number_bill_ids
            )
            continue
        title_bill_id = _get_bill_id_by_title(
            report_to_link.printed_title,
            report_to_link.presentation_date,
            title_key_to_candidate_bills,
        )
        if title_bill_id is not None:
            links.append(
                SelectCommitteeLink(
                    report_to_link.parliament_report_id,
                    title_bill_id,
                    SelectCommitteeLinkRule.TITLE_DATE,
                )
            )
            continue
        unlinked_parliament_report_ids.append(report_to_link.parliament_report_id)
    return SelectCommitteeLinkPlan(links, unlinked_parliament_report_ids)


def validate_can_find_hand_kept_select_committee_reports(
    hand_kept_select_committee_reports: list[HandKeptSelectCommitteeReport],
    parliament_report_ids: set[int],
) -> None:
    for hand_kept_entry in hand_kept_select_committee_reports:
        if hand_kept_entry.select_committee_report_id not in parliament_report_ids:
            raise HansardHandKeptEntryError(
                f"hand_kept_select_committee_reports.json: report {hand_kept_entry.select_committee_report_id} "
                "is not in Parliament's Select Committee list"
            )
