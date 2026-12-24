import json
from typing import Optional

import pytest

from crud.sitting import SittingAttendanceTextRow
from database.speaker import Speaker
from enums import LeaveSpeakerLinkSource
from schemas.leave_name_misprint import LeaveNameMisprint
from services.attendance import (
    EntryLine,
    EntryName,
    build_inverted_name_to_canonical,
    build_speaker_lookups,
    get_sitting_entry_lines,
    get_sitting_entry_names,
)
from services.leave_period import (
    LeaveEntrySpeakerLink,
    LeaveNameLookups,
    LeaveSittingEntry,
    build_leave_name_lookups,
    get_leave_entry_speaker_link,
)
from utils.leave_entry import get_leave_name_form, get_leave_name_key

_PARLIAMENT_NUMBER = 14
_LEE_SPEAKER_ID = 1
_ISWARAN_SPEAKER_ID = 2
_FIRST_ISWARAN_SPEAKER_ID = 3
_SECOND_ISWARAN_SPEAKER_ID = 4


def _build_speaker(name: str) -> Speaker:
    return Speaker(
        name=name,
        party="PAP",
        is_legislative_assembly=False,
        parliament_number=_PARLIAMENT_NUMBER,
    )


_SPEAKERS = [
    _build_speaker("Lee Hsien Loong"),
    _build_speaker("S. Iswaran"),
    _build_speaker("Tan Wu Meng"),
    _build_speaker("Tan Wu Meng"),
]
_LOOKUPS = build_speaker_lookups(_SPEAKERS, [])
_INVERTED_NAME_TO_CANONICAL = build_inverted_name_to_canonical(_SPEAKERS, [])
_NAME_PARLIAMENT_NUMBER_TO_SPEAKER_ID = {
    ("Lee Hsien Loong", _PARLIAMENT_NUMBER): _LEE_SPEAKER_ID,
    ("S. Iswaran", _PARLIAMENT_NUMBER): _ISWARAN_SPEAKER_ID,
}


def _get_link(
    name: str,
    entry_name_key_to_speaker_ids: Optional[dict[str, list[Optional[int]]]] = None,
    parliament_number: Optional[int] = _PARLIAMENT_NUMBER,
) -> Optional[LeaveEntrySpeakerLink]:
    return get_leave_entry_speaker_link(
        name,
        parliament_number,
        LeaveNameLookups(
            _LOOKUPS,
            _INVERTED_NAME_TO_CANONICAL,
            _NAME_PARLIAMENT_NUMBER_TO_SPEAKER_ID,
            {},
            {},
            {},
            {},
            {},
        ),
        entry_name_key_to_speaker_ids or {},
        [],
    )


def test_rule_a_links_a_name_with_a_title() -> None:
    assert _get_link("Mr Lee Hsien Loong") == LeaveEntrySpeakerLink(
        _LEE_SPEAKER_ID, LeaveSpeakerLinkSource.ROSTER_NAME
    )


def test_rule_a_links_initials_with_periods() -> None:
    assert _get_link("Mr S Iswaran") == LeaveEntrySpeakerLink(
        _ISWARAN_SPEAKER_ID, LeaveSpeakerLinkSource.ROSTER_NAME
    )


def test_a_name_held_by_two_speakers_falls_through_to_rule_b() -> None:
    entry_name_key_to_speaker_ids: dict[str, list[Optional[int]]] = {
        get_leave_name_key("Tan Wu Meng"): [_FIRST_ISWARAN_SPEAKER_ID]
    }

    assert _get_link("Dr Tan Wu Meng", entry_name_key_to_speaker_ids) == (
        LeaveEntrySpeakerLink(
            _FIRST_ISWARAN_SPEAKER_ID, LeaveSpeakerLinkSource.SITTING_ATTENDANCE_ENTRY
        )
    )


