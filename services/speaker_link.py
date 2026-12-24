# NOTE: the Chairman is not looked up by date, because the chair changes within a sitting.

import bisect
import json
import math
import re
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from typing import Iterable, Optional, Sequence

from crud.attendance import AttendanceSpeakerRow
from crud.speech import SpeechKindRow, SpeechRow, SpeechSpeakerRow
from enums import DivisionVoteNameRule, ReportVersion, SpeechKind
from exceptions import HansardUnlabelledSpeechError
from schemas.hansard_report_response import HansardReportSection
from schemas.listed_turn import ListedTurn
from schemas.unlabelled_speech import UnlabelledSpeechRange
from utils.division_vote_name import (
    ParsedVoteName,
    get_name_words,
    get_vote_lookup_keys,
)
from utils.markdown_parser import (
    ASTERISK,
    BYTE_ORDER_MARK,
    EMPHASIS_MARK,
    get_cleaned_report_markdown,
)
from utils.names import (
    CHAIR_FORM_PATTERN,
    CLOSING_PARENTHESIS,
    LABEL_COLON,
    MP_NAME_SEPARATOR,
    OPENING_PARENTHESIS,
    fold_mohamed,
    normalize_name,
    strip_title,
)
from utils.near_miss_name import (
    NearMissRoster,
    SittingAttendees,
    get_near_miss_speaker_id,
)
from utils.office import (
    Bracket,
    fold_office,
    get_label_office,
    is_name_bracket,
    parse_brackets,
    remove_brackets,
)
from utils.parliament_numbers import infer_parliament
from utils.speaker_resolution import (
    NameLookups,
    SpeakerLookups,
    build_strict_name_matches,
    resolve_folded_canonical_name,
    resolve_strict_canonical_name,
    resolve_unfolded_canonical_name,
    resolve_whole_canonical_name,
)
from utils.speaker_resolution_constants import (
    COLONIAL_PARLIAMENT_FALLBACKS,
    COLONIAL_PARLIAMENT_NUMBER,
    DEPUTY_SPEAKER_TERMS,
    DEPUTY_SPEAKER_WOMEN,
    NON_SPEAKERS,
    OFFICE_TO_HEAD_OF_STATE_TERMS,
    ROLE_AND_PARLIAMENT_TO_SPEAKER,
    ROLE_TO_DATED_TERMS,
    SPEAKER_WOMEN,
)
from utils.speaker_terms import SPEAKER_TERMS


class ChairRole(StrEnum):
    SPEAKER = "speaker"
    DEPUTY_SPEAKER = "deputy speaker"


CHAIRMAN_RE = re.compile(r"^(?:the ?|mr ?)?chairman:?$", re.IGNORECASE)
_ATTENDANCE_WORDS_MIN_WORD_COUNT = 2
_ANNOTATION_RE = re.compile(
    r"\[([^\]\[]{0,90}?)\s*(?:temporarily\s+)?in the Chair\]", re.IGNORECASE
)
_CHAIR_EVENT_RE = re.compile(
    r"Thereupon,? (?:Mr|Mdm) (Deputy Speaker|Speaker)\s*(?:\([^)]*\))? (?:left|took|resumed|vacated)[^.]{0,30}the Chair",
    re.IGNORECASE,
)
_HEADER_RE = re.compile(r"MPs Speaking:\|([^\n]*)")
_HEADER_TAG_RE = re.compile(
    r"^\s*(.*?)\s*\((?:Mr|Mdm) (Deputy Speaker|Speaker)\)\s*$", re.IGNORECASE
)
_SPEAKER_ROLE_RE = re.compile(r"^(?:Mr|Mdm)\s*Speaker$", re.IGNORECASE)
_DEPUTY_ROLE_RE = re.compile(r"^(?:Mr|Mdm)\s*Deputy\s*Speaker$", re.IGNORECASE)
_DEPUTY_MENTION_RE = re.compile(r"Deputy\s*Speaker", re.IGNORECASE)
_NAMED_DEPUTY_RE = re.compile(r"Deputy\s*Speaker\s*\(([^)]+)\)", re.IGNORECASE)
_TITLE_RE = re.compile(r"^(?:Mr|Mdm|Dr|Sir|Mrs|Ms)\s+")
BARE_DEPUTY_RE = re.compile(r"^mr deputy speaker:?$", re.IGNORECASE)
_NAMED_DEPUTY_ROW_RE = re.compile(
    r"^(?:Mr|Mdm)\s*Deputy\s*Speaker\s*\(([^)]+)\)", re.IGNORECASE
)
_NAMED_DEPUTY_LABEL_RE = re.compile(
    r"(?:Mr|Mdm)\s*Deputy\s*Speaker\s*\(([^)]+)\)\s*:", re.IGNORECASE
)
_SPEAKER_LABEL_RE = re.compile(r"\b(?:Mr|Mdm|Madam)\s*Speaker\s*:", re.IGNORECASE)
_SUSPENSION_RE = re.compile(
    r"Sitting (?:was )?suspended|Sitting resumed|resumed at \d", re.IGNORECASE
)
_MEMBER_LABEL_TAIL = r"\s*(?:\([^)]*\))?\s*:"
_LABEL_TRAILING_CHARACTERS = ";, "
_NON_LETTER_RE = re.compile(r"[^a-z ]")
_TRAILING_PARENTHETICAL_RE = re.compile(r"\s*\([^)]*\)\s*$")
_ALIGN_KEY_LENGTH = 35
_MIN_ALIGN_KEY_LENGTH = 12
_EVENT_SLACK = 3
_TITLE_WORDS = frozenset({"mr", "mdm", "ms", "mrs", "dr", "sir"})
_CARRIED_HOLDER_OPENER = " ("
_ACTING_PREFIX = "acting "
_ACTING_SUFFIX = " acting"
_FOLDED_AND_SEPARATOR = " and "

CARRIED_ROLES = ("The Chief Secretary",)

_WOMAN_SPEAKER_LABEL = "Mdm Speaker"
_WOMAN_TITLE_PREFIX = "Mdm"
_SPEAKER_LABELS = ("Mr Speaker", _WOMAN_SPEAKER_LABEL)
_DEPUTY_SPEAKER_LABELS = (
    "Mr Deputy Speaker",
    "Mr DeputySpeaker",
    "Mdm Deputy Speaker",
    "Mdm DeputySpeaker",
    "The Deputy Speaker",
)

DATE_DEPENDENT_ROLES = (*ROLE_TO_DATED_TERMS, *_SPEAKER_LABELS, *_DEPUTY_SPEAKER_LABELS)

