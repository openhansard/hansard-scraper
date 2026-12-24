from datetime import date
from typing import Optional

import pytest

from database.speaker import Speaker
from services.attendance import build_speaker_lookups
from utils.near_miss_name import (
    SittingAttendees,
    get_near_miss_speaker_id,
    get_near_miss_vote_speaker_id,
    get_slip_count,
)

_PARLIAMENT_NUMBER = 6
_SITTING_DATE = date(1986, 8, 25)
_LAST_SITTING_DATE = date(2012, 8, 13)
_FIRST_LATER_DATE = date(2012, 8, 14)


def _build_speaker(
    speaker_id: int,
    name: str,
    parliament_number: int = _PARLIAMENT_NUMBER,
    person_id: Optional[int] = None,
) -> Speaker:
    return Speaker(
        id=speaker_id,
        name=name,
        party="",
        parliament_number=parliament_number,
        is_legislative_assembly=False,
        person_id=person_id if person_id is not None else speaker_id,
    )


def _get_speaker_id(
    name: str,
    speakers: list[Speaker],
    *,
    parliament_number: int = _PARLIAMENT_NUMBER,
    sitting_date: date = _SITTING_DATE,
    attendee_speaker_ids: frozenset[int] = frozenset(),
    unlinked_names: tuple[str, ...] = (),
    linked_speaker_ids: frozenset[int] = frozenset(),
    parliament_attendee_speaker_ids: frozenset[int] = frozenset(),
) -> Optional[int]:
    return get_near_miss_speaker_id(
        name,
        parliament_number,
        build_speaker_lookups(speakers, []).near_miss_roster,
        SittingAttendees(
            sitting_date,
            attendee_speaker_ids,
            unlinked_names,
            attendee_speaker_ids | parliament_attendee_speaker_ids,
        ),
        linked_speaker_ids,
    )


@pytest.mark.parametrize(
    ("first", "second", "slip_count"),
    [
        ("limchoon", "limchoon", 0),
        ("limchoon", "limchoan", 1),
        ("limchoon", "limchooon", 1),
        ("limchoon", "limchon", 1),
        ("limchoon", "limhcoon", 1),
        ("limchoon", "ilmchoan", 2),
        ("limchoon", "tanchoon", 3),
        ("limchoon", "tangchoon", 4),
        ("limchoon", "ongbeng", 4),
        ("limchoon", "limchoonmong", 4),
    ],
)
def test_slip_count_reads_each_slip_and_stops_past_three(
    first: str, second: str, slip_count: int
) -> None:
    assert get_slip_count(first, second) == slip_count
    assert get_slip_count(second, first) == slip_count


@pytest.mark.parametrize(
    ("printed_name", "roster_name", "is_linked"),
    [
        ("Tan Hoa", "Tan Hoe", False),
        ("Tan Hack", "Tan Hock", True),
        ("Ong Tak La", "Ong Tek Li", False),
        ("Ong Tak Lii", "Ong Tek Li", False),
        ("Ong Tak Lea", "Ong Tek Lee", True),
        ("Ong Tak Laa", "Ong Tek Lee", False),
    ],
)
def test_a_slip_needs_enough_letters(
    printed_name: str, roster_name: str, is_linked: bool
) -> None:
    speaker = _build_speaker(1, roster_name)

    assert _get_speaker_id(printed_name, [speaker]) == (
        speaker.id if is_linked else None
    )


def test_a_second_member_less_than_two_slips_further_refuses() -> None:
    near = _build_speaker(1, "Lim Choon Mong")

    assert _get_speaker_id("Lim Choon Mang", [near]) == near.id
    assert (
        _get_speaker_id("Lim Choon Mang", [near, _build_speaker(2, "Lim Chong Mang")])
        is None
    )
    assert (
        _get_speaker_id("Lim Choon Mang", [near, _build_speaker(2, "Lim Kheen Mang")])
        == near.id
    )


