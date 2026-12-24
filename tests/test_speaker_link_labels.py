from datetime import datetime
from typing import Optional

import pytest

from database.speaker import Speaker
from services.attendance import build_speaker_lookups
from services.speaker_link import (
    get_labels_holding_whole_name,
    label_holds_whole_name,
    resolve_speech_speaker_id,
)

_PARTY = "People's Action Party"
_SPEAKERS = (
    Speaker(
        id=1,
        name="Yeoh Ghim Seng",
        party=_PARTY,
        is_legislative_assembly=False,
        parliament_number=6,
    ),
    Speaker(
        id=2,
        name="Teo Chee Hean",
        party=_PARTY,
        is_legislative_assembly=False,
        parliament_number=9,
    ),
    Speaker(
        id=3,
        name="Teh Cheang Wan",
        party=_PARTY,
        is_legislative_assembly=False,
        parliament_number=5,
    ),
    Speaker(
        id=4,
        name="Desmond Choo",
        party=_PARTY,
        is_legislative_assembly=False,
        parliament_number=13,
    ),
    Speaker(
        id=5,
        name="David Marshall",
        party="Labour Front",
        is_legislative_assembly=True,
        parliament_number=0,
    ),
    Speaker(
        id=6,
        name="Ng Eng Hen",
        party=_PARTY,
        is_legislative_assembly=False,
        parliament_number=10,
    ),
    Speaker(
        id=7,
        name="Seah Kian Peng",
        party=_PARTY,
        is_legislative_assembly=False,
        parliament_number=15,
    ),
    Speaker(
        id=8,
        name="Masagos Zulkifli Bin Masagos Mohamad",
        party=_PARTY,
        is_legislative_assembly=False,
        parliament_number=15,
    ),
    Speaker(
        id=9,
        name="Kenneth Tiong",
        party="Workers' Party",
        is_legislative_assembly=False,
        parliament_number=15,
    ),
    Speaker(
        id=10,
        name="Tan Chuan-Jin",
        party=_PARTY,
        is_legislative_assembly=False,
        parliament_number=13,
    ),
    Speaker(
        id=11,
        name="Rahmat Bin Kenap",
        party=_PARTY,
        is_legislative_assembly=True,
        parliament_number=1,
    ),
    Speaker(
        id=12,
        name="Mohd Ali Bin Alwi",
        party=_PARTY,
        is_legislative_assembly=True,
        parliament_number=0,
    ),
    Speaker(
        id=13,
        name="Foo Mee Har",
        party=_PARTY,
        is_legislative_assembly=False,
        parliament_number=12,
    ),
    Speaker(
        id=14,
        name="Othman Bin Wok",
        party=_PARTY,
        is_legislative_assembly=True,
        parliament_number=1,
    ),
    Speaker(
        id=15,
        name="Ho Peng Kee",
        party=_PARTY,
        is_legislative_assembly=False,
        parliament_number=9,
    ),
    Speaker(
        id=16,
        name="J B Jeyaretnam",
        party="Workers' Party",
        is_legislative_assembly=False,
        parliament_number=6,
    ),
    Speaker(
        id=17,
        name="Jasmin Lau",
        party=_PARTY,
        is_legislative_assembly=False,
        parliament_number=15,
    ),
    Speaker(
        id=18,
        name="Lee Boon Yang",
        party=_PARTY,
        is_legislative_assembly=False,
        parliament_number=6,
    ),
    Speaker(
        id=19,
        name="Mohamad Maidin B P M",
        party=_PARTY,
        is_legislative_assembly=False,
        parliament_number=9,
    ),
)
_LOOKUPS = build_speaker_lookups(list(_SPEAKERS), [])
_NAME_AND_PARLIAMENT_TO_SPEAKER_ID = {
    (speaker.name, speaker.parliament_number): speaker.id
    for speaker in _SPEAKERS
    if speaker.id is not None
}


@pytest.mark.parametrize(
    ("label", "parliament", "expected_speaker_id"),
    [
        ("Inche Mohd. Ali Bin Alwi Kampong Kembangan)", 0, 12),
        ("Ms Foo Mee Har West Coast)", 12, 13),
        ("Dr Yeoh Ghim Seng (Mr Speaker)", 6, 1),
        ("MR TEO CHEE HEAN", 9, 2),
        ("Mr Teh Cheang Won", 5, 3),
        ("Mr Desmond Choo –", 13, 4),
        ('"Mr David Marshall', 0, 5),
        ("Dr Ng Eng Hen.", 10, 6),
        ("Mr Masagos Zulkifli B M M", 15, 8),
        (
            "The Minister for Social and Family Development (Mr Masagos Zulkifli B M M)",
            15,
            8,
        ),
        ("Mr Kenneth Tiong Boon Kiat (Aljunied)", 15, 9),
        ("Mr Kenneth Tiong Boon Kiat", 15, 9),
        ("Inche Rahamat", 1, 11),
        ("Inche Othman", 1, 14),
        ("Inche Othman", 0, 14),
        ("Mr Jeyaretenam", 6, 16),
        ("Assoc Prof. Ho Peng Kee", 9, 15),
        ("Assoc. Prof. Ho Peng Kee", 9, 15),
        ("Assoc.Prof. Ho Peng Kee", 9, 15),
        ("The Acting Minister for Manpower (Jasmin Lau)", 15, 17),
        (
            "The Acting Minister for Manpower (Jasmin Lau) (for the Prime Minister)",
            15,
            17,
        ),
        (
            "The Minister of State for Home Affairs (Dr Lee Boon Yang (for the Minister for Home Affairs))",
            6,
            18,
        ),
        (
            "The Parliamentary Secretary to the Minister for Education (Encik Mohamad Maidin B P M (Marine Parade))",
            9,
            19,
        ),
        ("The Chairman (Teo Chee Hean)", 9, 2),
    ],
)
def test_label_that_names_a_member_links_to_that_member(
    label: str, parliament: int, expected_speaker_id: Optional[int]
) -> None:
    speaker_id = resolve_speech_speaker_id(
        label, parliament, None, _LOOKUPS, _NAME_AND_PARLIAMENT_TO_SPEAKER_ID
    )

    assert speaker_id == expected_speaker_id