_LEADING_LIST_NUMBER_RE = re.compile(r"^\d+\\?\.\s*")
_LEADING_DOT_RE = re.compile(r"^\.\s+")
_ASSOC_PROF_RE = re.compile(r"\bAssoc(?:\.Prof\.| Prof\.)")
_RANK_QUALIFIER_RE = re.compile(r"\s*[\[(](?:NS|Res)[\])]\s*")
_TRAILING_MR_SPEAKER_RE = re.compile(r"\s+Mr Speaker,?$")
_LEADING_QUOTE_RE = re.compile(r"^[\"“”'‘’]+")
_TRAILING_DASH_RE = re.compile(r"\s*[–—-]+$")
_TRAILING_NAME_DOT_RE = re.compile(r"(?<=[A-Za-z]{3})\.$")
_UPPERCASE_TITLE_RE = re.compile(r"^(?:MR|MRS|MS|DR|MDM|PROF)\b")
_PRESIDING_BRACKET_RE = re.compile(r"\s*\((?:Mr|Mdm) Speaker\)$")
_WHITESPACE_RE = re.compile(r"\s+")
_INVERTED_NAME_RE = re.compile(r"^([A-Z][a-z]+), ([A-Z][a-z]+)$")
_DOUBLED_LABEL_RE = re.compile(r"^(.{6,}?)\s+\1$")
_PARENTHESIS_RE = re.compile(r"\(([^)]+)\)")
_LABEL_PUNCTUATION_RE = re.compile(r"[()\[\]:;,]")
_TITLE_DOT_PREFIX_RE = re.compile(r"^(Mr|Mrs|Dr|Ms)\.\s+")
_GLUED_TITLE_RE = re.compile(r"^(Mr|Mrs|Dr|Ms|Mdm)([A-Z])")
_TITLED_RE = re.compile(r"^(?:Mr|Mrs|Ms|Mdm|Dr|Miss|Inche|Encik|Assoc|Prof|Er)\b")

_ADDRESS_TITLES = (
    "GOVERNOR'S ADDRESS",
    "PRESIDENT'S ADDRESS",
    "YANG DI-PERTUAN NEGARA'S SPEECH",
)

# NOTE: SPRS prints these labels without the opening bracket.
_LABEL_WITHOUT_OPENING_BRACKET_TO_LABEL = {
    "Inche Mohd. Ali Bin Alwi Kampong Kembangan)": "Inche Mohd. Ali Bin Alwi (Kampong Kembangan)",
    "Ms Foo Mee Har West Coast)": "Ms Foo Mee Har (West Coast)",
}


@dataclass(frozen=True)
class DeputySpeakerNames:
    speech_id_to_deputy_name: dict[int, str]
    labelled: set[str]
    mentioned: set[str]


@dataclass(frozen=True)
class ChairMark:
    position: int
    end: int
    deputy_name: Optional[str]


@dataclass(frozen=True)
class SectionSpan:
    title: str
    start: int
    end: int


@dataclass(frozen=True)
class SittingText:
    text: str
    section_spans: list[SectionSpan]
    chair_marks: list[ChairMark]


@dataclass(frozen=True)
class ChairAnnotation:
    position: int
    text: str


def _normalize_text(text: str) -> str:
    return _WHITESPACE_RE.sub(" ", text.replace(ASTERISK, "")).strip()


def _get_header_holders(markdown: str) -> dict[str, set[str]]:
    header = _HEADER_RE.search(markdown)
    if header is None:
        return {}
    role_to_holder_names: dict[str, set[str]] = {}
    for entry in header.group(1).split(MP_NAME_SEPARATOR):
        tag = _HEADER_TAG_RE.match(entry.replace(ASTERISK, ""))
        if tag is not None:
            role_to_holder_names.setdefault(tag.group(2).lower(), set()).add(
                _TITLE_RE.sub("", tag.group(1).strip())
            )
    return role_to_holder_names


def _get_positions(
    normalized_text: str, speech_rows: list[SpeechRow]
) -> list[Optional[int]]:
    positions: list[Optional[int]] = []
    cursor = 0
    for speech_row in speech_rows:
        key = _normalize_text(speech_row.transcript)[:_ALIGN_KEY_LENGTH]
        found = (
            normalized_text.find(key, cursor)
            if len(key) >= _MIN_ALIGN_KEY_LENGTH
            else -1
        )
        positions.append(found if found >= 0 else None)
        if found >= 0:
            cursor = found + 1
    return positions


def _get_name_words(name: str) -> set[str]:
    return set(_NON_LETTER_RE.sub("", name.lower()).split()) - _TITLE_WORDS


def _is_other_name_in_annotations(
    annotations: list[ChairAnnotation], name: str
) -> bool:
    for annotation in annotations:
        named = _PARENTHESIS_RE.search(_normalize_text(annotation.text))
        if named is not None and not (
            _get_name_words(named.group(1)) & _get_name_words(name)
        ):
            return True
    return False


def _get_bound_position(
    positions: list[Optional[int]], index: int, annotations: list[ChairAnnotation]
) -> Optional[int]:
    if positions[index] is not None:
        return positions[index]
    low = next(
        (
            positions[row_index]
            for row_index in range(index - 1, -1, -1)
            if positions[row_index] is not None
        ),
        0,
    )
    high = next(
        (
            positions[row_index]
            for row_index in range(index + 1, len(positions))
            if positions[row_index] is not None
        ),
        None,
    )
    if any(
        low <= annotation.position < (high if high is not None else math.inf)
        for annotation in annotations
    ):
        return None
    return low + 1


