import pytest

from utils.office_lane import OfficeLane, get_office_lanes

_PRIME_MINISTERS_OFFICE = "Prime Minister's Office"
_LAW = "Law"
_HOME_AFFAIRS = "Home Affairs"
_FOREIGN_AFFAIRS = "Foreign Affairs"


def test_jayakumars_law_titles_give_three_ranks_under_law() -> None:
    assert get_office_lanes(
        "Minister of State, Ministry of Law and Ministry of Home Affairs",
        [_LAW, _HOME_AFFAIRS],
    ) == [
        OfficeLane(name=_LAW, role="Minister of State"),
        OfficeLane(name=_HOME_AFFAIRS, role="Minister of State"),
    ]
    assert get_office_lanes(
        "Minister for Home Affairs and Second Minister for Law", [_HOME_AFFAIRS, _LAW]
    ) == [
        OfficeLane(name=_HOME_AFFAIRS, role="Minister"),
        OfficeLane(name=_LAW, role="Second Minister"),
    ]
    assert get_office_lanes(
        "Minister for Law and Minister for Foreign Affairs", [_LAW, _FOREIGN_AFFAIRS]
    ) == [
        OfficeLane(name=_LAW, role="Minister"),
        OfficeLane(name=_FOREIGN_AFFAIRS, role="Minister"),
    ]


def test_a_title_naming_three_ministries_gives_a_lane_for_each() -> None:
    assert get_office_lanes(
        "Minister for Labour and Second Minister for Law and Home Affairs",
        ["Labour", _LAW, _HOME_AFFAIRS],
    ) == [
        OfficeLane(name="Labour", role="Minister"),
        OfficeLane(name=_LAW, role="Second Minister"),
        OfficeLane(name=_HOME_AFFAIRS, role="Second Minister"),
    ]


def test_a_deputy_prime_minister_clause_is_a_row_under_the_prime_ministers_office() -> (
    None
):
    assert get_office_lanes(
        "Second Deputy Prime Minister (Foreign Affairs)", [_FOREIGN_AFFAIRS]
    ) == [
        OfficeLane(name=_FOREIGN_AFFAIRS, role="Second Deputy Prime Minister"),
        OfficeLane(name=_PRIME_MINISTERS_OFFICE, role="Second Deputy Prime Minister"),
    ]
    assert get_office_lanes("Deputy Prime Minister and Minister for Law", [_LAW]) == [
        OfficeLane(name=_LAW, role="Minister"),
        OfficeLane(name=_PRIME_MINISTERS_OFFICE, role="Deputy Prime Minister"),
    ]


def test_the_misprint_minster_still_reads_as_deputy_prime_minister() -> None:
    assert get_office_lanes("Deputy Prime Minster and Leader of the House", []) == [
        OfficeLane(name=_PRIME_MINISTERS_OFFICE, role="Deputy Prime Minister"),
        OfficeLane(name="Leader of the House", role=""),
    ]
    assert get_office_lanes(
        "Second Deputy Prime Minster (Foreign Affairs)", [_FOREIGN_AFFAIRS]
    ) == [
        OfficeLane(name=_FOREIGN_AFFAIRS, role="Second Deputy Prime Minister"),
        OfficeLane(name=_PRIME_MINISTERS_OFFICE, role="Second Deputy Prime Minister"),
    ]


def test_an_acting_rank_and_a_ministry_of_clause_each_keep_their_own_rank() -> None:
    assert get_office_lanes(
        "Acting Minister for Home Affairs and Minister of State, Ministry of Defence",
        [_HOME_AFFAIRS, "Defence"],
    ) == [
        OfficeLane(name=_HOME_AFFAIRS, role="Acting Minister"),
        OfficeLane(name="Defence", role="Minister of State"),
    ]


def test_an_acting_prime_minister_is_a_rank_under_the_prime_ministers_office() -> None:
    assert get_office_lanes(
        "Acting Prime Minister and Minister for Finance",
        [_PRIME_MINISTERS_OFFICE, "Finance"],
    ) == [
        OfficeLane(name=_PRIME_MINISTERS_OFFICE, role="Acting Prime Minister"),
        OfficeLane(name="Finance", role="Minister"),
    ]


