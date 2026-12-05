import re
from dataclasses import dataclass, replace
from datetime import date, timedelta
from enum import StrEnum
from typing import Optional

from enums import (
    LeaveEntryFormat,
    LeaveNameSource,
    LeaveSectionWording,
    LeaveYearSource,
)
from schemas.leave_date_misprint import LeaveDateMisprint
from schemas.leave_heading_year import LeaveHeadingYear
from schemas.leave_line_reading import LeaveLineReading
from utils.leave_entry import (
    MONTH_NAME_TO_NUMBER,
    DayAndMonth,
    LeaveDates,
    LeaveEntry,
    get_candidate_years,
    get_nearest_leave_dates,
    get_nearest_year_dates,
)
from utils.names import TITLE_PREFIXES, strip_title

_SECTION_HEADING_RE = re.compile(
    r"^#*\s*(?:\*\*)?\s*permission\s+to\s+members?\s+(?:to\s+)?be\s+absent\s*(?:\*\*)?\s*:?\s*(?:\*\*)?\s*(?:Under\s+the\s+provisions?\b.*)?$",
    re.IGNORECASE,
)
_HEADING_WORDS_RE = re.compile(
    r"permission\s+to\s+(?:the\s+)?members?\s+(?:to\s+)?(?:be|remain)\s+(?:or\s+to\s+remain\s+)?absent",
    re.IGNORECASE,
)
_GRANTING_WORDS_RE = re.compile(
    r"(?:granted|given)\s+permission[^\n]{0,200}?\b(?:be|remain)\b[^\n]{0,20}?\babsent\b",
    re.IGNORECASE,
)
_WEEKDAY_PATTERN = r"(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)"
_GRANTED_SENTENCE_RE = re.compile(
    rf"granted\s+permission\s+(?!(?:to\s+)?the\s+(?:following|members\s+listed\s+below)\b)(?:to\s+)?(?P<who>.+?),?\s+to\s+(?:be|remain)\b(?:\s+or\s+to\s+remain)?\s+absent\b"
    rf"[^0-9]*?(?:on\s+)?(?:{_WEEKDAY_PATTERN},?\s*)?(?:the\s+)?(?P<dates>\d.*?)[.\s]*$",
    re.IGNORECASE,
)
_OFFICE_AND_NAME_IN_BRACKET_RE = re.compile(
    r"^the\s+(?P<office>[^()]+?)\s*\(\s*(?P<name>[^()]+?)\s*\)$", re.IGNORECASE
)
_SIGNATURE_LINE_RE = re.compile(r"^\|?\s*_?(?:Deputy )?Speaker")
_CAPITAL_SIGNATURE_LINE_RE = re.compile(r"^\|\s*\|?\s*\(?[A-Z .]{6,}\)?,?\s*$")
_GLUED_BOLD_HEADING_RE = re.compile(r"\s*\*\*[A-Z].*$")
_NUMBERED_ITEM_LINE_RE = re.compile(r"^\([ivxlc]+\)\s")
_LIST_MARK_HEADING_LINE_RE = re.compile(r"^\|[\s|]*[+*]\s*[A-Z][A-Z ,'()&-]*[A-Z)]$")
_PREAMBLE_LINE_RE = re.compile(
    r"^(?:Under the provisions?\b|The following Member|\*\*Mr Speaker|Mr Speaker|I have|---)"
)
_CONSTITUENCY_BRACKET_RE = re.compile(r"\([^)]*\)")
_MONTH_PATTERN = r"(?:January|February|March|April|May|June|July|August|September|October|November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept|Sep|Oct|Nov|Dec)\.?"
_DAY_PATTERN = r"(?<!\d)\d{1,2}(?:\s?(?:st|nd|rd|th))?"
_RANGE_RE = re.compile(
    rf"(?:(?:from|on)\s+)?(?P<start>(?P<start_day>{_DAY_PATTERN})(?:\s+(?P<start_month>{_MONTH_PATTERN}))?(?:,?\s*(?P<start_year>\d{{4}}))?)"
    rf"\s*,?\s+to\s+(?P<end>(?P<end_day>{_DAY_PATTERN})(?:\s+(?P<end_month>{_MONTH_PATTERN}))?(?:,?\s*(?P<end_year>\d{{4}}))?)",
    re.IGNORECASE,
)
_ALTERNATION_SEPARATOR = "|"
_NUMBER_WORD_TO_COUNT = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
}
_NUMBER_WORD_PATTERN = _ALTERNATION_SEPARATOR.join(_NUMBER_WORD_TO_COUNT)
_DURATION_START_PATTERN = rf"(?:for\s+(?:a\s+period\s+of\s+)?)?(?:\d+|{_NUMBER_WORD_PATTERN})\s+(?:day|week|month|year)s?\b"
_DATE_PART_START_RE = re.compile(
    rf"(?:\s*-+\s*|\s*[–—]\s*|,\s*|\s+)(?=from\b|during\b|on\s+{_DAY_PATTERN}|{_DURATION_START_PATTERN}|{_DAY_PATTERN}\s*(?:{_MONTH_PATTERN}|to\b|and\b|,))",
    re.IGNORECASE,
)
_DAY_LIST_RE = re.compile(
    rf"(?:on\s+)?(?P<days>{_DAY_PATTERN}(?:\s*(?:,|and)\s*{_DAY_PATTERN})+)\s+(?P<month>{_MONTH_PATTERN}),?\s*(?P<year>\d{{4}})",
    re.IGNORECASE,
)
_SINGLE_DAY_RE = re.compile(
    rf"^(?:on\s+)?(?P<days>{_DAY_PATTERN})\s+(?P<month>{_MONTH_PATTERN}),?\s*(?P<year>\d{{4}})",
    re.IGNORECASE,
)
_DAY_ITEM_RE = re.compile(
    rf"(?:on\s+)?(?P<days>{_DAY_PATTERN}(?:\s*(?:,|and)\s*{_DAY_PATTERN})*)\s+(?P<month>{_MONTH_PATTERN})(?:,?\s*(?P<year>\d{{4}}))?",
    re.IGNORECASE,
)
_MIN_MIXED_ITEM_COUNT = 2
_DURING_MONTHS_RE = re.compile(
    rf"^during\s+(?P<start>(?P<start_month>{_MONTH_PATTERN}),?\s+(?P<start_year>\d{{4}}))"
    rf"(?:\s+and\s+(?P<end>(?P<end_month>{_MONTH_PATTERN}),?\s+(?P<end_year>\d{{4}})))?[.;]?$",
    re.IGNORECASE,
)
_MONTH_END_PHRASE_RE = re.compile(
    rf"^from\s+(?P<start>(?P<start_day>{_DAY_PATTERN})\s+(?P<start_month>{_MONTH_PATTERN}))"
    rf"\s+to\s+(?P<end>the\s+(?P<phrase>end|first\s+week)\s+(?:of|in)\s+(?P<end_month>{_MONTH_PATTERN}),?\s+(?P<end_year>\d{{4}}))[.;]?$",
    re.IGNORECASE,
)
_FIRST_WEEK_LAST_DAY = 7
_OPEN_ENDED_GRANT_RE = re.compile(
    r"\ball\s+future\s+(?:[A-Za-z]+\s+)?sittings\b.*?(?P<end_words>until\s+such\s+time\s+as\s+(?:he|she)\s+is\s+able\s+to\s+be\s+present)",
    re.IGNORECASE,
)
_PRINTED_START_DATE_RE = re.compile(
    rf"(?P<start>(?P<day>{_DAY_PATTERN})\s+(?P<month>{_MONTH_PATTERN}),?\s+(?P<year>\d{{4}}))",
    re.IGNORECASE,
)
_END_PHRASE = "end"


class _DurationUnit(StrEnum):
    DAY = "day"
    WEEK = "week"
    MONTH = "month"
    YEAR = "year"