def test_rule_b_links_one_entry() -> None:
    entry_name_key_to_speaker_ids: dict[str, list[Optional[int]]] = {
        get_leave_name_key("Mr Louis Chua"): [9]
    }

    assert _get_link("Louis Chua", entry_name_key_to_speaker_ids) == (
        LeaveEntrySpeakerLink(9, LeaveSpeakerLinkSource.SITTING_ATTENDANCE_ENTRY)
    )


def test_two_entries_with_one_key_link_nothing() -> None:
    entry_name_key_to_speaker_ids: dict[str, list[Optional[int]]] = {
        get_leave_name_key("Tan Wu Meng"): [
            _FIRST_ISWARAN_SPEAKER_ID,
            _SECOND_ISWARAN_SPEAKER_ID,
        ]
    }

    assert _get_link("Tan Wu Meng", entry_name_key_to_speaker_ids) is None


def test_an_entry_whose_attendance_row_has_no_id_links_nothing() -> None:
    entry_name_key_to_speaker_ids: dict[str, list[Optional[int]]] = {
        get_leave_name_key("Louis Chua"): [None]
    }

    assert _get_link("Louis Chua", entry_name_key_to_speaker_ids) is None


def test_a_name_with_no_match_gives_none() -> None:
    assert _get_link("Mr Nobody Known") is None


def test_a_surname_alone_gives_none() -> None:
    assert _get_link("Lee") is None
    assert _get_link("Iswaran") is None


def test_a_name_missing_its_last_word_gives_none() -> None:
    assert _get_link("Lee Hsien") is None


def test_a_name_with_no_known_parliament_skips_rule_a() -> None:
    assert _get_link("Mr Lee Hsien Loong", parliament_number=None) is None


def _build_sitting_attendance_text_row(
    markdown_content: Optional[str], attendance_list: Optional[str]
) -> SittingAttendanceTextRow:
    return SittingAttendanceTextRow(
        id=1,
        sitting_date="2-4-2025",
        parlement_no=_PARLIAMENT_NUMBER,
        volume_no=None,
        markdown_content=markdown_content,
        attendance_list=attendance_list,
    )


def test_get_sitting_entry_names_on_a_markdown_sitting_gives_the_printed_names() -> (
    None
):
    markdown_content = (
        "PRESENT:\n"
        "Mr Lee Hsien Loong (Ang Mo Kio).\n"
        "ABSENT:\n"
        "Mr Nobody Known (Nowhere).\n"
    )

    entry_names = get_sitting_entry_names(
        _build_sitting_attendance_text_row(markdown_content, None), _LOOKUPS
    )

    assert entry_names == [
        EntryName("Lee Hsien Loong", "Lee Hsien Loong"),
        EntryName("Nobody Known", "Nobody Known"),
    ]


def test_get_sitting_entry_names_on_a_list_sitting_gives_the_printed_names() -> None:
    attendance_list = json.dumps(
        [
            {"mpName": "Mr S Iswaran (West Coast)", "attendance": True},
            {"mpName": None, "attendance": True},
        ]
    )

    entry_names = get_sitting_entry_names(
        _build_sitting_attendance_text_row(None, attendance_list), _LOOKUPS
    )

    assert [entry_name.printed_name for entry_name in entry_names] == ["S Iswaran"]
    assert [entry_name.speaker_name for entry_name in entry_names] == ["S. Iswaran"]


def test_get_sitting_entry_lines_keeps_the_whole_line_with_the_speaker_name() -> None:
    markdown_content = (
        "PRESENT:\n"
        "Mr Lee Hsien Loong (Ang Mo Kio).\n"
        "ABSENT:\n"
        "Mr Nobody Known (Nowhere).\n"
    )

    entry_lines = get_sitting_entry_lines(
        _build_sitting_attendance_text_row(markdown_content, None), _LOOKUPS
    )

    assert entry_lines == [
        EntryLine("Mr Lee Hsien Loong (Ang Mo Kio).", "Lee Hsien Loong"),
        EntryLine("Mr Nobody Known (Nowhere).", "Nobody Known"),
    ]


