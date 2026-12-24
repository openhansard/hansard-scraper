import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from typing import Optional

from crud.attendance import AttendanceLocationRow
from crud.sitting import SittingAttendanceTextRow
from database.attendance import Attendance
from database.sitting import Sitting
from database.speaker import Speaker
from enums import AttendanceOfficeSource, PersonNameSpellingKind
from exceptions import HansardDataFileError, HansardWriteCheckError
from schemas.constituency_names import ConstituencyNames
from schemas.hansard_report_response import HansardReportAttendanceEntry
from schemas.person_name_spelling import PersonNameSpellingEntry
from utils.markdown_parser import BOLD_MARKER, HORIZONTAL_RULE
from utils.names import (
    CLOSING_PARENTHESIS,
    INVERTED_NAME_SEPARATOR,
    OPENING_PARENTHESIS,
    TITLE_PREFIXES,
    fold_mohamed,
    invert_to_natural,
    is_holding_mohamed,
    normalize_name,
    period_normalize,
    strip_bin,
    strip_title,
)
from utils.near_miss_name import (
    NearMissMember,
    NearMissRoster,
    SittingAttendees,
    get_member_name_forms,
    get_near_miss_speaker_id,
)
from utils.parliament_numbers import (
    get_roster_parliament_numbers,
    infer_parliament,
)
from utils.sitting_dates import parse_sitting_date
from utils.speaker_resolution import (
    NameLookups,
    SpeakerLookups,
    get_attendance_speaker_id,
    normalize_for_lookup,
    resolve_canonical_name,
)
from utils.speaker_resolution_constants import COLONIAL_PARLIAMENT_NUMBER
from utils.speaker_terms import SPEAKER_TERMS

_HONORIFIC_SUFFIX_RE = re.compile(r"(?:,\s*[A-Z][A-Z.]*(?:\s+[A-Z][A-Z.]*)*)+$")

_ISLAMIC_SUFFIX_RE = re.compile(r"\s+[Aa]l-[Hh]aj[jh]?\s*$")

_OFFICIAL_ROLE_SUFFIX_RE = re.compile(
    r",\s*(?:Acting\s+)?(?:Financial|Chief|Colonial)\s+Secretary"
    r"|,\s*Attorney[-\s]General"
    r"|,\s*(?:Acting\s+)?Governor\b",
    re.I,
)

_MIN_SURNAME_LOOKUP_LENGTH = 2
_MIN_PREFIX_WORD_COUNT = 2
_MIN_MULTIWORD_SURNAME_LENGTH = 2
_MIN_REARRANGEABLE_WORD_COUNT = 3
_MIN_WORDSET_SUBSET_WORDS = 3

_LEAVE_NOTE_PREFIX = (
    "For information on permission given to Members for leave of absence"
)

_SECTION_END_RE = re.compile(
    r"#|\||\*\*|\*[^\s*]|\d{1,2}(?:st|nd|rd|th) [A-Za-z]+,? \d{4}$|(?:Mr|Mdm) Speaker, preceded by"
)
_MARKUP_RE = re.compile(r"[*|#_\[\]]")
_SPEAKER_OFFICE_NAME = "speaker"

_ALTERNATION_SEPARATOR = "|"
_WORD_SEPARATOR = " "
_LINE_SEPARATOR = "\n"
_REARRANGED_NAME_TEMPLATE = "{last} {middle} {first}"
_SECTION_HEADER_TEMPLATE = r"^(?:\*{{2}}|#+)?\s*{section}\s*:(?:\*{{2}})?\s*$"
_GLUED_SECTION_LABEL_TEMPLATE = r"^{section}\s*:\s*"

_TITLE_ALTERNATION = _ALTERNATION_SEPARATOR.join(
    re.escape(prefix.strip()) for prefix in TITLE_PREFIXES if prefix[0].isalpha()
)
_ENTRY_LINE_RE = re.compile(rf"^(?:{_TITLE_ALTERNATION})\s+[A-Z][^()]{{0,80}}\(")
# NOTE: the source prints a capital I as a lowercase l, as in "Encik lbrahim Othman".
_NEXT_ENTRY_START_RE = re.compile(
    rf"(?<=[\s.,;)\d])(?:{_TITLE_ALTERNATION})\s+[A-Zl][^()]{{0,80}}\("
)
_SECTION_HEADER_RE = re.compile(
    r"^(?:\*{2}|#+)?\s*(?:PRESENT|ABSENT)\s*:(?:\*{2})?\s*$", re.IGNORECASE
)
_MASTHEAD_LINE = "## PARLIAMENTARY DEBATES"
_SPEAKER_ENTRY_MARKER = "SPEAKER"
_NAME_TRAILING_CHARACTERS = ", "
_LINE_TRAILING_CHARACTERS = ". "
_BULLET_MARKER = "* "
_TRAILING_BRACKET_RE = re.compile(r"\((.+)\)\s*$")
_CHAIR_ENTRY_RE = re.compile(r"\bspeaker\b", re.IGNORECASE)
_RANK_BRACKET_RE = re.compile(r"\((?:Res|NS)\)")
_EX_OFFICIO_OFFICE_RE = re.compile(
    r"((?:Acting\s+)?(?:Attorney[- ]General|Chief Secretary|Financial Secretary)(?:\s*\(Acting\))?)\s*\(ex-?officio\)",
    re.IGNORECASE,
)
_ENTRY_OFFICE_SEPARATOR = ","
_ENTRY_OFFICE_STRIP_CHARACTERS = ",.; "
_SECTION_LABEL_PREFIX_RE = re.compile(r"^(?:Absent|Present):\s*", re.IGNORECASE)
_LEADING_NUMBER_RE = re.compile(r"^\d+(?=[A-Z])")
_NUMBERED_ITEM_RE = re.compile(r"^\d+\\\.?\s")
_MAX_MASTHEAD_LINES = 20

# NOTE: the source cut this entry, 10 June 1963.
_TRUNCATED_LINE_TO_ENTRY_LINE: dict[str, str] = {
    "Tunah), Parliamentary Secretary to the Prime Minister.": "Inche Yaacob Bin Mohamed (Bukit Timah), Parliamentary Secretary to the Prime Minister.",
}


def _build_direct_lookup(speakers: list[Speaker]) -> dict[tuple[str, int], str]:
    key_to_count: dict[tuple[str, int], int] = {}
    entries: list[tuple[tuple[str, int], str]] = []
    for speaker in speakers:
        key = (period_normalize(speaker.name), speaker.parliament_number)
        key_to_count[key] = key_to_count.get(key, 0) + 1
        entries.append((key, speaker.name))
    return {
        key: canonical_name for key, canonical_name in entries if key_to_count[key] == 1
    }


