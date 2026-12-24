from datetime import datetime
from typing import Optional

import pytest

from crud.attendance import AttendanceSpeakerRow
from crud.speech import SpeechSpeakerRow
from database.speaker import Speaker
from enums import (
    DivisionVoteNameRule,
    LeaveSpeakerLinkSource,
    PersonNameSpellingKind,
)
from exceptions import HansardDataFileError
from schemas.person_decision import PersonDecisionMember
from schemas.person_name_spelling import PersonNameSpellingEntry
from services.attendance import (
    build_inverted_name_to_canonical,
    build_speaker_lookups,
)
from services.leave_period import (
    LeaveEntrySpeakerLink,
    build_leave_name_lookups,
    get_leave_entry_speaker_link,
)
from services.speaker_link import (
    VoteSpeakerMatch,
    resolve_attendance_rows,
    resolve_speech_rows,
    resolve_vote_speaker,
)
from utils.names import fold_mohamed
from utils.speaker_resolution import (
    resolve_canonical_name,
    resolve_unfolded_canonical_name,
)

_SITTING_DATE = datetime(1990, 1, 18)
_PARLIAMENT_NUMBER = 7
_ROW_ID = 1
_SECOND_SPEAKER_ID = 2
_MOHAMED_SPELLINGS = [
    "Mohd",
    "Muhammad",
    "Muhamad",
    "Mohamad",
    "Mohammed",
    "Mohammad",
]


def _build_speaker(
    speaker_id: int, name: str, parliament_number: int = _PARLIAMENT_NUMBER
) -> Speaker:
    return Speaker(
        id=speaker_id,
        name=name,
        party="",
        parliament_number=parliament_number,
        is_legislative_assembly=False,
        person_id=speaker_id,
    )


def _get_name_to_speaker_id(speakers: list[Speaker]) -> dict[tuple[str, int], int]:
    return {
        (speaker.name, speaker.parliament_number): speaker.id
        for speaker in speakers
        if speaker.id is not None
    }


def _get_speech_speaker_id(
    name: str, speakers: list[Speaker], parliament_number: int = _PARLIAMENT_NUMBER
) -> Optional[int]:
    return resolve_speech_rows(
        [SpeechSpeakerRow(_ROW_ID, f"Mr {name}", parliament_number, _SITTING_DATE)],
        build_speaker_lookups(speakers, []),
        _get_name_to_speaker_id(speakers),
    ).id_to_speaker_id.get(_ROW_ID)


def _get_attendance_speaker_id(
    name: str, speakers: list[Speaker], parliament_number: int = _PARLIAMENT_NUMBER
) -> Optional[int]:
    return resolve_attendance_rows(
        [AttendanceSpeakerRow(_ROW_ID, name, parliament_number, None)],
        build_speaker_lookups(speakers, []),
        _get_name_to_speaker_id(speakers),
    ).id_to_speaker_id.get(_ROW_ID)


def _resolve_vote(
    name: str, speakers: list[Speaker], parliament_number: int = _PARLIAMENT_NUMBER
) -> Optional[VoteSpeakerMatch]:
    return resolve_vote_speaker(
        name,
        parliament_number,
        build_speaker_lookups(speakers, []),
        build_inverted_name_to_canonical(speakers, []),
        _get_name_to_speaker_id(speakers),
        {
            speaker.id: speaker.person_id
            for speaker in speakers
            if speaker.id is not None
        },
    )


def _get_leave_link(
    name: str, speakers: list[Speaker], parliament_number: int = _PARLIAMENT_NUMBER
) -> Optional[LeaveEntrySpeakerLink]:
    return get_leave_entry_speaker_link(
        f"Mr {name}",
        parliament_number,
        build_leave_name_lookups(
            speakers,
            build_speaker_lookups(speakers, []),
            build_inverted_name_to_canonical(speakers, []),
            [],
        ),
        {},
        [],
    )


