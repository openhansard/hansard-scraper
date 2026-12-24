import json
from typing import Optional

import pytest

from crud.attendance import AttendanceSpeakerRow
from crud.sitting import SittingAttendanceTextRow
from database.sitting import Sitting
from database.speaker import Speaker
from schemas.constituency_names import ConstituencyNames
from services.attendance import (
    build_constituency_lookups,
    build_sitting_attendances_from_list,
    build_sitting_attendances_from_markdown,
    build_speaker_lookups,
    get_name_to_speaker_name,
    get_sitting_attendance_offices,
    get_sitting_entry_lines,
    get_sitting_entry_names,
)
from services.speaker_link import resolve_attendance_rows

_PARLIAMENT_NUMBER = 6
_SITTING_DATE = "25-8-1986"
_CONSTITUENCY_LOOKUPS = build_constituency_lookups(ConstituencyNames(names=[], rows=[]))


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


def _get_stored_names(
    names: list[str],
    speakers: list[Speaker],
    parliament_number: Optional[int] = _PARLIAMENT_NUMBER,
    sitting_date: str = _SITTING_DATE,
) -> list[str]:
    name_to_speaker_name = get_name_to_speaker_name(
        names, parliament_number, sitting_date, build_speaker_lookups(speakers, [])
    )
    return [name_to_speaker_name[name] for name in names]


def _get_linked_speaker_ids(
    names: list[str],
    speakers: list[Speaker],
    parliament_number: int = _PARLIAMENT_NUMBER,
) -> list[Optional[int]]:
    lookups = build_speaker_lookups(speakers, [])
    id_to_speaker_id = resolve_attendance_rows(
        [
            AttendanceSpeakerRow(index, speaker_name, parliament_number, None)
            for index, speaker_name in enumerate(
                _get_stored_names(names, speakers, parliament_number)
            )
        ],
        lookups,
        lookups.name_parliament_number_to_speaker_id,
    ).id_to_speaker_id
    return [id_to_speaker_id.get(index) for index in range(len(names))]


_TEONG = _build_speaker(1, "Teong Eng Siong")
_TAN = _build_speaker(2, "Tan Soo Khoon")


def test_a_misspelt_entry_takes_the_roster_name_and_stage_8_links_it() -> None:
    names = ["Teong Eng Siang", "Tan Soo Khoon"]

    assert _get_stored_names(names, [_TEONG, _TAN]) == [_TEONG.name, _TAN.name]
    assert _get_linked_speaker_ids(names, [_TEONG, _TAN]) == [_TEONG.id, _TAN.id]


_MISPRINT_CASES = (
    ("Tay Bon Too", "Tay Boon Too", 1, "13-3-1967"),
    ("Wong Lm Ken", "Wong Lin Ken", 2, "10-5-1968"),
    ("Tan Soc Khoon", "Tan Soo Khoon", 4, "24-2-1977"),
    ("Tan Cheng Sen", "Tan Cheng San", 4, "12-1-1979"),
    ("Sha'ari bib Tadin", "Sha'ari Bin Tadin", 4, "30-3-1979"),
    ("Too Chong Tee", "Teo Chong Tee", 4, "21-3-1980"),
)


@pytest.mark.parametrize(
    ("printed_name", "name", "parliament_number", "sitting_date"), _MISPRINT_CASES
)
def test_a_misprint_the_record_holds_takes_the_roster_name(
    printed_name: str, name: str, parliament_number: int, sitting_date: str
) -> None:
    speakers = [
        _build_speaker(index, roster_name, roster_parliament_number)
        for index, (_, roster_name, roster_parliament_number, _) in enumerate(
            _MISPRINT_CASES, start=1
        )
    ]

    assert _get_stored_names(
        [printed_name], speakers, parliament_number, sitting_date
    ) == [name]


def test_a_member_another_entry_links_to_is_never_offered() -> None:
    names = ["Teong Eng Siang", "Teong Eng Siong"]

    assert _get_stored_names(names, [_TEONG, _TAN]) == names
    assert _get_linked_speaker_ids(names, [_TEONG, _TAN]) == [None, _TEONG.id]


def test_two_entries_that_take_one_member_both_stay_unlinked() -> None:
    names = ["Teong Eng Siang", "Teong Emg Sioong"]

    for name in names:
        assert _get_stored_names([name], [_TEONG]) == [_TEONG.name]
    assert _get_stored_names(names, [_TEONG]) == names
    assert _get_linked_speaker_ids(names, [_TEONG]) == [None, None]