def test_a_name_with_the_same_letters_links_only_when_one_member_has_them() -> None:
    member = _build_speaker(1, "Lee Khoon Choy")

    assert _get_speaker_id("Leekhoon-Choy", [member]) == member.id
    assert (
        _get_speaker_id("Leekhoon-Choy", [member, _build_speaker(2, "Lee Khoon Choi")])
        == member.id
    )
    assert (
        _get_speaker_id("Leekhoon-Choy", [member, _build_speaker(2, "Lee Khoonchoy")])
        is None
    )


def test_one_person_in_two_parliaments_is_one_candidate() -> None:
    assembly_speaker = _build_speaker(1, "Lim Choon Mong", 0, person_id=9)
    speaker = _build_speaker(2, "Lim Choon Mong", 1, person_id=9)
    speakers = [speaker, assembly_speaker]

    assert (
        _get_speaker_id("Lim Choon Mang", speakers, parliament_number=0)
        == assembly_speaker.id
    )
    assert (
        _get_speaker_id("Lim Choon Mang", speakers, parliament_number=1) == speaker.id
    )


@pytest.mark.parametrize(
    ("roster_parliament_number", "speaker_id"), [(3, 1), (4, None)]
)
def test_an_assembly_name_is_read_against_parliaments_0_to_3(
    roster_parliament_number: int, speaker_id: Optional[int]
) -> None:
    speakers = [_build_speaker(1, "Lim Choon Mong", roster_parliament_number)]

    assert _get_speaker_id("Lim Choon Mang", speakers, parliament_number=0) == (
        speaker_id
    )


def test_an_assembly_twin_in_a_later_parliament_refuses() -> None:
    speakers = [
        _build_speaker(1, "Lim Choon Mong", parliament_number=0),
        _build_speaker(2, "Lim Choon Meng", parliament_number=2),
    ]

    assert _get_speaker_id("Lim Choon Mang", speakers, parliament_number=0) is None


def test_the_sitting_list_narrows_the_members_and_no_list_reads_the_roster() -> None:
    speakers = [
        _build_speaker(1, "Lim Choon Mong"),
        _build_speaker(2, "Lim Choon Meng"),
        _build_speaker(3, "Tan Soo Khoon"),
    ]

    assert _get_speaker_id("Lim Choon Mang", speakers) is None
    assert (
        _get_speaker_id(
            "Lim Choon Mang", speakers, attendee_speaker_ids=frozenset({1, 3})
        )
        == 1
    )
    assert (
        _get_speaker_id("Lim Choon Mang", speakers, attendee_speaker_ids=frozenset({3}))
        is None
    )


def test_an_unlinked_list_entry_near_the_name_refuses() -> None:
    speakers = [_build_speaker(1, "Lim Choon Mong")]

    for unlinked_name, speaker_id in (
        ("Mr Lim Choon Mang", None),
        ("Lim Choan Meng", None),
        ("Tan Soo Khoon", 1),
    ):
        assert (
            _get_speaker_id("Lim Choon Mang", speakers, unlinked_names=(unlinked_name,))
            == speaker_id
        )


@pytest.mark.parametrize(
    ("printed_name", "listed_name", "is_linked"),
    [
        ("Tang See Chimm", "Chiam See Tong", False),
        ("Tang See Chimm", "Tang See Chim", True),
        ("Cham See Tong", "Tang See Chim", False),
        ("Cham See Tong", "Chiam See Tong", True),
        ("Chim See Tong", "Chiam See Tong", False),
        ("Chim See Tong", "Tang See Chim", False),
    ],
)
def test_a_member_the_sitting_list_lacks_refuses_when_as_near_as_the_one_listed(
    printed_name: str, listed_name: str, is_linked: bool
) -> None:
    speakers = [
        _build_speaker(1, "Chiam See Tong"),
        _build_speaker(2, "Tang See Chim"),
    ]
    listed_speaker = next(
        speaker for speaker in speakers if speaker.name == listed_name
    )
    assert listed_speaker.id is not None

    assert (
        _get_speaker_id(
            printed_name,
            speakers,
            attendee_speaker_ids=frozenset({listed_speaker.id}),
        )
        == listed_speaker.id
    )
    assert _get_speaker_id(
        printed_name,
        speakers,
        attendee_speaker_ids=frozenset({listed_speaker.id}),
        parliament_attendee_speaker_ids=frozenset({1, 2}),
    ) == (listed_speaker.id if is_linked else None)