_DAYS_IN_WEEK = 7
_MONTHS_IN_YEAR = 12
_DURATION_COUNT_PATTERN = rf"(?:for\s+(?:a\s+period\s+of\s+)?)?(?P<count>\d+|{_NUMBER_WORD_PATTERN})\s+(?P<unit>day|week|month|year)s?,?\s+"
_DURATION_COUNT_RE = re.compile(_DURATION_COUNT_PATTERN, re.IGNORECASE)
_DURATION_RE = re.compile(
    rf"{_DURATION_COUNT_PATTERN}(?:commencing\s+)?from\s+(?:the\s+)?(?P<day>{_DAY_PATTERN})(?:\s+of)?\s+(?P<month>{_MONTH_PATTERN})(?:,?\s*(?P<year>\d{{4}}))?",
    re.IGNORECASE,
)
_FROM_ONLY_RE = re.compile(
    rf"^from\s+(?P<day>{_DAY_PATTERN})\s+(?P<month>{_MONTH_PATTERN}),?\s*(?P<year>\d{{4}})",
    re.IGNORECASE,
)
_DAY_RE = re.compile(_DAY_PATTERN)
_DATE_LEFTOVER_RE = re.compile(
    r"^[\s,.;]*(?:and[\s,.;]*(?:from[\s,.;]*)?)*$", re.IGNORECASE
)
_ITALIC_LINE_RE = re.compile(r"^\|\s*_(?P<text>[^|]*?)_\s*$")
_ENTRY_BREAK_RE = re.compile(r"(?<=\.)\s+(?=\S)|(?<=\d(?:st|nd|rd|th))\s+(?=\S)")
_TRAILING_TEXT_RE = re.compile(r"\.\s+\S|\s+\((?=[a-z]{4})")
_NON_DIGIT_RE = re.compile(r"\D")
_DIGIT_RE = re.compile(r"\d")
_NAME_TRAILING_CHARACTERS = ".,-_ "
_OFFICE_OPENING = ","
_SEPARATOR_DASH_RE = re.compile(
    r"(?<=\s)[-–—]+(?=\s+[a-z(])|(?<=\S)[-–—]+(?=\s+[a-z]{5})"
)
_OFFICE_TRAILING_CHARACTERS = ",-. "
_PERIOD = "."
_SPACE = " "
_LINE_SEPARATOR = "\n"
_BOLD_MARKER = "**"
_TABLE_CELL_SEPARATOR = "|"
_TABLE_CELL_STRIP_CHARACTERS = " |"
_TABLE_DATE_COLUMN_COUNT = 2
_SECTION_END_PREFIXES = ("#", "[")
_EMPHASIS_MARKS = "_*"
_YEARS_IN_CENTURY = 100
_FULL_YEAR_DIGIT_COUNT = 4
_TABLE_DATE_PATTERN = rf"\d{{1,2}}\s*{_MONTH_PATTERN}(?:\s+\d{{2}}(?:\d{{2}})?)?"
_TABLE_ROW_RE = re.compile(
    rf"^\s*(?:\|\s*)*(?:(?P<name>[^|]*?)\s*\|\s*)?(?P<from>{_TABLE_DATE_PATTERN})\s*\|\s*(?P<to>{_TABLE_DATE_PATTERN}|-+|–|—)"
    rf"(?:\s*\|\s*(?P<second_from>{_TABLE_DATE_PATTERN})\s*\|\s*(?P<second_to>{_TABLE_DATE_PATTERN}))?\s*\|?\s*$",
    re.IGNORECASE,
)
_ITALIC_TABLE_ROW_RE = re.compile(
    rf"^\|\s*_(?:(?P<name>[^|]*?)\s+)?(?P<from>{_TABLE_DATE_PATTERN})\s+(?P<to>{_TABLE_DATE_PATTERN})_\s*$",
    re.IGNORECASE,
)
_GLUED_DAY_AND_MONTH_RE = re.compile(r"(?<=\d)(?=[A-Za-z])")
_FIRST_TABLE_RANGE = ("from", "to")
_SECOND_TABLE_FROM_GROUP = "second_from"
_SECOND_TABLE_TO_GROUP = "second_to"
_SECOND_TABLE_RANGE = (_SECOND_TABLE_FROM_GROUP, _SECOND_TABLE_TO_GROUP)
_TABLE_HEADING_YEAR_RE = re.compile(
    r"\(?(\d{4})(?:/(\d{4}(?!\d)|\d{2}(?=\d{4}|\D|$)))?\)?"
)
_TABLE_HEADING_NOISE_RE = re.compile(r"[|\s]+")
_TABLE_SPACER_RE = re.compile(r"^[|\s_]*$")
_TABLE_HEADING_FRAGMENT_RE = re.compile(r"^\(?\d{4}(?:/\d{2,4})?\)?\s*\*{0,2}$")
_TABLE_DATE_TOKEN_RE = re.compile(r"\b\d{1,2}\s+[A-Za-z]")
_ONE_DAY_MARK_RE = re.compile(r"^(?:-+|–|—)$")
_MAX_CUT_COPY_LINES = 3
_BARE_DAYS_TABLE_ROW_RE = re.compile(
    r"^\s*(?:\|\s*)*(?P<name>[^|\d]*?)\s*\|[\s|]*(?P<from>\d{1,2})[\s|]+(?P<to>\d{1,2})[\s|]*$"
)


def _get_misprint_pattern(leave_date_misprint: LeaveDateMisprint) -> str:
    return rf"(?<!\w){re.escape(leave_date_misprint.printed)}(?!\w)"


def get_listed_leave_date_misprints(
    date_text: str, leave_date_misprints: list[LeaveDateMisprint]
) -> list[LeaveDateMisprint]:
    return [
        leave_date_misprint
        for leave_date_misprint in leave_date_misprints
        if re.search(_get_misprint_pattern(leave_date_misprint), date_text)
    ]


def apply_leave_date_misprints(
    date_text: str, leave_date_misprints: list[LeaveDateMisprint]
) -> str:
    for leave_date_misprint in leave_date_misprints:
        date_text = re.sub(
            _get_misprint_pattern(leave_date_misprint),
            leave_date_misprint.reading,
            date_text,
        )
    return date_text


def _is_section_end(line: str, is_entry_seen: bool) -> bool:
    if line.startswith(_SECTION_END_PREFIXES):
        return True
    if _SIGNATURE_LINE_RE.match(line):
        return True
    if _CAPITAL_SIGNATURE_LINE_RE.match(line):
        return True
    if _NUMBERED_ITEM_LINE_RE.match(line):
        return True
    if _LIST_MARK_HEADING_LINE_RE.match(line):
        return True
    return is_entry_seen and line.startswith(_BOLD_MARKER)


def _join_wrapped_lines(lines: list[str]) -> list[str]:
    joined_lines: list[str] = []
    is_prose_entry_open = False
    for line in lines:
        if _TABLE_CELL_SEPARATOR in line:
            joined_lines.append(line)
            is_prose_entry_open = False
            continue
        if strip_title(line) != line or _CONSTITUENCY_BRACKET_RE.search(line):
            joined_lines.append(line)
            is_prose_entry_open = True
            continue
        if is_prose_entry_open:
            joined_lines[-1] += _SPACE + line
            continue
        joined_lines.append(line)
    return joined_lines


def _get_spaced_text(text: str) -> str:
    return _SPACE.join(text.split())


def _get_cut_copy_length(lines: list[str], start: int) -> int:
    for run_length in range(1, _MAX_CUT_COPY_LINES + 1):
        following_index = start + run_length
        if following_index >= len(lines):
            return 0
        if any(
            _TABLE_CELL_SEPARATOR in line for line in lines[start : following_index + 1]
        ):
            return 0
        run_text = _get_spaced_text(_SPACE.join(lines[start:following_index]))
        following_text = _get_spaced_text(lines[following_index])
        if len(run_text) < len(following_text) and following_text.startswith(run_text):
            return run_length
    return 0