def test_speaker_titles_share_one_lane_whatever_their_case_and_honorific() -> None:
    assert get_office_lanes("Mr SPEAKER", []) == [OfficeLane(name="Speaker", role="")]
    assert get_office_lanes("The Honourable Mr SPEAKER", []) == [
        OfficeLane(name="Speaker", role="")
    ]
    assert get_office_lanes("Mdm SPEAKER", []) == [OfficeLane(name="Speaker", role="")]
    assert get_office_lanes("Mr DEPUTY SPEAKER", []) == [
        OfficeLane(name="Deputy Speaker", role="")
    ]


def test_a_senior_minister_clause_is_a_row_under_the_prime_ministers_office() -> None:
    assert get_office_lanes("Senior Minister", []) == [
        OfficeLane(name=_PRIME_MINISTERS_OFFICE, role="Senior Minister")
    ]
    assert get_office_lanes(
        "Senior Minister and Coordinating Minister for National Security",
        ["National Security"],
    ) == [
        OfficeLane(name="National Security", role="Coordinating Minister"),
        OfficeLane(name=_PRIME_MINISTERS_OFFICE, role="Senior Minister"),
    ]
    assert get_office_lanes(
        "Senior Minister of State, Prime Minister's Office", [_PRIME_MINISTERS_OFFICE]
    ) == [OfficeLane(name=_PRIME_MINISTERS_OFFICE, role="Senior Minister of State")]


def test_a_chief_minister_clause_heads_a_lane_of_its_own() -> None:
    assert get_office_lanes("Chief Minister", []) == [
        OfficeLane(name="Chief Minister", role="")
    ]
    assert get_office_lanes(
        "Chief Minister and Minister for Commerce and Industry",
        ["Commerce and Industry"],
    ) == [
        OfficeLane(name="Commerce and Industry", role="Minister"),
        OfficeLane(name="Chief Minister", role=""),
    ]


def test_a_minister_of_state_to_two_ministers_keeps_the_rank_under_both() -> None:
    assert get_office_lanes(
        "Minister of State to the Minister for Communications and Information and Minister for Health",
        ["Communications and Information", "Health"],
    ) == [
        OfficeLane(name="Communications and Information", role="Minister of State"),
        OfficeLane(name="Health", role="Minister of State"),
    ]


def test_a_parliamentary_secretary_to_the_deputy_prime_minister_is_not_the_office() -> (
    None
):
    assert get_office_lanes(
        "Parliamentary Secretary to the Deputy Prime Minister", []
    ) == [OfficeLane(name="Parliamentary Secretary", role="")]


def test_a_covering_clause_keeps_covering_in_its_rank() -> None:
    assert get_office_lanes(
        "Deputy Prime Minister and Coordinating Minister for Economic and Social Policies, and Minister for Finance (Covering) (with effect from 12 May 2016)",
        ["Economic and Social Policies", "Finance"],
    ) == [
        OfficeLane(name="Economic and Social Policies", role="Coordinating Minister"),
        OfficeLane(name="Finance", role="Minister (Covering)"),
        OfficeLane(name=_PRIME_MINISTERS_OFFICE, role="Deputy Prime Minister"),
    ]