def test_a_member_on_no_list_of_the_parliament_refuses_nothing() -> None:
    speakers = [
        _build_speaker(1, "Govindaswamy, P.", parliament_number=1),
        _build_speaker(2, "Govindasamy, N.", parliament_number=2),
    ]

    for parliament_attendee_speaker_ids, speaker_id in (
        (frozenset({1}), 1),
        (frozenset({1, 2}), None),
    ):
        assert (
            _get_speaker_id(
                "Govindasamy, P",
                speakers,
                parliament_number=0,
                sitting_date=date(1963, 12, 18),
                attendee_speaker_ids=frozenset({1}),
                parliament_attendee_speaker_ids=parliament_attendee_speaker_ids,
            )
            == speaker_id
        )


def test_a_sitting_with_no_list_reads_no_other_list_of_the_parliament() -> None:
    speakers = [
        _build_speaker(1, "Lim Choon Mong"),
        _build_speaker(2, "Tan Soo Khoon"),
    ]

    assert (
        _get_speaker_id(
            "Lim Choon Mang",
            speakers,
            parliament_attendee_speaker_ids=frozenset({1, 2}),
        )
        == 1
    )


def test_a_person_listed_under_another_parliaments_row_is_not_missing() -> None:
    speakers = [
        _build_speaker(1, "Lim Choon Mong", parliament_number=0, person_id=9),
        _build_speaker(2, "Lim Choon Mong", parliament_number=1, person_id=9),
    ]

    assert (
        _get_speaker_id(
            "Lim Choon Mang",
            speakers,
            parliament_number=0,
            attendee_speaker_ids=frozenset({2}),
            parliament_attendee_speaker_ids=frozenset({1, 2}),
        )
        == 1
    )


def test_the_rule_stops_at_the_older_systems_last_sitting() -> None:
    speakers = [_build_speaker(1, "Lim Choon Mong")]

    assert (
        _get_speaker_id("Lim Choon Mang", speakers, sitting_date=_LAST_SITTING_DATE)
        == 1
    )
    assert (
        _get_speaker_id("Lim Choon Mang", speakers, sitting_date=_FIRST_LATER_DATE)
        is None
    )


def test_a_member_linked_in_the_same_list_clears_the_nearer_twin() -> None:
    twin = _build_speaker(1, "Lee Choon Eng")
    member = _build_speaker(2, "Lim Choon Mong")
    speakers = [twin, member]
    attendee_speaker_ids = frozenset({1, 2})

    assert (
        _get_speaker_id(
            "Lee Choon Mong", speakers, attendee_speaker_ids=attendee_speaker_ids
        )
        is None
    )
    assert (
        _get_speaker_id(
            "Lee Choon Mong",
            speakers,
            attendee_speaker_ids=attendee_speaker_ids,
            linked_speaker_ids=frozenset({1}),
        )
        == member.id
    )
    for linked_speaker_ids, speaker_id in (
        (frozenset(), None),
        (frozenset({1}), member.id),
    ):
        assert (
            _get_speaker_id(
                "Lee Choon Mong",
                speakers,
                attendee_speaker_ids=frozenset({2}),
                linked_speaker_ids=linked_speaker_ids,
                parliament_attendee_speaker_ids=attendee_speaker_ids,
            )
            == speaker_id
        )