def _build_bin_free_lookup(
    speakers: list[Speaker],
    direct_key_to_canonical_name: dict[tuple[str, int], str],
) -> dict[tuple[str, int], str]:
    key_to_count: dict[tuple[str, int], int] = {}
    entries: list[tuple[tuple[str, int], str]] = []
    for speaker in speakers:
        key = (period_normalize(strip_bin(speaker.name)), speaker.parliament_number)
        key_to_count[key] = key_to_count.get(key, 0) + 1
        entries.append((key, speaker.name))
    return {
        key: canonical_name
        for key, canonical_name in entries
        if key_to_count[key] == 1 and key not in direct_key_to_canonical_name
    }


def _build_inverted_lookup(speakers: list[Speaker]) -> dict[tuple[str, int], str]:
    inverted_key_to_canonical_name: dict[tuple[str, int], str] = {}
    surname_key_to_count: dict[tuple[str, int], int] = {}
    surname_only_entries: list[tuple[tuple[str, int], str]] = []
    for speaker in speakers:
        parliament_number = speaker.parliament_number
        if INVERTED_NAME_SEPARATOR in speaker.name:
            natural_stripped = invert_to_natural(speaker.name)
            key = (normalize_for_lookup(natural_stripped), parliament_number)
            inverted_key_to_canonical_name[key] = speaker.name
            surname = speaker.name.split(INVERTED_NAME_SEPARATOR)[0]
            surname_words = surname.split()
            if len(surname_words) >= _MIN_MULTIWORD_SURNAME_LENGTH:
                surname_key = (normalize_for_lookup(surname), parliament_number)
                surname_key_to_count[surname_key] = (
                    surname_key_to_count.get(surname_key, 0) + 1
                )
                surname_only_entries.append((surname_key, speaker.name))
        else:
            words = speaker.name.split()
            if len(words) >= _MIN_REARRANGEABLE_WORD_COUNT:
                rearranged = _REARRANGED_NAME_TEMPLATE.format(
                    last=words[-1],
                    middle=_WORD_SEPARATOR.join(words[1:-1]),
                    first=words[0],
                )
                if rearranged != speaker.name:
                    rearranged_stripped = strip_title(rearranged).strip()
                    rearranged_key = (
                        normalize_for_lookup(rearranged_stripped),
                        parliament_number,
                    )
                    if rearranged_key not in inverted_key_to_canonical_name:
                        inverted_key_to_canonical_name[rearranged_key] = speaker.name
    for surname_key, canonical_name in surname_only_entries:
        if (
            surname_key_to_count.get(surname_key, 0) == 1
            and surname_key not in inverted_key_to_canonical_name
        ):
            inverted_key_to_canonical_name[surname_key] = canonical_name
    return inverted_key_to_canonical_name


def _build_wordset_lookup(
    speakers: list[Speaker],
) -> dict[tuple[frozenset, int, int], str]:
    triples: list[tuple[str, str, int]] = []
    for speaker in speakers:
        natural = invert_to_natural(speaker.name)
        if natural:
            triples.append((natural, speaker.name, speaker.parliament_number))
        triples.append((speaker.name, speaker.name, speaker.parliament_number))
    key_to_count: dict[tuple[frozenset, int, int], int] = {}
    entries: list[tuple[tuple[frozenset, int, int], str]] = []
    for display, canonical_name, parliament_number in triples:
        words = period_normalize(display).split()
        key = (frozenset(words), len(words), parliament_number)
        key_to_count[key] = key_to_count.get(key, 0) + 1
        entries.append((key, canonical_name))
    wordset_key_to_canonical_name: dict[tuple[frozenset, int, int], str] = {}
    for key, canonical_name in entries:
        if key_to_count[key] == 1 and key not in wordset_key_to_canonical_name:
            wordset_key_to_canonical_name[key] = canonical_name
    return wordset_key_to_canonical_name


def _build_wordset_subset_lookup(
    speakers: list[Speaker],
) -> dict[tuple[frozenset, int], str]:
    triples: list[tuple[str, str, int]] = []
    for speaker in speakers:
        natural = invert_to_natural(speaker.name)
        if natural:
            triples.append((natural, speaker.name, speaker.parliament_number))
        triples.append((speaker.name, speaker.name, speaker.parliament_number))
    key_to_count: dict[tuple[frozenset, int], int] = {}
    entries: list[tuple[tuple[frozenset, int], str]] = []
    for display, canonical_name, parliament_number in triples:
        words = period_normalize(strip_title(display)).split()
        if len(words) < _MIN_WORDSET_SUBSET_WORDS:
            continue
        words = [word for word in words if len(word) > 1]
        key = (frozenset(words), parliament_number)
        key_to_count[key] = key_to_count.get(key, 0) + 1
        entries.append((key, canonical_name))
    wordset_subset_key_to_canonical_name: dict[tuple[frozenset, int], str] = {}
    for key, canonical_name in entries:
        if key_to_count[key] == 1 and key not in wordset_subset_key_to_canonical_name:
            wordset_subset_key_to_canonical_name[key] = canonical_name
    return wordset_subset_key_to_canonical_name


def _build_prefix_lookup(speakers: list[Speaker]) -> dict[tuple[str, int], str]:
    forms: list[tuple[str, str, int]] = []
    for speaker in speakers:
        natural = invert_to_natural(speaker.name)
        if natural:
            forms.append((natural, speaker.name, speaker.parliament_number))
        forms.append((speaker.name, speaker.name, speaker.parliament_number))
    prefix_key_to_count: dict[tuple[str, int], int] = {}
    prefix_entries: list[tuple[tuple[str, int], str]] = []
    for display, canonical_name, parliament_number in forms:
        words = period_normalize(display).split()
        for prefix_length in range(_MIN_PREFIX_WORD_COUNT, len(words)):
            joined_prefix = _WORD_SEPARATOR.join(words[:prefix_length])
            prefix_key = (joined_prefix, parliament_number)
            prefix_key_to_count[prefix_key] = prefix_key_to_count.get(prefix_key, 0) + 1
            prefix_entries.append((prefix_key, canonical_name))
    prefix_key_to_canonical_name: dict[tuple[str, int], str] = {}
    for prefix_key, canonical_name in prefix_entries:
        if (
            prefix_key_to_count[prefix_key] == 1
            and prefix_key not in prefix_key_to_canonical_name
        ):
            prefix_key_to_canonical_name[prefix_key] = canonical_name
    return prefix_key_to_canonical_name


