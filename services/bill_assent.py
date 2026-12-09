import re
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Optional

from enums import BillAssentDateKind, BillAssentRefusalReason
from schemas.sitting_a2b_item import SittingA2bItem
from utils.title_key import get_bill_title_key

_MONTH_NAMES = (
    "january",
    "february",
    "march",
    "april",
    "may",
    "june",
    "july",
    "august",
    "september",
    "october",
    "november",
    "december",
)
_PRINTED_DATE_PATTERN = re.compile(
    r"\b(\d{1,2})\s*(?:st|nd|rd|th)?\s*(?:day\s+)?(?:of\s+)?("
    + "|".join(_MONTH_NAMES)
    + r")\s*,?\s*([\dl]{4})\b",
    re.IGNORECASE,
)
_DAY_LIST_END_PATTERN = re.compile(
    r"\d{1,2}\s*(?:st|nd|rd|th)?\s*(?:,|and)\s*$", re.IGNORECASE
)
_MESSAGE_DATE_LEAD_PATTERN = re.compile(r"\bdated\s+(?:the\s+)?$", re.IGNORECASE)
_RECEIPT_DATE_TAIL_PATTERN = re.compile(r"\s*,?\s*I\s+received\b", re.IGNORECASE)
_PASSED_DATE_LEAD_PATTERN = re.compile(r"\bpassed\b[^.;:]{0,60}$", re.IGNORECASE)
_REFERENCE_DATE_LEAD_PATTERN = re.compile(
    r"\bwith reference to\b[^;:]{0,60}$", re.IGNORECASE
)
_SAME_DAY_PATTERN = re.compile(r"\b(?:this|that) day\b", re.IGNORECASE)
_TITLE_END_PATTERN = re.compile(
    r"\bBi(?:ll|11)\b(?!s)(?:,?\s+\d{4}\b)?|\bAct,?\s+\d{4}\b", re.IGNORECASE
)
_TITLE_START_PATTERN = re.compile(
    r"(?:(?<=\s)|^)(?<!No\. )(?<!No )\(?(?:[ivx]{1,5}|\d{1,2})"
    r"(?:[.)](?=\s)|\)(?=[A-Z]))"
    r"|[;:]|\bassented to\b(?:\s+the)?|\bfollowing Bills?\b",
    re.IGNORECASE,
)
_TITLE_LEAD_PATTERN = re.compile(r"^[\s,.\-]*(?:and\s+)?[\s,.\-]*", re.IGNORECASE)
_ASSENT_LEAD_PATTERN = re.compile(r"\bassent", re.IGNORECASE)
_OTHER_LEAD_PATTERN = re.compile(
    r"\breserved\s+for\b|\bsignification\b|\bwithh[eo]ld\b|\bdisallow|\brefus",
    re.IGNORECASE,
)
_NOT_TITLE_PATTERN = re.compile(
    r"\b(?:passed|assents?|Speaker|President|Governor|Excellency|message"
    r"|Order in Council|Negara)\b",
    re.IGNORECASE,
)
_FLATTENED_PATTERN = re.compile(r"(?:[\s|_*#\"]|-{3,})+")
_DATE_OF_ASSENT_COLUMN = "date of assent"
_SECTION_NAME_LABEL = "Section Name:"
_MISREAD_BILL_PATTERN = re.compile(r"\bBi11\b")
_BILL_WORD = "Bill"
_MISREAD_YEAR_DIGIT = "l"
_YEAR_DIGIT = "1"
_SPACE = " "
_MAX_TITLE_LENGTH = 150
_MAX_DAYS_FROM_THIRD_READING_TO_ASSENT = 200
_MAX_DAYS_FROM_ASSENT_TO_NOTICE = 300
_MAX_DAYS_FROM_NOTICE_TO_ASSENT = 60
_NUMBER_KEY_PART_PATTERN = re.compile(r"no\d+")
_LONG_TITLE_ITEM_PATTERN = re.compile(
    r"\bAn\s+Ordinance\s+((?:to|for)\b.*?)(?=\.\s+[A-Z(]|\(\s*[ivx]{1,5}\s*\)|\.?\s*$)"
)
_QUOTED_LONG_TITLE_PATTERN = re.compile(
    r"[\"“]\s*(?:An\s+Ordinance\s+)?((?:to|for)\s[^\"“”]+)[\"”]",
    re.IGNORECASE,
)
_FIRST_READING_TEXT = "First time"
_BRACKETED_PATTERN = re.compile(r"\([^()]*\)")
_NOT_LETTER_PATTERN = re.compile(r"[^a-z]")
_LONG_TITLE_LEAD = "An Ordinance "
_A2B_ITEM_PATTERN = re.compile(
    r"^\s*(?:(?P<numeral>[ivxlc]+|\d{1,3})\.\s+)?(?P<title>\S.*?)\s*$", re.IGNORECASE
)
_A2B_LIST_START_NUMERALS = frozenset({"i", "1"})
_A2B_TRAILING_FOOTNOTE_MARK = re.compile(r"[\s*]*\*$")