@pytest.mark.parametrize(
    ("printed_name", "roster_name"),
    [
        ("Mr Lim, Choon Mang", "Lim Choon Mong"),
        ("Barkar, E.W.", "Barker, E.W."),
        ("Baharaddin Bin Mohd. Ariff", "Baharuddin Bin Mohamed Ariff"),
        ("Yaacob Mohamed Salch", "Yaacob Bin Mohammad Saleh"),
        ("Encik Rahmat bin Haji Kenop", "Rahmat Bin Kenap"),
        ("Choon Mang Lim", "Lim, Choon Mong"),
    ],
)
def test_the_name_is_read_in_each_form_the_exact_tiers_use(
    printed_name: str, roster_name: str
) -> None:
    speakers = [_build_speaker(1, roster_name)]

    assert _get_speaker_id(printed_name, speakers) == 1


def test_a_name_with_no_letters_links_no_one() -> None:
    assert _get_speaker_id("...", [_build_speaker(1, "Lim Choon Mong")]) is None


def _get_vote_speaker_id(
    name: str,
    speakers: list[Speaker],
    attendee_speaker_ids: frozenset[int],
    parliament_attendee_speaker_ids: frozenset[int] = frozenset(),
) -> Optional[int]:
    return get_near_miss_vote_speaker_id(
        name,
        _PARLIAMENT_NUMBER,
        build_speaker_lookups(speakers, []).near_miss_roster,
        SittingAttendees(
            _SITTING_DATE,
            attendee_speaker_ids,
            (),
            attendee_speaker_ids | parliament_attendee_speaker_ids,
        ),
        frozenset(),
    )


@pytest.mark.parametrize(
    ("printed_name", "roster_name"),
    [
        ("Kandaswamy, G", "G. Kandasamy"),
        ("Shanmugan, K", "K Shanmugam"),
        ("Joyakumar, S", "S Jayakumar"),
        ("Marhsall, David", "David Marshall"),
        ("Rajab, A. P", "A.P. Rajah"),
        ("Maminen, John", "John Mammen"),
    ],
)
def test_only_a_vote_name_is_turned_from_surname_first(
    printed_name: str, roster_name: str
) -> None:
    speakers = [_build_speaker(1, roster_name)]

    assert _get_vote_speaker_id(printed_name, speakers, frozenset({1})) == 1
    assert _get_speaker_id(printed_name, speakers) is None


@pytest.mark.parametrize(
    ("printed_name", "roster_name"),
    [
        ("Marhsall David", "David Marshall"),
        ("Kian Lam, Arthor", "Arthur Kian Lam"),
        ("Zoohri, Wan Husain", "Wan Hussin Zoohri"),
        ("Rajab, A. P, J. P", "A.P. Rajah"),
        ("Rajab, a. p", "A.P. Rajah"),
    ],
)
def test_only_one_surname_before_initials_or_one_given_name_is_turned(
    printed_name: str, roster_name: str
) -> None:
    assert (
        _get_vote_speaker_id(
            printed_name, [_build_speaker(1, roster_name)], frozenset({1})
        )
        is None
    )


def test_a_turned_vote_name_near_two_members_refuses() -> None:
    speakers = [
        _build_speaker(1, "G. Kandasamy"),
        _build_speaker(2, "G. Kandaswami"),
    ]

    assert _get_vote_speaker_id("Kandaswamy, G", speakers, frozenset({1})) == 1
    assert _get_vote_speaker_id("Kandaswamy, G", speakers, frozenset({1, 2})) is None
    assert (
        _get_vote_speaker_id("Kandaswamy, G", speakers, frozenset({1}), frozenset({2}))
        is None
    )


def test_a_member_near_the_printed_order_refuses_a_turned_vote_name() -> None:
    speakers = [
        _build_speaker(1, "David Marshall"),
        _build_speaker(2, "Marshal David"),
    ]

    assert _get_vote_speaker_id("Marhsall, David", speakers, frozenset({1})) == 1
    assert _get_vote_speaker_id("Marhsall, David", speakers, frozenset({1, 2})) is None