def _build_surname_fallback_lookup(
    speakers: list[Speaker],
) -> dict[tuple[str, int], str]:
    surname_key_to_count: dict[tuple[str, int], int] = {}
    surname_entries: list[tuple[tuple[str, int], str]] = []
    for speaker in speakers:
        natural = invert_to_natural(speaker.name) or speaker.name
        words = period_normalize(natural).split()
        if not words:
            continue
        last_word = words[-1]
        if len(last_word) < _MIN_SURNAME_LOOKUP_LENGTH:
            continue
        surname_key = (last_word, speaker.parliament_number)
        surname_key_to_count[surname_key] = surname_key_to_count.get(surname_key, 0) + 1
        surname_entries.append((surname_key, speaker.name))
    return {
        key: canonical_name
        for key, canonical_name in surname_entries
        if surname_key_to_count[key] == 1
    }


@dataclass(frozen=True)
class _NameForm:
    name: str
    canonical_name: str
    parliament_number: int


# NOTE: stage 7 and stage 8 of a rebuild run before stage 9 sets person ids; until then a shared roster name stands for the person, as stage 9 joins every row of one name.
def _is_same_person(speaker: Speaker, other_speaker: Speaker) -> bool:
    if speaker.person_id is None or other_speaker.person_id is None:
        return speaker.name == other_speaker.name
    return speaker.person_id == other_speaker.person_id


# NOTE: an entry whose member has no row is skipped here, because stage 9 refuses it (build_person_name_spellings).
def _build_spelling_forms(
    speakers: list[Speaker], person_name_spellings: list[PersonNameSpellingEntry]
) -> list[_NameForm]:
    key_to_speaker = {
        (speaker.name, speaker.parliament_number): speaker for speaker in speakers
    }
    spelling_forms: list[_NameForm] = []
    for person_name_spelling in person_name_spellings:
        if person_name_spelling.kind == PersonNameSpellingKind.OTHER_NAME:
            continue
        member = person_name_spelling.member
        member_speaker = key_to_speaker.get((member.name, member.parliament_number))
        if member_speaker is None:
            continue
        spelling_forms.extend(
            _NameForm(
                person_name_spelling.spelling, speaker.name, speaker.parliament_number
            )
            for speaker in speakers
            if _is_same_person(speaker, member_speaker)
        )
    return spelling_forms


def _build_roster_forms(speakers: list[Speaker]) -> list[_NameForm]:
    return [
        _NameForm(speaker.name, speaker.name, speaker.parliament_number)
        for speaker in speakers
    ]


def _get_folded_words(name: str) -> frozenset[str]:
    natural_name = invert_to_natural(name) or name
    return frozenset(period_normalize(strip_bin(fold_mohamed(natural_name))).split())


# NOTE: a surname counts too, because the inverted lookup links a surname of two or more words by itself.
def _build_folded_words_key_to_canonical_names(
    name_forms: list[_NameForm],
) -> dict[tuple[frozenset[str], int], set[str]]:
    folded_words_key_to_canonical_names: defaultdict[
        tuple[frozenset[str], int], set[str]
    ] = defaultdict(set)
    for name_form in name_forms:
        surname, _, _ = name_form.name.partition(INVERTED_NAME_SEPARATOR)
        for name in (name_form.name, surname):
            folded_words_key_to_canonical_names[
                (_get_folded_words(name), name_form.parliament_number)
            ].add(name_form.canonical_name)
    return folded_words_key_to_canonical_names


# NOTE: the roster lookups drop a key two members share, so a missing key is no proof that a spelling is free.
def _validate_can_add_spelling_forms(
    speakers: list[Speaker], spelling_forms: list[_NameForm]
) -> None:
    folded_words_key_to_canonical_names = _build_folded_words_key_to_canonical_names(
        [*_build_roster_forms(speakers), *spelling_forms]
    )
    for spelling_form in spelling_forms:
        canonical_names = folded_words_key_to_canonical_names[
            (_get_folded_words(spelling_form.name), spelling_form.parliament_number)
        ]
        if len(canonical_names) > 1:
            raise HansardDataFileError(
                f"data/person_name_spellings.json gives {spelling_form.name!r} to {spelling_form.canonical_name!r} in Parliament {spelling_form.parliament_number}, where it reads as {sorted(canonical_names)}"
            )


def _get_validated_spelling_forms(
    speakers: list[Speaker], person_name_spellings: list[PersonNameSpellingEntry]
) -> list[_NameForm]:
    spelling_forms = _build_spelling_forms(speakers, person_name_spellings)
    _validate_can_add_spelling_forms(speakers, spelling_forms)
    return spelling_forms


def _build_name_form_lookups(name_forms: list[_NameForm]) -> NameLookups:
    direct: dict[tuple[str, int], str] = {}
    bin_free: dict[tuple[str, int], str] = {}
    inverted: dict[tuple[str, int], str] = {}
    wordset: dict[tuple[frozenset, int, int], str] = {}
    for name_form in name_forms:
        name = name_form.name
        canonical_name = name_form.canonical_name
        parliament_number = name_form.parliament_number
        words = period_normalize(name).split()
        direct[(period_normalize(name), parliament_number)] = canonical_name
        bin_free[(period_normalize(strip_bin(name)), parliament_number)] = (
            canonical_name
        )
        inverted[(normalize_for_lookup(name), parliament_number)] = canonical_name
        wordset[(frozenset(words), len(words), parliament_number)] = canonical_name
    return NameLookups(
        direct=direct,
        bin_free=bin_free,
        inverted=inverted,
        wordset=wordset,
        wordset_subset={},
        prefix={},
        surname_fallback={},
    )


# NOTE: a folded name two members share links no one, and the tiers that match part of a name stay empty, so they cannot link a third member in its place.
def _build_mohamed_folded_lookups(
    speakers: list[Speaker], spelling_forms: list[_NameForm]
) -> NameLookups:
    roster_key_to_count = Counter(
        (speaker.name, speaker.parliament_number) for speaker in speakers
    )
    name_forms = [*_build_roster_forms(speakers), *spelling_forms]
    folded_words_key_to_canonical_names = _build_folded_words_key_to_canonical_names(
        name_forms
    )
    folded_forms: list[_NameForm] = []
    for name_form in name_forms:
        canonical_name = name_form.canonical_name
        parliament_number = name_form.parliament_number
        if roster_key_to_count[(canonical_name, parliament_number)] > 1:
            continue
        folded_words_key = (_get_folded_words(name_form.name), parliament_number)
        if len(folded_words_key_to_canonical_names[folded_words_key]) > 1:
            continue
        folded_forms.extend(
            _NameForm(fold_mohamed(name), canonical_name, parliament_number)
            for name in (name_form.name, invert_to_natural(name_form.name))
            if name is not None and is_holding_mohamed(name)
        )
    return _build_name_form_lookups(folded_forms)