def get_chairman_names(markdown: str, speech_rows: list[SpeechRow]) -> dict[int, str]:
    normalized_text = _normalize_text(markdown)
    annotations = [
        ChairAnnotation(match.start(), match.group(1))
        for match in _ANNOTATION_RE.finditer(normalized_text)
    ]
    events = [
        (match.start(), match.group(1).lower())
        for match in _CHAIR_EVENT_RE.finditer(normalized_text)
    ]
    role_to_holder_names = _get_header_holders(markdown)
    is_header_present = bool(_HEADER_RE.search(markdown))
    is_deputy_named = bool(_DEPUTY_MENTION_RE.search(normalized_text))
    suspension_positions = [
        match.start() for match in _SUSPENSION_RE.finditer(normalized_text)
    ]
    positions = _get_positions(normalized_text, speech_rows)
    speech_id_to_name: dict[int, str] = {}
    for index, speech_row in enumerate(speech_rows):
        if not speech_row.speaker or not CHAIRMAN_RE.match(speech_row.speaker):
            continue
        position = _get_bound_position(positions, index, annotations)
        if position is None:
            continue
        preceding = [
            annotation for annotation in annotations if annotation.position < position
        ]
        after_roles = {
            role
            for event_position, role in events
            if event_position >= position - _EVENT_SLACK
        }
        before_roles = {
            role
            for event_position, role in events
            if event_position < position - _EVENT_SLACK
        }
        if preceding:
            annotation_position = preceding[-1].position
            text = _normalize_text(preceding[-1].text)
            named_deputy = _NAMED_DEPUTY_RE.search(text)
            if named_deputy is not None or not (
                _SPEAKER_ROLE_RE.match(text) or _DEPUTY_ROLE_RE.match(text)
            ):
                if any(
                    annotation_position < event_position < position
                    for event_position, _ in events
                ):
                    continue
                speech_id_to_name[speech_row.id] = (
                    named_deputy.group(1).strip() if named_deputy is not None else text
                )
            elif _SPEAKER_ROLE_RE.match(text):
                holders = role_to_holder_names.get(ChairRole.SPEAKER, set())
                if (
                    after_roles == {ChairRole.SPEAKER}
                    and not before_roles
                    and len(holders) == 1
                ):
                    speech_id_to_name[speech_row.id] = next(iter(holders))
                # NOTE: a Deputy Speaker named anywhere in the report, or a suspension, may hand over the chair without a note, so the header's Speaker takes the chair only without either.
                elif (
                    len(holders) == 1
                    and not is_deputy_named
                    and not any(
                        annotation_position < event_position < position
                        for event_position, _ in events
                    )
                    and not any(
                        annotation_position < suspension_position < position
                        for suspension_position in suspension_positions
                    )
                ):
                    speech_id_to_name[speech_row.id] = next(iter(holders))
                # NOTE: with no MPs Speaking header, the annotation goes to stage 8, which finds the Speaker in SPEAKER_TERMS.
                elif not is_header_present and not any(
                    annotation_position < event_position < position
                    for event_position, _ in events
                ):
                    speech_id_to_name[speech_row.id] = text
            continue
        if len(after_roles) != 1:
            continue
        holders = role_to_holder_names.get(next(iter(after_roles)), set())
        if len(holders) != 1:
            continue
        name = next(iter(holders))
        if not _is_other_name_in_annotations(annotations, name):
            speech_id_to_name[speech_row.id] = name
    return speech_id_to_name


def get_deputy_speaker_names(
    markdown: str, speech_rows: list[SpeechRow]
) -> DeputySpeakerNames:
    normalized_text = _normalize_text(markdown)
    annotations = [
        ChairAnnotation(match.start(), match.group(1))
        for match in _ANNOTATION_RE.finditer(normalized_text)
    ]
    position_to_deputy_match = {
        annotation.position: _NAMED_DEPUTY_RE.search(_normalize_text(annotation.text))
        for annotation in annotations
    }
    position_to_deputy_name = {
        position: _TITLE_RE.sub("", match.group(1).strip())
        for position, match in position_to_deputy_match.items()
        if match is not None
    }
    events = [match.start() for match in _CHAIR_EVENT_RE.finditer(normalized_text)]
    positions = _get_positions(normalized_text, speech_rows)
    speech_id_to_deputy_name: dict[int, str] = {}
    labelled: set[str] = set()
    for index, speech_row in enumerate(speech_rows):
        if not speech_row.speaker:
            continue
        named_deputy_match = _NAMED_DEPUTY_ROW_RE.match(speech_row.speaker.strip())
        if named_deputy_match is not None:
            labelled.add(_TITLE_RE.sub("", named_deputy_match.group(1).strip()))
        if not BARE_DEPUTY_RE.match(speech_row.speaker.strip()):
            continue
        position = _get_bound_position(positions, index, annotations)
        if position is None:
            continue
        preceding = [
            annotation.position
            for annotation in annotations
            if annotation.position < position
        ]
        deputy_name = position_to_deputy_name.get(preceding[-1]) if preceding else None
        if deputy_name is not None and not any(
            preceding[-1] < event_position < position for event_position in events
        ):
            speech_id_to_deputy_name[speech_row.id] = deputy_name
    mentioned = set(position_to_deputy_name.values()) | labelled
    header = _HEADER_RE.search(markdown)
    for entry in header.group(1).split(MP_NAME_SEPARATOR) if header is not None else []:
        name = _TITLE_RE.sub(
            "", _TRAILING_PARENTHETICAL_RE.sub("", entry.replace(ASTERISK, "").strip())
        )
        if name:
            mentioned.add(name)
    return DeputySpeakerNames(speech_id_to_deputy_name, labelled, mentioned)


def _build_chair_marks(text: str) -> list[ChairMark]:
    chair_marks = []
    for match in _ANNOTATION_RE.finditer(text):
        named_deputy_match = _NAMED_DEPUTY_RE.search(match.group(1))
        chair_marks.append(
            ChairMark(
                match.start(),
                match.end(),
                None
                if named_deputy_match is None
                else named_deputy_match.group(1).strip(),
            )
        )
    for match in _NAMED_DEPUTY_LABEL_RE.finditer(text):
        chair_marks.append(
            ChairMark(match.start(), match.end(), match.group(1).strip())
        )
    for pattern in (_CHAIR_EVENT_RE, _SPEAKER_LABEL_RE, _SUSPENSION_RE):
        chair_marks.extend(
            ChairMark(match.start(), match.end(), None)
            for match in pattern.finditer(text)
        )
    return sorted(chair_marks, key=lambda chair_mark: chair_mark.position)


def build_sitting_text_from_markdown(markdown: str) -> SittingText:
    text = _normalize_text(markdown)
    return SittingText(text, [], _build_chair_marks(text))


def build_sitting_text_from_sections(sections: str) -> SittingText:
    parts = []
    section_spans = []
    length = 0
    for raw_section in json.loads(sections):
        section = HansardReportSection.model_validate(raw_section)
        title = "" if section.title is None else _normalize_text(section.title)
        body = (
            ""
            if section.content is None
            else _normalize_text(
                get_cleaned_report_markdown(section.content, ReportVersion.SPRS3)
            )
        )
        part = f"{title} {body} "
        section_spans.append(SectionSpan(title.lower(), length, length + len(part)))
        parts.append(part)
        length += len(part)
    text = "".join(parts)
    return SittingText(text, section_spans, _build_chair_marks(text))


def _get_chair_deputy_name(
    sitting_text: SittingText, chair_mark_positions: list[int], position: int
) -> Optional[str]:
    index = bisect.bisect_left(chair_mark_positions, position)
    if index == 0:
        return None
    last_chair_mark = sitting_text.chair_marks[index - 1]
    if last_chair_mark.deputy_name is None:
        return None
    member_label_re = re.compile(
        re.escape(last_chair_mark.deputy_name) + _MEMBER_LABEL_TAIL
    )
    if member_label_re.search(sitting_text.text, last_chair_mark.end, position):
        return None
    if index < len(sitting_text.chair_marks):
        next_deputy_name = sitting_text.chair_marks[index].deputy_name
        if next_deputy_name is not None and _get_name_words(
            next_deputy_name
        ) & _get_name_words(last_chair_mark.deputy_name):
            return None
    return last_chair_mark.deputy_name


