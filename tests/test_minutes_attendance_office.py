from pathlib import Path

from crud.attendance import AttendanceMemberRow
from services.minutes_attendance_office import (
    MinutesAttendanceEntry,
    get_matched_speaker_id,
    get_minutes_attendance_entries,
    get_title_words,
    is_title_readable,
)
from utils.data_files import get_ministry_names

_FIXTURE_DIRECTORY = Path(__file__).parent / "minutes_attendance_fixtures"
_SITTING_ID = 1
_ABDULLAH_TARMUGI_SPEAKER_ID = 702
_VIVIAN_BALAKRISHNAN_TITLE = (
    "Acting Minister for Community Development, Youth and Sports and Senior "
    "Minister of State, Ministry of Trade and Industry"
)
_MALIKI_TITLE = (
    "Parliamentary Secretary, Ministry of Community Development, Youth and Sports "
    "and Ministry of Health"
)


def _read_fixture(name: str) -> str:
    return (_FIXTURE_DIRECTORY / name).read_text(encoding="utf-8")


def _get_entries(name: str) -> list[MinutesAttendanceEntry]:
    minutes_attendance_entries = get_minutes_attendance_entries(_read_fixture(name))
    assert minutes_attendance_entries is not None
    return minutes_attendance_entries


def _get_member_row(
    speaker_id: int, speaker_name: str, location_name: str
) -> AttendanceMemberRow:
    return AttendanceMemberRow(
        sitting_id=_SITTING_ID,
        speaker_id=speaker_id,
        speaker_name=speaker_name,
        location_name=location_name,
    )


def test_text_without_a_present_heading_gives_none() -> None:
    assert get_minutes_attendance_entries("ABSENT:\n\nMr A B (C), Minister.") is None


def test_2005_02_28_reads_one_titled_entry_per_line() -> None:
    assert _get_entries("2005_02_28_one_entry_per_line.txt") == [
        MinutesAttendanceEntry(
            printed_name="Mr THARMAN SHANMUGARATNAM",
            printed_constituency="Jurong",
            office_printed="Minister for Education",
            entry_line_printed=(
                "Mr THARMAN SHANMUGARATNAM (Jurong), Minister for Education"
            ),
        ),
        MinutesAttendanceEntry(
            printed_name="Dr VIVIAN BALAKRISHNAN",
            printed_constituency="Holland-Bukit Panjang",
            office_printed=_VIVIAN_BALAKRISHNAN_TITLE,
            entry_line_printed=(
                "Dr VIVIAN BALAKRISHNAN (Holland-Bukit Panjang), "
                + _VIVIAN_BALAKRISHNAN_TITLE
            ),
        ),
    ]


def test_2005_05_16_reads_a_member_printed_twice_as_two_entries() -> None:
    maliki_entry = MinutesAttendanceEntry(
        printed_name="Dr MOHAMAD MALIKI BIN OSMAN",
        printed_constituency="Sembawang",
        office_printed=_MALIKI_TITLE,
        entry_line_printed="Dr MOHAMAD MALIKI BIN OSMAN (Sembawang), " + _MALIKI_TITLE,
    )
    member_rows = [
        _get_member_row(764, "Mohamad Maliki Bin Osman", "Sembawang"),
        _get_member_row(799, "Lily Neo", "Jalan Besar"),
    ]

    minutes_attendance_entries = _get_entries("2005_05_16_member_printed_twice.txt")

    assert minutes_attendance_entries == [maliki_entry, maliki_entry]
    assert [
        get_matched_speaker_id(entry, member_rows)
        for entry in minutes_attendance_entries
    ] == [764, 764]


def test_2005_01_12_joins_single_letters_to_match_a_member_in_a_grc() -> None:
    member_rows = [
        _get_member_row(763, "Mohamed Maidin BPM", "Marine Parade GRC"),
        _get_member_row(721, "Goh Chok Tong", "Marine Parade GRC"),
        _get_member_row(764, "Mohamad Maliki Bin Osman", "Sembawang GRC"),
    ]

    minutes_attendance_entries = _get_entries("2005_01_12_single_letters_in_a_name.txt")

    assert [entry.printed_name for entry in minutes_attendance_entries] == [
        "Mr MOHAMAD MAIDIN B P M",
        "Dr MOHAMAD MALIKI BIN OSMAN",
    ]
    assert [
        get_matched_speaker_id(entry, member_rows)
        for entry in minutes_attendance_entries
    ] == [763, 764]