def _get_person_key(speaker: Speaker) -> str:
    if speaker.person_id is None:
        return f"speaker {speaker.id}"
    return f"person {speaker.person_id}"


def _build_speaker_id_to_name_forms(
    speakers: list[Speaker], name_lookups: list[dict[tuple[str, int], str]]
) -> dict[int, frozenset[str]]:
    canonical_key_to_lookup_keys: defaultdict[tuple[str, int], list[str]] = defaultdict(
        list
    )
    for name_lookup in name_lookups:
        for (lookup_key, parliament_number), canonical_name in name_lookup.items():
            canonical_key_to_lookup_keys[(canonical_name, parliament_number)].append(
                lookup_key
            )
    return {
        speaker.id: get_member_name_forms(
            speaker.name,
            canonical_key_to_lookup_keys[(speaker.name, speaker.parliament_number)],
        )
        for speaker in speakers
        if speaker.id is not None
    }


# NOTE: the member keeps the speaker id of the first Parliament of the roster that seats the person, as every other tier does.
def _build_near_miss_members(
    parliament_number: int,
    speakers: list[Speaker],
    speaker_id_to_name_forms: dict[int, frozenset[str]],
) -> list[NearMissMember]:
    person_key_to_speaker_ids: defaultdict[str, list[int]] = defaultdict(list)
    for roster_parliament_number in get_roster_parliament_numbers(parliament_number):
        for speaker in speakers:
            if speaker.id is None:
                continue
            if speaker.parliament_number == roster_parliament_number:
                person_key_to_speaker_ids[_get_person_key(speaker)].append(speaker.id)
    return [
        NearMissMember(
            speaker_id=speaker_ids[0],
            person_key=person_key,
            name_forms=frozenset().union(
                *(speaker_id_to_name_forms[speaker_id] for speaker_id in speaker_ids)
            ),
        )
        for person_key, speaker_ids in person_key_to_speaker_ids.items()
    ]


def _build_near_miss_roster(
    speakers: list[Speaker], name_lookups: list[dict[tuple[str, int], str]]
) -> NearMissRoster:
    speaker_id_to_name_forms = _build_speaker_id_to_name_forms(speakers, name_lookups)
    return NearMissRoster(
        parliament_number_to_members={
            parliament_number: _build_near_miss_members(
                parliament_number, speakers, speaker_id_to_name_forms
            )
            for parliament_number in {
                COLONIAL_PARLIAMENT_NUMBER,
                *(speaker.parliament_number for speaker in speakers),
            }
        },
        speaker_id_to_person_key={
            speaker.id: _get_person_key(speaker)
            for speaker in speakers
            if speaker.id is not None
        },
    )


def build_speaker_lookups(
    speakers: list[Speaker], person_name_spellings: list[PersonNameSpellingEntry]
) -> SpeakerLookups:
    spelling_forms = _get_validated_spelling_forms(speakers, person_name_spellings)
    spelling_lookups = _build_name_form_lookups(spelling_forms)
    direct_key_to_canonical_name = _build_direct_lookup(speakers)
    direct = spelling_lookups.direct | direct_key_to_canonical_name
    bin_free = spelling_lookups.bin_free | _build_bin_free_lookup(
        speakers, direct_key_to_canonical_name
    )
    inverted = spelling_lookups.inverted | _build_inverted_lookup(speakers)
    return SpeakerLookups(
        direct=direct,
        bin_free=bin_free,
        inverted=inverted,
        wordset=spelling_lookups.wordset | _build_wordset_lookup(speakers),
        wordset_subset=_build_wordset_subset_lookup(speakers),
        prefix=_build_prefix_lookup(speakers),
        surname_fallback=_build_surname_fallback_lookup(speakers),
        mohamed_folded=_build_mohamed_folded_lookups(speakers, spelling_forms),
        near_miss_roster=_build_near_miss_roster(
            speakers, [direct, inverted, bin_free]
        ),
        name_parliament_number_to_speaker_id={
            (speaker.name, speaker.parliament_number): speaker.id
            for speaker in speakers
            if speaker.id is not None
        },
        speaker_id_to_name={
            speaker.id: speaker.name for speaker in speakers if speaker.id is not None
        },
    )


def _get_natural_order_name(name: str) -> Optional[str]:
    inverted_name = invert_to_natural(name)
    if inverted_name is not None:
        return inverted_name
    words = name.split()
    if len(words) < _MIN_REARRANGEABLE_WORD_COUNT:
        return None
    rearranged = _REARRANGED_NAME_TEMPLATE.format(
        last=words[-1],
        middle=_WORD_SEPARATOR.join(words[1:-1]),
        first=words[0],
    )
    if rearranged == name:
        return None
    return strip_title(rearranged).strip()


def build_inverted_name_to_canonical(
    speakers: list[Speaker], person_name_spellings: list[PersonNameSpellingEntry]
) -> dict[tuple[str, int], str]:
    key_to_count: dict[tuple[str, int], int] = {}
    entries: list[tuple[tuple[str, int], str]] = []
    for speaker in speakers:
        natural_name = _get_natural_order_name(speaker.name)
        if natural_name is None:
            continue
        key = (normalize_for_lookup(natural_name), speaker.parliament_number)
        key_to_count[key] = key_to_count.get(key, 0) + 1
        entries.append((key, speaker.name))
    spelling_lookups = _build_name_form_lookups(
        _get_validated_spelling_forms(speakers, person_name_spellings)
    )
    return spelling_lookups.inverted | {
        key: canonical_name for key, canonical_name in entries if key_to_count[key] == 1
    }


@dataclass(frozen=True)
class ParsedAttendee:
    name: str
    constituency: Optional[str]


def _get_closing_parenthesis_index(text: str, open_index: int) -> Optional[int]:
    depth = 0
    for character_index in range(open_index, len(text)):
        if text[character_index] == OPENING_PARENTHESIS:
            depth += 1
        elif text[character_index] == CLOSING_PARENTHESIS:
            depth -= 1
            if depth == 0:
                return character_index
    return None


def _strip_name_decorations(name_part: str) -> str:
    # NOTE: the role suffix goes first, so a mixed-case role title never blocks the all-caps honorific strip.
    name = strip_title(name_part.strip())
    name = (
        _OFFICIAL_ROLE_SUFFIX_RE.sub("", name).rstrip(_NAME_TRAILING_CHARACTERS).strip()
    )
    name = _HONORIFIC_SUFFIX_RE.sub("", name).rstrip(_NAME_TRAILING_CHARACTERS).strip()
    return _ISLAMIC_SUFFIX_RE.sub("", name).strip()