@pytest.mark.parametrize("spelling", _MOHAMED_SPELLINGS)
@pytest.mark.parametrize(
    ("printed_template", "roster_template"),
    [("Ali Mohamed Noor", "Ali {} Noor"), ("Ali {} Noor", "Ali Mohamed Noor")],
)
def test_each_spelling_reads_as_mohamed_on_every_path(
    spelling: str, printed_template: str, roster_template: str
) -> None:
    printed_name = printed_template.format(spelling)
    speakers = [_build_speaker(1, roster_template.format(spelling))]

    assert _get_speech_speaker_id(printed_name, speakers) == 1
    assert _get_attendance_speaker_id(printed_name, speakers) == 1
    assert _resolve_vote(printed_name, speakers) == VoteSpeakerMatch(
        1, DivisionVoteNameRule.EXACT
    )
    assert _get_leave_link(printed_name, speakers) == LeaveEntrySpeakerLink(
        1, LeaveSpeakerLinkSource.ROSTER_NAME
    )


@pytest.mark.parametrize(
    ("printed_name", "speaker_name"),
    [
        ("Mohamed Maliki Bin Osman", "Mohamad Maliki Bin Osman"),
        (
            "Mohd Sidik Bin Haji Abdul Hamid",
            "Mohamed Sidik Bin Haji Abdul Hamid",
        ),
        ("Ahmad Jabri Bin Mohamad Akib", "Ahmad Jabri Bin Mohammad Akib"),
    ],
)
def test_the_fold_alone_links_a_name_the_record_prints(
    printed_name: str, speaker_name: str
) -> None:
    speakers = [_build_speaker(1, speaker_name)]
    lookups = build_speaker_lookups(speakers, [])

    assert _get_attendance_speaker_id(printed_name, speakers) == 1
    assert (
        resolve_unfolded_canonical_name(printed_name, _PARLIAMENT_NUMBER, lookups)
        is None
    )


def test_the_fold_ignores_case_and_leaves_longer_words() -> None:
    assert fold_mohamed("ALI MOHD Mohamedali Mohdnoor") == (
        "ALI Mohamed Mohamedali Mohdnoor"
    )


@pytest.mark.parametrize(
    ("printed_name", "name_rule"),
    [
        ("Noor, Ali Muhammad", DivisionVoteNameRule.INVERTED),
        ("Ali Muhammad bin Noor", DivisionVoteNameRule.BIN_FREE),
        ("Noor Muhammad Ali", DivisionVoteNameRule.SAME_WORDS),
    ],
)
def test_a_folded_vote_name_takes_the_rule_of_its_tier(
    printed_name: str, name_rule: DivisionVoteNameRule
) -> None:
    speakers = [_build_speaker(1, "Ali Mohd Noor")]

    assert _resolve_vote(printed_name, speakers) == VoteSpeakerMatch(1, name_rule)


@pytest.mark.parametrize(
    "other_names", [(), ("Ali Mohamed Noor Rahim",), ("Noor, Ali Mohammad",)]
)
def test_a_fold_two_members_share_links_no_one(other_names: tuple[str, ...]) -> None:
    speakers = [
        _build_speaker(speaker_id, name)
        for speaker_id, name in enumerate(
            ("Ali Mohd Noor", "Ali Muhammad bin Noor", *other_names), start=1
        )
    ]

    assert _get_speech_speaker_id("Ali Muhamad Noor", speakers) is None
    assert _get_attendance_speaker_id("Ali Muhamad Noor", speakers) is None
    assert _resolve_vote("Ali Muhamad Noor", speakers) is None
    assert _get_leave_link("Ali Muhamad Noor", speakers) is None


def test_a_fold_of_a_name_two_rows_hold_links_no_one() -> None:
    speakers = [_build_speaker(1, "Ali Mohd Noor"), _build_speaker(2, "Ali Mohd Noor")]

    assert _get_speech_speaker_id("Ali Muhamad Noor", speakers) is None
    assert _get_attendance_speaker_id("Ali Muhamad Noor", speakers) is None
    assert _resolve_vote("Ali Muhamad Noor", speakers) is None
    assert _get_leave_link("Ali Muhamad Noor", speakers) is None