def test_2005_east_coast_misprint_matches_the_name_anywhere_in_the_sitting() -> None:
    member_rows = [
        _get_member_row(712, "Chew Heng Ching", "East Coast GRC"),
        _get_member_row(754, "Raymond Lim Siang Keat", "East Coast GRC"),
        _get_member_row(735, "S Iswaran", "West Coast GRC"),
        _get_member_row(751, "Khaw Boon Wan", "Tanjong Pagar GRC"),
    ]

    minutes_attendance_entries = _get_entries("2005_east_coast_misprint.txt")

    assert minutes_attendance_entries[0] == MinutesAttendanceEntry(
        printed_name="Mr S ISWARAN",
        printed_constituency="East Coast",
        office_printed="Deputy Speaker",
        entry_line_printed="Mr S ISWARAN (East Coast), Deputy Speaker",
    )
    assert [
        get_matched_speaker_id(entry, member_rows)
        for entry in minutes_attendance_entries
    ] == [735, 751]


def test_2012_09_10_member_not_in_hansard_matches_no_member() -> None:
    member_rows = [
        _get_member_row(951, "Ang Hin Kee", "Ang Mo Kio GRC"),
        _get_member_row(990, "Lee Li Lian", "Punggol East"),
    ]

    minutes_attendance_entries = _get_entries("2012_09_10_member_not_in_hansard.txt")

    assert minutes_attendance_entries == [
        MinutesAttendanceEntry(
            printed_name="MR MICHAEL PALMER",
            printed_constituency="Punggol East",
            office_printed="Mr SPEAKER",
            entry_line_printed="Mr SPEAKER (MR MICHAEL PALMER (Punggol East))",
        )
    ]
    assert get_matched_speaker_id(minutes_attendance_entries[0], member_rows) is None


def test_2023_10_03_splits_two_entries_on_one_line() -> None:
    assert _get_entries("2023_10_03_run_together_entries.txt") == [
        MinutesAttendanceEntry(
            printed_name="Ms GRACE FU HAI YIEN",
            printed_constituency="Yuhua",
            office_printed="Minister for Sustainability and the Environment",
            entry_line_printed=(
                "Ms GRACE FU HAI YIEN (Yuhua), Minister for Sustainability and the "
                "Environment"
            ),
        ),
        MinutesAttendanceEntry(
            printed_name="Mr GAN KIM YONG",
            printed_constituency="Chua Chu Kang",
            office_printed="Minister for Trade and Industry",
            entry_line_printed=(
                "Mr GAN KIM YONG (Chua Chu Kang), Minister for Trade and Industry"
            ),
        ),
        MinutesAttendanceEntry(
            printed_name="Mr DESMOND LEE",
            printed_constituency="West Coast",
            office_printed=(
                "Minister for National Development and Minister -in-charge of "
                "Social Services Integration"
            ),
            entry_line_printed=(
                "Mr DESMOND LEE (West Coast), Minister for National Development and "
                "Minister -in-charge of Social Services Integration"
            ),
        ),
    ]


def test_2023_11_06_splits_an_entry_whose_name_runs_onto_the_next_line() -> None:
    assert [
        (entry.printed_name, entry.office_printed)
        for entry in _get_entries("2023_11_06_name_split_across_lines.txt")
    ] == [
        (
            "Ms GRACE FU HAI YIEN",
            "Minister for Sustainability and the Environment",
        ),
        ("Mr GAN KIM YONG", "Minister for Trade and Industry"),
    ]


def test_2024_05_08_reads_past_the_column_page_headers() -> None:
    assert [
        (entry.printed_name, entry.office_printed)
        for entry in _get_entries("2024_05_08_no_full_stop_and_column_header.txt")
    ] == [
        (
            "Ms LOW YEN LING",
            "Minister of State, Ministry of Culture, Community and Youth and "
            "Ministry of Trade and Industry",
        ),
        (
            "Mr EDWIN TONG CHUN FAI",
            "Minister for Culture, Community and Youth and Second Minister for Law",
        ),
        ("Mr LAWRENCE WONG", "Deputy Prime Minister and Minister for Finance"),
    ]


def test_an_honorific_split_from_its_name_stays_with_the_entry() -> None:
    assert _get_entries("honorific_split_from_name.txt") == [
        MinutesAttendanceEntry(
            printed_name="Assoc Prof Dr MUHAMMAD FAISHAL IBRAHIM",
            printed_constituency="Nee Soon",
            office_printed=(
                "Minister of State, Ministry of Home Affairs and Ministry of "
                "National Development"
            ),
            entry_line_printed=(
                "Assoc Prof Dr MUHAMMAD FAISHAL IBRAHIM (Nee Soon), Minister of "
                "State, Ministry of Home Affairs and Ministry of National Development"
            ),
        )
    ]