def test_get_sitting_entry_lines_on_a_list_sitting_keeps_the_printed_entry() -> None:
    attendance_list = json.dumps(
        [
            {"mpName": "Mr S Iswaran (West Coast)", "attendance": True},
            {"mpName": None, "attendance": True},
        ]
    )

    entry_lines = get_sitting_entry_lines(
        _build_sitting_attendance_text_row(None, attendance_list), _LOOKUPS
    )

    assert entry_lines == [EntryLine("Mr S Iswaran (West Coast)", "S. Iswaran")]


_JULY_1997_PARLIAMENT_NUMBER = 9
_JULY_1997_SPEAKERS = [
    Speaker(
        id=speaker_id,
        name=name,
        party="PAP",
        is_legislative_assembly=False,
        parliament_number=_JULY_1997_PARLIAMENT_NUMBER,
    )
    for speaker_id, name in enumerate(
        ("Lim T E, David", "Sinnakaruppan, R", "Vasoo, S", "Lim Hwee Hua"), start=1
    )
]
_JULY_1997_SPEAKER_NAME_TO_ID = {
    speaker.name: speaker_id
    for speaker_id, speaker in enumerate(_JULY_1997_SPEAKERS, start=1)
}
# NOTE: the lines of sitting 11 July 1997 (6354)
_JULY_1997_ATTENDANCE = (
    "PRESENT:\n"
    "Mr R. Sinnakaruppan (Kreta Ayer-Tanglin).\n"
    "Dr S. Vasoo (Tanjong Pagar).\n"
    "Mr David T. E. Lim (Aljunied).\n"
    "Mrs Lim Hwee Hua (Marine Parade).\n"
)


def _get_july_1997_link(name: str) -> Optional[LeaveEntrySpeakerLink]:
    lookups = build_speaker_lookups(_JULY_1997_SPEAKERS, [])
    entry_name_key_to_speaker_ids: dict[str, list[Optional[int]]] = {}
    sitting_entries = []
    for entry_name in get_sitting_entry_names(
        SittingAttendanceTextRow(
            id=6354,
            sitting_date="11-7-1997",
            parlement_no=_JULY_1997_PARLIAMENT_NUMBER,
            volume_no=None,
            markdown_content=_JULY_1997_ATTENDANCE,
            attendance_list=None,
        ),
        lookups,
    ):
        entry_name_key_to_speaker_ids.setdefault(
            get_leave_name_key(entry_name.printed_name), []
        ).append(_JULY_1997_SPEAKER_NAME_TO_ID.get(entry_name.speaker_name))
        sitting_entries.append(
            LeaveSittingEntry(
                entry_name.printed_name,
                _JULY_1997_SPEAKER_NAME_TO_ID.get(entry_name.speaker_name),
            )
        )
    return get_leave_entry_speaker_link(
        name,
        _JULY_1997_PARLIAMENT_NUMBER,
        build_leave_name_lookups(
            _JULY_1997_SPEAKERS,
            lookups,
            build_inverted_name_to_canonical(_JULY_1997_SPEAKERS, []),
            [],
        ),
        entry_name_key_to_speaker_ids,
        sitting_entries,
    )


def test_rule_b_reads_a_leave_name_and_an_attendance_name_alike_without_full_stops() -> (
    None
):
    assert _get_july_1997_link("Mr David T E Lim") == LeaveEntrySpeakerLink(
        1, LeaveSpeakerLinkSource.SITTING_ATTENDANCE_ENTRY
    )
    assert _get_july_1997_link("Mr R Sinnakaruppan") == LeaveEntrySpeakerLink(
        2, LeaveSpeakerLinkSource.SITTING_ATTENDANCE_ENTRY
    )
    assert _get_july_1997_link("Dr S Vasoo") == LeaveEntrySpeakerLink(
        3, LeaveSpeakerLinkSource.SITTING_ATTENDANCE_ENTRY
    )


def test_a_name_with_a_word_the_attendance_entry_does_not_hold_links_nothing() -> None:
    assert _get_july_1997_link("Mr David T F Lim") is None