@dataclass(frozen=True)
class PrintedAssent:
    printed_title: str
    printed_date: str
    assent_date: date
    assent_date_kind: BillAssentDateKind


@dataclass(frozen=True)
class UndatedPrintedAssent:
    reason: BillAssentRefusalReason
    printed_assent: PrintedAssent  # assent_date: the latest day the notice allows


# The reasons parse_undated_printed_assents gives. A refusal with one of them
# stores the latest day the notice allows, not the day of assent.
UNDATED_ASSENT_REFUSAL_REASONS = frozenset(
    {
        BillAssentRefusalReason.SEVERAL_MESSAGE_DAYS,
        BillAssentRefusalReason.NO_ASSENT_DATE_PRINTED,
    }
)


@dataclass(frozen=True)
class A2bAssents:
    printed_assents: list[PrintedAssent]
    undated_printed_assents: list[UndatedPrintedAssent]


@dataclass(frozen=True)
class NoticeAssent:
    report_id: int
    notice_sitting_date: date
    title_key: str
    printed_assent: PrintedAssent


@dataclass(frozen=True)
class AssentBill:
    bill_id: int
    title_key: str
    third_reading_dates: tuple[date, ...]
    act_publication_date: Optional[date]


@dataclass(frozen=True)
class LongTitleBill:
    bill_id: int
    long_title_key: str
    first_sitting_date: date
    third_reading_dates: tuple[date, ...]


@dataclass(frozen=True)
class BillAssentMatch:
    bill_id: int
    notice_assent: NoticeAssent


@dataclass(frozen=True)
class BillAssentRefusal:
    reason: BillAssentRefusalReason
    notice_assent: NoticeAssent
    bill_ids: tuple[int, ...]


@dataclass(frozen=True)
class BillAssentMatching:
    matches: list[BillAssentMatch]
    refusals: list[BillAssentRefusal]
    duplicate_printing_count: int


@dataclass(frozen=True)
class _PrintedDate:
    start: int
    end: int
    printed_date: str
    assent_date: date
    assent_date_kind: BillAssentDateKind
    is_shared_by_several_days: bool
    is_receipt_day: bool


@dataclass(frozen=True)
class _AssentTitleLine:
    printed_title: str
    printed_assent: Optional[PrintedAssent]  # None when no date governs the line
    is_date_shared_by_several_days: bool


@dataclass(frozen=True)
class _AssentKey:
    title_key: str
    assent_date: date


def _get_notice_text(markdown_content: str) -> str:
    section_name_start = markdown_content.find(_SECTION_NAME_LABEL)
    body_start = (
        0 if section_name_start < 0 else markdown_content.find("\n", section_name_start)
    )
    return _FLATTENED_PATTERN.sub(_SPACE, markdown_content[body_start:])


def _get_printed_date_kind(text_before: str) -> BillAssentDateKind:
    if _MESSAGE_DATE_LEAD_PATTERN.search(text_before) is not None:
        return BillAssentDateKind.MESSAGE_DAY
    return BillAssentDateKind.ASSENT_DAY


