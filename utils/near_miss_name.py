import re
from dataclasses import dataclass
from datetime import date
from typing import Optional

from utils.names import (
    fold_mohamed,
    invert_to_natural,
    normalize_name,
    strip_bin,
    strip_middle_haji,
    strip_title,
)

# NOTE: the older system's last sitting. The rule reads that system's misprints; a later name that links to no one is left for a person to read.
NEAR_MISS_LAST_SITTING_DATE = date(2012, 8, 13)

_MAX_COUNTED_SLIPS = 3
_OVER_MAX_COUNTED_SLIPS = _MAX_COUNTED_SLIPS + 1
# NOTE: the shorter the name, the more easily a slip turns it into another member's name, so each slip needs a longer one.
_SLIP_COUNT_TO_MIN_LETTER_COUNT = {0: 0, 1: 7, 2: 9}
# NOTE: every other member is two slips further off, or the one meant is in doubt; at 0 slips only a second member with the same letters is.
_SLIP_COUNT_TO_MIN_RUNNER_UP_SLIP_COUNT = {0: 1, 1: 3, 2: 4}
# NOTE: an entry of the list linked to no one, this close to the name, may be the member meant, whom the roster lacks.
_MAX_UNLINKED_NAME_SLIP_COUNT = 2

_NOT_LETTER_OR_DIGIT_RE = re.compile(r"[^a-z0-9]")
# NOTE: "Rajab, A. P" or "Marhsall, David": a surname of one word, then only initials or one given name.
_SURNAME_FIRST_NAME_RE = re.compile(
    r"^([A-Za-z'-]+), ([A-Z](?:[. ]*[A-Z])*|[A-Z][a-z]+)$"
)


@dataclass(frozen=True)
class NearMissMember:
    speaker_id: int
    person_key: str
    name_forms: frozenset[str]


# NOTE: a person with a row in more than one Parliament of a roster is one member here, holding the forms of every row.
@dataclass(frozen=True)
class NearMissRoster:
    parliament_number_to_members: dict[int, list[NearMissMember]]
    speaker_id_to_person_key: dict[int, str]


@dataclass(frozen=True)
class SittingAttendees:
    sitting_date: date
    speaker_ids: frozenset[int]
    unlinked_names: tuple[str, ...]
    parliament_attendee_speaker_ids: frozenset[int]


@dataclass(frozen=True)
class _Candidate:
    speaker_id: int
    slip_count: int
    letter_count: int


def _get_letters(name: str) -> str:
    return _NOT_LETTER_OR_DIGIT_RE.sub("", name.lower())


def _get_letter_forms(names: list[str]) -> frozenset[str]:
    return frozenset(
        letters for name in names if (letters := _get_letters(fold_mohamed(name)))
    )


def get_member_name_forms(name: str, lookup_keys: list[str]) -> frozenset[str]:
    natural_name = invert_to_natural(name) or name
    untitled_name = strip_title(natural_name)
    return _get_letter_forms(
        [name, natural_name, untitled_name, strip_bin(untitled_name), *lookup_keys]
    )


def get_printed_name_forms(name: str) -> frozenset[str]:
    untitled_name = strip_title(normalize_name(name))
    name_without_haji = strip_middle_haji(untitled_name)
    return _get_letter_forms(
        [
            untitled_name,
            strip_bin(untitled_name),
            name_without_haji,
            strip_bin(name_without_haji),
        ]
    )


def _get_printed_vote_name_forms(name: str) -> frozenset[str]:
    printed_name_forms = get_printed_name_forms(name)
    surname_first_name = _SURNAME_FIRST_NAME_RE.match(name)
    if surname_first_name is None:
        return printed_name_forms
    surname, given_name = surname_first_name.groups()
    return printed_name_forms | get_printed_name_forms(f"{given_name} {surname}")


def get_slip_count(first: str, second: str) -> int:
    if abs(len(first) - len(second)) > _MAX_COUNTED_SLIPS:
        return _OVER_MAX_COUNTED_SLIPS
    row_before_previous: list[int] = []
    previous_row = list(range(len(second) + 1))
    for first_index, first_letter in enumerate(first, start=1):
        row = [first_index]
        for second_index, second_letter in enumerate(second, start=1):
            slip_count = min(
                previous_row[second_index] + 1,
                row[second_index - 1] + 1,
                previous_row[second_index - 1] + (first_letter != second_letter),
            )
            if (
                first_index > 1
                and second_index > 1
                and first_letter == second[second_index - 2]
                and first[first_index - 2] == second_letter
            ):
                slip_count = min(slip_count, row_before_previous[second_index - 2] + 1)
            row.append(slip_count)
        if min(row) > _MAX_COUNTED_SLIPS:
            return _OVER_MAX_COUNTED_SLIPS
        row_before_previous, previous_row = previous_row, row
    return min(previous_row[-1], _OVER_MAX_COUNTED_SLIPS)