def _get_section_positions(
    sitting_text: SittingText, section_span: SectionSpan, speech_rows: list[SpeechRow]
) -> list[Optional[int]]:
    section_text = sitting_text.text[section_span.start : section_span.end]
    return [
        None if position is None else position + section_span.start
        for position in _get_positions(section_text, speech_rows)
    ]


# NOTE: two sections of a sitting can share a title, one per reading, so the report is aligned in the one that places most of its rows, and in none on a tie.
def _get_sitting_positions(
    sitting_text: SittingText, report_title: str, speech_rows: list[SpeechRow]
) -> Optional[list[Optional[int]]]:
    title = _normalize_text(report_title).lower()
    section_spans = [
        section_span
        for section_span in sitting_text.section_spans
        if section_span.title == title
    ]
    if not section_spans:
        return _get_positions(sitting_text.text, speech_rows)
    section_positions = [
        _get_section_positions(sitting_text, section_span, speech_rows)
        for section_span in section_spans
    ]
    aligned_counts = [
        sum(position is not None for position in positions)
        for positions in section_positions
    ]
    most_aligned = max(aligned_counts)
    if aligned_counts.count(most_aligned) > 1:
        return None
    return section_positions[aligned_counts.index(most_aligned)]


def get_sitting_deputy_speaker_names(
    sitting_text: SittingText, report_title: str, speech_rows: list[SpeechRow]
) -> dict[int, str]:
    positions = _get_sitting_positions(sitting_text, report_title, speech_rows)
    if positions is None:
        return {}
    chair_mark_positions = [
        chair_mark.position for chair_mark in sitting_text.chair_marks
    ]
    chair_mark_annotations = [
        ChairAnnotation(chair_mark.position, "")
        for chair_mark in sitting_text.chair_marks
    ]
    speech_id_to_deputy_name = {}
    for index, speech_row in enumerate(speech_rows):
        if not speech_row.speaker or not BARE_DEPUTY_RE.match(
            speech_row.speaker.strip()
        ):
            continue
        position = _get_bound_position(positions, index, chair_mark_annotations)
        if position is None:
            continue
        deputy_name = _get_chair_deputy_name(
            sitting_text, chair_mark_positions, position
        )
        if deputy_name is not None:
            speech_id_to_deputy_name[speech_row.id] = deputy_name
    return speech_id_to_deputy_name


def get_deputy_speaker_names_in_text(text: str) -> set[str]:
    names = {
        _TITLE_RE.sub("", match.group(1).strip())
        for match in _NAMED_DEPUTY_RE.finditer(_normalize_text(text))
    }
    names |= _get_header_holders(text).get(ChairRole.DEPUTY_SPEAKER, set())
    return names


def get_carried_role_names(speech_rows: list[SpeechRow]) -> dict[int, str]:
    role_to_holder: dict[str, str] = {}
    speech_id_to_name: dict[int, str] = {}
    for speech_row in speech_rows:
        if not speech_row.speaker:
            continue
        speaker = speech_row.speaker.rstrip(LABEL_COLON).strip()
        for role in CARRIED_ROLES:
            holder = role_to_holder.get(role)
            if speaker == role and holder is not None:
                speech_id_to_name[speech_row.id] = holder
            elif speaker.startswith(role + _CARRIED_HOLDER_OPENER):
                role_to_holder[role] = (
                    speaker[len(role + _CARRIED_HOLDER_OPENER) :]
                    .rstrip(CLOSING_PARENTHESIS)
                    .strip()
                )
    return speech_id_to_name


def get_office_only_label_key(speaker_label: str) -> Optional[str]:
    if OPENING_PARENTHESIS in speaker_label:
        return None
    office = get_label_office(speaker_label)
    if office is None:
        return None
    if CHAIR_FORM_PATTERN.search(office):
        return None
    return fold_office(office)


def _is_stand_in_entry(office_key: str, folded_entry_office: str) -> bool:
    for office in (office_key, *office_key.split(_FOLDED_AND_SEPARATOR)):
        if re.search(rf"\b{_ACTING_PREFIX}{re.escape(office)}\b", folded_entry_office):
            return True
        if folded_entry_office == f"{office}{_ACTING_SUFFIX}":
            return True
    return False


def get_office_holder_speaker_id(
    office_key: str,
    speaker_id_to_office_printed: dict[int, str],
    present_speaker_ids: frozenset[int],
    unlinked_offices_printed: Sequence[str],
) -> Optional[int]:
    speaker_id_to_folded_office = {
        speaker_id: fold_office(office_printed)
        for speaker_id, office_printed in speaker_id_to_office_printed.items()
    }
    unlinked_folded_offices = [
        fold_office(office_printed) for office_printed in unlinked_offices_printed
    ]
    for folded_office in (
        *speaker_id_to_folded_office.values(),
        *unlinked_folded_offices,
    ):
        if _is_stand_in_entry(office_key, folded_office):
            return None
    holder_speaker_ids = [
        speaker_id
        for speaker_id, folded_office in speaker_id_to_folded_office.items()
        if folded_office == office_key
    ]
    if len(holder_speaker_ids) != 1:
        return None
    if office_key in unlinked_folded_offices:
        return None
    if holder_speaker_ids[0] not in present_speaker_ids:
        return None
    return holder_speaker_ids[0]


def _is_unlabelled_speech(speaker: Optional[str], kind: Optional[SpeechKind]) -> bool:
    return speaker is None and kind == SpeechKind.SPEECH


def _get_unlabelled_row_index(
    report_id: str,
    speech_rows: list[SpeechKindRow],
    transcript_start: str,
    first_index: int,
) -> int:
    for index in range(first_index, len(speech_rows)):
        speech_row = speech_rows[index]
        if _is_unlabelled_speech(
            speech_row.speaker, speech_row.kind
        ) and speech_row.transcript.removeprefix(EMPHASIS_MARK).startswith(
            transcript_start
        ):
            return index
    raise HansardUnlabelledSpeechError(
        f"Report {report_id}: no unlabelled row starts with {transcript_start!r}"
    )


# NOTE: the stored transcript keeps the stray mark a language note leaves open (`_[_Please refer ...`), which the range's locator, written from the parse, lacks
def get_unlabelled_range_speaker_ids(
    speech_range: UnlabelledSpeechRange,
    speech_rows: list[SpeechKindRow],
    speaker_id: int,
) -> dict[int, int]:
    start = _get_unlabelled_row_index(
        speech_range.report_id, speech_rows, speech_range.first_transcript_start, 0
    )
    end = _get_unlabelled_row_index(
        speech_range.report_id, speech_rows, speech_range.last_transcript_start, start
    )
    return {
        speech_row.id: speaker_id
        for speech_row in speech_rows[start : end + 1]
        if _is_unlabelled_speech(speech_row.speaker, speech_row.kind)
        and speech_row.speaker_id is None
    }