def test_a_roster_name_printed_without_its_comma_links_the_roster_name() -> None:
    assert _get_july_1997_link("Mr Lim T E David") == LeaveEntrySpeakerLink(
        1, LeaveSpeakerLinkSource.ROSTER_NAME
    )


def test_the_leave_name_key_ignores_full_stops_after_initials() -> None:
    assert get_leave_name_key("David T. E. Lim") == get_leave_name_key("David T E Lim")
    assert get_leave_name_key("R. Sinnakaruppan") == "r sinnakaruppan"


_FORMS_PARLIAMENT_NUMBER = 6
_FORMS_SPEAKER_NAMES = (
    "Tay Eng Soon",
    "Yeoh Ghim Seng",
    "Mohamed Maidin BPM",
    "Koo Tsai Kee",
    "Teo Chee Hean",
    "Ahmad Mohd Magad",
    "Zulkifli Bin Baharudin",
    "Beng Kian Lam, Arthur",
    "Yaacob Bin Mohamed",
    "Lee Yock Suan",
    "Low Seow Chay, Assoc Prof",
    "Hu Tsu Tau, Richard",
    "Saidi Shariff",
    "Yu-Foo Yee Shoon",
)
_FORMS_SPEAKERS = [
    Speaker(
        id=speaker_id,
        name=name,
        party="PAP",
        is_legislative_assembly=False,
        parliament_number=_FORMS_PARLIAMENT_NUMBER,
    )
    for speaker_id, name in enumerate(_FORMS_SPEAKER_NAMES, start=1)
]
_FORMS_NAME_TO_SPEAKER_ID = {
    name: speaker_id for speaker_id, name in enumerate(_FORMS_SPEAKER_NAMES, start=1)
}


def _get_forms_link(name: str) -> Optional[LeaveEntrySpeakerLink]:
    return get_leave_entry_speaker_link(
        name,
        _FORMS_PARLIAMENT_NUMBER,
        build_leave_name_lookups(
            _FORMS_SPEAKERS,
            build_speaker_lookups(_FORMS_SPEAKERS, []),
            build_inverted_name_to_canonical(_FORMS_SPEAKERS, []),
            [],
        ),
        {},
        [],
    )


@pytest.mark.parametrize(
    ("printed_name", "speaker_name"),
    [
        ("Dr Tay Eng Soon, P.B.M", "Tay Eng Soon"),
        ("Dr Tay Eng Soon, PBM", "Tay Eng Soon"),
        ("Dr Tay Eng Soon, P.B.m", "Tay Eng Soon"),
        ("Dr Yeoh Ghim Seng, B.B.M., J.P", "Yeoh Ghim Seng"),
        ("Mr Mohamed Maidin BPM", "Mohamed Maidin BPM"),
        ("A/P Koo Tsai Kee", "Koo Tsai Kee"),
        ("Radm Teo Chee Hean", "Teo Chee Hean"),
        ("Mr Ahmad Md Magad", "Ahmad Mohd Magad"),
        ("Mr Zulkifli Baharudin", "Zulkifli Bin Baharudin"),
        ("Dr Arthur Beng Kian Lam", "Beng Kian Lam, Arthur"),
        ("Inche Yaacob Bin Mohamed Al-Haj", "Yaacob Bin Mohamed"),
        ("A/P Low Seow Chay`", "Low Seow Chay, Assoc Prof"),
        ("Dr Hu Tsu Tau Richard", "Hu Tsu Tau, Richard"),
        ("Encik Mohamad Maidin BPM", "Mohamed Maidin BPM"),
        ("Tuan Haji Ya'acob Mohamed", "Yaacob Bin Mohamed"),
        ("Encik Saidi Haji Shariff", "Saidi Shariff"),
        ("Mrs Yu Foo Yee Shoon ??", "Yu-Foo Yee Shoon"),
    ],
)
def test_a_roster_name_form_links_the_roster_name(
    printed_name: str, speaker_name: str
) -> None:
    assert _get_forms_link(printed_name) == LeaveEntrySpeakerLink(
        _FORMS_NAME_TO_SPEAKER_ID[speaker_name], LeaveSpeakerLinkSource.ROSTER_NAME
    )