def _build_printed_date(date_match: re.Match[str]) -> date:
    return date(
        int(date_match.group(3).replace(_MISREAD_YEAR_DIGIT, _YEAR_DIGIT)),
        _MONTH_NAMES.index(date_match.group(2).lower()) + 1,
        int(date_match.group(1)),
    )


def _get_printed_dates(notice_text: str) -> list[_PrintedDate]:
    printed_dates: list[_PrintedDate] = []
    for match in _PRINTED_DATE_PATTERN.finditer(notice_text):
        text_before = notice_text[: match.start()]
        if _PASSED_DATE_LEAD_PATTERN.search(text_before) is not None:
            continue
        if _REFERENCE_DATE_LEAD_PATTERN.search(text_before) is not None:
            continue
        printed_dates.append(
            _PrintedDate(
                start=match.start(),
                end=match.end(),
                printed_date=match.group(0),
                assent_date=_build_printed_date(match),
                assent_date_kind=_get_printed_date_kind(text_before),
                is_shared_by_several_days=_DAY_LIST_END_PATTERN.search(text_before)
                is not None,
                is_receipt_day=_RECEIPT_DATE_TAIL_PATTERN.match(
                    notice_text, match.end()
                )
                is not None,
            )
        )
    return printed_dates


def _get_governing_date(
    printed_dates: list[_PrintedDate],
    notice_text: str,
    title_start: int,
    title_end: int,
    is_date_after_title: bool,
) -> Optional[_PrintedDate]:
    if not is_date_after_title:
        preceding_dates = [
            printed_date
            for printed_date in printed_dates
            if printed_date.end <= title_start
        ]
        return preceding_dates[-1] if preceding_dates else None
    following_dates = [
        printed_date
        for printed_date in printed_dates
        if printed_date.start >= title_end
    ]
    if not following_dates:
        return None
    if _TITLE_END_PATTERN.search(notice_text[title_end : following_dates[0].start]):
        return None
    return following_dates[0]


def _is_assent_lead(lead_text: str) -> bool:
    last_assent_start = max(
        (match.start() for match in _ASSENT_LEAD_PATTERN.finditer(lead_text)),
        default=-1,
    )
    last_other_start = max(
        (match.start() for match in _OTHER_LEAD_PATTERN.finditer(lead_text)),
        default=-1,
    )
    return last_assent_start >= 0 and last_other_start < last_assent_start


def _get_assent_date_kind(
    governing_date: _PrintedDate, notice_text: str, title_start: int
) -> BillAssentDateKind:
    if governing_date.is_receipt_day:
        return BillAssentDateKind.MESSAGE_DAY
    if governing_date.assent_date_kind == BillAssentDateKind.ASSENT_DAY:
        return BillAssentDateKind.ASSENT_DAY
    if _SAME_DAY_PATTERN.search(notice_text[governing_date.end : title_start]):
        return BillAssentDateKind.ASSENT_DAY
    return BillAssentDateKind.MESSAGE_DAY


def _get_assent_title_lines(markdown_content: str) -> list[_AssentTitleLine]:
    notice_text = _get_notice_text(markdown_content)
    printed_dates = _get_printed_dates(notice_text)
    is_date_after_title = _DATE_OF_ASSENT_COLUMN in notice_text.lower()
    assent_title_lines: list[_AssentTitleLine] = []
    previous_title_end = 0
    for title_end_match in _TITLE_END_PATTERN.finditer(notice_text):
        title_start = max(
            [previous_title_end]
            + [
                match.end()
                for match in _TITLE_START_PATTERN.finditer(
                    notice_text, previous_title_end, title_end_match.start()
                )
            ]
            + [
                printed_date.end
                for printed_date in printed_dates
                if previous_title_end <= printed_date.end <= title_end_match.start()
            ]
        )
        previous_title_end = title_end_match.end()
        printed_title = _TITLE_LEAD_PATTERN.sub(
            "", notice_text[title_start : title_end_match.end()]
        ).strip()
        if not printed_title[:1].isupper():
            continue
        if len(printed_title) > _MAX_TITLE_LENGTH:
            continue
        if _NOT_TITLE_PATTERN.search(printed_title) is not None:
            continue
        if not _is_assent_lead(notice_text[:title_start]):
            continue
        governing_date = _get_governing_date(
            printed_dates,
            notice_text,
            title_start,
            title_end_match.end(),
            is_date_after_title,
        )
        assent_title_lines.append(
            _AssentTitleLine(
                printed_title=printed_title,
                printed_assent=None
                if governing_date is None
                else PrintedAssent(
                    printed_title=printed_title,
                    printed_date=governing_date.printed_date,
                    assent_date=governing_date.assent_date,
                    assent_date_kind=_get_assent_date_kind(
                        governing_date, notice_text, title_start
                    ),
                ),
                is_date_shared_by_several_days=governing_date is not None
                and governing_date.is_shared_by_several_days,
            )
        )
    return assent_title_lines