def _drop_cut_copies(lines: list[str]) -> list[str]:
    kept_lines: list[str] = []
    index = 0
    while index < len(lines):
        cut_copy_length = _get_cut_copy_length(lines, index)
        if cut_copy_length > 0:
            index += cut_copy_length
            continue
        kept_lines.append(lines[index])
        index += 1
    return kept_lines


def get_leave_section_wordings(markdown_content: str) -> list[LeaveSectionWording]:
    leave_section_wordings = []
    if _HEADING_WORDS_RE.search(markdown_content):
        leave_section_wordings.append(LeaveSectionWording.HEADING_WORDS)
    if _GRANTING_WORDS_RE.search(markdown_content):
        leave_section_wordings.append(LeaveSectionWording.GRANTING_SENTENCE)
    return leave_section_wordings


def _get_one_member_granted_sentence(line: str) -> Optional[re.Match[str]]:
    granted_sentence = _GRANTED_SENTENCE_RE.search(line)
    if granted_sentence is None:
        return None
    # NOTE: a sentence with two constituency brackets names two Members and stays
    # unread, or the second Member would be stored as the first one's office.
    if len(_CONSTITUENCY_BRACKET_RE.findall(granted_sentence.group("who"))) > 1:
        return None
    return granted_sentence


def get_leave_sections(markdown_content: str) -> list[list[str]]:
    sections: list[list[str]] = []
    section_lines: Optional[list[str]] = None
    is_entry_seen = False
    for markdown_line in markdown_content.split(_LINE_SEPARATOR):
        line = markdown_line.strip()
        if _SECTION_HEADING_RE.match(line):
            if section_lines is not None:
                sections.append(section_lines)
            section_lines = []
            is_entry_seen = False
            continue
        if section_lines is None:
            continue
        if not line:
            continue
        if (
            _PREAMBLE_LINE_RE.match(line)
            and _get_one_member_granted_sentence(line) is None
        ):
            continue
        if _is_section_end(line, is_entry_seen):
            sections.append(section_lines)
            section_lines = None
            continue
        glued_heading = (
            None
            if _TABLE_CELL_SEPARATOR in line or line.startswith(_BOLD_MARKER)
            else _GLUED_BOLD_HEADING_RE.search(line)
        )
        if glued_heading is not None:
            entry_text = line[: glued_heading.start()].strip()
            if entry_text:
                section_lines.append(entry_text)
            sections.append(section_lines)
            section_lines = None
            continue
        section_lines.append(line)
        is_entry_seen = True
    if section_lines is not None:
        sections.append(section_lines)
    return [_drop_cut_copies(_join_wrapped_lines(lines)) for lines in sections if lines]


@dataclass(frozen=True)
class _ProseEntryParts:
    printed_name: str
    office_printed: Optional[str]
    is_office_after_comma: bool
    printed_line: str
    reading_line: str
    date_text: str
    date_text_offset: int


@dataclass(frozen=True)
class _PrintingDates:
    entry_format: LeaveEntryFormat
    printed_from: Optional[str]
    printed_to: Optional[str]
    leave_dates: Optional[LeaveDates]
    year_source: Optional[LeaveYearSource]
    end_text: Optional[str]


@dataclass(frozen=True)
class _DateItemTexts:
    start_day: str
    start_month: Optional[str]
    start_year: Optional[str]
    end_day: str
    end_month: Optional[str]
    end_year: Optional[str]


@dataclass(frozen=True)
class _RangeParts:
    match: re.Match
    is_start_month_printed: bool
    start_day: int
    start_month: int
    start_year: Optional[int]
    end_day: int
    end_month: int
    end_year: Optional[int]


@dataclass(frozen=True)
class _RangeYears:
    start_year: Optional[int]
    end_year: Optional[int]


_UNREAD_PRINTING = _PrintingDates(LeaveEntryFormat.UNREAD, None, None, None, None, None)
_NO_RANGE_YEARS = _RangeYears(None, None)


def _get_office_printed(text_after_bracket: str) -> Optional[str]:
    return text_after_bracket.strip(_OFFICE_TRAILING_CHARACTERS) or None


def _get_label_end(line: str, label_start: int, cut_start: int) -> int:
    label_end = cut_start
    for separator_dash in _SEPARATOR_DASH_RE.finditer(line, label_start, cut_start):
        label_end = separator_dash.start()
    return label_end


def _build_prose_entry_parts(
    line: str, leave_date_misprints: list[LeaveDateMisprint]
) -> Optional[_ProseEntryParts]:
    reading_line = apply_leave_date_misprints(line, leave_date_misprints)
    title_length = len(line) - len(strip_title(line))
    bracket = _CONSTITUENCY_BRACKET_RE.search(line, title_length)
    search_start = title_length if bracket is None else bracket.end()
    match = _DATE_PART_START_RE.search(reading_line, search_start)
    if match is None:
        if bracket is None:
            return None
        printed_name = line[: bracket.start()].rstrip(_NAME_TRAILING_CHARACTERS).strip()
        if _DIGIT_RE.search(printed_name):
            return None
        return _ProseEntryParts(
            printed_name=printed_name,
            office_printed=_get_office_printed(line[bracket.end() :]),
            is_office_after_comma=line[bracket.end() :].startswith(_OFFICE_OPENING),
            printed_line=line,
            reading_line=reading_line,
            date_text="",
            date_text_offset=len(line),
        )
    # NOTE: a misprint before the cut would shift the offsets, so that line goes to UNREAD and no name or office is altered
    if reading_line[: match.start()] != line[: match.start()]:
        return None
    label_end = _get_label_end(line, search_start, match.start())
    name_end = label_end if bracket is None else bracket.start()
    printed_name = line[:name_end].rstrip(_NAME_TRAILING_CHARACTERS).strip()
    if _DIGIT_RE.search(printed_name):
        return None
    text_after_bracket = "" if bracket is None else line[bracket.end() : label_end]
    date_text_with_margin = reading_line[match.end() :]
    margin_length = len(date_text_with_margin) - len(date_text_with_margin.lstrip())
    return _ProseEntryParts(
        printed_name=printed_name,
        office_printed=_get_office_printed(text_after_bracket),
        is_office_after_comma=text_after_bracket.startswith(_OFFICE_OPENING),
        printed_line=line,
        reading_line=reading_line,
        date_text=date_text_with_margin.strip().rstrip(_PERIOD),
        date_text_offset=match.end() + margin_length,
    )


def _has_date_text_left(date_text: str, matches: list[re.Match]) -> bool:
    remaining_parts = []
    position = 0
    for match in matches:
        remaining_parts.append(date_text[position : match.start()])
        position = match.end()
    remaining_parts.append(date_text[position:])
    return _DATE_LEFTOVER_RE.match("".join(remaining_parts)) is None


def _get_month(month_text: str) -> int:
    return MONTH_NAME_TO_NUMBER[month_text.rstrip(_PERIOD).lower()]


def _get_printed_month(month_text: Optional[str]) -> Optional[int]:
    if month_text is None:
        return None
    return _get_month(month_text)


def _get_day(day_text: str) -> int:
    return int(_NON_DIGIT_RE.sub("", day_text))


def _get_printed_year(year_text: Optional[str]) -> Optional[int]:
    if year_text is None:
        return None
    return int(year_text)


def _build_date_item_texts(match: re.Match) -> _DateItemTexts:
    if match.re is _DAY_ITEM_RE:
        first_day = _DAY_RE.findall(match.group("days"))[0]
        return _DateItemTexts(
            first_day,
            match.group("month"),
            match.group("year"),
            first_day,
            match.group("month"),
            match.group("year"),
        )
    return _DateItemTexts(
        match.group("start_day"),
        match.group("start_month"),
        match.group("start_year"),
        match.group("end_day"),
        match.group("end_month"),
        match.group("end_year"),
    )


def _get_end_month(
    date_item_texts: _DateItemTexts, later_range_parts: Optional[_RangeParts]
) -> Optional[int]:
    printed_end_month = _get_printed_month(date_item_texts.end_month)
    if printed_end_month is not None:
        return printed_end_month
    if later_range_parts is None:
        return None
    return later_range_parts.start_month