def test_an_unlinked_entry_close_to_the_name_refuses_it() -> None:
    names = ["Teong Eng Siang", "Teong Eng Siangan"]
    far_names = ["Teong Eng Siang", "Wong Kwei Cheong"]

    assert _get_stored_names(names, [_TEONG]) == names
    assert _get_stored_names(far_names, [_TEONG]) == [_TEONG.name, far_names[1]]


def test_one_print_listed_twice_is_one_name() -> None:
    assert _get_stored_names(["Teong Eng Siang"] * 2, [_TEONG]) == [_TEONG.name] * 2


@pytest.mark.parametrize(
    ("sitting_date", "is_linked"),
    [("13-8-2012", True), ("14-8-2012", False), ("10-9-2012", False)],
)
def test_the_rule_stops_at_the_older_systems_last_sitting(
    sitting_date: str, is_linked: bool
) -> None:
    assert _get_stored_names(
        ["Teong Eng Siang"], [_TEONG], sitting_date=sitting_date
    ) == [_TEONG.name if is_linked else "Teong Eng Siang"]


def test_a_sitting_with_no_parliament_keeps_the_print() -> None:
    assert _get_stored_names(["Teong Eng Siang"], [_TEONG], None) == ["Teong Eng Siang"]


def test_an_assembly_entry_a_later_roster_holds_counts_as_linked() -> None:
    speaker = _build_speaker(1, "Teong Eng Siong", parliament_number=1)
    listed_names = ["Eng Siong Teong", "Teong Eng Siang"]

    assert _get_stored_names(listed_names, [speaker], 0) == listed_names
    assert _get_linked_speaker_ids(listed_names, [speaker], 0) == [speaker.id, None]
    assert _get_stored_names(["Teong Eng Siang"], [speaker], 0) == [speaker.name]
    assert _get_linked_speaker_ids(["Teong Eng Siang"], [speaker], 0) == [speaker.id]


_MARKDOWN = (
    "**PRESENT:**\n\n"
    "Mr Teong Eng Siang (Kreta Ayer), Minister for Health.\n\n"
    "Mr Tan Soo Khoon (Alexandra).\n\n"
    "**ABSENT:**\n\n"
    "Mr Wong Kwei Cheong (Cairnhill)."
)


def test_every_reader_of_a_list_gives_an_entry_the_same_member() -> None:
    lookups = build_speaker_lookups([_TEONG, _TAN], [])
    sitting = Sitting(
        id=1,
        sitting_date=_SITTING_DATE,
        parlement_no=_PARLIAMENT_NUMBER,
        markdown_content=_MARKDOWN,
        attendance_list=json.dumps(
            [
                {"mpName": "Mr Teong Eng Siang (Kreta Ayer)", "attendance": True},
                {"mpName": "Mr Tan Soo Khoon (Alexandra)", "attendance": True},
                {"mpName": "Mr Wong Kwei Cheong (Cairnhill)", "attendance": False},
            ]
        ),
    )
    text_row = SittingAttendanceTextRow(
        1, _SITTING_DATE, _PARLIAMENT_NUMBER, None, _MARKDOWN, None
    )
    speaker_names = [_TEONG.name, _TAN.name, "Wong Kwei Cheong"]

    for build_sitting_attendances in (
        build_sitting_attendances_from_markdown,
        build_sitting_attendances_from_list,
    ):
        attendances = build_sitting_attendances(sitting, lookups, _CONSTITUENCY_LOOKUPS)
        assert [attendance.speaker_name for attendance in attendances] == speaker_names
        assert [attendance.is_present for attendance in attendances] == [
            True,
            True,
            False,
        ]
    entry_names = get_sitting_entry_names(text_row, lookups)
    assert [entry_name.speaker_name for entry_name in entry_names] == speaker_names
    assert entry_names[0].printed_name == "Teong Eng Siang"
    assert [
        entry_line.speaker_name
        for entry_line in get_sitting_entry_lines(text_row, lookups)
    ] == speaker_names
    assert [
        sitting_attendance_office.speaker_name
        for sitting_attendance_office in get_sitting_attendance_offices(
            text_row, lookups
        )
    ] == [_TEONG.name]


