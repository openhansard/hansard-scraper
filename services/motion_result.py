import re
from dataclasses import dataclass
from typing import Optional

from crud.speech import SpeechOrdinalKindRow
from enums import MotionResultKind, SpeechKind
from services.printed_member import is_chair_label, normalise_text

_RESULT_TEXT_LENGTH = 300
_ADJOURNED_ROW_COUNT = 3
_CLOSING_ROW_COUNT = 15
_OPENING_ROW_COUNT = 3
_LINE_PUNCTUATION = " _*[]"
_DEBATE_ON_RE = re.compile(
    r"^\W*(?:resumption\s+of\s+)?debate\s+on\s+(?:the\s+)?", re.IGNORECASE
)
_NOT_TITLE_WORD_RE = re.compile(r"(?:[^a-z0-9]|\bthe\b)+")
_ADJOURNED_RE = re.compile(
    r"\bdebate\s+(?:(?:to\s+)?be\s+)?(?:now\s+)?(?:adjourned|resumed)\b|\badjourn\s+the\s+debate\b|\bdo\s+now\s+adjourn\b|\bexempted\s+business\b|\bexempted\s+from\b",
    re.IGNORECASE,
)
_RESUMED_RE = re.compile(
    r"\bdebate\s+resumed\b|\bresumption\s+of\s+debate\b", re.IGNORECASE
)
_PUT_AND = r"\W+(?:(?:accordingly|again)\W+)?(?:put\W+)?(?:and\W+)?"
_AGREED_AS_AMENDED_RE = re.compile(
    rf"^(?:original\s+)?(?:motion|question),?\s+as\s+amended,?{_PUT_AND}agreed\s+to\b",
    re.IGNORECASE,
)
_AGREED_RE = re.compile(
    rf"^(?:original\s+)?(?:motion|question){_PUT_AND}agreed\s+to\b", re.IGNORECASE
)
_NEGATIVED_RE = re.compile(
    rf"^(?:original\s+)?(?:motion|question){_PUT_AND}negatived\b|^question,?\s*[\"“]\s*that\s+this\s+(?:house|parliament)\b.*\bnegatived\W*$",
    re.IGNORECASE,
)
_WITHDRAWN_RE = re.compile(
    r"^(?:original\s+)?motion\b.{0,40}\bwithdrawn\b", re.IGNORECASE
)
_LAPSED_RE = re.compile(r"\bmotion\b.{0,600}\blapses?\b", re.IGNORECASE)
_RESOLVED_RE = re.compile(r"^resolved\b", re.IGNORECASE)


@dataclass(frozen=True)
class MotionResultReading:
    result: MotionResultKind
    result_text: str
    report_id: int
    ordinal: int


def get_motion_title_key(title: str) -> str:
    return _NOT_TITLE_WORD_RE.sub(" ", _DEBATE_ON_RE.sub("", title).lower()).strip()


def _classify_result(row: SpeechOrdinalKindRow) -> Optional[MotionResultKind]:
    text = normalise_text(row.transcript).strip(_LINE_PUNCTUATION)
    if _LAPSED_RE.search(text) is not None:
        return MotionResultKind.LAPSED
    if row.kind == SpeechKind.SPEECH:
        return None
    if _AGREED_AS_AMENDED_RE.match(text) is not None:
        return MotionResultKind.AGREED_AS_AMENDED
    if _AGREED_RE.match(text) is not None:
        return MotionResultKind.AGREED
    if _NEGATIVED_RE.match(text) is not None:
        return MotionResultKind.NEGATIVED
    if _WITHDRAWN_RE.match(text) is not None:
        return MotionResultKind.WITHDRAWN
    if _RESOLVED_RE.match(text) is not None:
        return MotionResultKind.RESOLVED
    return None


def _is_about_adjournment(rows: list[SpeechOrdinalKindRow], row_index: int) -> bool:
    return any(
        _ADJOURNED_RE.search(row.transcript) is not None
        for row in rows[
            max(0, row_index - _ADJOURNED_ROW_COUNT) : row_index
            + 1
            + _ADJOURNED_ROW_COUNT
        ]
    )


def is_debate_adjourned(rows: list[SpeechOrdinalKindRow]) -> bool:
    return any(
        _ADJOURNED_RE.search(row.transcript) is not None
        for row in rows[-_CLOSING_ROW_COUNT:]
    )


def is_debate_resumed(rows: list[SpeechOrdinalKindRow]) -> bool:
    return any(
        _RESUMED_RE.search(row.transcript) is not None
        for row in rows[:_OPENING_ROW_COUNT]
    )


def read_motion_results(rows: list[SpeechOrdinalKindRow]) -> list[MotionResultReading]:
    readings = [
        MotionResultReading(
            result,
            normalise_text(row.transcript)[:_RESULT_TEXT_LENGTH],
            row.report_id,
            row.ordinal,
        )
        for row_index, row in enumerate(rows)
        if (row.kind != SpeechKind.SPEECH or is_chair_label(row.speaker))
        and (result := _classify_result(row)) is not None
        and not _is_about_adjournment(rows, row_index)
    ]
    put_readings = [
        reading for reading in readings if reading.result != MotionResultKind.RESOLVED
    ]
    return put_readings or readings


def get_single_motion_result(
    readings: list[MotionResultReading],
) -> Optional[MotionResultReading]:
    as_amended_readings = [
        reading
        for reading in readings
        if reading.result == MotionResultKind.AGREED_AS_AMENDED
    ]
    if as_amended_readings:
        return as_amended_readings[-1]
    return readings[0] if len(readings) == 1 else None
