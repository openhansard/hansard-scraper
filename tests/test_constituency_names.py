import json
from dataclasses import dataclass

from crud.attendance import AttendanceLocationRow
from database.sitting import Sitting
from schemas.constituency_names import (
    ConstituencyName,
    ConstituencyNames,
    ConstituencyRowName,
)
from services.attendance import (
    ConstituencyLookups,
    LocationChange,
    build_constituency_lookups,
    build_sitting_attendances_from_list,
    build_sitting_attendances_from_markdown,
    build_speaker_lookups,
    get_constituency_name,
    get_location_changes,
)
from utils.data_files import get_colonial_members, get_constituency_names

_ROW_NAME_COUNT = 53
_ACTING_ROW_NAME_COUNT = 43
_GRC_NAME_COUNT = 17


@dataclass(frozen=True)
class _FileLookups:
    constituency_names: ConstituencyNames
    lookups: ConstituencyLookups


def _build_file_lookups() -> _FileLookups:
    constituency_names = get_constituency_names()
    return _FileLookups(
        constituency_names, build_constituency_lookups(constituency_names)
    )


def _build_test_lookups() -> ConstituencyLookups:
    return build_constituency_lookups(
        ConstituencyNames(
            names=[
                ConstituencyName(printed="Aijunied", constituency="Aljunied"),
                ConstituencyName(
                    printed="Chua Chu Kang",
                    parliament_number=0,
                    constituency="Choa Chu Kang",
                ),
                ConstituencyName(printed="Mac Pherson", constituency="MacPherson"),
            ],
            rows=[
                ConstituencyRowName(
                    sitting_date="13-2-1960",
                    speaker_name="Goh Chew Chua",
                    printed="Mac Pherson",
                    constituency="Tampines",
                    reason="test",
                )
            ],
        )
    )


def test_a_printed_form_with_no_entry_is_kept() -> None:
    assert (
        get_constituency_name(
            "Bukit Timah", 5, "1-1-1980", "Someone", _build_test_lookups()
        )
        == "Bukit Timah"
    )


def test_a_missing_constituency_stays_missing() -> None:
    assert (
        get_constituency_name(None, 5, "1-1-1980", "Someone", _build_test_lookups())
        is None
    )


def test_an_entry_without_a_parliament_applies_to_every_parliament() -> None:
    lookups = _build_test_lookups()

    assert (
        get_constituency_name("Aijunied", 0, "1-1-1960", "Someone", lookups)
        == "Aljunied"
    )
    assert (
        get_constituency_name("Aijunied", 9, "1-1-2000", "Someone", lookups)
        == "Aljunied"
    )
    assert get_constituency_name("Aijunied", None, None, None, lookups) == "Aljunied"


def test_an_entry_with_a_parliament_applies_to_that_parliament_only() -> None:
    lookups = _build_test_lookups()

    assert (
        get_constituency_name("Chua Chu Kang", 0, "1-1-1960", "Someone", lookups)
        == "Choa Chu Kang"
    )
    assert (
        get_constituency_name("Chua Chu Kang", 2, "1-1-1970", "Someone", lookups)
        == "Chua Chu Kang"
    )


def test_a_row_entry_beats_the_general_entry_and_applies_to_one_row() -> None:
    lookups = _build_test_lookups()

    assert (
        get_constituency_name("Mac Pherson", 0, "13-2-1960", "Goh Chew Chua", lookups)
        == "Tampines"
    )
    assert (
        get_constituency_name("Mac Pherson", 0, "13-2-1960", "Someone Else", lookups)
        == "MacPherson"
    )
    assert (
        get_constituency_name("Mac Pherson", 0, "14-2-1960", "Goh Chew Chua", lookups)
        == "MacPherson"
    )


def test_data_file_has_no_duplicate_keys_and_no_entry_that_maps_to_itself() -> None:
    constituency_names = _build_file_lookups().constituency_names

    name_keys = [
        (name.printed, name.parliament_number) for name in constituency_names.names
    ]
    row_keys = [
        (row_name.sitting_date, row_name.speaker_name, row_name.printed)
        for row_name in constituency_names.rows
    ]
    assert len(name_keys) == len(set(name_keys))
    assert len(row_keys) == len(set(row_keys))
    assert all(name.printed != name.constituency for name in constituency_names.names)
    assert all(
        row_name.printed != row_name.constituency
        for row_name in constituency_names.rows
    )
    assert len(constituency_names.rows) == _ROW_NAME_COUNT