def _get_listed_turn_row_index(
    listed_turn: ListedTurn, speech_rows: list[SpeechKindRow]
) -> Optional[int]:
    return next(
        (
            index
            for index, speech_row in enumerate(speech_rows)
            if speech_row.speaker == listed_turn.printed_label
            and speech_row.transcript.removeprefix(EMPHASIS_MARK).startswith(
                listed_turn.first_words
            )
        ),
        None,
    )


# NOTE: a turn the source now prints with a bold label has no stored row that opens with the listed words, so it has nothing to credit here.
def get_listed_turn_speaker_ids(
    listed_turn: ListedTurn, speech_rows: list[SpeechKindRow], speaker_id: int
) -> dict[int, int]:
    start = _get_listed_turn_row_index(listed_turn, speech_rows)
    if start is None:
        return {}
    speech_id_to_speaker_id: dict[int, int] = {}
    for speech_row in speech_rows[start:]:
        if speech_row.speaker == listed_turn.printed_label:
            if speech_row.speaker_id is None:
                speech_id_to_speaker_id[speech_row.id] = speaker_id
            continue
        if (
            speech_row.speaker is not None
            or speech_row.kind != SpeechKind.CHAMBER_EVENT
        ):
            break
    return speech_id_to_speaker_id


def _clean_speaker_label(speaker_label: str) -> str:
    speaker_label = speaker_label.replace(BYTE_ORDER_MARK, "").strip()
    speaker_label = _LABEL_WITHOUT_OPENING_BRACKET_TO_LABEL.get(
        speaker_label, speaker_label
    )
    speaker_label = _LEADING_LIST_NUMBER_RE.sub("", speaker_label)
    speaker_label = _LEADING_DOT_RE.sub("", speaker_label)
    speaker_label = _ASSOC_PROF_RE.sub("Assoc. Prof.", speaker_label)
    speaker_label = _RANK_QUALIFIER_RE.sub(" ", speaker_label)
    speaker_label = _TRAILING_MR_SPEAKER_RE.sub("", speaker_label)
    speaker_label = _LEADING_QUOTE_RE.sub("", speaker_label)
    speaker_label = _PRESIDING_BRACKET_RE.sub("", speaker_label)
    speaker_label = _TRAILING_DASH_RE.sub("", speaker_label)
    speaker_label = _TRAILING_NAME_DOT_RE.sub("", speaker_label)
    if _UPPERCASE_TITLE_RE.match(speaker_label) and speaker_label.isupper():
        speaker_label = speaker_label.title()
    speaker_label = (
        _WHITESPACE_RE.sub(" ", speaker_label)
        .rstrip(_LABEL_TRAILING_CHARACTERS)
        .strip()
    )
    if speaker_label.count(OPENING_PARENTHESIS) > speaker_label.count(
        CLOSING_PARENTHESIS
    ):
        cut = speaker_label.rfind(OPENING_PARENTHESIS)
        inner = speaker_label[cut + 1 :].strip()
        speaker_label = (
            f"{speaker_label[:cut]}({inner})"
            if _TITLED_RE.match(inner)
            else speaker_label[:cut].strip()
        )
    inverted = _INVERTED_NAME_RE.match(speaker_label)
    if inverted is not None:
        speaker_label = f"{inverted.group(2)} {inverted.group(1)}"
    doubled = _DOUBLED_LABEL_RE.match(speaker_label)
    return doubled.group(1) if doubled is not None else speaker_label


def _get_bracket_name(bracket: Bracket) -> str:
    return remove_brackets(bracket.inner, parse_brackets(bracket.inner))


def get_holders_on(terms: Sequence[tuple[date, date, str]], day: date) -> list[str]:
    return [name for first, last, name in terms if first <= day <= last]


def _get_holder_on(
    terms: Sequence[tuple[date, date, str]], sitting_date: Optional[datetime]
) -> Optional[str]:
    if sitting_date is None:
        return None
    holders = get_holders_on(terms, sitting_date.date())
    return holders[0] if len(holders) == 1 else None


@dataclass(frozen=True)
class ResolvedName:
    canonical_name: Optional[str]
    parliament_number: int


def _resolve_with_parliament_fallback(
    name: str,
    parliament_number: int,
    lookups: SpeakerLookups,
    name_parliament_number_to_speaker_id: dict[tuple[str, int], int],
) -> ResolvedName:
    for resolve_name in (
        resolve_unfolded_canonical_name,
        resolve_folded_canonical_name,
    ):
        canonical_name = resolve_name(name, parliament_number, lookups)
        if canonical_name is not None:
            return ResolvedName(canonical_name, parliament_number)
        if parliament_number != COLONIAL_PARLIAMENT_NUMBER:
            continue
        for fallback_parliament_number in COLONIAL_PARLIAMENT_FALLBACKS:
            candidate = resolve_name(name, fallback_parliament_number, lookups)
            if (
                candidate
                and (candidate, fallback_parliament_number)
                in name_parliament_number_to_speaker_id
            ):
                return ResolvedName(candidate, fallback_parliament_number)
    return ResolvedName(None, parliament_number)


def _get_speaker_id(
    name: str,
    parliament_number: int,
    lookups: SpeakerLookups,
    name_parliament_number_to_speaker_id: dict[tuple[str, int], int],
) -> Optional[int]:
    resolved_name = _resolve_with_parliament_fallback(
        name, parliament_number, lookups, name_parliament_number_to_speaker_id
    )
    return (
        name_parliament_number_to_speaker_id.get(
            (resolved_name.canonical_name, resolved_name.parliament_number)
        )
        if resolved_name.canonical_name
        else None
    )


@dataclass(frozen=True)
class VoteSpeakerMatch:
    speaker_id: int
    name_rule: DivisionVoteNameRule


@dataclass(frozen=True)
class VoteNameLookups:
    speaker_lookups: SpeakerLookups
    inverted_name_to_canonical: dict[tuple[str, int], str]
    name_parliament_number_to_speaker_id: dict[tuple[str, int], int]
    speaker_id_to_person_id: dict[int, Optional[int]]
    speaker_id_to_party: dict[int, str]
    speaker_id_to_name_words: dict[int, frozenset[str]]


@dataclass(frozen=True)
class ResolvedVoteName:
    name: ParsedVoteName
    name_to_resolve: str
    vote_speaker_match: Optional[VoteSpeakerMatch]


