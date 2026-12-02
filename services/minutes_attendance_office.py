import re
from dataclasses import dataclass
from typing import Optional

from crud.attendance import AttendanceMemberRow
from utils.names import CHAIR_FORM_PATTERN

_HONORIFIC = r"(?:Mr|Mrs|Ms|Mdm|Miss|Madam|Dr|Prof|Professor|Assoc|Asst|Er|RAdm|BG|MG)"
_SPACE_RE = re.compile(r"\s+")
_CONTROL_RE = re.compile(r"[\x07\x08\x0b\x0c\x0e]")
_PAGE_HEADER_RE = re.compile(
    r"^No\.\s*(?:\d+\s*)?\d{1,2}\s*(?:ST|ND|RD|TH)?\s*[A-Z]+\s*,?\s*\d{4}\s*\d+$"
)
_PRESENT_RE = re.compile(r"^P\s*R\s*E\s*S\s*E\s*N\s*T\s*:$")
_ABSENT_RE = re.compile(r"^A\s*B\s*S\s*E\s*N\s*T\s*:$")
_ENTRY_START_RE = re.compile(
    r"(?<=\S)\s+(?=(?:"
    + _HONORIFIC
    + r"\.?\s+)+[A-Z][A-Z'\-\.]+(?:\s+[A-Z][A-Z'\-\.]+)*\s*[\(\[])"
)
_HONORIFIC_ONLY_RE = re.compile(r"^(?:" + _HONORIFIC + r"\.?\s*)+$")
_TRAILING_HONORIFIC_RE = re.compile(r"\s+(" + _HONORIFIC + r"\.?)$")
_PAGE_NUMBER_RE = re.compile(r"^\d+$")
_LIST_END_RE = re.compile(r"^(?:_{3,}|\d+(?:\.\d+)?\.?\s|IN ATTENDANCE)")
_RANK_RE = re.compile(r"\((?:NS|Res)\)|\[NS\]")
_CAPS_WORD_RE = re.compile(r"\b[A-Z][A-Z'\-\.]+\b")
_ENTRY_HONORIFIC_RE = re.compile(
    r"^(?:Mr|Mrs|Ms|Mdm|Miss|Madam|Dr|Prof|Assoc|Asso|Er|RAdm|Radm|BG|MG|Inche|Encik|Asst|SPEAKER)\b",
    re.IGNORECASE,
)
_HEADING_RE = re.compile(r"^[A-Z][A-Z ]+$")
_LETTER_RUN_RE = re.compile(r"[a-z]+")
_NAME_HONORIFIC_RE = re.compile(
    r"^(?:(?:the honourable|assoc\.?|asso c|prof\.?|professor|dr|mr|mrs|ms|mdm|miss|madam|er|radm|bg|mg|inche|encik|asst|\(ns\)|\[ns\])\s+)+",
    re.IGNORECASE,
)
_NOT_LETTER_RE = re.compile(r"[^a-z]")
_NOT_LETTER_OR_SPACE_RE = re.compile(r"[^a-z ]")
_SINGLE_LETTER_RUN_RE = re.compile(r"\b([a-z])\s+(?=[a-z]\b)")
_NAME_PARTICLES = frozenset({"bin", "binte"})
_CONSTITUENCY_DROPPED_WORD = "grc"
_MIN_SHARED_NAME_WORDS = 2
_TITLE_ROLE_WORDS = frozenset(
    {
        "for",
        "of",
        "to",
        "in",
        "and",
        "the",
        "state",
        "senior",
        "deputy",
        "parliamentary",
        "secretary",
        "second",
        "speaker",
        "whip",
        "leader",
        "house",
        "coordinating",
        "co",
        "ordinating",
        "charge",
        "acting",
        "mr",
        "mdm",
        "opposition",
        "mentor",
        "schools",
        "higher",
        "skills",
        "covering",
        "with",
        "effect",
        "from",
        "government",
        "minister",
        "ministry",
        "prime",
        "office",
        "s",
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
    }
)
_NON_BREAKING_SPACE = "\xa0"
_SPACE = " "
_LINE_SEPARATOR = "\n"
_HYPHEN = "-"
_SPACED_HYPHEN = " -"
_SENTENCE_END = "."
_OPENING_BRACKETS = "(["
_CLOSING_BRACKETS = ")]"
_OPENING_BRACKET = "("
_CLOSING_BRACKET = ")"
_CONSTITUENCY_STRIPPED_CHARACTERS = " ("
_OFFICE_STRIPPED_CHARACTERS = " ,.;"
_ENTRY_LINE_STRIPPED_CHARACTERS = ". "


@dataclass(frozen=True)
class MinutesAttendanceEntry:
    printed_name: str
    printed_constituency: str
    office_printed: str
    entry_line_printed: str


@dataclass(frozen=True)
class _NameKey:
    words: frozenset[str]
    letters: str