def test_a_name_the_roster_holds_as_printed_keeps_its_member() -> None:
    speakers = [
        _build_speaker(1, "Ali Mohd Noor"),
        _build_speaker(2, "Ali Muhammad Noor"),
    ]

    assert _get_speech_speaker_id("Ali Muhammad Noor", speakers) == _SECOND_SPEAKER_ID
    assert (
        _get_attendance_speaker_id("Ali Muhammad Noor", speakers) == _SECOND_SPEAKER_ID
    )
    assert _resolve_vote("Ali Muhammad Noor", speakers) == VoteSpeakerMatch(
        2, DivisionVoteNameRule.EXACT
    )
    assert _get_leave_link("Ali Muhammad Noor", speakers) == LeaveEntrySpeakerLink(
        2, LeaveSpeakerLinkSource.ROSTER_NAME
    )


def test_a_partial_match_as_printed_comes_before_the_fold() -> None:
    speakers = [
        _build_speaker(1, "Ali Mohd"),
        _build_speaker(2, "Ali Muhammad Noor"),
    ]

    assert _get_speech_speaker_id("Ali Muhammad", speakers) == _SECOND_SPEAKER_ID


def test_an_assembly_name_a_later_roster_holds_as_printed_comes_before_the_fold() -> (
    None
):
    speakers = [
        _build_speaker(1, "Ali Mohd Noor", 0),
        _build_speaker(2, "Ali Muhammad Noor", 1),
    ]

    assert (
        _get_speech_speaker_id("Ali Muhammad Noor", speakers, 0) == _SECOND_SPEAKER_ID
    )
    assert (
        _get_attendance_speaker_id("Ali Muhammad Noor", speakers, 0)
        == _SECOND_SPEAKER_ID
    )
    assert (
        resolve_canonical_name(
            "Ali Muhammad Noor", 0, build_speaker_lookups(speakers, [])
        )
        is None
    )
    assert _resolve_vote("Ali Muhammad Noor", speakers, 0) == VoteSpeakerMatch(
        2, DivisionVoteNameRule.EXACT
    )
    assert _get_leave_link("Ali Muhammad Noor", speakers, 0) == LeaveEntrySpeakerLink(
        2, LeaveSpeakerLinkSource.ROSTER_NAME
    )


def test_an_assembly_name_folds_on_a_later_roster() -> None:
    speakers = [_build_speaker(1, "Ali Mohd Noor", 2)]

    assert _get_speech_speaker_id("Ali Muhammad Noor", speakers, 0) == 1
    assert _resolve_vote("Ali Muhammad Noor", speakers, 0) == VoteSpeakerMatch(
        1, DivisionVoteNameRule.EXACT
    )


def test_a_vote_name_that_reads_as_two_members_is_not_folded() -> None:
    speakers = [
        _build_speaker(1, "Rahim Muhammad Ali"),
        _build_speaker(2, "Ali, Rahim Muhammad"),
    ]

    assert _resolve_vote("Rahim Muhammad Ali", speakers) is None


def _build_spelling(spelling: str) -> PersonNameSpellingEntry:
    return PersonNameSpellingEntry(
        member=PersonDecisionMember(
            name="Ali Mohd Noor", parliament_number=_PARLIAMENT_NUMBER
        ),
        spelling=spelling,
        kind=PersonNameSpellingKind.OTHER_SPELLING,
        note="[a source](https://example.org/source)",
    )


def test_a_listed_spelling_is_folded_too() -> None:
    lookups = build_speaker_lookups(
        [_build_speaker(1, "Ali Mohd Noor")], [_build_spelling("Alee Muhammad Noor")]
    )

    assert resolve_canonical_name("Alee Mohamad Noor", _PARLIAMENT_NUMBER, lookups) == (
        "Ali Mohd Noor"
    )


def test_a_listed_spelling_that_folds_to_another_member_raises() -> None:
    speakers = [
        _build_speaker(1, "Ali Mohd Noor"),
        _build_speaker(2, "Alee Mohamad Noor"),
    ]

    with pytest.raises(HansardDataFileError, match="'Alee Muhammad Noor'"):
        build_speaker_lookups(speakers, [_build_spelling("Alee Muhammad Noor")])
