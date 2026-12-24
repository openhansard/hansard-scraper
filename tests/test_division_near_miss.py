from datetime import date
from typing import Optional

from sqlmodel import Session

from database.speaker import Speaker
from enums import DivisionVoteChoice, DivisionVoteNameRule, RecordedDissentChoice
from populate.recorded_dissents import build_planned_members, build_vote_name_lookups
from services.attendance import (
    build_inverted_name_to_canonical,
    build_speaker_lookups,
)
from services.speaker_link import (
    ResolvedVoteName,
    VoteNameLookups,
    VoteSpeakerMatch,
    resolve_by_attendance_list,
)
from utils.division_vote_name import ParsedVoteName, get_name_words
from utils.near_miss_name import SittingAttendees

_PARLIAMENT_NUMBER = 0
_SITTING_DATE = date(1956, 11, 6)
_FIRST_LATER_DATE = date(2012, 8, 14)
_SPEAKER_ID_TO_NAME = {
    1: "Lee Choon Eng",
    2: "Lim Choon Mong",
    3: "Tan Soo Khoon",
    4: "Jessica Tan Soon Neo",
    5: "David Marshall",
}


def _build_speakers() -> list[Speaker]:
    return [
        Speaker(
            id=speaker_id,
            name=name,
            party="",
            parliament_number=_PARLIAMENT_NUMBER,
            is_legislative_assembly=True,
            person_id=speaker_id,
        )
        for speaker_id, name in _SPEAKER_ID_TO_NAME.items()
    ]


def _build_name_lookups() -> VoteNameLookups:
    speakers = _build_speakers()
    return VoteNameLookups(
        speaker_lookups=build_speaker_lookups(speakers, []),
        inverted_name_to_canonical=build_inverted_name_to_canonical(speakers, []),
        name_parliament_number_to_speaker_id={
            (name, _PARLIAMENT_NUMBER): speaker_id
            for speaker_id, name in _SPEAKER_ID_TO_NAME.items()
        },
        speaker_id_to_person_id={
            speaker_id: speaker_id for speaker_id in _SPEAKER_ID_TO_NAME
        },
        speaker_id_to_party=dict.fromkeys(_SPEAKER_ID_TO_NAME, ""),
        speaker_id_to_name_words={
            speaker_id: get_name_words(name)
            for speaker_id, name in _SPEAKER_ID_TO_NAME.items()
        },
    )


def _resolve(
    printed_name_to_strict_speaker_id: dict[str, Optional[int]],
    sitting_date: date = _SITTING_DATE,
    attendee_speaker_ids: frozenset[int] = frozenset(_SPEAKER_ID_TO_NAME),
) -> list[Optional[VoteSpeakerMatch]]:
    return [
        resolved_name.vote_speaker_match
        for resolved_name in resolve_by_attendance_list(
            [
                ResolvedVoteName(
                    name=ParsedVoteName(ordinal, printed_name, DivisionVoteChoice.AYE),
                    name_to_resolve=printed_name,
                    vote_speaker_match=(
                        None
                        if speaker_id is None
                        else VoteSpeakerMatch(speaker_id, DivisionVoteNameRule.EXACT)
                    ),
                )
                for ordinal, (printed_name, speaker_id) in enumerate(
                    printed_name_to_strict_speaker_id.items(), start=1
                )
            ],
            _PARLIAMENT_NUMBER,
            SittingAttendees(
                sitting_date, attendee_speaker_ids, (), frozenset(_SPEAKER_ID_TO_NAME)
            ),
            _build_name_lookups(),
        )
    ]


def _near_miss_match(speaker_id: int) -> VoteSpeakerMatch:
    return VoteSpeakerMatch(speaker_id, DivisionVoteNameRule.NEAR_MISS)


def test_a_misspelt_vote_name_links_to_the_member_it_nearly_names() -> None:
    assert _resolve({"Tan Soo Khocn.": None}) == [_near_miss_match(3)]
    assert _resolve({"Tan Soo Khocn (absent).": None}) == [_near_miss_match(3)]


def test_a_misspelt_vote_name_printed_surname_first_links() -> None:
    assert _resolve({"Marhsall, David.": None}) == [_near_miss_match(5)]
    assert _resolve({"Marshall, David": 5, "Marhsall, David.": None}) == [
        VoteSpeakerMatch(5, DivisionVoteNameRule.EXACT),
        None,
    ]


def test_a_member_linked_in_the_vote_list_leaves_the_name_to_the_other() -> None:
    assert _resolve({"Lee Choon Mong": None}) == [None]
    assert _resolve({"Lee Choon Eng": 1, "Lee Choon Mong": None}) == [
        VoteSpeakerMatch(1, DivisionVoteNameRule.EXACT),
        _near_miss_match(2),
    ]


def test_a_member_the_attendance_list_lacks_leaves_the_name_unlinked() -> None:
    attendee_speaker_ids = frozenset({2, 3, 4})

    assert _resolve(
        {"Lee Choon Mong": None}, attendee_speaker_ids=attendee_speaker_ids
    ) == [None]
    assert _resolve(
        {"Lee Choon Eng": 1, "Lee Choon Mong": None},
        attendee_speaker_ids=attendee_speaker_ids,
    ) == [
        VoteSpeakerMatch(1, DivisionVoteNameRule.EXACT),
        _near_miss_match(2),
    ]


def test_a_member_linked_in_the_vote_list_is_not_linked_twice() -> None:
    assert _resolve({"Tan Soo Khoon": 3, "Tan Soo Khocn": None}) == [
        VoteSpeakerMatch(3, DivisionVoteNameRule.EXACT),
        None,
    ]


def test_two_misspelt_names_near_one_member_both_stay_unlinked() -> None:
    assert _resolve({"Tan Soo Khocn": None, "Tan Soo Khcon": None}) == [None, None]


def test_the_whole_words_rule_is_tried_first() -> None:
    assert _resolve({"Jessica Tan": None, "Jessica Tan Soon Nco": None}) == [
        VoteSpeakerMatch(4, DivisionVoteNameRule.ATTENDANCE_WORDS),
        None,
    ]


def test_a_vote_after_the_older_system_stays_unlinked() -> None:
    assert _resolve({"Tan Soo Khocn": None}, _FIRST_LATER_DATE) == [None]


def test_a_misspelt_dissent_name_links_by_near_miss(scratch_session: Session) -> None:
    speakers = [
        Speaker(
            name=name,
            party="",
            parliament_number=_PARLIAMENT_NUMBER,
            is_legislative_assembly=True,
        )
        for name in _SPEAKER_ID_TO_NAME.values()
    ]
    scratch_session.add_all(speakers)
    scratch_session.flush()
    name_to_speaker_id = {
        speaker.name: speaker.id for speaker in speakers if speaker.id is not None
    }

    attendee_speaker_ids = frozenset(name_to_speaker_id.values())
    (planned_member,) = build_planned_members(
        ["Mr Tan Soo Khocn"],
        RecordedDissentChoice.DISSENT,
        _PARLIAMENT_NUMBER,
        SittingAttendees(_SITTING_DATE, attendee_speaker_ids, (), attendee_speaker_ids),
        build_vote_name_lookups(scratch_session),
    )

    assert planned_member.speaker_id == name_to_speaker_id["Tan Soo Khoon"]
    assert planned_member.name_rule == DivisionVoteNameRule.NEAR_MISS
    assert planned_member.printed_name == "Mr Tan Soo Khocn"