def test_the_same_words_in_another_order_link_nothing() -> None:
    assert _get_forms_link("Mr Suan Lee Yock") is None


def test_letters_that_are_no_honour_stay_in_the_name() -> None:
    assert get_leave_name_form("Mr Ong Ah Heng, BA") == "Mr Ong Ah Heng, BA"


def test_honour_letters_with_no_mark_before_them_stay_in_the_name() -> None:
    assert get_leave_name_form("Mr Ho See Beng PBM") == "Mr Ho See Beng PBM"


def test_a_clean_name_key_that_two_speakers_hold_links_nothing() -> None:
    speakers = [
        Speaker(
            id=speaker_id,
            name=name,
            party="PAP",
            is_legislative_assembly=False,
            parliament_number=_FORMS_PARLIAMENT_NUMBER,
        )
        for speaker_id, name in enumerate(("Tan Ah-Kow", "Tan Ah Kow."), start=1)
    ]

    assert (
        get_leave_entry_speaker_link(
            "Mr Tan Ah Kow`",
            _FORMS_PARLIAMENT_NUMBER,
            build_leave_name_lookups(
                speakers,
                build_speaker_lookups(speakers, []),
                build_inverted_name_to_canonical(speakers, []),
                [],
            ),
            {},
            [],
        )
        is None
    )


def _get_assembly_link(
    name: str, first_person_id: Optional[int], second_person_id: Optional[int]
) -> Optional[LeaveEntrySpeakerLink]:
    speakers = [
        Speaker(
            id=speaker_id,
            name="Goh Keng Swee",
            party="PAP",
            is_legislative_assembly=False,
            parliament_number=parliament_number,
            person_id=person_id,
        )
        for speaker_id, parliament_number, person_id in (
            (1, 1, first_person_id),
            (2, 2, second_person_id),
        )
    ]
    return get_leave_entry_speaker_link(
        name,
        0,
        build_leave_name_lookups(
            speakers,
            build_speaker_lookups(speakers, []),
            build_inverted_name_to_canonical(speakers, []),
            [],
        ),
        {},
        [],
    )


def test_an_assembly_name_links_the_one_member_of_the_first_parliament_rosters() -> (
    None
):
    assert _get_assembly_link("Dr Goh Keng Swee", 5, 5) == LeaveEntrySpeakerLink(
        1, LeaveSpeakerLinkSource.ROSTER_NAME
    )


def test_an_assembly_name_that_two_members_hold_links_nothing() -> None:
    assert _get_assembly_link("Dr Goh Keng Swee", 5, 6) is None


def test_an_assembly_name_with_no_person_on_two_rosters_links_nothing() -> None:
    assert _get_assembly_link("Dr Goh Keng Swee", None, None) is None


def test_a_listed_misprint_links_the_name_it_reads_as() -> None:
    assert get_leave_entry_speaker_link(
        "Mr Lee Yock Sunn",
        _FORMS_PARLIAMENT_NUMBER,
        build_leave_name_lookups(
            _FORMS_SPEAKERS,
            build_speaker_lookups(_FORMS_SPEAKERS, []),
            build_inverted_name_to_canonical(_FORMS_SPEAKERS, []),
            [
                LeaveNameMisprint(
                    printed="Mr Lee Yock Sunn",
                    reading="Mr Lee Yock Suan",
                    reason="",
                )
            ],
        ),
        {},
        [],
    ) == LeaveEntrySpeakerLink(
        _FORMS_NAME_TO_SPEAKER_ID["Lee Yock Suan"],
        LeaveSpeakerLinkSource.ROSTER_NAME,
    )


def test_an_unlisted_misprint_links_nothing() -> None:
    assert _get_forms_link("Mr Lee Yock Sunn") is None