def resolve_vote_speaker(
    name: str,
    parliament_number: int,
    lookups: SpeakerLookups,
    inverted_name_to_canonical: dict[tuple[str, int], str],
    name_parliament_number_to_speaker_id: dict[tuple[str, int], int],
    speaker_id_to_person_id: dict[int, Optional[int]],
) -> Optional[VoteSpeakerMatch]:
    if parliament_number != COLONIAL_PARLIAMENT_NUMBER:
        candidate_parliament_numbers = (parliament_number,)
    else:
        candidate_parliament_numbers = (
            COLONIAL_PARLIAMENT_NUMBER,
            *COLONIAL_PARLIAMENT_FALLBACKS,
        )
    # NOTE: a name that already reads as two Members stays unlinked, so the fold waits for a name that reads as none.
    name_to_match = name
    name_lookups: NameLookups = lookups
    if not any(
        build_strict_name_matches(
            name, candidate_parliament_number, lookups, inverted_name_to_canonical
        )
        for candidate_parliament_number in candidate_parliament_numbers
    ):
        name_to_match = fold_mohamed(name)
        name_lookups = lookups.mohamed_folded
        inverted_name_to_canonical = lookups.mohamed_folded.inverted
    vote_speaker_matches: list[VoteSpeakerMatch] = []
    for candidate_parliament_number in candidate_parliament_numbers:
        strict_match = resolve_strict_canonical_name(
            name_to_match,
            candidate_parliament_number,
            name_lookups,
            inverted_name_to_canonical,
        )
        if strict_match is None:
            continue
        speaker_id = name_parliament_number_to_speaker_id.get(
            (strict_match.canonical_name, candidate_parliament_number)
        )
        if speaker_id is not None:
            vote_speaker_matches.append(
                VoteSpeakerMatch(speaker_id, strict_match.name_rule)
            )
    if not vote_speaker_matches:
        return None
    person_ids = {
        speaker_id_to_person_id.get(match.speaker_id) for match in vote_speaker_matches
    }
    if len(vote_speaker_matches) > 1 and (len(person_ids) != 1 or None in person_ids):
        return None
    return vote_speaker_matches[0]


def _get_attendance_word_speaker_id(
    name_to_resolve: str,
    candidate_speaker_ids: frozenset[int],
    speaker_id_to_name_words: dict[int, frozenset[str]],
) -> Optional[int]:
    matching_speaker_ids = {
        speaker_id
        for lookup_key in get_vote_lookup_keys(name_to_resolve)
        if len(printed_words := get_name_words(lookup_key))
        >= _ATTENDANCE_WORDS_MIN_WORD_COUNT
        for speaker_id in candidate_speaker_ids
        if printed_words <= speaker_id_to_name_words.get(speaker_id, frozenset())
    }
    if len(matching_speaker_ids) != 1:
        return None
    return next(iter(matching_speaker_ids))


def _get_linked_speaker_ids(resolved_names: list[ResolvedVoteName]) -> frozenset[int]:
    return frozenset(
        resolved_name.vote_speaker_match.speaker_id
        for resolved_name in resolved_names
        if resolved_name.vote_speaker_match is not None
    )


def _link_unshared_speaker_ids(
    resolved_names: list[ResolvedVoteName],
    index_to_speaker_id: dict[int, int],
    name_rule: DivisionVoteNameRule,
) -> list[ResolvedVoteName]:
    speaker_id_to_name_count = Counter(index_to_speaker_id.values())
    return [
        ResolvedVoteName(
            name=resolved_name.name,
            name_to_resolve=resolved_name.name_to_resolve,
            vote_speaker_match=VoteSpeakerMatch(index_to_speaker_id[index], name_rule),
        )
        if index in index_to_speaker_id
        and speaker_id_to_name_count[index_to_speaker_id[index]] == 1
        else resolved_name
        for index, resolved_name in enumerate(resolved_names)
    ]


def resolve_by_attendance_words(
    resolved_names: list[ResolvedVoteName],
    attendee_speaker_ids: frozenset[int],
    speaker_id_to_name_words: dict[int, frozenset[str]],
) -> list[ResolvedVoteName]:
    candidate_speaker_ids = attendee_speaker_ids - _get_linked_speaker_ids(
        resolved_names
    )
    index_to_speaker_id: dict[int, int] = {}
    for index, resolved_name in enumerate(resolved_names):
        if resolved_name.vote_speaker_match is not None:
            continue
        speaker_id = _get_attendance_word_speaker_id(
            resolved_name.name_to_resolve,
            candidate_speaker_ids,
            speaker_id_to_name_words,
        )
        if speaker_id is not None:
            index_to_speaker_id[index] = speaker_id
    return _link_unshared_speaker_ids(
        resolved_names, index_to_speaker_id, DivisionVoteNameRule.ATTENDANCE_WORDS
    )


def resolve_by_near_miss(
    resolved_names: list[ResolvedVoteName],
    parliament_number: int,
    sitting_attendees: SittingAttendees,
    near_miss_roster: NearMissRoster,
) -> list[ResolvedVoteName]:
    linked_speaker_ids = _get_linked_speaker_ids(resolved_names)
    index_to_speaker_id: dict[int, int] = {}
    for index, resolved_name in enumerate(resolved_names):
        if resolved_name.vote_speaker_match is not None:
            continue
        lookup_key, *_ = get_vote_lookup_keys(resolved_name.name_to_resolve)
        speaker_id = get_near_miss_speaker_id(
            lookup_key,
            parliament_number,
            near_miss_roster,
            sitting_attendees,
            linked_speaker_ids,
        )
        if speaker_id is not None:
            index_to_speaker_id[index] = speaker_id
    return _link_unshared_speaker_ids(
        resolved_names, index_to_speaker_id, DivisionVoteNameRule.NEAR_MISS
    )


# NOTE: tried only after the strict tiers, by whole words and then by near miss. A Member linked in this list is never a candidate, and two names that take the same candidate both stay unlinked.
def resolve_by_attendance_list(
    resolved_names: list[ResolvedVoteName],
    parliament_number: int,
    sitting_attendees: SittingAttendees,
    name_lookups: VoteNameLookups,
) -> list[ResolvedVoteName]:
    return resolve_by_near_miss(
        resolve_by_attendance_words(
            resolved_names,
            sitting_attendees.speaker_ids,
            name_lookups.speaker_id_to_name_words,
        ),
        parliament_number,
        sitting_attendees,
        name_lookups.speaker_lookups.near_miss_roster,
    )


def _get_presiding_officer_id(
    name: Optional[str],
    parliament_number: int,
    lookups: SpeakerLookups,
    name_parliament_number_to_speaker_id: dict[tuple[str, int], int],
) -> Optional[int]:
    if not name:
        return None
    return _get_speaker_id(
        name, parliament_number, lookups, name_parliament_number_to_speaker_id
    )