@pytest.mark.parametrize(
    "office_printed, ministry_names, lanes",
    [
        (
            "Minister, Prime Minister's Office, Second Minister for Finance, and National Development, and Leader of the House",
            [_PRIME_MINISTERS_OFFICE, "Finance", "National Development"],
            [
                OfficeLane(name=_PRIME_MINISTERS_OFFICE, role="Minister"),
                OfficeLane(name="Finance", role="Second Minister"),
                OfficeLane(name="National Development", role="Second Minister"),
                OfficeLane(name="Leader of the House", role=""),
            ],
        ),
        (
            "Senior Minister of State for Education, and Sustainability and the Environment, and Government Whip",
            ["Education", "Sustainability and the Environment"],
            [
                OfficeLane(name="Education", role="Senior Minister of State"),
                OfficeLane(
                    name="Sustainability and the Environment",
                    role="Senior Minister of State",
                ),
                OfficeLane(name="Government Whip", role=""),
            ],
        ),
        (
            "Second Minister for Foreign Affairs and Home Affairs, and Deputy Government Whip",
            [_FOREIGN_AFFAIRS, _HOME_AFFAIRS],
            [
                OfficeLane(name=_FOREIGN_AFFAIRS, role="Second Minister"),
                OfficeLane(name=_HOME_AFFAIRS, role="Second Minister"),
                OfficeLane(name="Deputy Government Whip", role=""),
            ],
        ),
        (
            "Acting Minister-in-charge of Muslim Affairs, Senior Minister of State for Defence and Deputy Leader of the House",
            ["Muslim Affairs", "Defence"],
            [
                OfficeLane(name="Muslim Affairs", role="Acting Minister-in-charge"),
                OfficeLane(name="Defence", role="Senior Minister of State"),
                OfficeLane(name="Deputy Leader of the House", role=""),
            ],
        ),
        (
            "Parliamentary Secretary to the Minister for Home Affairs and Acting Government Whip",
            [_HOME_AFFAIRS],
            [
                OfficeLane(name=_HOME_AFFAIRS, role="Parliamentary Secretary"),
                OfficeLane(name="Acting Government Whip", role=""),
            ],
        ),
        (
            "Minister for Information, Communications and the Arts and GovernmentWhip",
            ["Information, Communications and the Arts"],
            [
                OfficeLane(
                    name="Information, Communications and the Arts", role="Minister"
                ),
                OfficeLane(name="Government Whip", role=""),
            ],
        ),
    ],
)
def test_a_house_office_clause_heads_a_lane_named_for_the_office(
    office_printed: str, ministry_names: list[str], lanes: list[OfficeLane]
) -> None:
    assert get_office_lanes(office_printed, ministry_names) == lanes


@pytest.mark.parametrize(
    "office_printed",
    [
        "Deputy Government Whip",
        "Deputy Leader of the House",
        "Parliamentary Secretary to the Leader of the House",
    ],
)
def test_a_house_office_gives_no_lane_for_the_office_it_qualifies(
    office_printed: str,
) -> None:
    lane_names = [lane.name for lane in get_office_lanes(office_printed, [])]
    assert "Leader of the House" not in lane_names
    assert "Government Whip" not in lane_names


def test_a_parliamentary_secretary_keeps_the_rank_under_every_ministry() -> None:
    assert get_office_lanes(
        "Parliamentary Secretary to the Ministers for Culture, Community and Youth and Social and Family Development",
        ["Culture, Community and Youth", "Social and Family Development"],
    ) == [
        OfficeLane(name="Culture, Community and Youth", role="Parliamentary Secretary"),
        OfficeLane(
            name="Social and Family Development", role="Parliamentary Secretary"
        ),
    ]


def test_a_minister_misprinted_by_one_letter_still_gives_its_rank() -> None:
    assert get_office_lanes("Prime Ministdr", [_PRIME_MINISTERS_OFFICE]) == [
        OfficeLane(name=_PRIME_MINISTERS_OFFICE, role="Prime Minister")
    ]
    assert get_office_lanes(
        "PrimeMinister and Minister for Finance", [_PRIME_MINISTERS_OFFICE, "Finance"]
    ) == [
        OfficeLane(name=_PRIME_MINISTERS_OFFICE, role="Prime Minister"),
        OfficeLane(name="Finance", role="Minister"),
    ]
    assert get_office_lanes("Minister For Health", ["Health"]) == [
        OfficeLane(name="Health", role="Minister")
    ]


def test_a_misprinted_ministry_name_takes_the_rank_of_its_closest_clause() -> None:
    assert get_office_lanes("Minister of State, Ministry of Cutture", ["Culture"]) == [
        OfficeLane(name="Culture", role="Minister of State")
    ]
    assert get_office_lanes(
        "Minister for Communications and Information, Second Minister for Dgence and Second Minister for National Development",
        ["Communications and Information", "Defence", "National Development"],
    ) == [
        OfficeLane(name="Communications and Information", role="Minister"),
        OfficeLane(name="Defence", role="Second Minister"),
        OfficeLane(name="National Development", role="Second Minister"),
    ]


def test_a_misprinted_ministry_word_is_not_read_as_a_rank() -> None:
    assert get_office_lanes(
        "Minister of State, Prime Minister's Office and MinistrY of Community Development and Sports",
        [_PRIME_MINISTERS_OFFICE, "Community Development and Sports"],
    ) == [
        OfficeLane(name=_PRIME_MINISTERS_OFFICE, role="Minister of State"),
        OfficeLane(name="Community Development and Sports", role="Minister of State"),
    ]