def _parse_name_and_location(text: str) -> ParsedAttendee:
    text = text.strip().rstrip(_LINE_TRAILING_CHARACTERS)

    # NOTE: the first parenthetical is the constituency, so a later portfolio parenthetical never replaces it.
    first_open = text.find(OPENING_PARENTHESIS)
    if first_open == -1:
        return ParsedAttendee(_strip_name_decorations(text), None)
    close_index = _get_closing_parenthesis_index(text, first_open)
    if close_index is None:
        return ParsedAttendee(
            _strip_name_decorations(
                text[:first_open].rstrip(
                    _NAME_TRAILING_CHARACTERS + CLOSING_PARENTHESIS
                )
            ),
            None,
        )
    constituency = text[first_open + 1 : close_index].strip()
    return ParsedAttendee(
        _strip_name_decorations(text[:first_open].rstrip(_NAME_TRAILING_CHARACTERS)),
        constituency,
    )


def _get_constituency_open_index(text: str) -> int:
    first_open = text.find(OPENING_PARENTHESIS)
    if first_open == -1:
        return first_open
    rank_match = _RANK_BRACKET_RE.match(text, first_open)
    if rank_match is None:
        return first_open
    return text.find(OPENING_PARENTHESIS, rank_match.end())


@dataclass(frozen=True)
class EntryOfficeParts:
    office_printed: str
    source: AttendanceOfficeSource


def get_entry_office_parts(entry_line: str) -> Optional[EntryOfficeParts]:
    text = entry_line.strip().removeprefix(_BULLET_MARKER)
    ex_officio_match = _EX_OFFICIO_OFFICE_RE.search(text)
    if ex_officio_match is not None:
        return EntryOfficeParts(
            ex_officio_match.group(1), AttendanceOfficeSource.BEFORE_EX_OFFICIO_BRACKET
        )
    first_open = _get_constituency_open_index(text)
    if first_open == -1:
        _, _, office = text.partition(_ENTRY_OFFICE_SEPARATOR)
        office = office.strip(_ENTRY_OFFICE_STRIP_CHARACTERS)
        if not office:
            return None
        if not office[0].isalpha():
            return None
        # NOTE: a closing bracket with no opening bracket is a constituency, not an office.
        if CLOSING_PARENTHESIS in office and OPENING_PARENTHESIS not in office:
            return None
        return EntryOfficeParts(office, AttendanceOfficeSource.AFTER_NAME_COMMA)
    chair_form = text[:first_open].strip()
    chair_match = _CHAIR_ENTRY_RE.search(chair_form)
    if chair_match is not None:
        return EntryOfficeParts(
            chair_form[: chair_match.end()], AttendanceOfficeSource.CHAIR_FORM
        )
    close_index = _get_closing_parenthesis_index(text, first_open)
    if close_index is None:
        return None
    # NOTE: a heading glued to the last entry is not part of its office.
    office, _, _ = text[close_index + 1 :].partition(BOLD_MARKER)
    office = office.strip(_ENTRY_OFFICE_STRIP_CHARACTERS)
    # NOTE: a line that repeats its constituency bracket prints no office.
    if office == text[first_open : close_index + 1]:
        return None
    if not office:
        return None
    if not office[0].isalpha():
        return None
    return EntryOfficeParts(office, AttendanceOfficeSource.AFTER_CONSTITUENCY_BRACKET)


def get_entry_office(entry_line: str) -> Optional[str]:
    entry_office_parts = get_entry_office_parts(entry_line)
    if entry_office_parts is None:
        return None
    return entry_office_parts.office_printed


def parse_speaker_line(line: str) -> ParsedAttendee:
    line = line.rstrip(_LINE_TRAILING_CHARACTERS)
    match = _TRAILING_BRACKET_RE.search(line)
    if match is None:
        return ParsedAttendee(_SPEAKER_ENTRY_MARKER, None)
    inner = match.group(1).strip()
    _, _, name_after_marker = line[: match.start()].partition(_SPEAKER_ENTRY_MARKER)
    name_before_constituency = name_after_marker.strip()
    if name_before_constituency:
        return ParsedAttendee(_strip_name_decorations(name_before_constituency), inner)
    inner_stripped = strip_title(inner)
    return _parse_name_and_location(inner_stripped)


def _get_presiding_officer_name(sitting_date: str) -> Optional[str]:
    day = parse_sitting_date(sitting_date).date()
    names = [name for first, last, name in SPEAKER_TERMS if first <= day <= last]
    return names[0] if len(names) == 1 else None


def parse_entry_line(line: str, sitting_date: str) -> Optional[ParsedAttendee]:
    line = line.strip()
    line = _TRUNCATED_LINE_TO_ENTRY_LINE.get(line, line)
    if not line:
        return None
    if line.startswith(_BULLET_MARKER):
        line = line[len(_BULLET_MARKER) :].strip()
    if not line:
        return None
    if line.startswith(BOLD_MARKER):
        line = line[len(BOLD_MARKER) :].strip()
    line = _SECTION_LABEL_PREFIX_RE.sub("", line)
    if not line:
        return None
    line = _LEADING_NUMBER_RE.sub("", line)

    # NOTE: a name entry carries a title or a bracketed constituency; office fragments and prose have neither.
    if strip_title(line) == line and OPENING_PARENTHESIS not in line:
        return None

    parsed = (
        parse_speaker_line(line)
        if _SPEAKER_ENTRY_MARKER in line
        else _parse_name_and_location(strip_title(line))
    )
    if _MARKUP_RE.search(parsed.name):
        return None
    if parsed.name.lower() != _SPEAKER_OFFICE_NAME:
        return parsed

    presiding_officer_name = _get_presiding_officer_name(sitting_date)
    if presiding_officer_name is None:
        return parsed
    return ParsedAttendee(presiding_officer_name, None)


def _get_masthead_end_index(lines: list[str], masthead_index: int) -> Optional[int]:
    for line_index in range(
        masthead_index + 1, min(masthead_index + _MAX_MASTHEAD_LINES, len(lines))
    ):
        stripped = lines[line_index].strip()
        if _SECTION_HEADER_RE.match(stripped):
            return None
        if _ENTRY_LINE_RE.match(stripped):
            return line_index
    return None