def parse_printed_assents(markdown_content: str) -> list[PrintedAssent]:
    return [
        assent_title_line.printed_assent
        for assent_title_line in _get_assent_title_lines(markdown_content)
        if assent_title_line.printed_assent is not None
        and not assent_title_line.is_date_shared_by_several_days
    ]


def parse_undated_printed_assents(
    markdown_content: str, notice_sitting_date: date
) -> list[UndatedPrintedAssent]:
    undated_printed_assents: list[UndatedPrintedAssent] = []
    for assent_title_line in _get_assent_title_lines(markdown_content):
        if assent_title_line.printed_assent is None:
            undated_printed_assents.append(
                UndatedPrintedAssent(
                    reason=BillAssentRefusalReason.NO_ASSENT_DATE_PRINTED,
                    printed_assent=PrintedAssent(
                        printed_title=assent_title_line.printed_title,
                        printed_date="",
                        assent_date=notice_sitting_date,
                        assent_date_kind=BillAssentDateKind.MESSAGE_DAY,
                    ),
                )
            )
        elif assent_title_line.is_date_shared_by_several_days:
            undated_printed_assents.append(
                UndatedPrintedAssent(
                    reason=BillAssentRefusalReason.SEVERAL_MESSAGE_DAYS,
                    printed_assent=replace(
                        assent_title_line.printed_assent,
                        assent_date_kind=BillAssentDateKind.MESSAGE_DAY,
                    ),
                )
            )
    return undated_printed_assents


def _parse_a2b_date(printed_date: str) -> Optional[date]:
    date_match = _PRINTED_DATE_PATTERN.fullmatch(printed_date)
    if date_match is None:
        return None
    try:
        return _build_printed_date(date_match)
    except ValueError:
        return None


def parse_a2b_assents(
    a2b_items: list[SittingA2bItem], sitting_date: date
) -> A2bAssents:
    printed_assents: list[PrintedAssent] = []
    undated_printed_assents: list[UndatedPrintedAssent] = []
    # The list prints a date on the first line of each group ("i.") and leaves
    # the rest of the group blank, so a blank line takes the group's date.
    list_assent_date: Optional[date] = None
    for a2b_item in a2b_items:
        item_match = _A2B_ITEM_PATTERN.match(a2b_item.bill)
        if item_match is None:
            continue
        printed_title = item_match.group("title")
        printed_date = (a2b_item.date or "").strip()
        if printed_date:
            list_assent_date = _parse_a2b_date(printed_date)
        elif (item_match.group("numeral") or "").lower() in _A2B_LIST_START_NUMERALS:
            list_assent_date = None
        if list_assent_date is None:
            undated_printed_assents.append(
                UndatedPrintedAssent(
                    reason=BillAssentRefusalReason.NO_ASSENT_DATE_PRINTED,
                    printed_assent=PrintedAssent(
                        printed_title=printed_title,
                        printed_date=printed_date,
                        assent_date=sitting_date,
                        assent_date_kind=BillAssentDateKind.MESSAGE_DAY,
                    ),
                )
            )
            continue
        printed_assents.append(
            PrintedAssent(
                printed_title=printed_title,
                printed_date=printed_date,
                assent_date=list_assent_date,
                assent_date_kind=BillAssentDateKind.ASSENT_DAY,
            )
        )
    return A2bAssents(printed_assents, undated_printed_assents)