def test_data_file_targets_of_general_entries_are_never_printed_forms_of_general_entries() -> (
    None
):
    constituency_names = _build_file_lookups().constituency_names

    printed_forms = {
        name.printed
        for name in constituency_names.names
        if name.parliament_number is None
    }
    assert not printed_forms & {
        name.constituency
        for name in constituency_names.names
        if name.parliament_number is None
    }
    assert not printed_forms & {
        row_name.constituency for row_name in constituency_names.rows
    }


def test_data_file_keeps_the_spellings_the_source_prints_consistently_as_the_election_spelling() -> (
    None
):
    lookups = _build_file_lookups().lookups

    assert (
        get_constituency_name("Ponggol-Tampenis", 0, "1-1-1957", "Someone", lookups)
        == "Punggol-Tampines"
    )
    assert (
        get_constituency_name("Kampung Glam", 3, "1-1-1969", "Someone", lookups)
        == "Kampong Glam"
    )
    assert (
        get_constituency_name("Choa Chu Kang", 2, "1-1-1970", "Someone", lookups)
        == "Chua Chu Kang"
    )
    assert (
        get_constituency_name("Mac Pherson", 3, "1-1-1969", "Someone", lookups)
        == "MacPherson"
    )


def test_data_file_drops_the_grc_suffix_the_source_prints_in_parliaments_7_and_8() -> (
    None
):
    file_lookups = _build_file_lookups()

    grc_names = [
        name
        for name in file_lookups.constituency_names.names
        if name.printed.endswith(" GRC")
    ]
    assert len(grc_names) == _GRC_NAME_COUNT
    assert all(
        name.printed == f"{name.constituency} GRC" and name.parliament_number is None
        for name in grc_names
    )
    assert (
        get_constituency_name(
            "Aljunied GRC", 7, "1-1-1990", "Someone", file_lookups.lookups
        )
        == "Aljunied"
    )
    assert (
        get_constituency_name(
            "Bedok GRC", 8, "10-1-1994", "Someone", file_lookups.lookups
        )
        == "Bedok"
    )
    assert (
        get_constituency_name("Bedok GRC", None, None, None, file_lookups.lookups)
        == "Bedok"
    )
    assert (
        get_constituency_name("Bedok", 9, "1-1-2000", "Someone", file_lookups.lookups)
        == "Bedok"
    )


def test_data_file_leaves_seat_types_and_non_places_alone() -> None:
    lookups = _build_file_lookups().lookups

    assert (
        get_constituency_name("Nominated Member", 8, "1-1-1995", "Someone", lookups)
        == "Nominated Member"
    )
    assert (
        get_constituency_name(
            "Non-Constituency Member", 8, "1-1-1995", "Someone", lookups
        )
        == "Non-Constituency Member"
    )
    assert (
        get_constituency_name("Acting", 0, "1-1-1957", "Someone", lookups) == "Acting"
    )
    assert (
        get_constituency_name(
            "Sir George Oehlers, O.B.E.", 0, "1-1-1957", "Someone", lookups
        )
        == "Sir George Oehlers, O.B.E."
    )
    assert (
        get_constituency_name("Amendment", 0, "1-1-1957", "Someone", lookups)
        == "Amendment"
    )


def test_data_file_fixes_the_spelling_of_a_seat_type_only() -> None:
    lookups = _build_file_lookups().lookups

    assert (
        get_constituency_name("exofficio", 0, "1-1-1957", "Someone", lookups)
        == "ex-officio"
    )
    assert (
        get_constituency_name("NominatedMember", 10, "1-1-2005", "Someone", lookups)
        == "Nominated Member"
    )


def test_data_file_fixes_the_ward_rows_of_the_sitting_of_7_march_2011() -> None:
    lookups = _build_file_lookups().lookups

    assert (
        get_constituency_name("Nee Soon", 11, "7-3-2011", "K Shanmugam", lookups)
        == "Sembawang"
    )
    assert (
        get_constituency_name("Nee Soon", 11, "7-3-2011", "Lee Bee Wah", lookups)
        == "Ang Mo Kio"
    )
    assert (
        get_constituency_name(
            "Pioneer", 11, "7-3-2011", "Cedric Foo Chee Keng", lookups
        )
        == "West Coast"
    )
    assert (
        get_constituency_name("Pioneer", 12, "1-1-2012", "Someone", lookups)
        == "Pioneer"
    )