def _drop_masthead_blocks(lines: list[str]) -> list[str]:
    kept_lines = []
    resume_index = 0
    for line_index, line in enumerate(lines):
        if line_index < resume_index:
            continue
        if line.strip() == _MASTHEAD_LINE:
            masthead_end_index = _get_masthead_end_index(lines, line_index)
            if masthead_end_index is not None:
                resume_index = masthead_end_index
                continue
        kept_lines.append(line)
    return kept_lines


def split_entry_line(line: str) -> list[str]:
    if _SPEAKER_ENTRY_MARKER in line:
        return [line]
    first_close_index = line.find(CLOSING_PARENTHESIS)
    if first_close_index == -1:
        return [line]
    bounds = [
        0,
        *(
            match.start()
            for match in _NEXT_ENTRY_START_RE.finditer(line, first_close_index)
        ),
        len(line),
    ]
    return [line[start:end] for start, end in zip(bounds, bounds[1:])]


class AttendanceSection(StrEnum):
    PRESENT = "PRESENT"
    ABSENT = "ABSENT"


_SECTION_TO_IS_PRESENT = {
    AttendanceSection.PRESENT: True,
    AttendanceSection.ABSENT: False,
}


def _is_glued_section_label(line: str, section: AttendanceSection) -> bool:
    label_match = re.match(
        _GLUED_SECTION_LABEL_TEMPLATE.format(section=section), line, re.IGNORECASE
    )
    if label_match is None:
        return False
    return _ENTRY_LINE_RE.match(line[label_match.end() :]) is not None


def extract_section_lines(content: str, section: AttendanceSection) -> list[str]:
    # NOTE: a page masthead reprinted inside a list is not its end when a member entry follows it.
    lines = _drop_masthead_blocks(content.split(_LINE_SEPARATOR))
    is_in_section = False
    other_section = (
        AttendanceSection.ABSENT
        if section == AttendanceSection.PRESENT
        else AttendanceSection.PRESENT
    )
    entry_lines = []

    for line in lines:
        stripped = line.strip()

        if not is_in_section:
            if re.match(
                _SECTION_HEADER_TEMPLATE.format(section=section),
                stripped,
                re.IGNORECASE,
            ):
                is_in_section = True
            # NOTE: the record of 26 February 1999 prints "Absent:" on the line of its first absent entry.
            elif _is_glued_section_label(stripped, section):
                is_in_section = True
                entry_lines.append(line)
            continue

        if re.match(
            _SECTION_HEADER_TEMPLATE.format(section=other_section),
            stripped,
            re.IGNORECASE,
        ) or _is_glued_section_label(stripped, other_section):
            break
        if _SECTION_END_RE.match(stripped) or stripped == HORIZONTAL_RULE:
            break
        if _NUMBERED_ITEM_RE.match(stripped):
            break

        if stripped:
            entry_lines.append(line)
            # NOTE: a heading glued to the end of an entry line starts the text that follows the list.
            if BOLD_MARKER in stripped:
                break

    return entry_lines


@dataclass(frozen=True)
class ConstituencyLookups:
    printed_parliament_to_constituency: dict[tuple[str, Optional[int]], str]
    printed_to_constituency: dict[str, str]
    sitting_speaker_printed_to_constituency: dict[
        tuple[Optional[str], Optional[str], str], str
    ]


@dataclass(frozen=True)
class AttendanceNameChange:
    id: int
    sitting_id: int
    speaker_name_before: Optional[str]
    speaker_name_after: Optional[str]
    is_present: Optional[bool]
    location_name: Optional[str]
    speaker_id: Optional[int]


@dataclass(frozen=True)
class AttendancePresenceChange:
    id: int
    sitting_id: int
    speaker_name: Optional[str]
    location_name: Optional[str]
    speaker_id: Optional[int]
    is_present_before: Optional[bool]
    is_present_after: Optional[bool]


@dataclass(frozen=True)
class LocationChange:
    id: int
    speaker_name: Optional[str]
    sitting_date: Optional[str]
    location_name_before: str
    location_name_after: str


def build_constituency_lookups(
    constituency_names: ConstituencyNames,
) -> ConstituencyLookups:
    return ConstituencyLookups(
        printed_parliament_to_constituency={
            (name.printed, name.parliament_number): name.constituency
            for name in constituency_names.names
            if name.parliament_number is not None
        },
        printed_to_constituency={
            name.printed: name.constituency
            for name in constituency_names.names
            if name.parliament_number is None
        },
        sitting_speaker_printed_to_constituency={
            (
                row_name.sitting_date,
                row_name.speaker_name,
                row_name.printed,
            ): row_name.constituency
            for row_name in constituency_names.rows
        },
    )


def get_constituency_name(
    printed: Optional[str],
    parliament_number: Optional[int],
    sitting_date: Optional[str],
    speaker_name: Optional[str],
    lookups: ConstituencyLookups,
) -> Optional[str]:
    if printed is None:
        return None
    row_constituency = lookups.sitting_speaker_printed_to_constituency.get(
        (sitting_date, speaker_name, printed)
    )
    if row_constituency is not None:
        return row_constituency
    parliament_constituency = lookups.printed_parliament_to_constituency.get(
        (printed, parliament_number)
    )
    if parliament_constituency is not None:
        return parliament_constituency
    return lookups.printed_to_constituency.get(printed, printed)


def get_location_changes(
    attendance_location_rows: list[AttendanceLocationRow], lookups: ConstituencyLookups
) -> list[LocationChange]:
    location_changes = []
    for attendance_location_row in attendance_location_rows:
        location_name_after = get_constituency_name(
            attendance_location_row.location_name,
            infer_parliament(
                attendance_location_row.parlement_no, attendance_location_row.volume_no
            ),
            attendance_location_row.sitting_date,
            attendance_location_row.speaker_name,
            lookups,
        )
        if location_name_after == attendance_location_row.location_name:
            continue
        location_changes.append(
            LocationChange(
                attendance_location_row.id,
                attendance_location_row.speaker_name,
                attendance_location_row.sitting_date,
                attendance_location_row.location_name,
                location_name_after,
            )
        )
    return location_changes


def _drop_repeated_attendees(attendances: list[Attendance]) -> list[Attendance]:
    speaker_name_to_attendance: dict[Optional[str], Attendance] = {}
    for attendance in attendances:
        kept_attendance = speaker_name_to_attendance.get(attendance.speaker_name)
        if kept_attendance is None or (
            attendance.is_present and not kept_attendance.is_present
        ):
            speaker_name_to_attendance[attendance.speaker_name] = attendance
    return list(speaker_name_to_attendance.values())


