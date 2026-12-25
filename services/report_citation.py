import re
from datetime import date
from typing import Optional

from crud.speech import SpeechCitationRow
from utils.markdown_parser import EMPHASIS_MARK
from utils.printed_citation import (
    ColumnCitation,
    PrintedCitation,
    ResumptionHeading,
)
from utils.text import ZERO_WIDTH_SPACE

_QUOTE_MARKS = '"“”'
_SPACE = " "
_EMPHASIS_PAIR_TOUCHING_QUOTE_RE = re.compile(
    rf"(?<=[{_QUOTE_MARKS}])_\s_|_\s_(?=[{_QUOTE_MARKS}])"
)
_WHITESPACE_RE = re.compile(r"\s+")
_QUOTE_RE = re.compile(rf"[{_QUOTE_MARKS}]")
_NOTE_RE = re.compile(r"\[\s*Please\s+refer\s+to(.*?)\]", re.IGNORECASE)
_OFFICIAL_REPORT_RE = re.compile(r"Official\s+Report", re.IGNORECASE)
_TAIL_RE = re.compile(
    r"Official\s+Report[,\s]+(?P<day>\d{1,2})(?:st|nd|rd|th)?\s+(?P<month>[A-Za-z]+)[,\s]+(?P<year>\d{4})"
    r"[,\s]+Vol(?:ume|\.)?\s*\d+[,\s]+(?:Issue|No\.?)\s*(?:No\.?\s*)?\d+",
    re.IGNORECASE,
)
_SECTION_RE = re.compile(
    rf"[,\s]+[A-Z][^.;{_QUOTE_MARKS}\[\]]*?\s+section", re.IGNORECASE
)
_TITLE_SEPARATOR_RE = re.compile(
    rf"[{_QUOTE_MARKS}]\s*[;,]?\s*(?:and\s+)?(?:\([a-z]\)\s*)?[{_QUOTE_MARKS}]",
    re.IGNORECASE,
)
_LEADING_JOINER_RE = re.compile(r"^[;,\s]*(?:and\s+)?(?:\([a-z]\)\s*)?", re.IGNORECASE)
_MAX_HEADING_GAP = 120
# NOTE: the longest gap in the record is 28 days, and last year's debate of the same title is about a year back
_MAX_DAYS_TO_RESUMED_DAY = 60
_MONTH_NAME_TO_NUMBER = {
    "january": 1,
    "february": 2,
    "march": 3,
    "april": 4,
    "may": 5,
    "june": 6,
    "july": 7,
    "august": 8,
    "september": 9,
    "october": 10,
    "november": 11,
    "december": 12,
}
_MONTH_PATTERN = "|".join(_MONTH_NAME_TO_NUMBER)
# NOTE: the two openings are the ones populate/report_links.py reads speech rows for
_HEADING_RE = re.compile(
    r"^\W*(?P<heading>(?:(?:Order\s+read\s+for\s+)?(?:the\s+)?Resumption\s+of\s+Debate\s+on"
    r"|Order\s+read\s+for\s+(?:Resumption\s+of|Resuming)\s+(?:adjourned\s+)?"
    r"(?:Debate|Consideration|Discussion|Motion|Proceedings))\b"
    rf".{{0,{_MAX_HEADING_GAP}}}?[\[\(]\s*(?P<day>\d{{1,2}})(?:st|nd|rd|th)?\s+(?P<month>{_MONTH_PATTERN})(?:[,.\s]+(?P<year>\d{{4}}))?\s*[\]\)])",
    re.IGNORECASE,
)
_WRITTEN_DATE_PATTERN = (
    rf"(?<![\d.])(?P<day>\d{{1,2}})\s*(?:st|nd|rd|th)?\s+(?:of\s+)?"
    rf"(?P<month>{_MONTH_PATTERN})\b[,.]?\s*(?P<year>\d{{4}})"
)
_NUMERIC_DATE_PATTERN = (
    r"(?<![\d.])(?P<numeric_day>\d{1,2})\.(?P<numeric_month>\d{1,2})\."
    r"(?P<numeric_year>(?:19)?\d{2})(?!\d)"
)
_DATE_PATTERN = rf"(?:{_WRITTEN_DATE_PATTERN}|{_NUMERIC_DATE_PATTERN})"
_DATE_RE = re.compile(_DATE_PATTERN, re.IGNORECASE)
_CENTURY_OF_TWO_DIGIT_YEAR = 1900
_FIRST_FOUR_DIGIT_YEAR = 1000
_LATER_COLUMN_PATTERN = (
    r"\s*(?:-|–|—|to|and|&|,)\s*\d{1,4}"
    rf"(?!\d|\s*(?:st|nd|rd|th|{_MONTH_PATTERN})\b|\.\d)"
)
_COLUMN_PATTERN = (
    r"\b(?:cols?|columns?)(?![a-z])\.?\s*"
    rf"(?P<columns>\d{{1,4}}(?:{_LATER_COLUMN_PATTERN})*)"
)
_COLUMN_RE = re.compile(_COLUMN_PATTERN, re.IGNORECASE)
_NUMBER_RE = re.compile(r"\d+")
_RECORD_NAME_PATTERN = (
    r"\bHansard\b|\bOfficial\s+Report\b|\bDebates\b"
    r"|\bVol(?:ume\b|\.)?\s*(?:\d{1,3}|[IVX]+)\b"
)
_NUMBERED_PART_PATTERN = r"\bNo(?:[.,]\s*|\s+)(?:\d{1,3}|[IVX]+)\b|\bpage\s+\d{1,4}\b"
_JOINING_PATTERN = (
    r"\b(?:Singapore|Parliamentary|Legislative\s+Assembly|dated|of|the|on|at|in"
    r"|(?:Mon|Tues|Wednes|Thurs|Fri|Satur)day)\b"
    r"|[\s,.;:\[\]()'\"‘’“”*\-–—]"
)