@pytest.mark.parametrize(
    "office_printed, neighbour_office_printed, ministry_names",
    [
        ("DeputyGovernment Whip", "Deputy Government Whip", []),
        (
            "Deput Prime Minister and Minister for Trade and Industry",
            "Deputy Prime Minister and Minister for Trade and Industry",
            ["Trade and Industry"],
        ),
        (
            "Minister and Minister Deputy Prime of Defence",
            "Deputy Prime Minister and Minister of Defence",
            ["Defence"],
        ),
        (
            "DeputyPrime Minister, Minister for Home Affairs and Leader of the House",
            "Deputy Prime Minister, Minister for Home Affairs and Leader of the House",
            [_HOME_AFFAIRS],
        ),
        (
            "Minister for Health and Second Ministe; of Defence",
            "Minister for Health and Second Minister of Defence",
            ["Health", "Defence"],
        ),
        (
            "Minister for the Environment and Minister-in- charge of Muslim Affairs",
            "Minister for the Environment and Minister-in-charge of Muslim Affairs",
            ["Environment", "Muslim Affairs"],
        ),
        ("Minister of State Finance", "Minister of State for Finance", ["Finance"]),
        (
            "Minister of State Prime Minister's Office",
            "Minister of State, Prime Minister's Office",
            [_PRIME_MINISTERS_OFFICE],
        ),
        (
            "Par1iamentary Secretary to the Minister for Communications",
            "Parliamentary Secretary to the Minister for Communications",
            ["Communications"],
        ),
        (
            "Parliamentary Secretary .to the Minister for Education",
            "Parliamentary Secretary to the Minister for Education",
            ["Education"],
        ),
        (
            "Parliament Secretary to the Minister for Finance",
            "Parliamentary Secretary to the Minister for Finance",
            ["Finance"],
        ),
        (
            "Parliamentary SecretaFy to the Minister for Labour",
            "Parliamentary Secretary to the Minister for Labour",
            ["Labour"],
        ),
        (
            "Parliamentary Secmtery to the Minister for National Development",
            "Parliamentary Secretary to the Minister for National Development",
            ["National Development"],
        ),
        (
            "Padiamentarv Secretary to the Minister for National Development",
            "Parliamentary Secretary to the Minister for National Development",
            ["National Development"],
        ),
        (
            "Parliamefitary Secretary to the Minister for Social Affairs",
            "Parliamentary Secretary to the Minister for Social Affairs",
            ["Social Affairs"],
        ),
        (
            "Parliam(intary Secretary to the Minister for Trade and Industry and the Minister for Social Affairs",
            "Parliamentary Secretary to the Minister for Trade and Industry and the Minister for Social Affairs",
            ["Trade and Industry", "Social Affairs"],
        ),
        (
            "Senior Minister of State, Minister of Education",
            "Senior Minister of State, Ministry of Education",
            ["Education"],
        ),
        (
            "Senior Minister of State Ministry of Education",
            "Senior Minister of State, Ministry of Education",
            ["Education"],
        ),
        (
            "SeniorMinister of State, Ministry of Information, Communications and the Arts andMinistry of Health",
            "Senior Minister of State, Ministry of Information, Communications and the Arts and Ministry of Health",
            ["Information, Communications and the Arts", "Health"],
        ),
        (
            "senior Minister of State, Prime Minister's Office",
            "Senior Minister of State, Prime Minister's Office",
            [_PRIME_MINISTERS_OFFICE],
        ),
        (
            "Senio Parliamentary Secretary to the Ministe for Home Affairs",
            "Senior Parliamentary Secretary to the Minister for Home Affairs",
            [_HOME_AFFAIRS],
        ),
        (
            "Senior, Parliamentary Secretary to the Minister for Social Affairs",
            "Senior Parliamentary Secretary to the Minister for Social Affairs",
            ["Social Affairs"],
        ),
        (
            "Senior Parliamentary Secrete!ry to the Minister for the Environment",
            "Senior Parliamentary Secretary to the Minister for the Environment",
            ["Environment"],
        ),
    ],
)
def test_a_misread_title_gets_the_lanes_of_its_correctly_printed_neighbours(
    office_printed: str, neighbour_office_printed: str, ministry_names: list[str]
) -> None:
    assert get_office_lanes(office_printed, ministry_names) == get_office_lanes(
        neighbour_office_printed, ministry_names
    )