def _get_range_end_year(
    printed_start_year: Optional[int],
    printed_end_year: Optional[int],
    is_end_earlier: bool,
    end_month: int,
    later_range_parts: Optional[_RangeParts],
) -> Optional[int]:
    if printed_end_year is not None:
        return printed_end_year
    if printed_start_year is not None:
        return printed_start_year + 1 if is_end_earlier else printed_start_year
    if later_range_parts is None:
        return None
    if later_range_parts.start_year is None:
        return None
    if end_month > later_range_parts.start_month:
        return later_range_parts.start_year - 1
    return later_range_parts.start_year


def _build_range_years(
    date_item_texts: _DateItemTexts,
    start_day: int,
    start_month: int,
    end_day: int,
    end_month: int,
    later_range_parts: Optional[_RangeParts],
) -> Optional[_RangeYears]:
    printed_start_year = _get_printed_year(date_item_texts.start_year)
    is_end_earlier = (end_month, end_day) < (start_month, start_day)
    end_year = _get_range_end_year(
        printed_start_year,
        _get_printed_year(date_item_texts.end_year),
        is_end_earlier,
        end_month,
        later_range_parts,
    )
    if end_year is None:
        return None
    if printed_start_year is not None:
        return _RangeYears(printed_start_year, end_year)
    return _RangeYears(end_year - 1 if is_end_earlier else end_year, end_year)


def _build_range_parts(date_matches: list[re.Match]) -> Optional[list[_RangeParts]]:
    date_items_texts = [_build_date_item_texts(match) for match in date_matches]
    is_year_printed = any(
        date_item_texts.start_year is not None or date_item_texts.end_year is not None
        for date_item_texts in date_items_texts
    )
    range_parts_in_reverse: list[_RangeParts] = []
    later_range_parts: Optional[_RangeParts] = None
    for match, date_item_texts in zip(
        reversed(date_matches), reversed(date_items_texts)
    ):
        end_month = _get_end_month(date_item_texts, later_range_parts)
        if end_month is None:
            return None
        printed_start_month = _get_printed_month(date_item_texts.start_month)
        start_month = end_month if printed_start_month is None else printed_start_month
        start_day = _get_day(date_item_texts.start_day)
        end_day = _get_day(date_item_texts.end_day)
        range_years = (
            _build_range_years(
                date_item_texts,
                start_day,
                start_month,
                end_day,
                end_month,
                later_range_parts,
            )
            if is_year_printed
            else _NO_RANGE_YEARS
        )
        if range_years is None:
            return None
        later_range_parts = _RangeParts(
            match,
            printed_start_month is not None,
            start_day,
            start_month,
            range_years.start_year,
            end_day,
            end_month,
            range_years.end_year,
        )
        range_parts_in_reverse.append(later_range_parts)
    return range_parts_in_reverse[::-1]


def _build_range_dates(
    start_day: int,
    start_month: int,
    start_year: int,
    end_day: int,
    end_month: int,
    end_year: int,
) -> Optional[LeaveDates]:
    try:
        return LeaveDates(
            date(start_year, start_month, start_day),
            date(end_year, end_month, end_day),
        )
    except ValueError:
        return None


def _get_unchanged_text(
    printed_line: str, reading_line: str, start: int, end: int
) -> Optional[str]:
    if printed_line[start:end] != reading_line[start:end]:
        return None
    return reading_line[start:end]


def _get_printed_text(
    entry_parts: _ProseEntryParts, date_text_start: int, date_text_end: int
) -> Optional[str]:
    return _get_unchanged_text(
        entry_parts.printed_line,
        entry_parts.reading_line,
        entry_parts.date_text_offset + date_text_start,
        entry_parts.date_text_offset + date_text_end,
    )


def _build_range_printing(
    range_parts: _RangeParts,
    entry_parts: _ProseEntryParts,
    sitting_date: date,
    entry_format: LeaveEntryFormat,
) -> _PrintingDates:
    if (
        not range_parts.is_start_month_printed
        and range_parts.end_day < range_parts.start_day
    ):
        return _UNREAD_PRINTING
    if range_parts.start_year is not None and range_parts.end_year is not None:
        leave_dates = _build_range_dates(
            range_parts.start_day,
            range_parts.start_month,
            range_parts.start_year,
            range_parts.end_day,
            range_parts.end_month,
            range_parts.end_year,
        )
        year_source = LeaveYearSource.PRINTED_IN_ENTRY
    else:
        leave_dates = get_nearest_year_dates(
            DayAndMonth(range_parts.start_day, range_parts.start_month),
            DayAndMonth(range_parts.end_day, range_parts.end_month),
            sitting_date,
            get_candidate_years(sitting_date),
        )
        year_source = LeaveYearSource.NEAREST_TO_SITTING
    if leave_dates is None:
        return _UNREAD_PRINTING
    return _PrintingDates(
        entry_format,
        _get_printed_text(entry_parts, *range_parts.match.span("start")),
        _get_printed_text(entry_parts, *range_parts.match.span("end")),
        leave_dates,
        year_source,
        None,
    )


def _build_range_printings(
    entry_parts: _ProseEntryParts, sitting_date: date
) -> Optional[list[_PrintingDates]]:
    range_matches = list(_RANGE_RE.finditer(entry_parts.date_text))
    if not range_matches:
        return None
    if _has_date_text_left(entry_parts.date_text, range_matches):
        return None
    range_parts_in_order = _build_range_parts(range_matches)
    if range_parts_in_order is None:
        return [_UNREAD_PRINTING]
    return [
        _build_range_printing(
            range_parts, entry_parts, sitting_date, LeaveEntryFormat.PROSE_RANGE
        )
        for range_parts in range_parts_in_order
    ]


def _build_day_printings(
    entry_parts: _ProseEntryParts,
    match: re.Match,
    month: int,
    year: int,
    entry_format: LeaveEntryFormat,
) -> list[_PrintingDates]:
    printed_from = _get_printed_text(entry_parts, match.start("days"), match.end())
    day_printings = []
    for day_text in _DAY_RE.findall(match.group("days")):
        try:
            day_date = date(year, month, _get_day(day_text))
        except ValueError:
            day_printings.append(_UNREAD_PRINTING)
            continue
        day_printings.append(
            _PrintingDates(
                entry_format,
                printed_from,
                None,
                LeaveDates(day_date, day_date),
                LeaveYearSource.PRINTED_IN_ENTRY,
                None,
            )
        )
    return day_printings


def _build_day_list_printings(
    entry_parts: _ProseEntryParts,
) -> Optional[list[_PrintingDates]]:
    day_list_matches = list(_DAY_LIST_RE.finditer(entry_parts.date_text))
    if not day_list_matches:
        return None
    if _has_date_text_left(entry_parts.date_text, day_list_matches):
        return None
    return [
        printing_dates
        for match in day_list_matches
        for printing_dates in _build_day_printings(
            entry_parts,
            match,
            _get_month(match.group("month")),
            int(match.group("year")),
            LeaveEntryFormat.PROSE_DAY_LIST,
        )
    ]


def _build_single_day_printings(
    entry_parts: _ProseEntryParts,
) -> Optional[list[_PrintingDates]]:
    single_day_match = _SINGLE_DAY_RE.match(entry_parts.date_text)
    if single_day_match is None:
        return None
    if _has_date_text_left(entry_parts.date_text, [single_day_match]):
        return None
    return _build_day_printings(
        entry_parts,
        single_day_match,
        _get_month(single_day_match.group("month")),
        int(single_day_match.group("year")),
        LeaveEntryFormat.PROSE_SINGLE_DAY,
    )


def _add_calendar_months(start_date: date, month_count: int) -> date:
    year_count, month_index = divmod(
        start_date.month - 1 + month_count, _MONTHS_IN_YEAR
    )
    return date(start_date.year + year_count, month_index + 1, start_date.day)