def _build_uncaptured_pattern(pattern: str) -> str:
    return re.sub(r"\(\?P<\w+>", "(?:", pattern)


_CITATION_PART_PATTERN = "|".join(
    (
        _build_uncaptured_pattern(_DATE_PATTERN),
        _build_uncaptured_pattern(_COLUMN_PATTERN),
        _RECORD_NAME_PATTERN,
        _NUMBERED_PART_PATTERN,
    )
)
_CITATION_PART_RE = re.compile(_CITATION_PART_PATTERN, re.IGNORECASE)
_CITATION_RUN_RE = re.compile(
    rf"(?:{_CITATION_PART_PATTERN}|{_JOINING_PATTERN})+", re.IGNORECASE
)
_RECORD_NAME_RE = re.compile(_RECORD_NAME_PATTERN, re.IGNORECASE)
_BRACKETED_COLUMN_RE = re.compile(r"\[\s*col(?:umn)?s?\b", re.IGNORECASE)
_LINE_EDGES = " *.()[]"
_OTHER_BODY_RE = re.compile(
    r"Select\s+Committee|House\s+of\s+(?:Commons|Lords|Representatives)|\bCommons\b"
    r"|Dewan|Federal\s+(?:Parliament|Hansard)|Legislative\s+Council"
    r"|\bU\.?\s?K\.?\s+Hansard|British\s+Hansard|Westminster",
    re.IGNORECASE,
)
_OTHER_BODY_REACH_BEFORE = 120
_OTHER_BODY_REACH_AFTER = 80


def _remove_parser_marks(transcript: str) -> str:
    without_pairs = _EMPHASIS_PAIR_TOUCHING_QUOTE_RE.sub(
        "", transcript.replace(ZERO_WIDTH_SPACE, "")
    )
    return _WHITESPACE_RE.sub(_SPACE, without_pairs.replace(EMPHASIS_MARK, "")).strip()


