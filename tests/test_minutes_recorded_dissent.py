import json
from datetime import date
from pathlib import Path
from typing import Optional

import pytest

from enums import (
    DivisionListStatus,
    MinutesRecordedDissentPairing,
    RecordedDissentChoice,
)
from services.minutes_recorded_dissent import get_minutes_recorded_dissents
from services.recorded_dissent_pairing import (
    PairableHansardDissent,
    PairableMinutesDissent,
    get_recorded_dissent_pairings,
)

_FIXTURE_DIRECTORY = Path(__file__).parent / "division_fixtures" / "minutes_dissents"
_SITTING_DATE = date(2026, 5, 7)
_PRINTED_COUNT = 3
_LIST_HEAD = (
    "Question put, and agreed to with the following {count}Members dissenting:-\n\n"
)


@pytest.mark.parametrize(
    "fixture_path",
    sorted(_FIXTURE_DIRECTORY.glob("*.txt")),
    ids=lambda fixture_path: fixture_path.stem,
)
def test_golden_fixture(fixture_path: Path) -> None:
    expected = json.loads(
        fixture_path.with_suffix(".json").read_text(encoding="utf-8")
    )["expected_recorded_dissents"]

    minutes_text_dissents = get_minutes_recorded_dissents(
        fixture_path.read_text(encoding="utf-8")
    )

    assert minutes_text_dissents.unread_mentions == []
    assert [
        {
            "ordinal": parsed.ordinal,
            "choice": parsed.choice.value,
            "list_status": parsed.list_status.value,
            "printed_count": parsed.printed_count,
            "printed_decision": parsed.printed_decision,
            "question_text": parsed.question_text,
            "printed_names": parsed.printed_names,
        }
        for parsed in minutes_text_dissents.recorded_dissents
    ] == expected


def test_printed_list_keeps_the_decision_and_names_without_the_page_header() -> None:
    fixture_path = _FIXTURE_DIRECTORY / "minutes_2022_02_15_page_header_inside_list.txt"

    (parsed,) = get_minutes_recorded_dissents(
        fixture_path.read_text(encoding="utf-8")
    ).recorded_dissents

    assert parsed.printed_list.lstrip().startswith("Question agreed to with")
    assert parsed.printed_list.rstrip().endswith("Mr Dennis Tan Lip Fong (Hougang)")
    assert "FEBRUARY 2022" not in parsed.printed_list


def test_a_list_shorter_than_its_printed_count_disagrees() -> None:
    text = (
        _LIST_HEAD.format(count=f"{_PRINTED_COUNT} ")
        + "Mr Pritam Singh (Aljunied)\nMs Sylvia Lim (Aljunied)\n\nBill read a third time.\n"
    )

    (parsed,) = get_minutes_recorded_dissents(text).recorded_dissents

    assert parsed.list_status == DivisionListStatus.COUNTS_DISAGREE
    assert parsed.printed_count == _PRINTED_COUNT
    assert parsed.printed_names == []


def test_a_titled_name_with_no_bracket_after_the_list_is_unreadable() -> None:
    text = (
        _LIST_HEAD.format(count="")
        + "Mr Pritam Singh (Aljunied)\nMs Sylvia Lim\n\nBill read a third time.\n"
    )

    (parsed,) = get_minutes_recorded_dissents(text).recorded_dissents

    assert parsed.list_status == DivisionListStatus.LAYOUT_UNREADABLE
    assert parsed.printed_names == []


def test_an_entry_wrapped_over_two_lines_is_one_name() -> None:
    text = (
        _LIST_HEAD.format(count="")
        + "Mr Pritam Singh (Aljunied)\nMr Leon Perera (Non-\nConstituency Member)\n\nBill read a third time.\n"
    )

    (parsed,) = get_minutes_recorded_dissents(text).recorded_dissents

    assert parsed.list_status == DivisionListStatus.STORED
    assert parsed.printed_names == [
        "Mr Pritam Singh (Aljunied)",
        "Mr Leon Perera (Non- Constituency Member)",
    ]


def test_a_mention_outside_any_list_is_reported_unread() -> None:
    text = "Mr Speaker noted Members dissenting from the Motion.\n"

    minutes_text_dissents = get_minutes_recorded_dissents(text)

    assert minutes_text_dissents.recorded_dissents == []
    assert minutes_text_dissents.unread_mentions == [text.strip()]


def _hansard(
    recorded_dissent_id: int, sprs_report_id: str, speech_number: int
) -> PairableHansardDissent:
    return PairableHansardDissent(
        recorded_dissent_id=recorded_dissent_id,
        sitting_date=_SITTING_DATE,
        choice=RecordedDissentChoice.DISSENT,
        sprs_report_id=sprs_report_id,
        printed_place=None,
        speech_number=speech_number,
        speech_ordinal=recorded_dissent_id,
    )


def _minutes(ordinal: int, choice: RecordedDissentChoice) -> PairableMinutesDissent:
    return PairableMinutesDissent(_SITTING_DATE, ordinal, choice)


def test_pairing_pairs_in_printed_order() -> None:
    pairings = get_recorded_dissent_pairings(
        [_hansard(12, "bill-2#", 2), _hansard(11, "bill-1#", 1)],
        [
            _minutes(1, RecordedDissentChoice.DISSENT),
            _minutes(2, RecordedDissentChoice.DISSENT),
        ],
    )

    assert [(pairing.pairing, pairing.recorded_dissent_id) for pairing in pairings] == [
        (MinutesRecordedDissentPairing.PAIRED, 11),
        (MinutesRecordedDissentPairing.PAIRED, 12),
    ]