# NOTE: a member another entry of the list links to is never a candidate, and two names that take one member both stay unlinked, because one of them may name a member the roster lacks.
def _get_name_to_near_miss_speaker_id(
    name_to_linked_speaker_id: dict[str, Optional[int]],
    parliament_number: int,
    sitting_date: date,
    near_miss_roster: NearMissRoster,
) -> dict[str, int]:
    unlinked_names = {
        name
        for name, speaker_id in name_to_linked_speaker_id.items()
        if speaker_id is None
    }
    linked_speaker_ids = frozenset(
        speaker_id
        for speaker_id in name_to_linked_speaker_id.values()
        if speaker_id is not None
    )
    name_to_near_miss_speaker_id = {
        name: get_near_miss_speaker_id(
            name,
            parliament_number,
            near_miss_roster,
            SittingAttendees(
                sitting_date,
                frozenset(),
                tuple(unlinked_names - {name}),
                frozenset(),
            ),
            linked_speaker_ids,
        )
        for name in unlinked_names
    }
    speaker_id_to_name_count = Counter(name_to_near_miss_speaker_id.values())
    return {
        name: speaker_id
        for name, speaker_id in name_to_near_miss_speaker_id.items()
        if speaker_id is not None and speaker_id_to_name_count[speaker_id] == 1
    }


# NOTE: an Assembly name that only a later Parliament's roster holds is left as printed, because stage 8 links it as printed; the near-miss rule stores the roster name, because stage 8 cannot read a misprint.
def get_name_to_speaker_name(
    names: list[str],
    parliament_number: Optional[int],
    sitting_date: str,
    lookups: SpeakerLookups,
) -> dict[str, str]:
    if parliament_number is None:
        return {name: name for name in names}
    name_to_speaker_name = {
        name: resolve_canonical_name(name, parliament_number, lookups) or name
        for name in names
    }
    name_to_near_miss_speaker_id = _get_name_to_near_miss_speaker_id(
        {
            name: get_attendance_speaker_id(
                speaker_name,
                parliament_number,
                lookups,
                lookups.name_parliament_number_to_speaker_id,
            )
            for name, speaker_name in name_to_speaker_name.items()
        },
        parliament_number,
        parse_sitting_date(sitting_date).date(),
        lookups.near_miss_roster,
    )
    return name_to_speaker_name | {
        name: lookups.speaker_id_to_name[speaker_id]
        for name, speaker_id in name_to_near_miss_speaker_id.items()
    }


@dataclass(frozen=True)
class _PrintedEntry:
    entry_line: str
    is_present: Optional[bool]


@dataclass(frozen=True)
class _ResolvedEntry:
    entry_line: str
    is_present: Optional[bool]
    attendee: ParsedAttendee
    speaker_name: str


def _extract_markdown_entries(markdown_content: str) -> list[_PrintedEntry]:
    return [
        _PrintedEntry(entry_line, is_present)
        for section, is_present in _SECTION_TO_IS_PRESENT.items()
        for line in extract_section_lines(markdown_content, section)
        for entry_line in split_entry_line(line)
    ]


def _parse_list_entries(attendance_list: str) -> list[_PrintedEntry]:
    printed_entries = []
    for raw_entry in json.loads(attendance_list):
        entry = HansardReportAttendanceEntry.model_validate(raw_entry)
        if entry.mp_name is None:
            continue
        if entry.mp_name.startswith(_LEAVE_NOTE_PREFIX):
            continue
        printed_entries.append(_PrintedEntry(entry.mp_name, entry.attendance))
    return printed_entries


def _build_resolved_entries(
    printed_entries: list[_PrintedEntry],
    parliament_number: Optional[int],
    sitting_date: str,
    lookups: SpeakerLookups,
) -> list[_ResolvedEntry]:
    entry_and_attendees = [
        (printed_entry, attendee)
        for printed_entry in printed_entries
        if (attendee := parse_entry_line(printed_entry.entry_line, sitting_date))
        is not None
        and attendee.name
    ]
    name_to_speaker_name = get_name_to_speaker_name(
        [normalize_name(attendee.name) for _, attendee in entry_and_attendees],
        parliament_number,
        sitting_date,
        lookups,
    )
    return [
        _ResolvedEntry(
            printed_entry.entry_line,
            printed_entry.is_present,
            attendee,
            name_to_speaker_name[normalize_name(attendee.name)],
        )
        for printed_entry, attendee in entry_and_attendees
    ]


def _build_attendances(
    sitting: Sitting,
    printed_entries: list[_PrintedEntry],
    lookups: SpeakerLookups,
    constituency_lookups: ConstituencyLookups,
) -> list[Attendance]:
    parliament_number = infer_parliament(sitting.parlement_no, sitting.volume_no)
    return _drop_repeated_attendees(
        [
            Attendance(
                sitting_id=sitting.id,
                speaker_name=resolved_entry.speaker_name,
                is_present=resolved_entry.is_present,
                location_name=get_constituency_name(
                    resolved_entry.attendee.constituency,
                    parliament_number,
                    sitting.sitting_date,
                    resolved_entry.speaker_name,
                    constituency_lookups,
                ),
            )
            for resolved_entry in _build_resolved_entries(
                printed_entries, parliament_number, sitting.sitting_date, lookups
            )
        ]
    )


def build_sitting_attendances_from_markdown(
    sitting: Sitting, lookups: SpeakerLookups, constituency_lookups: ConstituencyLookups
) -> list[Attendance]:
    if not sitting.markdown_content:
        return []
    return _build_attendances(
        sitting,
        _extract_markdown_entries(sitting.markdown_content),
        lookups,
        constituency_lookups,
    )


def build_sitting_attendances_from_list(
    sitting: Sitting, lookups: SpeakerLookups, constituency_lookups: ConstituencyLookups
) -> list[Attendance]:
    if sitting.attendance_list is None:
        return []
    return _build_attendances(
        sitting,
        _parse_list_entries(sitting.attendance_list),
        lookups,
        constituency_lookups,
    )


def build_sitting_attendances(
    sitting: Sitting, lookups: SpeakerLookups, constituency_lookups: ConstituencyLookups
) -> list[Attendance]:
    if sitting.markdown_content is not None:
        return build_sitting_attendances_from_markdown(
            sitting, lookups, constituency_lookups
        )
    return build_sitting_attendances_from_list(sitting, lookups, constituency_lookups)


@dataclass(frozen=True)
class EntryOffice:
    speaker_name: str
    office_printed: str


def _get_printed_entries(
    sitting_attendance_text_row: SittingAttendanceTextRow,
) -> list[_PrintedEntry]:
    if sitting_attendance_text_row.markdown_content is not None:
        return _extract_markdown_entries(sitting_attendance_text_row.markdown_content)
    if sitting_attendance_text_row.attendance_list is None:
        return []
    return _parse_list_entries(sitting_attendance_text_row.attendance_list)