def test_an_entry_with_no_office_still_counts_for_the_offices_of_the_list() -> None:
    text_row = SittingAttendanceTextRow(
        1,
        _SITTING_DATE,
        _PARLIAMENT_NUMBER,
        None,
        f"{_MARKDOWN}\n\nMr Teong Eng Siong (Bukit Merah).",
        None,
    )

    assert [
        sitting_attendance_office.speaker_name
        for sitting_attendance_office in get_sitting_attendance_offices(
            text_row, build_speaker_lookups([_TEONG, _TAN], [])
        )
    ] == ["Teong Eng Siang"]


# NOTE: every pair on the roster the rule would confuse if it lacked one of them, less the Jumabhoys below.
_NEAR_TWINS = (
    (0, "William Tan", "William Tan", "Williams, A.A.", "Williams, A.A."),
    (0, "Ong Piah Teng", "Ong Piah Teng", "Ong Lian Teng", "Ong Lian Teng"),
    (0, "Govindaswamy, P.", "P. Govindaswamy", "Govindasamy, N.", "N. Govindasamy"),
    (2, "Govindaswamy, P.", "P. Govindaswamy", "Govindasamy, N.", "N. Govindasamy"),
    (3, "Govindaswamy, P.", "P. Govindaswamy", "Govindasamy, N.", "N. Govindasamy"),
    (4, "Govindaswamy, P.", "P. Govindaswamy", "Govindasamy, N.", "N. Govindasamy"),
    (6, "Chiam See Tong", "Chiam See Tong", "Tang See Chim", "Tang See Chim"),
)
_NEAR_TWIN_CASES = tuple(
    (parliament_number, *case)
    for parliament_number, first_name, first_print, second_name, second_print in _NEAR_TWINS
    for case in (
        (first_name, first_print, second_name, second_print),
        (second_name, second_print, first_name, first_print),
    )
)


@pytest.mark.parametrize(
    ("parliament_number", "name", "printed_name", "twin_name", "twin_printed_name"),
    _NEAR_TWIN_CASES,
)
def test_near_twins_on_one_list_never_take_each_others_entry(
    parliament_number: int,
    name: str,
    printed_name: str,
    twin_name: str,
    twin_printed_name: str,
) -> None:
    speaker = _build_speaker(1, name, parliament_number)
    twin = _build_speaker(2, twin_name, parliament_number)
    printed_names = [printed_name, twin_printed_name]

    assert _get_linked_speaker_ids(
        printed_names, [speaker, twin], parliament_number
    ) == [speaker.id, twin.id]
    assert _get_linked_speaker_ids(printed_names, [twin], parliament_number) == [
        None,
        twin.id,
    ]
    # NOTE: the limit of the refusal, and the proof that the line above depends on it.
    assert _get_linked_speaker_ids([printed_name], [twin], parliament_number) == [
        twin.id
    ]


def test_the_jumabhoys_on_one_list_link_each_to_himself() -> None:
    first_member = _build_speaker(1, "Jumabhoy, J.M.", parliament_number=0)
    second_member = _build_speaker(2, "Jumabhoy, R.", parliament_number=0)
    printed_names = ["J.M. Jumabhoy", "R. Jumabhoy"]

    assert _get_linked_speaker_ids(printed_names, [first_member, second_member], 0) == [
        first_member.id,
        second_member.id,
    ]
    assert _get_linked_speaker_ids(printed_names, [second_member], 0) == [
        None,
        second_member.id,
    ]
    # NOTE: the word-subset lookup drops a lone initial, so an exact tier gives this entry away before the rule reads it.
    assert _get_linked_speaker_ids(printed_names, [first_member], 0) == [
        first_member.id,
        first_member.id,
    ]


@pytest.mark.parametrize(
    ("printed_names", "speaker_ids"),
    [
        (["Chiam See Tang"], [None]),
        (["Chiam See Tang", "Tang See Chim"], [1, 2]),
        (["Chiam See Tang", "Tamg See Chim"], [None, 2]),
    ],
)
def test_a_misspelt_twin_links_only_when_the_exact_tiers_link_the_other(
    printed_names: list[str], speaker_ids: list[Optional[int]]
) -> None:
    speakers = [_build_speaker(1, "Chiam See Tong"), _build_speaker(2, "Tang See Chim")]

    assert _get_linked_speaker_ids(printed_names, speakers) == speaker_ids
