from datetime import datetime
from typing import Optional

import pytest

from crud.attendance import AttendanceSpeakerRow
from crud.speech import SpeechSpeakerRow
from database.speaker import Speaker
from enums import DivisionVoteNameRule, PersonNameSpellingKind
from exceptions import HansardDataFileError
from schemas.person_decision import PersonDecisionMember
from schemas.person_name_spelling import PersonNameSpellingEntry
from services.attendance import (
    build_inverted_name_to_canonical,
    build_speaker_lookups,
)
from services.speaker_link import (
    VoteSpeakerMatch,
    resolve_attendance_rows,
    resolve_speech_rows,
    resolve_vote_speaker,
)
from utils.data_files import get_person_name_spellings
from utils.speaker_resolution import resolve_canonical_name

_MEMBER_NAME = "Tan Wei Meng"
_OTHER_SPELLING = "Tan Way Meng"
_SITTING_DATE = datetime(1990, 1, 18)


def _build_speaker(
    speaker_id: int, name: str, parliament_number: int, person_id: Optional[int]
) -> Speaker:
    return Speaker(
        id=speaker_id,
        name=name,
        party="",
        parliament_number=parliament_number,
        is_legislative_assembly=False,
        person_id=person_id,
    )


_SPEAKERS = [
    _build_speaker(1, _MEMBER_NAME, 7, 100),
    _build_speaker(2, _MEMBER_NAME, 8, 100),
    _build_speaker(3, "Lim Ah Seng", 7, 200),
]


def _build_spelling(
    spelling: str = _OTHER_SPELLING,
    kind: PersonNameSpellingKind = PersonNameSpellingKind.OTHER_SPELLING,
    member_name: str = _MEMBER_NAME,
) -> PersonNameSpellingEntry:
    return PersonNameSpellingEntry(
        member=PersonDecisionMember(name=member_name, parliament_number=7),
        spelling=spelling,
        kind=kind,
        note="[a source](https://example.org/source)",
    )


def _get_name_to_speaker_id(speakers: list[Speaker]) -> dict[tuple[str, int], int]:
    return {
        (speaker.name, speaker.parliament_number): speaker.id
        for speaker in speakers
        if speaker.id is not None
    }


def _resolve_vote(
    name: str,
    parliament_number: int,
    speakers: list[Speaker],
    spellings: list[PersonNameSpellingEntry],
) -> Optional[VoteSpeakerMatch]:
    return resolve_vote_speaker(
        name,
        parliament_number,
        build_speaker_lookups(speakers, spellings),
        build_inverted_name_to_canonical(speakers, spellings),
        _get_name_to_speaker_id(speakers),
        {
            speaker.id: speaker.person_id
            for speaker in speakers
            if speaker.id is not None
        },
    )


@pytest.mark.parametrize(
    "kind",
    [
        PersonNameSpellingKind.CANONICAL,
        PersonNameSpellingKind.OTHER_SPELLING,
        PersonNameSpellingKind.TRANSLITERATION,
    ],
)
@pytest.mark.parametrize(("parliament_number", "speaker_id"), [(7, 1), (8, 2)])
def test_a_listed_spelling_links_speech_and_attendance_in_every_parliament_of_the_person(
    kind: PersonNameSpellingKind, parliament_number: int, speaker_id: int
) -> None:
    lookups = build_speaker_lookups(_SPEAKERS, [_build_spelling(kind=kind)])
    name_to_speaker_id = _get_name_to_speaker_id(_SPEAKERS)

    assert resolve_canonical_name(_OTHER_SPELLING, parliament_number, lookups) == (
        _MEMBER_NAME
    )
    assert resolve_speech_rows(
        [
            SpeechSpeakerRow(
                1, f"Mr {_OTHER_SPELLING}", parliament_number, _SITTING_DATE
            )
        ],
        lookups,
        name_to_speaker_id,
    ).id_to_speaker_id == {1: speaker_id}
    assert resolve_attendance_rows(
        [AttendanceSpeakerRow(1, _OTHER_SPELLING, parliament_number, None)],
        lookups,
        name_to_speaker_id,
    ).id_to_speaker_id == {1: speaker_id}


@pytest.mark.parametrize(
    ("printed_name", "member_name", "member_parliament_number", "parliament_number"),
    [
        ("Lai Tha Chai", "Lai Tai Chai", 3, 6),
        ("Ya'acob Bin Mohamed", "Yaacob Bin Mohamed", 1, 4),
        ("Rahamat Bin Kenap", "Rahmat Bin Kenap", 1, 1),
        ("Ahmad Khalis Bin Abdul Ghani", "Ahmad Khalis bin Abdul Gahni", 10, 10),
        ("Seet Ai Mee", "Seet Ai Mei, Dr", 7, 7),
    ],
)
def test_the_spellings_file_alone_links_a_name_the_record_prints(
    printed_name: str,
    member_name: str,
    member_parliament_number: int,
    parliament_number: int,
) -> None:
    speakers = [
        _build_speaker(speaker_id, member_name, sat_in_parliament_number, 100)
        for speaker_id, sat_in_parliament_number in enumerate(
            sorted({member_parliament_number, parliament_number}), start=1
        )
    ]

    assert (
        resolve_canonical_name(
            printed_name,
            parliament_number,
            build_speaker_lookups(speakers, get_person_name_spellings()),
        )
        == member_name
    )
    assert (
        resolve_canonical_name(
            printed_name, parliament_number, build_speaker_lookups(speakers, [])
        )
        is None
    )