def get_printed_assent_title_key(printed_title: str) -> str:
    return get_bill_title_key(_MISREAD_BILL_PATTERN.sub(_BILL_WORD, printed_title))


def get_a2b_assent_title_key(printed_title: str) -> str:
    # A footnote mark follows some Supply Bill lines ("Supply Bill*"). The stored
    # title keeps it, and only the key leaves it out.
    return get_printed_assent_title_key(
        _A2B_TRAILING_FOOTNOTE_MARK.sub("", printed_title)
    )


def get_long_title_key(long_title: str) -> str:
    return _NOT_LETTER_PATTERN.sub(
        "",
        _BRACKETED_PATTERN.sub("", long_title.removeprefix(_LONG_TITLE_LEAD)).lower(),
    )


def parse_printed_long_title_assents(markdown_content: str) -> list[PrintedAssent]:
    notice_text = _get_notice_text(markdown_content)
    printed_dates = _get_printed_dates(notice_text)
    printed_assents: list[PrintedAssent] = []
    for item_match in _LONG_TITLE_ITEM_PATTERN.finditer(notice_text):
        governing_date = _get_governing_date(
            printed_dates,
            notice_text,
            item_match.start(),
            item_match.end(),
            is_date_after_title=False,
        )
        if governing_date is None or governing_date.is_shared_by_several_days:
            continue
        if not _is_assent_lead(notice_text[: item_match.start()]):
            continue
        printed_assents.append(
            PrintedAssent(
                printed_title=_LONG_TITLE_LEAD + item_match.group(1).strip(),
                printed_date=governing_date.printed_date,
                assent_date=governing_date.assent_date,
                assent_date_kind=_get_assent_date_kind(
                    governing_date, notice_text, item_match.start()
                ),
            )
        )
    return printed_assents


def get_first_reading_long_title_key(
    reading_markdown_contents: list[str],
) -> Optional[str]:
    for markdown_content in reading_markdown_contents:
        first_reading_start = markdown_content.find(_FIRST_READING_TEXT)
        if first_reading_start < 0:
            continue
        long_title_keys = {
            get_long_title_key(long_title)
            for long_title in _QUOTED_LONG_TITLE_PATTERN.findall(
                markdown_content[:first_reading_start]
            )
        }
        return long_title_keys.pop() if len(long_title_keys) == 1 else None
    return None


def _get_unnumbered_title_key(title_key: str) -> str:
    return _NUMBER_KEY_PART_PATTERN.sub("", title_key)


def _is_within_assent_window(third_reading_date: date, assent_date: date) -> bool:
    return (
        third_reading_date
        <= assent_date
        <= third_reading_date + timedelta(days=_MAX_DAYS_FROM_THIRD_READING_TO_ASSENT)
    )


def _get_assent_dates_in_window(
    assent_bill: AssentBill,
    third_reading_date: date,
    title_key_to_assent_dates: dict[str, list[date]],
) -> list[date]:
    return [
        assent_date
        for assent_date in title_key_to_assent_dates.get(assent_bill.title_key, [])
        if _is_within_assent_window(third_reading_date, assent_date)
    ]


def _get_first_assent_key(
    assent_bill: AssentBill, title_key_to_assent_dates: dict[str, list[date]]
) -> Optional[_AssentKey]:
    assent_dates = _get_assent_dates_in_window(
        assent_bill, max(assent_bill.third_reading_dates), title_key_to_assent_dates
    )
    if not assent_dates:
        return None
    return _AssentKey(assent_bill.title_key, min(assent_dates))


def _has_unprinted_numbered_sibling(
    assent_key: _AssentKey,
    unnumbered_title_key_to_bills: dict[str, list[AssentBill]],
    title_key_to_assent_dates: dict[str, list[date]],
) -> bool:
    if _NUMBER_KEY_PART_PATTERN.search(assent_key.title_key) is not None:
        return False
    return any(
        sibling_bill.title_key != assent_key.title_key
        and _is_within_assent_window(third_reading_date, assent_key.assent_date)
        and not _get_assent_dates_in_window(
            sibling_bill, third_reading_date, title_key_to_assent_dates
        )
        for sibling_bill in unnumbered_title_key_to_bills.get(assent_key.title_key, [])
        for third_reading_date in sibling_bill.third_reading_dates
    )


