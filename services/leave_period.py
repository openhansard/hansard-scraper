import json
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from itertools import pairwise
from typing import Optional

from database.speaker import Speaker
from enums import (
    DivisionVoteNameRule,
    LeaveEntryFormat,
    LeaveNameSource,
    LeaveSpeakerLinkSource,
    LeaveYearSource,
)
from schemas.hansard_report_response import HansardReportPermissionEntry
from schemas.leave_name_misprint import LeaveNameMisprint
from utils.division_vote_name import get_name_words, get_vote_lookup_keys
from utils.leave_entry import (
    MONTH_NAME_TO_NUMBER,
    DayAndMonth,
    LeaveDates,
    LeaveEntry,
    get_candidate_years,
    get_leave_clean_name_key,
    get_leave_name_form,
    get_leave_name_key,
    get_nearest_year_dates,
    get_open_period_candidate_years,
)
from utils.names import (
    fold_mohamed,
    invert_to_natural,
    normalize_name,
    strip_title,
)
from utils.near_miss_name import SittingAttendees, get_near_miss_speaker_id
from utils.parliament_numbers import get_roster_parliament_numbers
from utils.speaker_resolution import SpeakerLookups, resolve_strict_canonical_name

_PRINTED_DAY_AND_MONTH_RE = re.compile(r"^(\d{1,2})\s+([A-Za-z]+)\.?$")
_SHORT_NAME_MIN_WORD_COUNT = 2
# NOTE: Haji and Hj are left out, because they also stand inside a name ("Encik Wan Hussin bin Hj Zoohri").
_NAME_OPENING_TITLES = (
    "Assoc Prof",
    "Asst Prof",
    "Prof",
    "Dr",
    "Mr",
    "Mrs",
    "Miss",
    "Ms",
    "Mdm",
    "Madam",
    "Encik",
    "Inche",
)
_NAME_OPENING_TITLE_RE = re.compile(
    rf"(?<!\S)(?:{'|'.join(_NAME_OPENING_TITLES)})\s+(?=\S)"
)


def _get_stored_text(printed_text: Optional[str]) -> Optional[str]:
    if printed_text is None:
        return None
    if not printed_text.strip():
        return None
    return printed_text


def _build_day_and_month(printed_date: Optional[str]) -> Optional[DayAndMonth]:
    if printed_date is None:
        return None
    match = _PRINTED_DAY_AND_MONTH_RE.match(printed_date.strip())
    if match is None:
        return None
    month = MONTH_NAME_TO_NUMBER.get(match.group(2).lower())
    if month is None:
        return None
    return DayAndMonth(int(match.group(1)), month)


def _get_list_entry_dates(
    permission_entry: HansardReportPermissionEntry, sitting_date: date
) -> Optional[LeaveDates]:
    printed_start = _build_day_and_month(permission_entry.printed_from)
    if printed_start is None:
        return None
    if permission_entry.end_dt_flag is True:
        return get_nearest_year_dates(
            printed_start,
            None,
            sitting_date,
            get_open_period_candidate_years(printed_start, sitting_date),
        )
    printed_end = _build_day_and_month(permission_entry.printed_to)
    if printed_end is None:
        return None
    return get_nearest_year_dates(
        printed_start, printed_end, sitting_date, get_candidate_years(sitting_date)
    )


@dataclass(frozen=True)
class _EntryName:
    printed_name: Optional[str]
    carried_name: Optional[str]
    name_source: LeaveNameSource


# NOTE: a title right after another title opens no second name ("Assoc Prof Dr Muhammad Faishal Ibrahim").
def _split_printed_names(printed_text: str) -> list[str]:
    later_name_starts = [
        title.start()
        for previous_title, title in pairwise(
            _NAME_OPENING_TITLE_RE.finditer(printed_text)
        )
        if previous_title.end() < title.start()
    ]
    if not later_name_starts:
        return [printed_text]
    return [
        printed_text[start:end].strip()
        for start, end in pairwise([0, *later_name_starts, len(printed_text)])
    ]


def _get_printed_names(member_name: Optional[str]) -> list[str]:
    printed_text = _get_stored_text(member_name)
    if printed_text is None:
        return []
    return _split_printed_names(printed_text)


def _build_entry_names(
    printed_names: list[str], names_above: list[str]
) -> list[_EntryName]:
    if printed_names:
        return [
            _EntryName(printed_name, None, LeaveNameSource.PRINTED)
            for printed_name in printed_names
        ]
    if names_above:
        return [
            _EntryName(None, name_above, LeaveNameSource.CARRIED_FROM_ROW_ABOVE)
            for name_above in names_above
        ]
    return [_EntryName(None, None, LeaveNameSource.NONE)]