def _get_printed_date(day: str, month: str, year: str) -> Optional[date]:
    month_number = _MONTH_NAME_TO_NUMBER.get(month.lower())
    if month_number is None:
        return None
    try:
        return date(int(year), month_number, int(day))
    except ValueError:
        return None


def _get_resumed_date(day: str, month: str, sitting_day: date) -> Optional[date]:
    for year in (sitting_day.year, sitting_day.year - 1):
        printed_date = _get_printed_date(day, month, str(year))
        if (
            printed_date is not None
            and 0 < (sitting_day - printed_date).days <= _MAX_DAYS_TO_RESUMED_DAY
        ):
            return printed_date
    return None


def _get_printed_titles(title_text: str) -> list[str]:
    quote_positions = [
        quote_match.start() for quote_match in _QUOTE_RE.finditer(title_text)
    ]
    if not quote_positions:
        return []
    if len(quote_positions) == 1:
        # NOTE: one quote mark means the opening quote was not printed, so the title ends at the closing one
        return [_LEADING_JOINER_RE.sub("", title_text[: quote_positions[0]]).strip()]
    return [
        title.strip().rstrip(",").strip()
        for title in _TITLE_SEPARATOR_RE.split(
            title_text[quote_positions[0] + 1 : quote_positions[-1]]
        )
    ]


def _build_note_citations(
    note_text: str, speech_citation_row: SpeechCitationRow
) -> list[PrintedCitation]:
    printed_citations = []
    position = 0
    for tail_match in _TAIL_RE.finditer(note_text):
        section_match = _SECTION_RE.match(note_text, tail_match.end())
        tail_end = tail_match.end() if section_match is None else section_match.end()
        printed_citation = _LEADING_JOINER_RE.sub(
            "", note_text[position:tail_end]
        ).strip()
        titles = _get_printed_titles(note_text[position : tail_match.start()])
        printed_date = _get_printed_date(
            tail_match.group("day"), tail_match.group("month"), tail_match.group("year")
        )
        position = tail_end
        for title in titles or [""]:
            printed_citations.append(
                PrintedCitation(
                    report_id=speech_citation_row.report_id,
                    ordinal=speech_citation_row.ordinal,
                    printed_citation=printed_citation,
                    printed_title=title or None,
                    printed_date=printed_date,
                    paragraph=speech_citation_row.transcript,
                )
            )
    if _OFFICIAL_REPORT_RE.search(note_text, position) is not None:
        printed_citations.append(
            PrintedCitation(
                report_id=speech_citation_row.report_id,
                ordinal=speech_citation_row.ordinal,
                printed_citation=_LEADING_JOINER_RE.sub(
                    "", note_text[position:]
                ).strip(),
                printed_title=None,
                printed_date=None,
                paragraph=speech_citation_row.transcript,
            )
        )
    return printed_citations


def get_printed_citations(
    speech_citation_row: SpeechCitationRow,
) -> list[PrintedCitation]:
    transcript = _remove_parser_marks(speech_citation_row.transcript)
    return [
        printed_citation
        for note_match in _NOTE_RE.finditer(transcript)
        for printed_citation in _build_note_citations(
            note_match.group(1), speech_citation_row
        )
    ]


def get_resumption_heading(
    speech_citation_row: SpeechCitationRow, sitting_day: date
) -> Optional[ResumptionHeading]:
    heading_match = _HEADING_RE.match(
        _remove_parser_marks(speech_citation_row.transcript)
    )
    if heading_match is None:
        return None
    day, month, year = heading_match.group("day", "month", "year")
    return ResumptionHeading(
        report_id=speech_citation_row.report_id,
        ordinal=speech_citation_row.ordinal,
        printed_citation=heading_match.group("heading"),
        printed_date=_get_resumed_date(day, month, sitting_day)
        if year is None
        else _get_printed_date(day, month, year),
        paragraph=speech_citation_row.transcript,
    )