def _get_lines(extracted_text: str) -> list[str]:
    text = _CONTROL_RE.sub(
        _LINE_SEPARATOR, extracted_text.replace(_NON_BREAKING_SPACE, _SPACE)
    )
    split_lines = [
        piece
        for line in text.splitlines()
        for piece in _ENTRY_START_RE.split(_SPACE_RE.sub(_SPACE, line).strip())
    ]
    lines = []
    carry = ""
    for split_line in split_lines:
        line = (carry + _SPACE + split_line).strip() if carry else split_line
        carry = ""
        if _HONORIFIC_ONLY_RE.match(line):
            carry = line
            continue
        trailing_honorific_match = _TRAILING_HONORIFIC_RE.search(line)
        if (
            trailing_honorific_match is not None
            and _OPENING_BRACKET in line[: trailing_honorific_match.start()]
        ):
            carry = trailing_honorific_match.group(1)
            line = line[: trailing_honorific_match.start()]
        lines.append(line)
    return lines


def _split_at_entry_starts(text: str) -> list[str]:
    pieces = []
    carry = ""
    for split_piece in _ENTRY_START_RE.split(text):
        piece = (carry + _SPACE + split_piece).strip() if carry else split_piece
        carry = ""
        if _HONORIFIC_ONLY_RE.match(piece):
            carry = piece
            continue
        pieces.append(piece)
    if carry:
        pieces.append(carry)
    return pieces


def _get_first_bracket_index(text: str) -> Optional[int]:
    unranked_text = _RANK_RE.sub(lambda match: _SPACE * len(match.group(0)), text)
    bracket_indexes = [
        index
        for index in (unranked_text.find(bracket) for bracket in _OPENING_BRACKETS)
        if index != -1
    ]
    return min(bracket_indexes) if bracket_indexes else None


def _get_close_index(text: str, open_index: int) -> Optional[int]:
    depth = 0
    for index in range(open_index, len(text)):
        if text[index] in _OPENING_BRACKETS:
            depth += 1
        elif text[index] in _CLOSING_BRACKETS:
            depth -= 1
            if depth == 0:
                return index
    return None


def _is_entry_line(line: str) -> bool:
    first_bracket_index = _get_first_bracket_index(line)
    if first_bracket_index is None:
        return False
    return (
        _CAPS_WORD_RE.search(line[:first_bracket_index]) is not None
        or _ENTRY_HONORIFIC_RE.match(line) is not None
    )


def _is_title_open(line: str) -> bool:
    first_bracket_index = _get_first_bracket_index(line)
    if first_bracket_index is None:
        return False
    close_index = _get_close_index(line, first_bracket_index)
    if close_index is None:
        return False
    rest = line[close_index + 1 :].strip()
    return rest not in ("", _SENTENCE_END) and not line.endswith(_SENTENCE_END)


def _join_lines(lines: list[str]) -> str:
    joined = ""
    for line in lines:
        if joined.endswith(_HYPHEN) and not joined.endswith(_SPACED_HYPHEN):
            joined += line
        elif joined:
            joined += _SPACE + line
        else:
            joined = line
    return joined.strip()


def _get_entry_line_groups(lines: list[str], present_index: int) -> list[list[str]]:
    entry_line_groups: list[list[str]] = []
    current_group: Optional[list[str]] = None
    is_open = False
    for line in lines[present_index + 1 :]:
        if not line or _PAGE_HEADER_RE.match(line) or _PAGE_NUMBER_RE.match(line):
            continue
        if _ABSENT_RE.match(line):
            current_group = None
            is_open = False
            continue
        if _LIST_END_RE.match(line):
            break
        if (
            is_open
            and current_group is not None
            and not _ENTRY_HONORIFIC_RE.match(line)
        ):
            current_group.append(line)
            is_open = not line.endswith(_SENTENCE_END)
            continue
        if _is_entry_line(line):
            current_group = [line]
            entry_line_groups.append(current_group)
            is_open = _is_title_open(line)
            continue
        if _HEADING_RE.match(line):
            continue
        break
    return entry_line_groups


def _get_chair_form_entry(
    piece: str, first_bracket_index: int, chair_form_end: int
) -> MinutesAttendanceEntry:
    close_index = _get_close_index(piece, first_bracket_index)
    inner = piece[first_bracket_index + 1 : close_index]
    inner_open_index = inner.find(_OPENING_BRACKET)
    if inner_open_index == -1:
        printed_name = inner.strip()
        printed_constituency = ""
    else:
        printed_name = inner[:inner_open_index].strip()
        printed_constituency = inner[
            inner_open_index + 1 : inner.rfind(_CLOSING_BRACKET)
        ].strip()
    return MinutesAttendanceEntry(
        printed_name=printed_name,
        printed_constituency=printed_constituency,
        office_printed=piece[:chair_form_end],
        entry_line_printed=piece.rstrip(_ENTRY_LINE_STRIPPED_CHARACTERS),
    )