def test_data_file_maps_acting_to_ex_officio_only_on_the_rows_that_print_ex_officio() -> (
    None
):
    file_lookups = _build_file_lookups()

    acting_row_names = [
        row_name
        for row_name in file_lookups.constituency_names.rows
        if row_name.printed == "Acting"
    ]
    assert len(acting_row_names) == _ACTING_ROW_NAME_COUNT
    assert all(row_name.constituency == "ex-officio" for row_name in acting_row_names)
    assert (
        get_constituency_name(
            "Acting", 0, "4-12-1957", "Stewart, S.T.", file_lookups.lookups
        )
        == "ex-officio"
    )
    assert (
        get_constituency_name("Acting", 0, "4-12-1957", "Someone", file_lookups.lookups)
        == "Acting"
    )


def test_sitting_markdown_attendance_takes_the_mapped_constituency() -> None:
    markdown = "PRESENT:\nMr Goh Chew Chua (Mac Pherson).\nMr Lee Kuan Yew (Aijunied).\nMr Lim Cher Kheng (Changi).\nABSENT:\nMr Wong Foo Nam (Chua Chu Kang).\n"
    sitting = Sitting(
        id=1, sitting_date="13-2-1960", volume_no=14, markdown_content=markdown
    )

    records = build_sitting_attendances_from_markdown(
        sitting, build_speaker_lookups([], []), _build_test_lookups()
    )

    assert [(record.speaker_name, record.location_name) for record in records] == [
        ("Goh Chew Chua", "Tampines"),
        ("Lee Kuan Yew", "Aljunied"),
        ("Lim Cher Kheng", "Changi"),
        ("Wong Foo Nam", "Choa Chu Kang"),
    ]


def test_attendance_list_takes_the_mapped_constituency() -> None:
    attendance_list = json.dumps(
        [
            {"mpName": "Mr Lee Kuan Yew (Aijunied)", "attendance": True},
            {"mpName": "Mr Lim Cher Kheng", "attendance": False},
        ]
    )
    sitting = Sitting(
        id=1, sitting_date="13-2-1960", volume_no=89, attendance_list=attendance_list
    )

    records = build_sitting_attendances_from_list(
        sitting, build_speaker_lookups([], []), _build_test_lookups()
    )

    assert [(record.speaker_name, record.location_name) for record in records] == [
        ("Lee Kuan Yew", "Aljunied"),
        ("Lim Cher Kheng", None),
    ]


def test_location_changes_cover_the_rows_that_differ_and_are_empty_once_applied() -> (
    None
):
    lookups = _build_test_lookups()
    location_rows = [
        AttendanceLocationRow(1, "Lee Kuan Yew", "Aijunied", "1-1-1960", None, 14),
        AttendanceLocationRow(2, "Lim Cher Kheng", "Changi", "1-1-1960", None, 14),
        AttendanceLocationRow(3, "Wong Foo Nam", "Chua Chu Kang", "1-1-1960", None, 14),
        AttendanceLocationRow(4, "Wong Foo Nam", "Chua Chu Kang", "1-1-1970", None, 30),
    ]

    location_changes = get_location_changes(location_rows, lookups)

    assert location_changes == [
        LocationChange(1, "Lee Kuan Yew", "1-1-1960", "Aijunied", "Aljunied"),
        LocationChange(3, "Wong Foo Nam", "1-1-1960", "Chua Chu Kang", "Choa Chu Kang"),
    ]
    applied_rows = [
        AttendanceLocationRow(
            location_row.id,
            location_row.speaker_name,
            next(
                (
                    change.location_name_after
                    for change in location_changes
                    if change.id == location_row.id
                ),
                location_row.location_name,
            ),
            location_row.sitting_date,
            location_row.parlement_no,
            location_row.volume_no,
        )
        for location_row in location_rows
    ]
    assert get_location_changes(applied_rows, lookups) == []


def test_data_file_keys_the_winslow_rows_on_the_colonial_roster_name() -> None:
    # 63eeb12 added his roster row, so stage 7 stores "Winslow, A.V." and the lookup keys on it
    roster_name = next(
        member.name for member in get_colonial_members() if "Winslow" in member.name
    )
    file_lookups = _build_file_lookups()

    for sitting_date in ("4-12-1957", "8-1-1958"):
        assert (
            get_constituency_name(
                "Acting", 0, sitting_date, roster_name, file_lookups.lookups
            )
            == "ex-officio"
        )