def _get_duration_end_date(start_date: date, count: int, unit: _DurationUnit) -> date:
    if unit == _DurationUnit.DAY:
        return start_date + timedelta(days=count - 1)
    if unit == _DurationUnit.WEEK:
        return start_date + timedelta(days=_DAYS_IN_WEEK * count - 1)
    if unit == _DurationUnit.MONTH:
        return _add_calendar_months(start_date, count) - timedelta(days=1)
    return _add_calendar_months(start_date, _MONTHS_IN_YEAR * count) - timedelta(days=1)


def _get_count(count_text: str) -> int:
    try:
        return int(count_text)
    except ValueError:
        return _NUMBER_WORD_TO_COUNT[count_text.lower()]


def _build_duration_leave_dates(match: re.Match, year: int) -> Optional[LeaveDates]:
    count = _get_count(match.group("count"))
    try:
        start_date = date(
            year,
            _get_month(match.group("month")),
            _get_day(match.group("day")),
        )
        return LeaveDates(
            start_date,
            _get_duration_end_date(
                start_date, count, _DurationUnit(match.group("unit").lower())
            ),
        )
    except ValueError:
        return None


def _get_nearest_year_duration_dates(
    match: re.Match, sitting_date: date
) -> Optional[LeaveDates]:
    return get_nearest_leave_dates(
        [
            leave_dates
            for year in get_candidate_years(sitting_date)
            if (leave_dates := _build_duration_leave_dates(match, year)) is not None
        ],
        sitting_date,
    )


def _build_from_only_leave_dates(match: re.Match) -> Optional[LeaveDates]:
    try:
        return LeaveDates(
            date(
                int(match.group("year")),
                _get_month(match.group("month")),
                _get_day(match.group("day")),
            ),
            None,
        )
    except ValueError:
        return None


def _build_start_date_printing(
    entry_parts: _ProseEntryParts,
    match: re.Match,
    leave_dates: Optional[LeaveDates],
    year_source: LeaveYearSource,
) -> _PrintingDates:
    if leave_dates is None:
        return _UNREAD_PRINTING
    return _PrintingDates(
        LeaveEntryFormat.PROSE_DURATION,
        _get_printed_text(entry_parts, match.start("day"), match.end()),
        None,
        leave_dates,
        year_source,
        None,
    )


def _build_rest_parts(
    entry_parts: _ProseEntryParts, skipped_length: int
) -> _ProseEntryParts:
    return replace(
        entry_parts,
        date_text=entry_parts.date_text[skipped_length:],
        date_text_offset=entry_parts.date_text_offset + skipped_length,
    )


def _build_duration_printings(
    entry_parts: _ProseEntryParts, sitting_date: date
) -> Optional[list[_PrintingDates]]:
    duration_match = _DURATION_RE.match(entry_parts.date_text)
    if duration_match is None:
        return None
    printed_year = _get_printed_year(duration_match.group("year"))
    if printed_year is None:
        duration_printing = _build_start_date_printing(
            entry_parts,
            duration_match,
            _get_nearest_year_duration_dates(duration_match, sitting_date),
            LeaveYearSource.NEAREST_TO_SITTING,
        )
    else:
        duration_printing = _build_start_date_printing(
            entry_parts,
            duration_match,
            _build_duration_leave_dates(duration_match, printed_year),
            LeaveYearSource.PRINTED_IN_ENTRY,
        )
    if not _has_date_text_left(entry_parts.date_text, [duration_match]):
        return [duration_printing]
    range_printings = _build_range_printings(
        _build_rest_parts(entry_parts, duration_match.end()), sitting_date
    )
    if range_printings is None:
        return None
    return [duration_printing, *range_printings]


def _build_count_free_printings(
    entry_parts: _ProseEntryParts, sitting_date: date
) -> Optional[list[_PrintingDates]]:
    count_match = _DURATION_COUNT_RE.match(entry_parts.date_text)
    if count_match is None:
        return None
    count_free_parts = _build_rest_parts(entry_parts, count_match.end())
    range_printings = _build_range_printings(count_free_parts, sitting_date)
    if range_printings is not None:
        return range_printings
    return _build_day_list_printings(count_free_parts)


def _build_from_only_printings(
    entry_parts: _ProseEntryParts,
) -> Optional[list[_PrintingDates]]:
    from_only_match = _FROM_ONLY_RE.match(entry_parts.date_text)
    if from_only_match is None:
        return None
    if _has_date_text_left(entry_parts.date_text, [from_only_match]):
        return None
    return [
        _build_start_date_printing(
            entry_parts,
            from_only_match,
            _build_from_only_leave_dates(from_only_match),
            LeaveYearSource.PRINTED_IN_ENTRY,
        )
    ]


def _get_mixed_date_matches(date_text: str) -> Optional[list[re.Match]]:
    range_matches = list(_RANGE_RE.finditer(date_text))
    date_matches = list(range_matches)
    stretch_start = 0
    for range_match in range_matches:
        date_matches.extend(
            _DAY_ITEM_RE.finditer(date_text, stretch_start, range_match.start())
        )
        stretch_start = range_match.end()
    date_matches.extend(_DAY_ITEM_RE.finditer(date_text, stretch_start, len(date_text)))
    date_matches.sort(key=lambda date_match: date_match.start())
    if len(date_matches) < _MIN_MIXED_ITEM_COUNT:
        return None
    if _has_date_text_left(date_text, date_matches):
        return None
    last_date_item_texts = _build_date_item_texts(date_matches[-1])
    if last_date_item_texts.end_year is None:
        return None
    return date_matches


def _build_mixed_printings(
    entry_parts: _ProseEntryParts, sitting_date: date
) -> Optional[list[_PrintingDates]]:
    date_matches = _get_mixed_date_matches(entry_parts.date_text)
    if date_matches is None:
        return None
    range_parts_in_order = _build_range_parts(date_matches)
    if range_parts_in_order is None:
        return [_UNREAD_PRINTING]
    mixed_printings: list[_PrintingDates] = []
    for range_parts in range_parts_in_order:
        if range_parts.match.re is _RANGE_RE:
            mixed_printings.append(
                _build_range_printing(
                    range_parts, entry_parts, sitting_date, LeaveEntryFormat.PROSE_MIXED
                )
            )
            continue
        if range_parts.start_year is None:
            mixed_printings.append(_UNREAD_PRINTING)
            continue
        mixed_printings.extend(
            _build_day_printings(
                entry_parts,
                range_parts.match,
                range_parts.start_month,
                range_parts.start_year,
                LeaveEntryFormat.PROSE_MIXED,
            )
        )
    return mixed_printings


def _get_month_last_date(year: int, month: int) -> date:
    return _add_calendar_months(date(year, month, day=1), 1) - timedelta(days=1)


def _build_month_printing(
    entry_parts: _ProseEntryParts,
    match: re.Match,
    leave_dates: LeaveDates,
) -> _PrintingDates:
    return _PrintingDates(
        LeaveEntryFormat.PROSE_RANGE,
        _get_printed_text(entry_parts, *match.span("start")),
        None
        if match.group("end") is None
        else _get_printed_text(entry_parts, *match.span("end")),
        leave_dates,
        LeaveYearSource.PRINTED_IN_ENTRY,
        None,
    )


def _build_during_months_printings(
    entry_parts: _ProseEntryParts,
) -> Optional[list[_PrintingDates]]:
    match = _DURING_MONTHS_RE.match(entry_parts.date_text)
    if match is None:
        return None
    start_date = date(
        int(match.group("start_year")),
        _get_month(match.group("start_month")),
        day=1,
    )
    if match.group("end") is None:
        return [
            _build_month_printing(
                entry_parts,
                match,
                LeaveDates(
                    start_date,
                    _get_month_last_date(start_date.year, start_date.month),
                ),
            )
        ]
    end_month_date = date(
        int(match.group("end_year")), _get_month(match.group("end_month")), day=1
    )
    if _add_calendar_months(start_date, 1) != end_month_date:
        return [_UNREAD_PRINTING]
    return [
        _build_month_printing(
            entry_parts,
            match,
            LeaveDates(
                start_date,
                _get_month_last_date(end_month_date.year, end_month_date.month),
            ),
        )
    ]