def _resolve_presiding_officer(
    speaker_label: str,
    parliament_number: int,
    sitting_date: Optional[datetime],
    lookups: SpeakerLookups,
    name_parliament_number_to_speaker_id: dict[tuple[str, int], int],
) -> Optional[int]:
    if speaker_label in _SPEAKER_LABELS:
        holder = _get_holder_on(SPEAKER_TERMS, sitting_date)
        is_woman_label = speaker_label == _WOMAN_SPEAKER_LABEL
        if is_woman_label != (holder in SPEAKER_WOMEN):
            return None
        return _get_presiding_officer_id(
            holder, parliament_number, lookups, name_parliament_number_to_speaker_id
        )
    if speaker_label.startswith(_DEPUTY_SPEAKER_LABELS):
        named_match = _PARENTHESIS_RE.search(speaker_label)
        terms = (
            [
                (start_date, end_date, holder)
                for start_date, end_date, holder in DEPUTY_SPEAKER_TERMS
                if holder in DEPUTY_SPEAKER_WOMEN
            ]
            if speaker_label.startswith(_WOMAN_TITLE_PREFIX)
            else DEPUTY_SPEAKER_TERMS
        )
        name = (
            normalize_name(strip_title(named_match.group(1).strip()))
            if named_match is not None
            else _get_holder_on(terms, sitting_date)
        )
        return _get_presiding_officer_id(
            name, parliament_number, lookups, name_parliament_number_to_speaker_id
        )
    return None


def _resolve_attendance_speaker_id(
    speaker_name: str,
    parliament_number: int,
    lookups: SpeakerLookups,
    name_parliament_number_to_speaker_id: dict[tuple[str, int], int],
) -> Optional[int]:
    speaker_id = name_parliament_number_to_speaker_id.get(
        (speaker_name, parliament_number)
    )
    if speaker_id is not None:
        return speaker_id
    name = normalize_name(strip_title(speaker_name))
    return _get_speaker_id(
        name, parliament_number, lookups, name_parliament_number_to_speaker_id
    )


def _get_role_key(
    speaker_label: str, parliament_number: int
) -> Optional[tuple[str, int]]:
    if parliament_number != COLONIAL_PARLIAMENT_NUMBER:
        return (speaker_label, parliament_number)
    for fallback_parliament_number in COLONIAL_PARLIAMENT_FALLBACKS:
        if (
            speaker_label,
            fallback_parliament_number,
        ) in ROLE_AND_PARLIAMENT_TO_SPEAKER:
            return (speaker_label, fallback_parliament_number)
    return None


def _separate_label_title(label_name: str) -> str:
    label_name = _GLUED_TITLE_RE.sub(r"\1 \2", label_name)
    return _TITLE_DOT_PREFIX_RE.sub(r"\1 ", label_name)


def _get_label_name_speaker_id(
    label_name: str,
    parliament_number: int,
    lookups: SpeakerLookups,
    name_parliament_number_to_speaker_id: dict[tuple[str, int], int],
) -> Optional[int]:
    name = normalize_name(strip_title(_separate_label_title(label_name)))
    if not name:
        return None
    return _get_speaker_id(
        name, parliament_number, lookups, name_parliament_number_to_speaker_id
    )


def _is_title_after_first_word(text: str) -> bool:
    words = text.split()
    word_runs = [" ".join(words[index:]) for index in range(1, len(words))]
    return any(strip_title(word_run) != word_run for word_run in word_runs)


def _get_untitled_bracket_speaker_id(
    brackets: list[Bracket],
    parliament_number: int,
    lookups: SpeakerLookups,
    name_parliament_number_to_speaker_id: dict[tuple[str, int], int],
) -> Optional[int]:
    canonical_names = {
        canonical_name
        for bracket in brackets
        if (
            canonical_name := resolve_whole_canonical_name(
                normalize_name(_get_bracket_name(bracket)), parliament_number, lookups
            )
        )
        is not None
    }
    if len(canonical_names) != 1:
        return None
    return name_parliament_number_to_speaker_id.get(
        (canonical_names.pop(), parliament_number)
    )


# NOTE: the same whole-name test as an untitled bracket, run over every run of words in the label, so a title or an office around the name does not hide it
def label_holds_whole_name(
    label: str, parliament_number: int, lookups: SpeakerLookups
) -> bool:
    words = _LABEL_PUNCTUATION_RE.sub(" ", label).split()
    return any(
        resolve_whole_canonical_name(
            normalize_name(" ".join(words[start:end])), parliament_number, lookups
        )
        is not None
        for start in range(len(words))
        for end in range(start + 1, len(words) + 1)
    )


def get_labels_holding_whole_name(
    label_to_parliament_numbers: dict[str, set[int]], lookups: SpeakerLookups
) -> set[str]:
    return {
        label
        for label, parliament_numbers in label_to_parliament_numbers.items()
        if any(
            label_holds_whole_name(label, parliament_number, lookups)
            for parliament_number in parliament_numbers
        )
    }


def _is_non_speaker(speaker: str) -> bool:
    return (
        speaker in NON_SPEAKERS
        or speaker.startswith(OPENING_PARENTHESIS)
        or speaker.startswith(EMPHASIS_MARK)
    )


def _get_title_bracket(brackets: list[Bracket]) -> Optional[Bracket]:
    return next(
        (bracket for bracket in reversed(brackets) if is_name_bracket(bracket)),
        None,
    )


def _get_label_name(speaker_label: str, brackets: list[Bracket]) -> str:
    title_bracket = _get_title_bracket(brackets)
    if title_bracket is not None:
        return _get_bracket_name(title_bracket)
    if not brackets:
        return speaker_label
    return speaker_label[: brackets[0].start].strip()


def resolve_speech_speaker_id(
    speaker: str,
    parliament_number: int,
    sitting_date: Optional[datetime],
    lookups: SpeakerLookups,
    name_parliament_number_to_speaker_id: dict[tuple[str, int], int],
) -> Optional[int]:
    if _is_non_speaker(speaker):
        return None

    speaker_label = _clean_speaker_label(speaker.rstrip(LABEL_COLON).strip())

    if speaker_label in _SPEAKER_LABELS or speaker_label.startswith(
        _DEPUTY_SPEAKER_LABELS
    ):
        return _resolve_presiding_officer(
            speaker_label,
            parliament_number,
            sitting_date,
            lookups,
            name_parliament_number_to_speaker_id,
        )

    dated_role_terms = ROLE_TO_DATED_TERMS.get(speaker_label)
    if dated_role_terms is not None:
        holder = _get_holder_on(dated_role_terms, sitting_date)
        if holder is None:
            return None
        return _get_speaker_id(
            holder, parliament_number, lookups, name_parliament_number_to_speaker_id
        )

    role_key = _get_role_key(speaker_label, parliament_number)
    if role_key is not None:
        role_name = ROLE_AND_PARLIAMENT_TO_SPEAKER.get(role_key)
        if role_name is not None:
            _, role_key_parliament_number = role_key
            return _get_speaker_id(
                role_name,
                role_key_parliament_number,
                lookups,
                name_parliament_number_to_speaker_id,
            )

    brackets = parse_brackets(speaker_label)
    label_name = _get_label_name(speaker_label, brackets)
    speaker_id = _get_label_name_speaker_id(
        label_name, parliament_number, lookups, name_parliament_number_to_speaker_id
    )
    if speaker_id is not None:
        return speaker_id
    if not brackets or _get_title_bracket(brackets) is not None:
        return None
    # NOTE: a bracket with no title is a constituency after a member's name; only after an office that prints no name can it hold the holder's name
    if get_label_office(label_name) is None or _is_title_after_first_word(label_name):
        return None
    return _get_untitled_bracket_speaker_id(
        brackets, parliament_number, lookups, name_parliament_number_to_speaker_id
    )