def _get_sitting_resolved_entries(
    sitting_attendance_text_row: SittingAttendanceTextRow, lookups: SpeakerLookups
) -> list[_ResolvedEntry]:
    return _build_resolved_entries(
        _get_printed_entries(sitting_attendance_text_row),
        infer_parliament(
            sitting_attendance_text_row.parlement_no,
            sitting_attendance_text_row.volume_no,
        ),
        sitting_attendance_text_row.sitting_date,
        lookups,
    )


@dataclass(frozen=True)
class SittingAttendanceOffice:
    speaker_name: str
    office_printed: str
    entry_line_printed: str
    source: AttendanceOfficeSource


def get_sitting_attendance_offices(
    sitting_attendance_text_row: SittingAttendanceTextRow, lookups: SpeakerLookups
) -> list[SittingAttendanceOffice]:
    sitting_attendance_offices = []
    for resolved_entry in _get_sitting_resolved_entries(
        sitting_attendance_text_row, lookups
    ):
        entry_office_parts = get_entry_office_parts(resolved_entry.entry_line)
        if entry_office_parts is None:
            continue
        sitting_attendance_offices.append(
            SittingAttendanceOffice(
                speaker_name=resolved_entry.speaker_name,
                office_printed=entry_office_parts.office_printed,
                entry_line_printed=resolved_entry.entry_line,
                source=entry_office_parts.source,
            )
        )
    return sitting_attendance_offices


def get_sitting_entry_offices(
    sitting_attendance_text_row: SittingAttendanceTextRow, lookups: SpeakerLookups
) -> list[EntryOffice]:
    return [
        EntryOffice(
            sitting_attendance_office.speaker_name,
            sitting_attendance_office.office_printed,
        )
        for sitting_attendance_office in get_sitting_attendance_offices(
            sitting_attendance_text_row, lookups
        )
    ]


@dataclass(frozen=True)
class EntryName:
    printed_name: str
    speaker_name: str


def get_sitting_entry_names(
    sitting_attendance_text_row: SittingAttendanceTextRow, lookups: SpeakerLookups
) -> list[EntryName]:
    return [
        EntryName(resolved_entry.attendee.name, resolved_entry.speaker_name)
        for resolved_entry in _get_sitting_resolved_entries(
            sitting_attendance_text_row, lookups
        )
    ]


@dataclass(frozen=True)
class EntryLine:
    entry_line: str
    speaker_name: str


def get_sitting_entry_lines(
    sitting_attendance_text_row: SittingAttendanceTextRow, lookups: SpeakerLookups
) -> list[EntryLine]:
    return [
        EntryLine(resolved_entry.entry_line, resolved_entry.speaker_name)
        for resolved_entry in _get_sitting_resolved_entries(
            sitting_attendance_text_row, lookups
        )
    ]


def _drop_equal_attendances(
    attendances: list[Attendance], other_attendances: list[Attendance]
) -> list[Attendance]:
    other_key_to_unmatched_count = Counter(
        (
            other_attendance.speaker_name,
            other_attendance.is_present,
            other_attendance.location_name,
        )
        for other_attendance in other_attendances
    )
    unmatched_attendances = []
    for attendance in attendances:
        key = (attendance.speaker_name, attendance.is_present, attendance.location_name)
        if other_key_to_unmatched_count[key] > 0:
            other_key_to_unmatched_count[key] -= 1
            continue
        unmatched_attendances.append(attendance)
    return unmatched_attendances


def get_attendance_name_changes(
    sitting_id: int,
    stored_attendances: list[Attendance],
    built_attendances: list[Attendance],
) -> list[AttendanceNameChange]:
    if len(stored_attendances) != len(built_attendances):
        raise HansardWriteCheckError(
            f"Sitting {sitting_id}: {len(stored_attendances)} stored attendance rows, stage 7 builds {len(built_attendances)}"
        )
    unmatched_stored_attendances = _drop_equal_attendances(
        stored_attendances, built_attendances
    )
    unmatched_built_attendances = _drop_equal_attendances(
        built_attendances, stored_attendances
    )
    name_changes = []
    for stored_attendance, built_attendance in zip(
        unmatched_stored_attendances, unmatched_built_attendances
    ):
        if stored_attendance.is_present != built_attendance.is_present:
            raise HansardWriteCheckError(
                f"Attendance row {stored_attendance.id}: presence {stored_attendance.is_present}, stage 7 builds {built_attendance.is_present}"
            )
        if stored_attendance.location_name != built_attendance.location_name:
            raise HansardWriteCheckError(
                f"Attendance row {stored_attendance.id}: location {stored_attendance.location_name!r}, stage 7 builds {built_attendance.location_name!r}"
            )
        name_changes.append(
            AttendanceNameChange(
                stored_attendance.id,
                sitting_id,
                stored_attendance.speaker_name,
                built_attendance.speaker_name,
                stored_attendance.is_present,
                stored_attendance.location_name,
                stored_attendance.speaker_id,
            )
        )
    return name_changes


def get_attendance_presence_changes(
    sitting_id: int,
    stored_attendances: list[Attendance],
    built_attendances: list[Attendance],
) -> list[AttendancePresenceChange]:
    if len(stored_attendances) != len(built_attendances):
        raise HansardWriteCheckError(
            f"Sitting {sitting_id}: {len(stored_attendances)} stored attendance rows, stage 7 builds {len(built_attendances)}"
        )
    unmatched_stored_attendances = _drop_equal_attendances(
        stored_attendances, built_attendances
    )
    name_location_to_built_attendance = {
        (
            built_attendance.speaker_name,
            built_attendance.location_name,
        ): built_attendance
        for built_attendance in _drop_equal_attendances(
            built_attendances, stored_attendances
        )
    }
    presence_changes = []
    for stored_attendance in unmatched_stored_attendances:
        built_attendance = name_location_to_built_attendance.pop(
            (stored_attendance.speaker_name, stored_attendance.location_name), None
        )
        if built_attendance is None:
            raise HansardWriteCheckError(
                f"Attendance row {stored_attendance.id}: stage 7 builds no row named {stored_attendance.speaker_name!r} in {stored_attendance.location_name!r}"
            )
        presence_changes.append(
            AttendancePresenceChange(
                stored_attendance.id,
                sitting_id,
                stored_attendance.speaker_name,
                stored_attendance.location_name,
                stored_attendance.speaker_id,
                stored_attendance.is_present,
                built_attendance.is_present,
            )
        )
    return presence_changes