@pytest.mark.parametrize(
    ("label", "parliament"),
    [
        pytest.param(
            "The Acting Minister for Manpower (Lau)",
            15,
            id="one word after an office is not read as a surname",
        ),
        pytest.param(
            "The Parliamentary Secretary to the Minister for Education (Mohamad Maidin)",
            9,
            id="part of a name after an office is not read as the whole name",
        ),
        pytest.param(
            "The Minister for Education (Teo Chee Hean) (Ho Peng Kee)",
            9,
            id="two brackets that name two members name neither",
        ),
        pytest.param(
            "The Minister for Manpower Mr Tan Ah Kow (Jasmin Lau)",
            15,
            id="a bracket after an office that prints a name is not read as a name",
        ),
        pytest.param(
            "The Acting Minister for Manpower (Jasmin Lau) (Mr Tan Ah Kow)",
            15,
            id="a titled bracket that links to no one is not passed over",
        ),
        pytest.param(
            "Mr Tan Ah Kow (Jasmin Lau)",
            15,
            id="a bracket after a name that links to no one is not read as a name",
        ),
        pytest.param(
            "Manpower (Jasmin Lau)",
            15,
            id="a bracket after text that is not an office is not read as a name",
        ),
    ],
)
def test_bracket_that_does_not_name_an_office_holder_alone_stays_unlinked(
    label: str, parliament: int
) -> None:
    speaker_id = resolve_speech_speaker_id(
        label, parliament, None, _LOOKUPS, _NAME_AND_PARLIAMENT_TO_SPEAKER_ID
    )

    assert speaker_id is None


def test_untitled_bracket_after_a_member_stays_a_constituency() -> None:
    speaker_id = resolve_speech_speaker_id(
        "Mr Desmond Choo (Tan Chuan-Jin)",
        13,
        None,
        _LOOKUPS,
        _NAME_AND_PARLIAMENT_TO_SPEAKER_ID,
    )

    assert speaker_id == _NAME_AND_PARLIAMENT_TO_SPEAKER_ID[("Desmond Choo", 13)]


def test_speaker_label_in_the_15th_parliament_links_to_the_speaker() -> None:
    speaker_id = resolve_speech_speaker_id(
        "Mr Speaker",
        15,
        datetime(2026, 10, 6),
        _LOOKUPS,
        _NAME_AND_PARLIAMENT_TO_SPEAKER_ID,
    )

    assert speaker_id == _NAME_AND_PARLIAMENT_TO_SPEAKER_ID[("Seah Kian Peng", 15)]


def test_speaker_label_in_the_13th_parliament_links_to_the_speaker_of_the_day() -> None:
    speaker_id = resolve_speech_speaker_id(
        "Mr Speaker",
        13,
        datetime(2019, 5, 8),
        _LOOKUPS,
        _NAME_AND_PARLIAMENT_TO_SPEAKER_ID,
    )

    assert speaker_id == _NAME_AND_PARLIAMENT_TO_SPEAKER_ID[("Tan Chuan-Jin", 13)]


@pytest.mark.parametrize(
    ("label", "parliament"),
    [
        ("The Acting Minister for Manpower (Jasmin Lau)", 15),
        ("The Acting Minister for Manpower (Ms Jasmin Lau)", 15),
        ("Lau Jasmin", 15),
        ("The Minister for Manpower Jasmin Lau, acting", 15),
        (
            "The Minister of State for Home Affairs (Dr Lee Boon Yang (for the Minister for Home Affairs))",
            6,
        ),
    ],
)
def test_a_label_holds_a_whole_name_on_the_roster_of_its_parliament(
    label: str, parliament: int
) -> None:
    assert label_holds_whole_name(label, parliament, _LOOKUPS)


@pytest.mark.parametrize(
    ("label", "parliament"),
    [
        ("The Chairman", 15),
        ("Mr Deputy Speaker", 15),
        ("The Acting Minister for Manpower (Jasmin Tan)", 15),
        ("The Acting Minister for Manpower (Jasmin)", 15),
        ("The Acting Minister for Manpower (Jasmin Lau)", 9),
        ("The Minister for Manpower", 15),
    ],
)
def test_a_label_without_a_whole_roster_name_holds_none(
    label: str, parliament: int
) -> None:
    assert not label_holds_whole_name(label, parliament, _LOOKUPS)


def test_the_labels_that_hold_a_whole_name_are_found_in_any_of_their_parliaments() -> (
    None
):
    label_to_parliament_numbers = {
        "The Acting Minister for Manpower (Jasmin Lau)": {9, 15},
        "The Acting Minister for Manpower (Jasmin Lau) ": {9},
        "The Chairman": {15},
    }

    assert get_labels_holding_whole_name(label_to_parliament_numbers, _LOOKUPS) == {
        "The Acting Minister for Manpower (Jasmin Lau)"
    }