@dataclass(frozen=True)
class ResolvedSpeakerIds:
    id_to_speaker_id: dict[int, int]
    row_count: int


def resolve_attendance_rows(
    attendance_rows: Iterable[AttendanceSpeakerRow],
    lookups: SpeakerLookups,
    name_parliament_number_to_speaker_id: dict[tuple[str, int], int],
) -> ResolvedSpeakerIds:
    key_to_speaker_id: dict[tuple[str, int], Optional[int]] = {}
    attendance_id_to_speaker_id: dict[int, int] = {}
    total = 0
    for attendance_row in attendance_rows:
        total += 1
        if not attendance_row.speaker_name:
            continue
        parliament_number = infer_parliament(
            attendance_row.parlement_no, attendance_row.volume_no
        )
        if parliament_number is None:
            continue
        key = (attendance_row.speaker_name, parliament_number)
        if key not in key_to_speaker_id:
            key_to_speaker_id[key] = _resolve_attendance_speaker_id(
                attendance_row.speaker_name,
                parliament_number,
                lookups,
                name_parliament_number_to_speaker_id,
            )
        if key_to_speaker_id[key] is not None:
            attendance_id_to_speaker_id[attendance_row.id] = key_to_speaker_id[key]
    return ResolvedSpeakerIds(attendance_id_to_speaker_id, total)


def resolve_speech_rows(
    speech_rows: Iterable[SpeechSpeakerRow],
    lookups: SpeakerLookups,
    name_parliament_number_to_speaker_id: dict[tuple[str, int], int],
) -> ResolvedSpeakerIds:
    key_to_speaker_id: dict[tuple[str, int, Optional[datetime]], Optional[int]] = {}
    speech_id_to_speaker_id: dict[int, int] = {}
    total = 0
    for speech_row in speech_rows:
        total += 1
        if not speech_row.speaker:
            continue
        date_key = (
            speech_row.sitting_date
            if speech_row.speaker.startswith(DATE_DEPENDENT_ROLES)
            else None
        )
        key = (speech_row.speaker, speech_row.parliament_number, date_key)
        if key not in key_to_speaker_id:
            key_to_speaker_id[key] = resolve_speech_speaker_id(
                speech_row.speaker,
                speech_row.parliament_number,
                speech_row.sitting_date,
                lookups,
                name_parliament_number_to_speaker_id,
            )
        if key_to_speaker_id[key] is not None:
            speech_id_to_speaker_id[speech_row.id] = key_to_speaker_id[key]
    return ResolvedSpeakerIds(speech_id_to_speaker_id, total)


def _get_near_miss_label_name(speaker: str) -> Optional[str]:
    if _is_non_speaker(speaker):
        return None
    speaker_label = _clean_speaker_label(speaker.rstrip(LABEL_COLON).strip())
    if speaker_label in _SPEAKER_LABELS:
        return None
    if speaker_label.startswith(_DEPUTY_SPEAKER_LABELS):
        named_match = _PARENTHESIS_RE.search(speaker_label)
        return None if named_match is None else named_match.group(1).strip()
    return _separate_label_title(
        _get_label_name(speaker_label, parse_brackets(speaker_label))
    )


def resolve_near_miss_speech_rows(
    speech_rows: list[SpeechSpeakerRow],
    sitting_date_to_attendees: dict[date, SittingAttendees],
    lookups: SpeakerLookups,
) -> dict[int, int]:
    key_to_speaker_id: dict[tuple[str, int, datetime], Optional[int]] = {}
    speech_id_to_speaker_id: dict[int, int] = {}
    for speech_row in speech_rows:
        if not speech_row.speaker:
            continue
        name = _get_near_miss_label_name(speech_row.speaker)
        if name is None:
            continue
        key = (name, speech_row.parliament_number, speech_row.sitting_date)
        if key not in key_to_speaker_id:
            key_to_speaker_id[key] = get_near_miss_speaker_id(
                name,
                speech_row.parliament_number,
                lookups.near_miss_roster,
                sitting_date_to_attendees[speech_row.sitting_date.date()],
                frozenset(),
            )
        speaker_id = key_to_speaker_id[key]
        if speaker_id is not None:
            speech_id_to_speaker_id[speech_row.id] = speaker_id
    return speech_id_to_speaker_id


# NOTE: a bare head-of-state string is the holder only in the Address itself; the same strings in addenda and adjournment reports are parser errors and stay unlinked.
def get_head_of_state_names(
    title: str, sitting_date: datetime, speech_rows: list[SpeechRow]
) -> dict[int, str]:
    if not title.upper().startswith(_ADDRESS_TITLES):
        return {}
    speech_id_to_name = {}
    for speech_row in speech_rows:
        if speech_row.speaker is None:
            continue
        head_of_state_terms = OFFICE_TO_HEAD_OF_STATE_TERMS.get(speech_row.speaker)
        if head_of_state_terms is not None:
            holder = _get_holder_on(head_of_state_terms, sitting_date)
            if holder is not None:
                speech_id_to_name[speech_row.id] = holder
    return speech_id_to_name


def get_speaker_id_for_name(
    name: str,
    parliament_number: int,
    lookups: SpeakerLookups,
    name_parliament_number_to_speaker_id: dict[tuple[str, int], int],
) -> Optional[int]:
    return _get_speaker_id(
        normalize_name(strip_title(name)),
        parliament_number,
        lookups,
        name_parliament_number_to_speaker_id,
    )


def get_speaker_ids_for_names(
    names: Iterable[str],
    parliament_number: int,
    lookups: SpeakerLookups,
    name_parliament_number_to_speaker_id: dict[tuple[str, int], int],
) -> set[int]:
    found = (
        get_speaker_id_for_name(
            name, parliament_number, lookups, name_parliament_number_to_speaker_id
        )
        for name in names
    )
    return {speaker_id for speaker_id in found if speaker_id is not None}