def test_a_name_that_is_not_a_spelling_is_not_a_form_of_the_member() -> None:
    lookups = build_speaker_lookups(
        _SPEAKERS, [_build_spelling(kind=PersonNameSpellingKind.OTHER_NAME)]
    )

    assert resolve_canonical_name(_OTHER_SPELLING, 7, lookups) is None


@pytest.mark.parametrize(
    ("member_person_id", "person_id", "is_reached"),
    [
        (None, None, True),
        (100, None, True),
        (None, 100, True),
        (100, 100, True),
        (100, 200, False),
    ],
)
def test_a_spelling_reaches_a_row_of_the_same_roster_name_until_person_ids_part_them(
    member_person_id: Optional[int], person_id: Optional[int], is_reached: bool
) -> None:
    speakers = [
        _build_speaker(1, _MEMBER_NAME, 7, member_person_id),
        _build_speaker(2, _MEMBER_NAME, 8, person_id),
        _build_speaker(3, "Lim Ah Seng", 8, None),
    ]
    lookups = build_speaker_lookups(speakers, [_build_spelling()])

    assert resolve_canonical_name(_OTHER_SPELLING, 7, lookups) == _MEMBER_NAME
    assert resolve_canonical_name(_OTHER_SPELLING, 8, lookups) == (
        _MEMBER_NAME if is_reached else None
    )


@pytest.mark.parametrize(
    ("label", "roster_name", "parliament_numbers"),
    [
        ("Encik Mohamad Maidin", "Mohamed Maidin BPM", (8, 9, 10)),
        ("Mr Lai Tha Chai", "Lai Tai Chai", (3, 4, 5, 6)),
    ],
)
def test_the_spellings_file_links_a_rebuilds_labels_before_stage_9(
    label: str, roster_name: str, parliament_numbers: tuple[int, ...]
) -> None:
    speakers = [
        _build_speaker(parliament_number, roster_name, parliament_number, None)
        for parliament_number in parliament_numbers
    ]

    assert resolve_speech_rows(
        [
            SpeechSpeakerRow(parliament_number, label, parliament_number, _SITTING_DATE)
            for parliament_number in parliament_numbers
        ],
        build_speaker_lookups(speakers, get_person_name_spellings()),
        _get_name_to_speaker_id(speakers),
    ).id_to_speaker_id == {
        parliament_number: parliament_number for parliament_number in parliament_numbers
    }


@pytest.mark.parametrize(
    ("printed_name", "spelling", "name_rule"),
    [
        (_OTHER_SPELLING, _OTHER_SPELLING, DivisionVoteNameRule.EXACT),
        ("Meng, Tan Way", _OTHER_SPELLING, DivisionVoteNameRule.INVERTED),
        ("Osman Kasim", "Osman bin Kasim", DivisionVoteNameRule.BIN_FREE),
        ("Way Meng Tan", _OTHER_SPELLING, DivisionVoteNameRule.SAME_WORDS),
    ],
)
def test_a_vote_name_in_a_listed_spelling_keeps_the_rule_of_its_tier(
    printed_name: str, spelling: str, name_rule: DivisionVoteNameRule
) -> None:
    assert _resolve_vote(printed_name, 8, _SPEAKERS, []) is None
    assert _resolve_vote(printed_name, 8, _SPEAKERS, [_build_spelling(spelling)]) == (
        VoteSpeakerMatch(2, name_rule)
    )


@pytest.mark.parametrize(
    "other_names",
    [
        (_OTHER_SPELLING,),
        ("Tan, Way Meng",),
        ("Way Meng Tan",),
        ("Tan Way Meng, Dr", "Meng, Tan Way"),
        ("Tan Way Meng, Peter",),
    ],
)
def test_a_spelling_that_reads_as_another_member_raises(
    other_names: tuple[str, ...],
) -> None:
    speakers = [
        *_SPEAKERS,
        *(
            _build_speaker(speaker_id, name, 8, speaker_id)
            for speaker_id, name in enumerate(other_names, start=10)
        ),
    ]

    with pytest.raises(HansardDataFileError, match="'Tan Way Meng' to 'Tan Wei Meng'"):
        build_speaker_lookups(speakers, [_build_spelling()])
    with pytest.raises(HansardDataFileError, match="'Tan Way Meng' to 'Tan Wei Meng'"):
        build_inverted_name_to_canonical(speakers, [_build_spelling()])


def test_one_spelling_listed_for_two_members_raises() -> None:
    with pytest.raises(HansardDataFileError, match="reads as"):
        build_speaker_lookups(
            _SPEAKERS,
            [_build_spelling(), _build_spelling(member_name="Lim Ah Seng")],
        )


def test_a_spelling_of_a_member_with_no_row_adds_nothing() -> None:
    lookups = build_speaker_lookups(
        _SPEAKERS, [_build_spelling(member_name="Koo Yong")]
    )

    assert lookups == build_speaker_lookups(_SPEAKERS, [])