def _get_nearest_form_candidate(
    member: NearMissMember, printed_name_forms: frozenset[str]
) -> _Candidate:
    slip_count, negative_letter_count = min(
        (
            get_slip_count(printed_name_form, member_name_form),
            -min(len(printed_name_form), len(member_name_form)),
        )
        for printed_name_form in printed_name_forms
        for member_name_form in member.name_forms
    )
    return _Candidate(member.speaker_id, slip_count, -negative_letter_count)


def _get_person_keys(
    speaker_ids: frozenset[int], roster: NearMissRoster
) -> frozenset[str]:
    return frozenset(
        roster.speaker_id_to_person_key[speaker_id] for speaker_id in speaker_ids
    )


def _get_candidate_members(
    parliament_number: int,
    roster: NearMissRoster,
    offered_speaker_ids: frozenset[int],
    excluded_speaker_ids: frozenset[int],
) -> list[NearMissMember]:
    offered_person_keys = _get_person_keys(offered_speaker_ids, roster)
    excluded_person_keys = _get_person_keys(excluded_speaker_ids, roster)
    return [
        member
        for member in roster.parliament_number_to_members.get(parliament_number, [])
        if (not offered_person_keys or member.person_key in offered_person_keys)
        and member.person_key not in excluded_person_keys
    ]


def _get_candidate_in_reach(candidates: list[_Candidate]) -> Optional[_Candidate]:
    if not candidates:
        return None
    nearest, *others = sorted(candidates, key=lambda candidate: candidate.slip_count)
    if nearest.slip_count not in _SLIP_COUNT_TO_MIN_LETTER_COUNT:
        return None
    if nearest.letter_count < _SLIP_COUNT_TO_MIN_LETTER_COUNT[nearest.slip_count]:
        return None
    min_runner_up_slip_count = _SLIP_COUNT_TO_MIN_RUNNER_UP_SLIP_COUNT[
        nearest.slip_count
    ]
    if any(candidate.slip_count < min_runner_up_slip_count for candidate in others):
        return None
    return nearest


def _is_near_unlinked_name(
    printed_name_forms: frozenset[str], unlinked_names: tuple[str, ...]
) -> bool:
    return any(
        get_slip_count(printed_name_form, unlinked_name_form)
        <= _MAX_UNLINKED_NAME_SLIP_COUNT
        for unlinked_name in unlinked_names
        for unlinked_name_form in get_printed_name_forms(unlinked_name)
        for printed_name_form in printed_name_forms
    )


# NOTE: a list can leave out a member who was there, so a person whom only the Parliament's other lists hold may be the one meant. The roster is not read for this, because the Assembly's also holds members of later Parliaments.
def _is_near_unlisted_member(
    printed_name_forms: frozenset[str],
    candidate: _Candidate,
    parliament_number: int,
    roster: NearMissRoster,
    sitting_attendees: SittingAttendees,
    linked_speaker_ids: frozenset[int],
) -> bool:
    if not sitting_attendees.speaker_ids:
        return False
    return any(
        _get_nearest_form_candidate(member, printed_name_forms).slip_count
        <= candidate.slip_count
        for member in _get_candidate_members(
            parliament_number,
            roster,
            sitting_attendees.parliament_attendee_speaker_ids,
            sitting_attendees.speaker_ids | linked_speaker_ids,
        )
    )


def _get_speaker_id_for_name_forms(
    printed_name_forms: frozenset[str],
    parliament_number: int,
    roster: NearMissRoster,
    sitting_attendees: SittingAttendees,
    linked_speaker_ids: frozenset[int],
) -> Optional[int]:
    if sitting_attendees.sitting_date > NEAR_MISS_LAST_SITTING_DATE:
        return None
    if not printed_name_forms:
        return None
    candidate = _get_candidate_in_reach(
        [
            _get_nearest_form_candidate(member, printed_name_forms)
            for member in _get_candidate_members(
                parliament_number,
                roster,
                sitting_attendees.speaker_ids,
                linked_speaker_ids,
            )
        ]
    )
    if candidate is None:
        return None
    if _is_near_unlinked_name(printed_name_forms, sitting_attendees.unlinked_names):
        return None
    if _is_near_unlisted_member(
        printed_name_forms,
        candidate,
        parliament_number,
        roster,
        sitting_attendees,
        linked_speaker_ids,
    ):
        return None
    return candidate.speaker_id


def get_near_miss_speaker_id(
    name: str,
    parliament_number: int,
    roster: NearMissRoster,
    sitting_attendees: SittingAttendees,
    linked_speaker_ids: frozenset[int],
) -> Optional[int]:
    return _get_speaker_id_for_name_forms(
        get_printed_name_forms(name),
        parliament_number,
        roster,
        sitting_attendees,
        linked_speaker_ids,
    )


# NOTE: a vote list prints the surname first, and the roster holds some members only in natural order. Both orders are read together, so a second member near either one refuses the name.
def get_near_miss_vote_speaker_id(
    name: str,
    parliament_number: int,
    roster: NearMissRoster,
    sitting_attendees: SittingAttendees,
    linked_speaker_ids: frozenset[int],
) -> Optional[int]:
    return _get_speaker_id_for_name_forms(
        _get_printed_vote_name_forms(name),
        parliament_number,
        roster,
        sitting_attendees,
        linked_speaker_ids,
    )