def build_leave_entries_from_list(
    permission_list: str,
    heading_from: Optional[str],
    heading_to: Optional[str],
    sitting_date: date,
) -> list[LeaveEntry]:
    leave_entries: list[LeaveEntry] = []
    last_printed_names: list[str] = []
    for raw_entry in json.loads(permission_list):
        permission_entry = HansardReportPermissionEntry.model_validate(raw_entry)
        printed_names = _get_printed_names(permission_entry.mp_name)
        leave_dates = _get_list_entry_dates(permission_entry, sitting_date)
        for entry_name in _build_entry_names(printed_names, last_printed_names):
            leave_entries.append(
                LeaveEntry(
                    ordinal=len(leave_entries) + 1,
                    printed_name=entry_name.printed_name,
                    carried_name=entry_name.carried_name,
                    printed_from=_get_stored_text(permission_entry.printed_from),
                    printed_to=_get_stored_text(permission_entry.printed_to),
                    printed_line=None,
                    printed_heading_from=_get_stored_text(heading_from),
                    printed_heading_to=_get_stored_text(heading_to),
                    office_printed=None,
                    leave_dates=leave_dates,
                    end_text=(
                        _get_stored_text(permission_entry.end_dt_text)
                        if permission_entry.end_dt_flag is True
                        else None
                    ),
                    entry_format=LeaveEntryFormat.STRUCTURED_LIST,
                    name_source=entry_name.name_source,
                    year_source=(
                        None
                        if leave_dates is None
                        else LeaveYearSource.NEAREST_TO_SITTING
                    ),
                )
            )
        if printed_names:
            last_printed_names = printed_names
    return leave_entries


@dataclass(frozen=True)
class LeaveEntrySpeakerLink:
    speaker_id: int
    speaker_link_source: LeaveSpeakerLinkSource


@dataclass(frozen=True)
class LeaveSittingEntry:
    printed_name: str
    speaker_id: Optional[int]


@dataclass(frozen=True)
class LeaveNameLookups:
    speaker_lookups: SpeakerLookups
    inverted_name_to_canonical: dict[tuple[str, int], str]
    name_parliament_number_to_speaker_id: dict[tuple[str, int], int]
    speaker_id_to_person_id: dict[int, Optional[int]]
    clean_name_key_to_speaker_ids: dict[tuple[str, int], list[int]]
    folded_name_key_to_speaker_ids: dict[tuple[str, int], list[int]]
    printed_name_to_reading: dict[str, str]
    speaker_id_to_name_words: dict[int, frozenset[str]]


def _build_clean_name_key_to_speaker_ids(
    speakers: list[Speaker],
) -> dict[tuple[str, int], list[int]]:
    clean_name_key_to_speaker_ids: defaultdict[tuple[str, int], list[int]] = (
        defaultdict(list)
    )
    for speaker in speakers:
        if speaker.id is None:
            continue
        clean_name_keys = {
            get_leave_clean_name_key(roster_name)
            for roster_name in (speaker.name, invert_to_natural(speaker.name))
            if roster_name is not None
        }
        for clean_name_key in clean_name_keys:
            clean_name_key_to_speaker_ids[
                (clean_name_key, speaker.parliament_number)
            ].append(speaker.id)
    return clean_name_key_to_speaker_ids


def _build_folded_name_key_to_speaker_ids(
    clean_name_key_to_speaker_ids: dict[tuple[str, int], list[int]],
) -> dict[tuple[str, int], list[int]]:
    folded_name_key_to_speaker_ids: defaultdict[tuple[str, int], list[int]] = (
        defaultdict(list)
    )
    for (
        clean_name_key,
        parliament_number,
    ), speaker_ids in clean_name_key_to_speaker_ids.items():
        folded_name_key_to_speaker_ids[
            (fold_mohamed(clean_name_key), parliament_number)
        ].extend(speaker_ids)
    return folded_name_key_to_speaker_ids


def build_leave_name_lookups(
    speakers: list[Speaker],
    speaker_lookups: SpeakerLookups,
    inverted_name_to_canonical: dict[tuple[str, int], str],
    leave_name_misprints: list[LeaveNameMisprint],
) -> LeaveNameLookups:
    clean_name_key_to_speaker_ids = _build_clean_name_key_to_speaker_ids(speakers)
    return LeaveNameLookups(
        speaker_lookups,
        inverted_name_to_canonical,
        {
            (speaker.name, speaker.parliament_number): speaker.id
            for speaker in speakers
            if speaker.id is not None
        },
        {
            speaker.id: speaker.person_id
            for speaker in speakers
            if speaker.id is not None
        },
        clean_name_key_to_speaker_ids,
        _build_folded_name_key_to_speaker_ids(clean_name_key_to_speaker_ids),
        {
            leave_name_misprint.printed: leave_name_misprint.reading
            for leave_name_misprint in leave_name_misprints
        },
        {
            speaker.id: get_name_words(speaker.name)
            for speaker in speakers
            if speaker.id is not None
        },
    )