def _is_assent_after_act_publication(
    assent_bill: AssentBill, assent_date: date
) -> bool:
    return (
        assent_bill.act_publication_date is not None
        and assent_date > assent_bill.act_publication_date
    )


def _is_assent_near_notice(notice_assent: NoticeAssent) -> bool:
    return (
        notice_assent.notice_sitting_date
        - timedelta(days=_MAX_DAYS_FROM_ASSENT_TO_NOTICE)
        <= notice_assent.printed_assent.assent_date
        <= notice_assent.notice_sitting_date
        + timedelta(days=_MAX_DAYS_FROM_NOTICE_TO_ASSENT)
    )


def _get_refusal_reason(
    assent_key: _AssentKey,
    claiming_bills: list[AssentBill],
    unnumbered_title_key_to_bills: dict[str, list[AssentBill]],
    title_key_to_assent_dates: dict[str, list[date]],
) -> Optional[BillAssentRefusalReason]:
    if not claiming_bills:
        return BillAssentRefusalReason.NO_BILL_PASSED_BEFORE
    if len(claiming_bills) > 1:
        return BillAssentRefusalReason.SEVERAL_BILLS
    if _has_unprinted_numbered_sibling(
        assent_key, unnumbered_title_key_to_bills, title_key_to_assent_dates
    ):
        return BillAssentRefusalReason.NUMBERED_SIBLING_UNPRINTED
    if _is_assent_after_act_publication(claiming_bills[0], assent_key.assent_date):
        return BillAssentRefusalReason.ASSENT_AFTER_ACT_PUBLISHED
    return None


def _get_near_notice_assents(notice_assents: list[NoticeAssent]) -> list[NoticeAssent]:
    return [
        notice_assent
        for notice_assent in notice_assents
        if _is_assent_near_notice(notice_assent)
    ]


def _get_far_from_notice_refusals(
    notice_assents: list[NoticeAssent],
) -> list[BillAssentRefusal]:
    return [
        BillAssentRefusal(
            reason=BillAssentRefusalReason.ASSENT_DATE_FAR_FROM_NOTICE,
            notice_assent=notice_assent,
            bill_ids=(),
        )
        for notice_assent in notice_assents
        if not _is_assent_near_notice(notice_assent)
    ]


def get_bill_assent_matching(
    notice_assents: list[NoticeAssent], assent_bills: list[AssentBill]
) -> BillAssentMatching:
    near_notice_assents = _get_near_notice_assents(notice_assents)
    refusals = _get_far_from_notice_refusals(notice_assents)
    assent_key_to_notice_assents: dict[_AssentKey, list[NoticeAssent]] = defaultdict(
        list
    )
    for notice_assent in sorted(
        near_notice_assents,
        key=lambda notice_assent: (
            notice_assent.notice_sitting_date,
            notice_assent.report_id,
        ),
    ):
        assent_key_to_notice_assents[
            _AssentKey(
                notice_assent.title_key, notice_assent.printed_assent.assent_date
            )
        ].append(notice_assent)
    title_key_to_assent_dates: dict[str, list[date]] = defaultdict(list)
    for assent_key in assent_key_to_notice_assents:
        title_key_to_assent_dates[assent_key.title_key].append(assent_key.assent_date)
    unnumbered_title_key_to_bills: dict[str, list[AssentBill]] = defaultdict(list)
    assent_key_to_claiming_bills: dict[_AssentKey, list[AssentBill]] = defaultdict(list)
    for assent_bill in assent_bills:
        if not assent_bill.third_reading_dates:
            continue
        unnumbered_title_key_to_bills[
            _get_unnumbered_title_key(assent_bill.title_key)
        ].append(assent_bill)
        first_assent_key = _get_first_assent_key(assent_bill, title_key_to_assent_dates)
        if first_assent_key is not None:
            assent_key_to_claiming_bills[first_assent_key].append(assent_bill)
    matches: list[BillAssentMatch] = []
    for assent_key, key_notice_assents in assent_key_to_notice_assents.items():
        claiming_bills = assent_key_to_claiming_bills[assent_key]
        refusal_reason = _get_refusal_reason(
            assent_key,
            claiming_bills,
            unnumbered_title_key_to_bills,
            title_key_to_assent_dates,
        )
        if refusal_reason is not None:
            refusals.append(
                BillAssentRefusal(
                    reason=refusal_reason,
                    notice_assent=key_notice_assents[0],
                    bill_ids=tuple(
                        claiming_bill.bill_id for claiming_bill in claiming_bills
                    ),
                )
            )
            continue
        matches.append(
            BillAssentMatch(claiming_bills[0].bill_id, key_notice_assents[0])
        )
    return BillAssentMatching(
        matches=matches,
        refusals=refusals,
        duplicate_printing_count=len(near_notice_assents)
        - len(assent_key_to_notice_assents),
    )