def _build_month_end_phrase_printings(
    entry_parts: _ProseEntryParts,
) -> Optional[list[_PrintingDates]]:
    match = _MONTH_END_PHRASE_RE.match(entry_parts.date_text)
    if match is None:
        return None
    end_year = int(match.group("end_year"))
    end_month = _get_month(match.group("end_month"))
    start_month = _get_month(match.group("start_month"))
    end_date = (
        _get_month_last_date(end_year, end_month)
        if match.group("phrase").lower() == _END_PHRASE
        else date(end_year, end_month, _FIRST_WEEK_LAST_DAY)
    )
    try:
        start_date = date(
            end_year - 1 if start_month > end_month else end_year,
            start_month,
            _get_day(match.group("start_day")),
        )
    except ValueError:
        return [_UNREAD_PRINTING]
    return [_build_month_printing(entry_parts, match, LeaveDates(start_date, end_date))]


def _build_dated_printings(
    entry_parts: _ProseEntryParts, sitting_date: date
) -> list[_PrintingDates]:
    range_printings = _build_range_printings(entry_parts, sitting_date)
    if range_printings is not None:
        return range_printings
    day_list_printings = _build_day_list_printings(entry_parts)
    if day_list_printings is not None:
        return day_list_printings
    single_day_printings = _build_single_day_printings(entry_parts)
    if single_day_printings is not None:
        return single_day_printings
    duration_printings = _build_duration_printings(entry_parts, sitting_date)
    if duration_printings is not None:
        return duration_printings
    from_only_printings = _build_from_only_printings(entry_parts)
    if from_only_printings is not None:
        return from_only_printings
    count_free_printings = _build_count_free_printings(entry_parts, sitting_date)
    if count_free_printings is not None:
        return count_free_printings
    mixed_printings = _build_mixed_printings(entry_parts, sitting_date)
    if mixed_printings is not None:
        return mixed_printings
    during_months_printings = _build_during_months_printings(entry_parts)
    if during_months_printings is not None:
        return during_months_printings
    month_end_phrase_printings = _build_month_end_phrase_printings(entry_parts)
    if month_end_phrase_printings is not None:
        return month_end_phrase_printings
    return [_UNREAD_PRINTING]


def _build_open_ended_printing(
    entry_parts: _ProseEntryParts, sitting_date: date
) -> Optional[_PrintingDates]:
    grant_match = _OPEN_ENDED_GRANT_RE.search(entry_parts.date_text)
    if grant_match is None:
        return None
    end_text = _get_printed_text(entry_parts, *grant_match.span("end_words"))
    if end_text is None:
        return _UNREAD_PRINTING
    start_match = _PRINTED_START_DATE_RE.search(
        entry_parts.date_text, 0, grant_match.start()
    )
    if start_match is None:
        return _PrintingDates(
            LeaveEntryFormat.PROSE_DURATION,
            None,
            None,
            LeaveDates(sitting_date, None),
            None,
            end_text,
        )
    start_dates = _build_from_only_leave_dates(start_match)
    if start_dates is None:
        return _UNREAD_PRINTING
    return _PrintingDates(
        LeaveEntryFormat.PROSE_DURATION,
        _get_printed_text(entry_parts, *start_match.span("start")),
        None,
        start_dates,
        LeaveYearSource.PRINTED_IN_ENTRY,
        end_text,
    )


def _build_prose_printings(
    entry_parts: Optional[_ProseEntryParts], sitting_date: date
) -> list[_PrintingDates]:
    if entry_parts is None:
        return [_UNREAD_PRINTING]
    open_ended_printing = _build_open_ended_printing(entry_parts, sitting_date)
    if open_ended_printing is not None:
        return [open_ended_printing]
    dated_printings = _build_dated_printings(entry_parts, sitting_date)
    if dated_printings != [_UNREAD_PRINTING]:
        return dated_printings
    for trailing_text in _TRAILING_TEXT_RE.finditer(entry_parts.date_text):
        trimmed_printings = _build_dated_printings(
            replace(
                entry_parts, date_text=entry_parts.date_text[: trailing_text.start()]
            ),
            sitting_date,
        )
        if trimmed_printings != [_UNREAD_PRINTING]:
            return trimmed_printings
    return dated_printings


def _has_title_prefix(text: str) -> bool:
    return any(text.lower().startswith(prefix.lower()) for prefix in TITLE_PREFIXES)


def _split_prose_line(
    line: str, leave_date_misprints: list[LeaveDateMisprint]
) -> list[str]:
    entry_parts = _build_prose_entry_parts(line, leave_date_misprints)
    if entry_parts is None:
        return [line]
    for entry_break in _ENTRY_BREAK_RE.finditer(line, entry_parts.date_text_offset):
        following_text = line[entry_break.end() :]
        if _has_title_prefix(following_text):
            return [
                line[: entry_break.start()],
                *_split_prose_line(following_text, leave_date_misprints),
            ]
    return [line]


@dataclass
class _TableSection:
    heading_text: str = ""
    is_row_seen: bool = False
    last_printed_name: Optional[str] = None
    last_read_entry: Optional[LeaveEntry] = None


@dataclass(frozen=True)
class _TableHeading:
    printed_from: Optional[str]
    printed_to: Optional[str]
    years: list[int]


@dataclass(frozen=True)
class _TableRowName:
    printed_name: Optional[str]
    carried_name: Optional[str]
    name_source: LeaveNameSource


@dataclass(frozen=True)
class _TableDateParts:
    day: int
    month: int
    year: Optional[int]


_NO_TABLE_ROW_NAME = _TableRowName(None, None, LeaveNameSource.NONE)


def _add_table_heading_text(table_section: _TableSection, line: str) -> None:
    if table_section.is_row_seen:
        table_section.heading_text = ""
        table_section.is_row_seen = False
    table_section.heading_text += _TABLE_HEADING_NOISE_RE.sub("", line)


def _get_table_heading_years(year_match: re.Match) -> list[int]:
    first_year = int(year_match.group(1))
    second_year_text = year_match.group(2)
    if second_year_text is None:
        return [first_year]
    if len(second_year_text) == _FULL_YEAR_DIGIT_COUNT:
        return [first_year, int(second_year_text)]
    second_year = first_year // _YEARS_IN_CENTURY * _YEARS_IN_CENTURY + int(
        second_year_text
    )
    if second_year < first_year:
        second_year += _YEARS_IN_CENTURY
    return [first_year, second_year]


def _build_table_heading(heading_text: str) -> _TableHeading:
    year_matches = list(_TABLE_HEADING_YEAR_RE.finditer(heading_text))[
        :_TABLE_DATE_COLUMN_COUNT
    ]
    return _TableHeading(
        printed_from=year_matches[0].group(0) if year_matches else None,
        printed_to=year_matches[1].group(0) if len(year_matches) > 1 else None,
        years=sorted(
            {
                year
                for year_match in year_matches
                for year in _get_table_heading_years(year_match)
            }
        ),
    )


def _get_offered_years(
    heading: _TableHeading,
    sitting_date: date,
    leave_heading_years: list[LeaveHeadingYear],
) -> list[int]:
    for leave_heading_year in leave_heading_years:
        if (
            leave_heading_year.sitting_date == sitting_date
            and leave_heading_year.printed_heading == heading.printed_from
        ):
            return [leave_heading_year.year]
    if len(heading.years) != 1:
        return heading.years
    return [heading.years[0] - 1, heading.years[0]]


def _take_table_row_name(
    table_section: _TableSection, name: Optional[str]
) -> _TableRowName:
    if name:
        table_section.last_printed_name = name
        return _TableRowName(name, None, LeaveNameSource.PRINTED)
    if table_section.last_printed_name is not None:
        return _TableRowName(
            None,
            table_section.last_printed_name,
            LeaveNameSource.CARRIED_FROM_ROW_ABOVE,
        )
    return _NO_TABLE_ROW_NAME