def _get_one_member_speaker_id(
    speaker_ids: list[int], speaker_id_to_person_id: dict[int, Optional[int]]
) -> Optional[int]:
    if not speaker_ids:
        return None
    if len(speaker_ids) == 1:
        return speaker_ids[0]
    person_ids = {speaker_id_to_person_id.get(speaker_id) for speaker_id in speaker_ids}
    if len(person_ids) != 1:
        return None
    if None in person_ids:
        return None
    return speaker_ids[0]


def _get_roster_name_form_speaker_ids(
    name: str, parliament_number: int, leave_name_lookups: LeaveNameLookups
) -> list[int]:
    name_to_resolve = strip_title(normalize_name(get_leave_name_form(name)))
    speaker_ids = []
    for roster_parliament_number in get_roster_parliament_numbers(parliament_number):
        strict_match = resolve_strict_canonical_name(
            name_to_resolve,
            roster_parliament_number,
            leave_name_lookups.speaker_lookups,
            leave_name_lookups.inverted_name_to_canonical,
        )
        if strict_match is None:
            continue
        if strict_match.name_rule == DivisionVoteNameRule.SAME_WORDS:
            continue
        speaker_ids.append(
            leave_name_lookups.name_parliament_number_to_speaker_id[
                (strict_match.canonical_name, roster_parliament_number)
            ]
        )
    return speaker_ids


def _get_name_key_speaker_ids(
    name_key: str,
    parliament_number: int,
    name_key_to_speaker_ids: dict[tuple[str, int], list[int]],
) -> list[int]:
    return [
        speaker_id
        for roster_parliament_number in get_roster_parliament_numbers(parliament_number)
        for speaker_id in name_key_to_speaker_ids.get(
            (name_key, roster_parliament_number), []
        )
    ]


def _is_sitting_entry_holding_words(
    sitting_entry: LeaveSittingEntry,
    name_words: frozenset[str],
    speaker_id_to_name_words: dict[int, frozenset[str]],
) -> bool:
    if name_words <= get_name_words(get_leave_name_key(sitting_entry.printed_name)):
        return True
    if sitting_entry.speaker_id is None:
        return False
    return name_words <= speaker_id_to_name_words.get(
        sitting_entry.speaker_id, frozenset()
    )


# NOTE: an entry with no link that holds the words still counts as a second Member, so a Member the roster lacks blocks the link.
def _get_short_name_speaker_id(
    name: str,
    sitting_entries: list[LeaveSittingEntry],
    speaker_id_to_name_words: dict[int, frozenset[str]],
) -> Optional[int]:
    name_to_match = strip_title(normalize_name(get_leave_name_form(name)))
    matching_speaker_ids = {
        sitting_entry.speaker_id
        for lookup_key in get_vote_lookup_keys(name_to_match)
        if len(name_words := get_name_words(lookup_key)) >= _SHORT_NAME_MIN_WORD_COUNT
        for sitting_entry in sitting_entries
        if _is_sitting_entry_holding_words(
            sitting_entry, name_words, speaker_id_to_name_words
        )
    }
    if len(matching_speaker_ids) != 1:
        return None
    return next(iter(matching_speaker_ids))