def test_a_title_on_the_line_after_the_bracket_joins_the_entry() -> None:
    assert [
        (entry.printed_name, entry.office_printed)
        for entry in _get_entries("title_on_the_next_line.txt")
    ] == [
        ("Mr MASAGOS ZULKIFLI B M M", "Minister for Social and Family Development"),
        (
            "Assoc Prof Dr MUHAMMAD FAISHAL IBRAHIM",
            "Acting Minister-in-charge of Muslim Affairs and Senior Minister of "
            "State, Ministry of Home Affairs",
        ),
        (
            "Mr MURALI PILLAI",
            "Senior Minister of State, Ministry of Law and Ministry of Transport",
        ),
    ]


def test_2025_reads_a_title_with_no_comma_after_the_bracket() -> None:
    eric_chua_title = (
        "Senior Parliamentary Secretary, Ministry of Culture, Community and Youth "
        "and Ministry of Social and Family Development"
    )

    assert _get_entries("2025_no_comma_after_the_bracket.txt") == [
        MinutesAttendanceEntry(
            printed_name="Mr ERIC CHUA",
            printed_constituency="Tanjong Pagar",
            office_printed=eric_chua_title,
            entry_line_printed="Mr ERIC CHUA (Tanjong Pagar) " + eric_chua_title,
        )
    ]


def test_an_unclosed_bracket_gives_no_entry() -> None:
    assert [
        entry.entry_line_printed for entry in _get_entries("unclosed_bracket.txt")
    ] == ["Mr SPEAKER (Mr Tan Chuan-Jin (Marine Parade))"]


def test_2014_01_20_titles_with_broken_words_are_not_readable() -> None:
    title_words = get_title_words(get_ministry_names())

    minutes_attendance_entries = _get_entries("2014_01_20_broken_words.txt")

    assert [entry.office_printed for entry in minutes_attendance_entries] == [
        "Minister for Soci al and Family Development and Second Ministe r for Defenc e",
        "Minister for Health and Government Wh ip",
    ]
    assert not any(
        is_title_readable(entry.office_printed, title_words)
        for entry in minutes_attendance_entries
    )


def test_the_chair_form_reads_the_member_inside_the_bracket() -> None:
    member_rows = [
        _get_member_row(
            _ABDULLAH_TARMUGI_SPEAKER_ID, "Abdullah Bin Tarmugi", "East Coast GRC"
        ),
        _get_member_row(712, "Chew Heng Ching", "East Coast GRC"),
    ]

    minutes_attendance_entries = _get_entries("chair_form.txt")

    assert minutes_attendance_entries == [
        MinutesAttendanceEntry(
            printed_name="Mr ABDULLAH TARMUGI",
            printed_constituency="East Coast",
            office_printed="Mr SPEAKER",
            entry_line_printed="Mr SPEAKER (Mr ABDULLAH TARMUGI (East Coast))",
        )
    ]
    assert (
        get_matched_speaker_id(minutes_attendance_entries[0], member_rows)
        == _ABDULLAH_TARMUGI_SPEAKER_ID
    )


def test_a_title_with_a_split_word_is_not_readable() -> None:
    assert not is_title_readable(
        "Seni or Ministe r of State", get_title_words(get_ministry_names())
    )


def test_a_title_of_role_and_ministry_words_is_readable() -> None:
    assert is_title_readable(
        "Senior Minister of State, Ministry of Trade and Industry",
        get_title_words(get_ministry_names()),
    )


def test_a_sole_member_in_the_constituency_is_not_taken_on_its_own() -> None:
    minutes_attendance_entry = MinutesAttendanceEntry(
        printed_name="Mr KHAW BUN WEN",
        printed_constituency="Tanjong Pagar",
        office_printed="Minister for Health",
        entry_line_printed="Mr KHAW BUN WEN (Tanjong Pagar), Minister for Health",
    )

    assert (
        get_matched_speaker_id(
            minutes_attendance_entry,
            [_get_member_row(751, "Khaw Boon Wan", "Tanjong Pagar GRC")],
        )
        is None
    )


def test_a_member_row_without_a_name_never_matches_by_name() -> None:
    minutes_attendance_entry = MinutesAttendanceEntry(
        printed_name="Mr S ISWARAN",
        printed_constituency="West Coast",
        office_printed="Deputy Speaker",
        entry_line_printed="Mr S ISWARAN (West Coast), Deputy Speaker",
    )

    assert (
        get_matched_speaker_id(
            minutes_attendance_entry,
            [
                AttendanceMemberRow(
                    sitting_id=_SITTING_ID,
                    speaker_id=735,
                    speaker_name=None,
                    location_name="West Coast GRC",
                )
            ],
        )
        is None
    )