_SHORT_NAME_PARLIAMENT_NUMBER = 9
_SHORT_NAME_SPEAKERS = [
    Speaker(
        id=speaker_id,
        name=name,
        party="PAP",
        is_legislative_assembly=False,
        parliament_number=_SHORT_NAME_PARLIAMENT_NUMBER,
    )
    for speaker_id, name in enumerate(
        (
            "Yeo Yong-Boon, George",
            "Yeo Cheow Tong",
            "Raymond Lim Siang Keat",
            "Lim Chun Leng, Michael, Dr",
            "Michael Lim Teck Huat",
            "Mohamad Maliki Bin Osman",
        ),
        start=1,
    )
]


def _get_short_name_link(
    name: str, sitting_entries: list[LeaveSittingEntry]
) -> Optional[LeaveEntrySpeakerLink]:
    return get_leave_entry_speaker_link(
        name,
        _SHORT_NAME_PARLIAMENT_NUMBER,
        build_leave_name_lookups(
            _SHORT_NAME_SPEAKERS,
            build_speaker_lookups(_SHORT_NAME_SPEAKERS, []),
            build_inverted_name_to_canonical(_SHORT_NAME_SPEAKERS, []),
            [],
        ),
        {},
        sitting_entries,
    )


_GEORGE_YEO_ENTRY = LeaveSittingEntry("BG George Yong-Boon Yeo", 1)
_YEO_CHEOW_TONG_ENTRY = LeaveSittingEntry("Mr Yeo Cheow Tong", 2)
_RAYMOND_LIM_ENTRY = LeaveSittingEntry("Mr Raymond Lim Siang Keat", 3)
_FIRST_MICHAEL_LIM_ENTRY = LeaveSittingEntry("Dr Michael Lim Chun Leng", 4)
_SECOND_MICHAEL_LIM_ENTRY = LeaveSittingEntry("Mr Michael Lim Teck Huat", 5)
_MALIKI_ENTRY = LeaveSittingEntry("Dr Mohamad Maliki Bin Osman", 6)
_SITTING_ENTRIES = [
    _GEORGE_YEO_ENTRY,
    _YEO_CHEOW_TONG_ENTRY,
    _RAYMOND_LIM_ENTRY,
    _FIRST_MICHAEL_LIM_ENTRY,
    _MALIKI_ENTRY,
]


@pytest.mark.parametrize(
    ("printed_name", "speaker_id"),
    [
        ("BG George Yeo", 1),
        ("Mr Raymond Lim", 3),
        ("Dr Michael Lim", 4),
        ("Dr Mohd Maliki Osman", 6),
    ],
)
def test_a_short_name_one_member_of_the_attendance_list_holds_links_them(
    printed_name: str, speaker_id: int
) -> None:
    assert _get_short_name_link(printed_name, _SITTING_ENTRIES) == (
        LeaveEntrySpeakerLink(
            speaker_id, LeaveSpeakerLinkSource.SITTING_ATTENDANCE_ENTRY
        )
    )


@pytest.mark.parametrize(
    "printed_name",
    [
        "BG George Yeow",
        "BG Geo Yeo",
        "BG George Yeo Cheow",
        "Mr Raymond",
        "Mr Raymond Tan",
    ],
)
def test_a_near_miss_of_a_short_name_links_nothing(printed_name: str) -> None:
    assert _get_short_name_link(printed_name, _SITTING_ENTRIES) is None


def test_a_short_name_two_members_of_the_attendance_list_hold_links_nothing() -> None:
    assert (
        _get_short_name_link(
            "Dr Michael Lim",
            [_FIRST_MICHAEL_LIM_ENTRY, _SECOND_MICHAEL_LIM_ENTRY],
        )
        is None
    )


def test_a_short_name_an_unlinked_attendance_entry_also_holds_links_nothing() -> None:
    assert (
        _get_short_name_link(
            "Mr Raymond Lim",
            [_RAYMOND_LIM_ENTRY, LeaveSittingEntry("Mr Raymond Lim Kok", None)],
        )
        is None
    )


def test_a_short_name_of_a_member_not_on_the_attendance_list_links_nothing() -> None:
    assert _get_short_name_link("BG George Yeo", [_YEO_CHEOW_TONG_ENTRY]) is None