def _get_table_printed_year(
    year_text: Optional[str], sitting_date: date
) -> Optional[int]:
    if year_text is None:
        return None
    printed_year = int(year_text)
    if len(year_text) == _FULL_YEAR_DIGIT_COUNT:
        return printed_year
    century_year = (
        sitting_date.year // _YEARS_IN_CENTURY * _YEARS_IN_CENTURY + printed_year
    )
    if century_year > sitting_date.year + 1:
        return century_year - _YEARS_IN_CENTURY
    return century_year


def _build_table_date_parts(cell_text: str, sitting_date: date) -> _TableDateParts:
    day_text, month_text, *year_texts = _GLUED_DAY_AND_MONTH_RE.sub(
        _SPACE, cell_text
    ).split()
    return _TableDateParts(
        _get_day(day_text),
        _get_month(month_text),
        _get_table_printed_year(year_texts[0] if year_texts else None, sitting_date),
    )


def _build_table_printed_year_dates(
    start: _TableDateParts, end: _TableDateParts
) -> Optional[LeaveDates]:
    if start.year is not None and end.year is not None:
        return _build_range_dates(
            start.day, start.month, start.year, end.day, end.month, end.year
        )
    year_step = int((end.month, end.day) < (start.month, start.day))
    if start.year is not None:
        return _build_range_dates(
            start.day,
            start.month,
            start.year,
            end.day,
            end.month,
            start.year + year_step,
        )
    if end.year is not None:
        return _build_range_dates(
            start.day,
            start.month,
            end.year - year_step,
            end.day,
            end.month,
            end.year,
        )
    return None


def _build_table_printing(
    row_match: re.Match,
    from_group: str,
    to_group: str,
    printed_line: str,
    reading_line: str,
    sitting_date: date,
    heading_years: list[int],
) -> _PrintingDates:
    to_text = row_match.group(to_group)
    start = _build_table_date_parts(row_match.group(from_group), sitting_date)
    end = (
        start
        if _ONE_DAY_MARK_RE.match(to_text)
        else _build_table_date_parts(to_text, sitting_date)
    )
    if start.year is not None or end.year is not None:
        leave_dates = _build_table_printed_year_dates(start, end)
        year_source = LeaveYearSource.PRINTED_IN_ENTRY
    else:
        leave_dates = get_nearest_year_dates(
            DayAndMonth(start.day, start.month),
            DayAndMonth(end.day, end.month),
            sitting_date,
            heading_years or get_candidate_years(sitting_date),
        )
        year_source = (
            LeaveYearSource.PRINTED_COLUMN_HEADING
            if heading_years
            else LeaveYearSource.NEAREST_TO_SITTING
        )
    if leave_dates is None:
        return _UNREAD_PRINTING
    return _PrintingDates(
        LeaveEntryFormat.TABLE_ROW,
        _get_unchanged_text(printed_line, reading_line, *row_match.span(from_group)),
        _get_unchanged_text(printed_line, reading_line, *row_match.span(to_group)),
        leave_dates,
        year_source,
        None,
    )


def _build_bare_days_printing(
    bare_days_match: re.Match,
    printed_line: str,
    reading_line: str,
    last_read_entry: Optional[LeaveEntry],
) -> _PrintingDates:
    if last_read_entry is None:
        return _UNREAD_PRINTING
    if last_read_entry.leave_dates is None:
        return _UNREAD_PRINTING
    above_start_date = last_read_entry.leave_dates.start_date
    start_day = int(bare_days_match.group("from"))
    end_day = int(bare_days_match.group("to"))
    if start_day < above_start_date.day:
        return _UNREAD_PRINTING
    start_month_date = date(above_start_date.year, above_start_date.month, day=1)
    end_month_date = (
        start_month_date
        if end_day >= start_day
        else _add_calendar_months(start_month_date, 1)
    )
    try:
        leave_dates = LeaveDates(
            date(start_month_date.year, start_month_date.month, start_day),
            date(end_month_date.year, end_month_date.month, end_day),
        )
    except ValueError:
        return _UNREAD_PRINTING
    return _PrintingDates(
        LeaveEntryFormat.TABLE_ROW,
        _get_unchanged_text(printed_line, reading_line, *bare_days_match.span("from")),
        _get_unchanged_text(printed_line, reading_line, *bare_days_match.span("to")),
        leave_dates,
        last_read_entry.year_source,
        None,
    )


def _build_table_entry(
    ordinal: int,
    printed_line: str,
    row_name: _TableRowName,
    heading: _TableHeading,
    printing_dates: _PrintingDates,
) -> LeaveEntry:
    return LeaveEntry(
        ordinal=ordinal,
        printed_name=row_name.printed_name,
        carried_name=row_name.carried_name,
        printed_from=printing_dates.printed_from,
        printed_to=printing_dates.printed_to,
        printed_line=printed_line,
        printed_heading_from=heading.printed_from,
        printed_heading_to=heading.printed_to,
        office_printed=None,
        leave_dates=printing_dates.leave_dates,
        end_text=printing_dates.end_text,
        entry_format=printing_dates.entry_format,
        name_source=row_name.name_source,
        year_source=printing_dates.year_source,
    )


def _parse_table_entries(
    printed_line: str,
    ordinal: int,
    table_section: _TableSection,
    sitting_date: date,
    leave_date_misprints: list[LeaveDateMisprint],
    leave_heading_years: list[LeaveHeadingYear],
) -> Optional[list[LeaveEntry]]:
    reading_line = apply_leave_date_misprints(printed_line, leave_date_misprints)
    row_match = _TABLE_ROW_RE.match(reading_line)
    if row_match is None:
        row_match = _ITALIC_TABLE_ROW_RE.match(reading_line)
    if row_match is not None:
        table_section.is_row_seen = True
        heading = _build_table_heading(table_section.heading_text)
        row_name = _take_table_row_name(table_section, row_match.group("name"))
        offered_years = _get_offered_years(heading, sitting_date, leave_heading_years)
        table_ranges: list[tuple[str, str]] = [_FIRST_TABLE_RANGE]
        if row_match.groupdict().get(_SECOND_TABLE_FROM_GROUP) is not None:
            table_ranges.append(_SECOND_TABLE_RANGE)
        table_entries = [
            _build_table_entry(
                ordinal + range_index,
                printed_line,
                row_name,
                heading,
                _build_table_printing(
                    row_match,
                    from_group,
                    to_group,
                    printed_line,
                    reading_line,
                    sitting_date,
                    offered_years,
                ),
            )
            for range_index, (from_group, to_group) in enumerate(table_ranges)
        ]
        for table_entry in table_entries:
            if table_entry.leave_dates is not None:
                table_section.last_read_entry = table_entry
        return table_entries
    bare_days_match = _BARE_DAYS_TABLE_ROW_RE.match(reading_line)
    if bare_days_match is not None:
        table_section.is_row_seen = True
        return [
            _build_table_entry(
                ordinal,
                printed_line,
                _take_table_row_name(table_section, bare_days_match.group("name")),
                _build_table_heading(table_section.heading_text),
                _build_bare_days_printing(
                    bare_days_match,
                    printed_line,
                    reading_line,
                    table_section.last_read_entry,
                ),
            )
        ]
    if _TABLE_HEADING_FRAGMENT_RE.match(printed_line):
        _add_table_heading_text(table_section, printed_line)
        return []
    if _TABLE_CELL_SEPARATOR not in printed_line:
        return None
    if _TABLE_SPACER_RE.match(printed_line):
        return []
    first_cell = (
        printed_line.strip(_TABLE_CELL_STRIP_CHARACTERS)
        .split(_TABLE_CELL_SEPARATOR, maxsplit=1)[0]
        .strip()
    )
    title_free_cell = first_cell.lstrip(_EMPHASIS_MARKS)
    if (
        _TABLE_DATE_TOKEN_RE.search(reading_line) is None
        and strip_title(title_free_cell) == title_free_cell
    ):
        _add_table_heading_text(table_section, printed_line)
        return []
    is_name_cell = bool(first_cell) and _DIGIT_RE.search(first_cell) is None
    return [
        _build_table_entry(
            ordinal,
            printed_line,
            (
                _take_table_row_name(table_section, first_cell)
                if is_name_cell
                else _NO_TABLE_ROW_NAME
            ),
            _build_table_heading(table_section.heading_text),
            _UNREAD_PRINTING,
        )
    ]


