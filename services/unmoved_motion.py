import re
from dataclasses import dataclass
from typing import Optional

from crud.speech import SpeechOrdinalKindRow
from enums import PutForwardKind, SpeechKind
from services.printed_member import (
    TITLED_NAME_PATTERN,
    clean_clause,
    get_split_names,
    is_chair_label,
    normalise_text,
)

_STOOD_IN_NAME_RE = re.compile(
    r"^\W*the\s+following\s+motion\W*\s+stood\s+in\s+the\s+names?\s+of\s+(.+?)\W*$",
    re.IGNORECASE,
)
_ABSENT_MEMBER_RE = re.compile(
    r"^(.{3,60}?)\s+is\s+(?:absent|not\s+(?:here|present))\b.*\bmotion\s+lapses\b",
    re.IGNORECASE,
)
_NOT_MOVED_RE = re.compile(
    r"\bmotion\s+is\s+(?:therefore\s+)?not\s+before\s+the\s+house\b|\bmotion\b.{0,60}\blapses\b|\bnotice\s+(?:therefore\s+)?lapses\b|\bis\s+not\s+moving\s+it\b",
    re.IGNORECASE,
)
_LEAVE_RE = re.compile(
    r"\bleave\s+be\s+(?:given|granted)\s+to\s+introduce\b", re.IGNORECASE
)
_SEAT_BRACKET_RE = re.compile(r"\s*\([^)]*\)")
_MOTION_TEXT_ROW_COUNT = 2


@dataclass(frozen=True)
class UnmovedMotion:
    kind: PutForwardKind
    names: list[str]
    ordinal: int
    result_text: str
    result_ordinal: int


def _get_printed_names(first_row: SpeechOrdinalKindRow) -> list[str]:
    text = _SEAT_BRACKET_RE.sub("", normalise_text(first_row.transcript))
    stood_match = _STOOD_IN_NAME_RE.match(text)
    if stood_match is not None:
        return get_split_names(stood_match.group(1))
    absent_match = _ABSENT_MEMBER_RE.match(text)
    if absent_match is None or not is_chair_label(first_row.speaker):
        return []
    name = clean_clause(absent_match.group(1))
    return [name] if TITLED_NAME_PATTERN.match(name) is not None else []


# NOTE: a motion that stood in a Member's name and was never moved has no words of moving, so only the notice printed above it and the Chair's words say whose it was and what became of it
def read_unmoved_motion(rows: list[SpeechOrdinalKindRow]) -> Optional[UnmovedMotion]:
    if not rows:
        return None
    names = _get_printed_names(rows[0])
    result_row = next(
        (
            row
            for row in rows
            if (row.kind != SpeechKind.SPEECH or is_chair_label(row.speaker))
            and _NOT_MOVED_RE.search(normalise_text(row.transcript)) is not None
        ),
        None,
    )
    if not names or result_row is None:
        return None
    motion_text = " ".join(row.transcript for row in rows[:_MOTION_TEXT_ROW_COUNT])
    return UnmovedMotion(
        PutForwardKind.MOTION
        if _LEAVE_RE.search(normalise_text(motion_text)) is None
        else PutForwardKind.LEAVE_MOTION,
        names,
        rows[0].ordinal,
        normalise_text(result_row.transcript),
        result_row.ordinal,
    )