def _get_date_of_match(date_match: re.Match) -> Optional[date]:
    if date_match.group("day") is not None:
        return _get_printed_date(
            date_match.group("day"),
            date_match.group("month"),
            date_match.group("year"),
        )
    year = int(date_match.group("numeric_year"))
    try:
        return date(
            year
            if year >= _FIRST_FOUR_DIGIT_YEAR
            else year + _CENTURY_OF_TWO_DIGIT_YEAR,
            int(date_match.group("numeric_month")),
            int(date_match.group("numeric_day")),
        )
    except ValueError:
        return None


def _get_single_date(text: str) -> Optional[date]:
    printed_dates = {
        _get_date_of_match(date_match) for date_match in _DATE_RE.finditer(text)
    }
    if len(printed_dates) != 1:
        return None
    return printed_dates.pop()


def _parse_column_numbers(printed_columns: str) -> list[int]:
    first_number, *later_numbers = _NUMBER_RE.findall(printed_columns)
    column_numbers = [int(first_number)]
    for later_number in later_numbers:
        # NOTE: the record shortens the end of a range, so "657-8" ends at 658
        column_numbers.append(
            int(first_number[: -len(later_number)] + later_number)
            if len(later_number) < len(first_number)
            else int(later_number)
        )
    return column_numbers


def _is_citation_of_the_record(
    printed_citation: str, citation_run: str, cleaned_transcript: str
) -> bool:
    if _RECORD_NAME_RE.search(printed_citation):
        return True
    # NOTE: the opening bracket sits before the first part, so the whole run is searched
    if _BRACKETED_COLUMN_RE.search(citation_run):
        return True
    return cleaned_transcript.strip(_LINE_EDGES) == printed_citation.strip(_LINE_EDGES)


def _is_other_body_named(cleaned_transcript: str, start: int, end: int) -> bool:
    nearby_text = cleaned_transcript[
        max(start - _OTHER_BODY_REACH_BEFORE, 0) : end + _OTHER_BODY_REACH_AFTER
    ]
    return _OTHER_BODY_RE.search(nearby_text) is not None


def _build_run_column_citations(
    run_match: re.Match,
    cleaned_transcript: str,
    speech_citation_row: SpeechCitationRow,
) -> list[ColumnCitation]:
    part_matches = list(
        _CITATION_PART_RE.finditer(
            cleaned_transcript, run_match.start(), run_match.end()
        )
    )
    if not part_matches:
        return []
    start = part_matches[0].start()
    end = part_matches[-1].end()
    printed_citation = cleaned_transcript[start:end]
    column_matches = list(_COLUMN_RE.finditer(printed_citation))
    if not column_matches:
        return []
    if not _is_citation_of_the_record(
        printed_citation, run_match.group(0), cleaned_transcript
    ):
        return []
    is_date_in_citation = _DATE_RE.search(printed_citation) is not None
    printed_date = _get_single_date(
        printed_citation if is_date_in_citation else cleaned_transcript[:start]
    )
    is_other_body_named = _is_other_body_named(cleaned_transcript, start, end)
    column_citations = []
    for column_match in column_matches:
        column_numbers = _parse_column_numbers(column_match.group("columns"))
        column_citations.append(
            ColumnCitation(
                report_id=speech_citation_row.report_id,
                ordinal=speech_citation_row.ordinal,
                printed_citation=printed_citation,
                printed_date=printed_date,
                is_date_in_citation=is_date_in_citation,
                is_other_body_named=is_other_body_named,
                column_start=min(column_numbers),
                column_end=max(column_numbers),
                paragraph=speech_citation_row.transcript,
            )
        )
    return column_citations


def get_column_citations(
    speech_citation_row: SpeechCitationRow,
) -> list[ColumnCitation]:
    cleaned_transcript = _remove_parser_marks(speech_citation_row.transcript)
    return [
        column_citation
        for run_match in _CITATION_RUN_RE.finditer(cleaned_transcript)
        for column_citation in _build_run_column_citations(
            run_match, cleaned_transcript, speech_citation_row
        )
    ]