def _get_entry(piece: str) -> Optional[MinutesAttendanceEntry]:
    first_bracket_index = _get_first_bracket_index(piece)
    if first_bracket_index is None:
        return None
    chair_form_match = CHAIR_FORM_PATTERN.match(piece)
    if chair_form_match is not None and chair_form_match.end() <= first_bracket_index:
        return _get_chair_form_entry(piece, first_bracket_index, chair_form_match.end())
    close_index = _get_close_index(piece, first_bracket_index)
    if close_index is None:
        return None
    office_printed = piece[close_index + 1 :].strip().strip(_OFFICE_STRIPPED_CHARACTERS)
    if not office_printed[:1].isalpha():
        return None
    return MinutesAttendanceEntry(
        printed_name=piece[:first_bracket_index].strip(),
        printed_constituency=piece[first_bracket_index + 1 : close_index].strip(
            _CONSTITUENCY_STRIPPED_CHARACTERS
        ),
        office_printed=office_printed,
        entry_line_printed=piece.rstrip(_ENTRY_LINE_STRIPPED_CHARACTERS),
    )


def get_minutes_attendance_entries(
    extracted_text: str,
) -> Optional[list[MinutesAttendanceEntry]]:
    lines = _get_lines(extracted_text)
    present_index = next(
        (index for index, line in enumerate(lines) if _PRESENT_RE.match(line)), None
    )
    if present_index is None:
        return None
    return [
        entry
        for entry_lines in _get_entry_line_groups(lines, present_index)
        for piece in _split_at_entry_starts(_join_lines(entry_lines))
        if (entry := _get_entry(piece)) is not None
    ]


def get_title_words(ministry_names: list[str]) -> frozenset[str]:
    return _TITLE_ROLE_WORDS | {
        word for name in ministry_names for word in _LETTER_RUN_RE.findall(name.lower())
    }


def is_title_readable(office_printed: str, title_words: frozenset[str]) -> bool:
    return all(
        word in title_words for word in _LETTER_RUN_RE.findall(office_printed.lower())
    )


def _get_constituency_key(constituency: Optional[str]) -> str:
    return _NOT_LETTER_RE.sub(
        "", (constituency or "").lower().replace(_CONSTITUENCY_DROPPED_WORD, "")
    )


def _get_name_key(name: str) -> _NameKey:
    unhonoured_name = _NAME_HONORIFIC_RE.sub("", name.strip()).lower()
    spaced_name = _SINGLE_LETTER_RUN_RE.sub(
        r"\1", _NOT_LETTER_OR_SPACE_RE.sub(_SPACE, unhonoured_name)
    )
    return _NameKey(
        words=frozenset(
            word for word in spaced_name.split() if word not in _NAME_PARTICLES
        ),
        letters=_NOT_LETTER_RE.sub("", unhonoured_name),
    )


def _is_same_name(entry_name_key: _NameKey, speaker_name: Optional[str]) -> bool:
    if speaker_name is None:
        return False
    speaker_name_key = _get_name_key(speaker_name)
    return (
        speaker_name_key.words == entry_name_key.words
        or speaker_name_key.letters == entry_name_key.letters
    )


def _get_sole_speaker_id(
    attendance_member_rows: list[AttendanceMemberRow],
) -> Optional[int]:
    if len(attendance_member_rows) != 1:
        return None
    return attendance_member_rows[0].speaker_id


def get_matched_speaker_id(
    minutes_attendance_entry: MinutesAttendanceEntry,
    attendance_member_rows: list[AttendanceMemberRow],
) -> Optional[int]:
    entry_name_key = _get_name_key(minutes_attendance_entry.printed_name)
    constituency_key = _get_constituency_key(
        minutes_attendance_entry.printed_constituency
    )
    constituency_rows = [
        attendance_member_row
        for attendance_member_row in attendance_member_rows
        if _get_constituency_key(attendance_member_row.location_name)
        == constituency_key
    ]
    same_name_speaker_id = _get_sole_speaker_id(
        [
            attendance_member_row
            for attendance_member_row in constituency_rows
            if _is_same_name(entry_name_key, attendance_member_row.speaker_name)
        ]
    )
    if same_name_speaker_id is not None:
        return same_name_speaker_id
    shared_words_speaker_id = _get_sole_speaker_id(
        [
            attendance_member_row
            for attendance_member_row in constituency_rows
            if attendance_member_row.speaker_name is not None
            and len(
                entry_name_key.words
                & _get_name_key(attendance_member_row.speaker_name).words
            )
            >= _MIN_SHARED_NAME_WORDS
        ]
    )
    if shared_words_speaker_id is not None:
        return shared_words_speaker_id
    return _get_sole_speaker_id(
        [
            attendance_member_row
            for attendance_member_row in attendance_member_rows
            if _is_same_name(entry_name_key, attendance_member_row.speaker_name)
        ]
    )