def get_undated_assent_refusal(
    reason: BillAssentRefusalReason,
    notice_assent: NoticeAssent,
    assent_bills: list[AssentBill],
) -> BillAssentRefusal:
    return BillAssentRefusal(
        reason=reason,
        notice_assent=notice_assent,
        bill_ids=tuple(
            assent_bill.bill_id
            for assent_bill in assent_bills
            if assent_bill.title_key == notice_assent.title_key
            and any(
                _is_within_assent_window(
                    third_reading_date, notice_assent.printed_assent.assent_date
                )
                for third_reading_date in assent_bill.third_reading_dates
            )
        ),
    )


def _get_long_title_refusal_reason(
    notice_assent: NoticeAssent,
    claiming_bills: list[LongTitleBill],
    taken_bill_ids: set[int],
) -> Optional[BillAssentRefusalReason]:
    if not claiming_bills:
        return BillAssentRefusalReason.LONG_TITLE_OF_NO_BILL
    if len(claiming_bills) > 1:
        return BillAssentRefusalReason.LONG_TITLE_OF_SEVERAL_BILLS
    if not claiming_bills[0].third_reading_dates or not _is_within_assent_window(
        max(claiming_bills[0].third_reading_dates),
        notice_assent.printed_assent.assent_date,
    ):
        return BillAssentRefusalReason.LONG_TITLE_BILL_NOT_PASSED_BEFORE
    if claiming_bills[0].bill_id in taken_bill_ids:
        return BillAssentRefusalReason.LONG_TITLE_BILL_TAKEN
    return None


def get_long_title_assent_matching(
    notice_assents: list[NoticeAssent],
    long_title_bills: list[LongTitleBill],
    title_matched_bill_ids: set[int],
) -> BillAssentMatching:
    refusals = _get_far_from_notice_refusals(notice_assents)
    matches: list[BillAssentMatch] = []
    taken_bill_ids = set(title_matched_bill_ids)
    for notice_assent in sorted(
        _get_near_notice_assents(notice_assents),
        key=lambda notice_assent: (
            notice_assent.printed_assent.assent_date,
            notice_assent.report_id,
        ),
    ):
        claiming_bills = [
            long_title_bill
            for long_title_bill in long_title_bills
            if long_title_bill.long_title_key == notice_assent.title_key
            and long_title_bill.first_sitting_date
            <= notice_assent.printed_assent.assent_date
        ]
        refusal_reason = _get_long_title_refusal_reason(
            notice_assent, claiming_bills, taken_bill_ids
        )
        if refusal_reason is not None:
            refusals.append(
                BillAssentRefusal(
                    reason=refusal_reason,
                    notice_assent=notice_assent,
                    bill_ids=tuple(
                        claiming_bill.bill_id for claiming_bill in claiming_bills
                    ),
                )
            )
            continue
        taken_bill_ids.add(claiming_bills[0].bill_id)
        matches.append(BillAssentMatch(claiming_bills[0].bill_id, notice_assent))
    return BillAssentMatching(
        matches=matches, refusals=refusals, duplicate_printing_count=0
    )