def get_leave_entry_speaker_link(
    name: str,
    parliament_number: Optional[int],
    leave_name_lookups: LeaveNameLookups,
    entry_name_key_to_speaker_ids: dict[str, list[Optional[int]]],
    sitting_entries: list[LeaveSittingEntry],
) -> Optional[LeaveEntrySpeakerLink]:
    name_to_link = leave_name_lookups.printed_name_to_reading.get(name, name)
    if parliament_number is not None:
        canonical_name = leave_name_lookups.speaker_lookups.direct.get(
            (get_leave_name_key(name_to_link), parliament_number)
        )
        if canonical_name is not None:
            return LeaveEntrySpeakerLink(
                leave_name_lookups.name_parliament_number_to_speaker_id[
                    (canonical_name, parliament_number)
                ],
                LeaveSpeakerLinkSource.ROSTER_NAME,
            )
    speaker_ids = entry_name_key_to_speaker_ids.get(
        get_leave_name_key(name_to_link), []
    )
    if len(speaker_ids) == 1 and speaker_ids[0] is not None:
        return LeaveEntrySpeakerLink(
            speaker_ids[0], LeaveSpeakerLinkSource.SITTING_ATTENDANCE_ENTRY
        )
    if parliament_number is None:
        return None
    clean_name_key = get_leave_clean_name_key(name_to_link)
    speaker_id = _get_one_member_speaker_id(
        _get_roster_name_form_speaker_ids(
            name_to_link, parliament_number, leave_name_lookups
        )
        or _get_name_key_speaker_ids(
            clean_name_key,
            parliament_number,
            leave_name_lookups.clean_name_key_to_speaker_ids,
        ),
        leave_name_lookups.speaker_id_to_person_id,
    )
    if speaker_id is not None:
        return LeaveEntrySpeakerLink(speaker_id, LeaveSpeakerLinkSource.ROSTER_NAME)
    short_name_speaker_id = _get_short_name_speaker_id(
        name_to_link, sitting_entries, leave_name_lookups.speaker_id_to_name_words
    )
    if short_name_speaker_id is not None:
        return LeaveEntrySpeakerLink(
            short_name_speaker_id, LeaveSpeakerLinkSource.SITTING_ATTENDANCE_ENTRY
        )
    folded_name_speaker_id = _get_one_member_speaker_id(
        _get_name_key_speaker_ids(
            fold_mohamed(clean_name_key),
            parliament_number,
            leave_name_lookups.folded_name_key_to_speaker_ids,
        ),
        leave_name_lookups.speaker_id_to_person_id,
    )
    if folded_name_speaker_id is None:
        return None
    return LeaveEntrySpeakerLink(
        folded_name_speaker_id, LeaveSpeakerLinkSource.ROSTER_NAME
    )


# NOTE: an entry of either list linked to no one may be the member meant, so the sitting's other unlinked leave names stand beside its unlinked attendance entries.
def _build_sitting_attendees(
    sitting_date: date,
    sitting_entries: list[LeaveSittingEntry],
    other_unlinked_leave_names: set[str],
    parliament_attendee_speaker_ids: frozenset[int],
) -> SittingAttendees:
    return SittingAttendees(
        sitting_date,
        frozenset(
            sitting_entry.speaker_id
            for sitting_entry in sitting_entries
            if sitting_entry.speaker_id is not None
        ),
        (
            *(
                sitting_entry.printed_name
                for sitting_entry in sitting_entries
                if sitting_entry.speaker_id is None
            ),
            *other_unlinked_leave_names,
        ),
        parliament_attendee_speaker_ids,
    )


def _get_near_miss_speaker_link(
    name: str,
    parliament_number: int,
    sitting_date: date,
    leave_name_lookups: LeaveNameLookups,
    sitting_entries: list[LeaveSittingEntry],
    unlinked_leave_names: set[str],
    parliament_attendee_speaker_ids: frozenset[int],
) -> Optional[LeaveEntrySpeakerLink]:
    speaker_id = get_near_miss_speaker_id(
        get_leave_name_form(leave_name_lookups.printed_name_to_reading.get(name, name)),
        parliament_number,
        leave_name_lookups.speaker_lookups.near_miss_roster,
        _build_sitting_attendees(
            sitting_date,
            sitting_entries,
            unlinked_leave_names - {name},
            parliament_attendee_speaker_ids,
        ),
        frozenset(),
    )
    if speaker_id is None:
        return None
    return LeaveEntrySpeakerLink(speaker_id, LeaveSpeakerLinkSource.NEAR_MISS)


def get_name_to_speaker_link(
    names: set[str],
    parliament_number: Optional[int],
    sitting_date: date,
    leave_name_lookups: LeaveNameLookups,
    entry_name_key_to_speaker_ids: dict[str, list[Optional[int]]],
    sitting_entries: list[LeaveSittingEntry],
    parliament_attendee_speaker_ids: frozenset[int],
) -> dict[str, Optional[LeaveEntrySpeakerLink]]:
    name_to_speaker_link = {
        name: get_leave_entry_speaker_link(
            name,
            parliament_number,
            leave_name_lookups,
            entry_name_key_to_speaker_ids,
            sitting_entries,
        )
        for name in names
    }
    if parliament_number is None:
        return name_to_speaker_link
    unlinked_leave_names = {
        name
        for name, speaker_link in name_to_speaker_link.items()
        if speaker_link is None
    }
    return name_to_speaker_link | {
        name: _get_near_miss_speaker_link(
            name,
            parliament_number,
            sitting_date,
            leave_name_lookups,
            sitting_entries,
            unlinked_leave_names,
            parliament_attendee_speaker_ids,
        )
        for name in unlinked_leave_names
    }