@pytest.mark.parametrize(
    ("hansard_dissents", "minutes_dissents", "pairing"),
    [
        (
            [],
            [_minutes(1, RecordedDissentChoice.DISSENT)],
            MinutesRecordedDissentPairing.NO_MATCHING_DISSENT,
        ),
        (
            [_hansard(11, "bill-1#", 1)],
            [_minutes(1, RecordedDissentChoice.ABSTENTION)],
            MinutesRecordedDissentPairing.NO_MATCHING_DISSENT,
        ),
        (
            [_hansard(11, "bill-1#", 1)],
            [
                _minutes(1, RecordedDissentChoice.DISSENT),
                _minutes(2, RecordedDissentChoice.DISSENT),
            ],
            MinutesRecordedDissentPairing.UNEQUAL_NUMBER,
        ),
        (
            [_hansard(11, "bill-1#", 1), _hansard(12, "bill-2#", 1)],
            [
                _minutes(1, RecordedDissentChoice.DISSENT),
                _minutes(2, RecordedDissentChoice.DISSENT),
            ],
            MinutesRecordedDissentPairing.TIED,
        ),
    ],
)
def test_pairing_leaves_a_row_unpaired(
    hansard_dissents: list[PairableHansardDissent],
    minutes_dissents: list[PairableMinutesDissent],
    pairing: MinutesRecordedDissentPairing,
) -> None:
    pairings = get_recorded_dissent_pairings(hansard_dissents, minutes_dissents)

    assert {row.pairing for row in pairings} == {pairing}
    assert {row.recorded_dissent_id for row in pairings} == {None}


def _hansard_with_question(
    recorded_dissent_id: int, question_text: Optional[str]
) -> PairableHansardDissent:
    return PairableHansardDissent(
        recorded_dissent_id=recorded_dissent_id,
        sitting_date=_SITTING_DATE,
        choice=RecordedDissentChoice.DISSENT,
        sprs_report_id="bill-1#",
        printed_place=None,
        speech_number=1,
        speech_ordinal=recorded_dissent_id,
        question_text=question_text,
    )


def _minutes_with_question(
    ordinal: int, printed_decision: str, question_text: Optional[str]
) -> PairableMinutesDissent:
    return PairableMinutesDissent(
        _SITTING_DATE,
        ordinal,
        RecordedDissentChoice.DISSENT,
        question_text,
        printed_decision,
    )


def test_unequal_group_pairs_the_row_whose_question_one_hansard_row_prints() -> None:
    pairings = get_recorded_dissent_pairings(
        [
            _hansard_with_question(
                1, 'Question, "That the Bill be read a Second time", put.'
            ),
            _hansard_with_question(
                2, 'Question, "That Clauses 1 to 16 stand part of the Bill", put.'
            ),
            _hansard_with_question(
                3, 'Question, "That the Bill be now read a Third time", put.'
            ),
        ],
        [
            _minutes_with_question(
                1,
                "Question put, and agreed to",
                "That the Bill be now read a third time.",
            )
        ],
    )

    assert [(row.pairing, row.recorded_dissent_id) for row in pairings] == [
        (MinutesRecordedDissentPairing.PAIRED, 3)
    ]


def test_unequal_group_pairs_a_decision_the_hansard_prints_as_its_put_line() -> None:
    pairings = get_recorded_dissent_pairings(
        [_hansard_with_question(10, "Original Motion, as amended, put and agreed to.")],
        [
            _minutes_with_question(
                1,
                'Question, "That amendment number (1) be made." put, and agreed to',
                "That amendment number (1) be made.",
            ),
            _minutes_with_question(
                2, "Original motion, as amended, put and agreed to", None
            ),
        ],
    )

    assert [(row.pairing, row.recorded_dissent_id) for row in pairings] == [
        (MinutesRecordedDissentPairing.UNEQUAL_NUMBER, None),
        (MinutesRecordedDissentPairing.PAIRED, 10),
    ]


def test_unequal_group_leaves_a_bare_decision_or_a_shared_match_unpaired() -> None:
    pairings = get_recorded_dissent_pairings(
        [
            _hansard_with_question(34, "Question put, and agreed to."),
            _hansard_with_question(
                35, "Question for Third Reading put, and agreed to."
            ),
            _hansard_with_question(36, None),
        ],
        [
            _minutes_with_question(
                1,
                "Question put, and agreed to",
                "That the Bill be now read a second time.",
            ),
            _minutes_with_question(
                2,
                "Question put, and agreed to",
                "That the Bill be now read a third time.",
            ),
        ],
    )

    assert [(row.pairing, row.recorded_dissent_id) for row in pairings] == [
        (MinutesRecordedDissentPairing.UNEQUAL_NUMBER, None),
        (MinutesRecordedDissentPairing.UNEQUAL_NUMBER, None),
    ]


def test_unequal_group_leaves_two_rows_with_one_matching_hansard_row_unpaired() -> None:
    pairings = get_recorded_dissent_pairings(
        [
            _hansard_with_question(
                1, 'Question, "That the Bill be read a Second time", put.'
            ),
            _hansard_with_question(2, "Question put, and agreed to."),
            _hansard_with_question(3, "Question put, and agreed to."),
        ],
        [
            _minutes_with_question(
                1, "Question put, and agreed to", "That the Bill be read a Second time"
            ),
            _minutes_with_question(
                2, "Question put, and agreed to", "That the Bill be read a Second time"
            ),
        ],
    )

    assert {row.recorded_dissent_id for row in pairings} == {None}