def _get_entry_office_printed(
    entry_parts: Optional[_ProseEntryParts], printing_dates: _PrintingDates
) -> Optional[str]:
    if entry_parts is None:
        return None
    if entry_parts.is_office_after_comma:
        return entry_parts.office_printed
    if printing_dates.entry_format == LeaveEntryFormat.UNREAD:
        return None
    if printing_dates.end_text is not None:
        return None
    return entry_parts.office_printed


def _build_prose_entry(
    ordinal: int,
    printed_line: str,
    entry_parts: Optional[_ProseEntryParts],
    printing_dates: _PrintingDates,
) -> LeaveEntry:
    return LeaveEntry(
        ordinal=ordinal,
        printed_name=None if entry_parts is None else entry_parts.printed_name,
        carried_name=None,
        printed_from=printing_dates.printed_from,
        printed_to=printing_dates.printed_to,
        printed_line=printed_line,
        printed_heading_from=None,
        printed_heading_to=None,
        office_printed=_get_entry_office_printed(entry_parts, printing_dates),
        leave_dates=printing_dates.leave_dates,
        end_text=printing_dates.end_text,
        entry_format=printing_dates.entry_format,
        name_source=(
            LeaveNameSource.NONE if entry_parts is None else LeaveNameSource.PRINTED
        ),
        year_source=printing_dates.year_source,
    )


def _build_prose_entries(
    printed_line: str,
    entry_line: str,
    first_ordinal: int,
    sitting_date: date,
    leave_date_misprints: list[LeaveDateMisprint],
) -> list[LeaveEntry]:
    leave_entries: list[LeaveEntry] = []
    for entry_text in _split_prose_line(entry_line, leave_date_misprints):
        entry_parts = _build_prose_entry_parts(entry_text, leave_date_misprints)
        for printing_dates in _build_prose_printings(entry_parts, sitting_date):
            leave_entries.append(
                _build_prose_entry(
                    first_ordinal + len(leave_entries),
                    printed_line,
                    entry_parts,
                    printing_dates,
                )
            )
    return leave_entries


def _parse_italic_prose_entries(
    printed_line: str,
    first_ordinal: int,
    sitting_date: date,
    leave_date_misprints: list[LeaveDateMisprint],
) -> Optional[list[LeaveEntry]]:
    italic_match = _ITALIC_LINE_RE.match(printed_line)
    if italic_match is None:
        return None
    italic_entries = _build_prose_entries(
        printed_line,
        italic_match.group("text"),
        first_ordinal,
        sitting_date,
        leave_date_misprints,
    )
    if all(
        italic_entry.entry_format == LeaveEntryFormat.UNREAD
        for italic_entry in italic_entries
    ):
        return None
    return italic_entries


def _build_granted_sentence_entry_parts(line: str) -> Optional[_ProseEntryParts]:
    granted_sentence = _get_one_member_granted_sentence(line)
    if granted_sentence is None:
        return None
    granted_to = granted_sentence.group("who").strip(_NAME_TRAILING_CHARACTERS)
    entry_parts = _ProseEntryParts(
        printed_name=granted_to,
        office_printed=None,
        is_office_after_comma=False,
        printed_line=line,
        reading_line=line,
        date_text=granted_sentence.group("dates"),
        date_text_offset=granted_sentence.start("dates"),
    )
    office_and_name = _OFFICE_AND_NAME_IN_BRACKET_RE.match(granted_to)
    if office_and_name is not None:
        return replace(
            entry_parts,
            printed_name=office_and_name.group("name").strip(),
            office_printed=office_and_name.group("office").strip(),
        )
    bracket = _CONSTITUENCY_BRACKET_RE.search(
        granted_to, len(granted_to) - len(strip_title(granted_to))
    )
    if bracket is None:
        return entry_parts
    office_printed = _get_office_printed(granted_to[bracket.end() :])
    return replace(
        entry_parts,
        printed_name=granted_to[: bracket.start()]
        .rstrip(_NAME_TRAILING_CHARACTERS)
        .strip(),
        office_printed=office_printed,
        is_office_after_comma=office_printed is not None,
    )


def _parse_granted_sentence_entries(
    line: str, first_ordinal: int, sitting_date: date
) -> Optional[list[LeaveEntry]]:
    entry_parts = _build_granted_sentence_entry_parts(line)
    if entry_parts is None:
        return None
    printings = _build_prose_printings(entry_parts, sitting_date)
    if all(printing.entry_format == LeaveEntryFormat.UNREAD for printing in printings):
        return None
    return [
        _build_prose_entry(first_ordinal + index, line, entry_parts, printing)
        for index, printing in enumerate(printings)
    ]


def _read_line(
    line: str,
    first_ordinal: int,
    table_section: _TableSection,
    sitting_date: date,
    leave_date_misprints: list[LeaveDateMisprint],
    leave_heading_years: list[LeaveHeadingYear],
) -> list[LeaveEntry]:
    granted_sentence_entries = _parse_granted_sentence_entries(
        line, first_ordinal, sitting_date
    )
    if granted_sentence_entries is not None:
        return granted_sentence_entries
    italic_entries = _parse_italic_prose_entries(
        line, first_ordinal, sitting_date, leave_date_misprints
    )
    if italic_entries is not None:
        return italic_entries
    table_entries = _parse_table_entries(
        line,
        first_ordinal,
        table_section,
        sitting_date,
        leave_date_misprints,
        leave_heading_years,
    )
    if table_entries is not None:
        return table_entries
    return _build_prose_entries(
        line, line, first_ordinal, sitting_date, leave_date_misprints
    )


def _keep_printed_text(printed_line: str, text: Optional[str]) -> Optional[str]:
    if text is None or text not in printed_line:
        return None
    return text


def _restore_printed_line(leave_entry: LeaveEntry, printed_line: str) -> LeaveEntry:
    return replace(
        leave_entry,
        printed_line=printed_line,
        printed_from=_keep_printed_text(printed_line, leave_entry.printed_from),
        printed_to=_keep_printed_text(printed_line, leave_entry.printed_to),
    )


def build_leave_entries_from_markdown(
    markdown_content: str,
    sitting_date: date,
    leave_date_misprints: list[LeaveDateMisprint],
    leave_heading_years: list[LeaveHeadingYear],
    leave_line_readings: list[LeaveLineReading],
) -> list[LeaveEntry]:
    printed_line_to_readings = {
        leave_line_reading.printed_line: leave_line_reading.readings
        for leave_line_reading in leave_line_readings
        if leave_line_reading.sitting_date == sitting_date
    }
    leave_entries: list[LeaveEntry] = []
    for section_lines in get_leave_sections(markdown_content):
        table_section = _TableSection()
        for printed_line in section_lines:
            readings = printed_line_to_readings.get(printed_line)
            if readings is None:
                leave_entries.extend(
                    _read_line(
                        printed_line,
                        len(leave_entries) + 1,
                        table_section,
                        sitting_date,
                        leave_date_misprints,
                        leave_heading_years,
                    )
                )
                continue
            for reading in readings:
                leave_entries.extend(
                    _restore_printed_line(read_entry, printed_line)
                    for read_entry in _read_line(
                        reading,
                        len(leave_entries) + 1,
                        table_section,
                        sitting_date,
                        leave_date_misprints,
                        leave_heading_years,
                    )
                )
    return leave_entries
