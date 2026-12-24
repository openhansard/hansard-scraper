from datetime import date
from typing import Optional

import pytest

from database.speaker import Speaker
from enums import LeaveSpeakerLinkSource
from services.attendance import (
    build_inverted_name_to_canonical,
    build_speaker_lookups,
)
from services.leave_period import (
    LeaveEntrySpeakerLink,
    LeaveNameLookups,
    LeaveSittingEntry,
    build_leave_name_lookups,
    get_name_to_speaker_link,
)

_PARLIAMENT_NUMBER = 6
_SITTING_DATE = date(1986, 8, 25)
_LAST_SITTING_DATE = date(2012, 8, 13)
_FIRST_LATER_DATE = date(2012, 8, 14)
_TEONG_SPEAKER_ID = 1
_TAN_SPEAKER_ID = 2
_SPEAKER_ID_TO_NAME = {
    _TEONG_SPEAKER_ID: "Teong Eng Siong",
    _TAN_SPEAKER_ID: "Tan Soo Khoon",
}
_MISSPELT_NAME = "Mr Teong Eng Siang"
_TWIN_SPEAKER_ID = 3
_NEAR_MISS_LINK = LeaveEntrySpeakerLink(
    _TEONG_SPEAKER_ID, LeaveSpeakerLinkSource.NEAR_MISS
)


def _build_leave_name_lookups(
    speaker_id_to_name: dict[int, str], parliament_number: int
) -> LeaveNameLookups:
    speakers = [
        Speaker(
            id=speaker_id,
            name=name,
            party="",
            is_legislative_assembly=False,
            parliament_number=parliament_number,
            person_id=speaker_id,
        )
        for speaker_id, name in speaker_id_to_name.items()
    ]
    return build_leave_name_lookups(
        speakers,
        build_speaker_lookups(speakers, []),
        build_inverted_name_to_canonical(speakers, []),
        [],
    )


def _get_name_to_link(
    names: set[str],
    sitting_entries: Optional[list[LeaveSittingEntry]] = None,
    sitting_date: date = _SITTING_DATE,
    parliament_number: Optional[int] = _PARLIAMENT_NUMBER,
    parliament_attendee_speaker_ids: frozenset[int] = frozenset(_SPEAKER_ID_TO_NAME),
) -> dict[str, Optional[LeaveEntrySpeakerLink]]:
    return get_name_to_speaker_link(
        names,
        parliament_number,
        sitting_date,
        _build_leave_name_lookups(_SPEAKER_ID_TO_NAME, _PARLIAMENT_NUMBER),
        {},
        sitting_entries or [],
        parliament_attendee_speaker_ids,
    )


def test_a_misspelt_name_links_and_a_name_the_exact_steps_link_keeps_its_source() -> (
    None
):
    assert _get_name_to_link({_MISSPELT_NAME, "Mr Tan Soo Khoon"}) == {
        _MISSPELT_NAME: _NEAR_MISS_LINK,
        "Mr Tan Soo Khoon": LeaveEntrySpeakerLink(
            _TAN_SPEAKER_ID, LeaveSpeakerLinkSource.ROSTER_NAME
        ),
    }


def test_another_unlinked_leave_name_close_to_it_refuses_both() -> None:
    other_name = "Mr Teong Eng Seang"

    assert _get_name_to_link({_MISSPELT_NAME, other_name}) == {
        _MISSPELT_NAME: None,
        other_name: None,
    }


def test_another_unlinked_leave_name_far_from_it_refuses_nothing() -> None:
    other_name = "Mr Wong Kwei Cheong"

    assert _get_name_to_link({_MISSPELT_NAME, other_name}) == {
        _MISSPELT_NAME: _NEAR_MISS_LINK,
        other_name: None,
    }


def test_an_unlinked_attendance_entry_with_the_same_print_refuses_the_link() -> None:
    assert _get_name_to_link(
        {_MISSPELT_NAME}, [LeaveSittingEntry(_MISSPELT_NAME, None)]
    ) == {_MISSPELT_NAME: None}


def test_only_a_member_on_the_attendance_list_is_a_candidate() -> None:
    listed_entry = LeaveSittingEntry("Mr Teong Eng Siong", _TEONG_SPEAKER_ID)
    other_entry = LeaveSittingEntry("Mr Tan Soo Khoon", _TAN_SPEAKER_ID)

    assert _get_name_to_link({_MISSPELT_NAME}, [listed_entry, other_entry]) == {
        _MISSPELT_NAME: _NEAR_MISS_LINK
    }
    assert _get_name_to_link({_MISSPELT_NAME}, [other_entry]) == {_MISSPELT_NAME: None}


@pytest.mark.parametrize(
    ("parliament_attendee_speaker_ids", "speaker_link"),
    [
        (frozenset({_TEONG_SPEAKER_ID}), _NEAR_MISS_LINK),
        (frozenset({_TEONG_SPEAKER_ID, _TWIN_SPEAKER_ID}), None),
    ],
)
def test_a_member_only_another_list_of_the_parliament_holds_refuses_the_link(
    parliament_attendee_speaker_ids: frozenset[int],
    speaker_link: Optional[LeaveEntrySpeakerLink],
) -> None:
    assert get_name_to_speaker_link(
        {_MISSPELT_NAME},
        _PARLIAMENT_NUMBER,
        _SITTING_DATE,
        _build_leave_name_lookups(
            _SPEAKER_ID_TO_NAME | {_TWIN_SPEAKER_ID: "Teong Eng Siing"},
            _PARLIAMENT_NUMBER,
        ),
        {},
        [LeaveSittingEntry("Mr Teong Eng Siong", _TEONG_SPEAKER_ID)],
        parliament_attendee_speaker_ids,
    ) == {_MISSPELT_NAME: speaker_link}


def test_the_last_sitting_of_the_older_system_is_the_last_the_rule_reads() -> None:
    assert _get_name_to_link({_MISSPELT_NAME}, sitting_date=_LAST_SITTING_DATE) == {
        _MISSPELT_NAME: _NEAR_MISS_LINK
    }
    assert _get_name_to_link({_MISSPELT_NAME}, sitting_date=_FIRST_LATER_DATE) == {
        _MISSPELT_NAME: None
    }


def test_a_sitting_with_no_parliament_links_nothing() -> None:
    assert _get_name_to_link({_MISSPELT_NAME}, parliament_number=None) == {
        _MISSPELT_NAME: None
    }


@pytest.mark.parametrize(
    ("printed_name", "speaker_name", "parliament_number", "sitting_date"),
    [
        ("Encik A. Rahirn Ishak", "A. Rahim Ishak", 3, date(1974, 8, 28)),
        ("Dr Wan Woon Bee", "Wan Soon Bee", 6, date(1986, 2, 24)),
        ("Mr Tan Soon Khoon", "Tan Soo Khoon", 8, date(1996, 7, 12)),
    ],
)
def test_a_misprint_the_record_holds_links(
    printed_name: str, speaker_name: str, parliament_number: int, sitting_date: date
) -> None:
    assert get_name_to_speaker_link(
        {printed_name},
        parliament_number,
        sitting_date,
        _build_leave_name_lookups(
            {_TEONG_SPEAKER_ID: "Teong Eng Siong", _TAN_SPEAKER_ID: speaker_name},
            parliament_number,
        ),
        {},
        [],
        frozenset(),
    ) == {
        printed_name: LeaveEntrySpeakerLink(
            _TAN_SPEAKER_ID, LeaveSpeakerLinkSource.NEAR_MISS
        )
    }
