import json
from pathlib import Path
from typing import Optional

import pytest

from crud.speech import SpeechParseRow
from enums import DivisionQuestionSource, SpeechKind
from services.division_question import get_division_question

_FIXTURE_DIRECTORY = Path(__file__).parent / "division_fixtures" / "questions"
_REPORT_ID = 1
_BILL_750_FIXTURE = "bill_750_second_and_third_reading_2025_02_04.json"


def _build_speech_parse_row(
    ordinal: int, kind: Optional[SpeechKind], speaker: Optional[str], transcript: str
) -> SpeechParseRow:
    return SpeechParseRow(
        id=ordinal,
        report_id=_REPORT_ID,
        ordinal=ordinal,
        speaker=speaker,
        transcript=transcript,
        kind=kind,
        speaker_id=None,
        language_note=None,
    )


def _read_fixture_rows(fixture: dict) -> list[SpeechParseRow]:
    return [
        _build_speech_parse_row(
            ordinal, None if kind is None else SpeechKind(kind), speaker, transcript
        )
        for ordinal, kind, speaker, transcript in fixture["rows"]
    ]


@pytest.mark.parametrize(
    "fixture_path",
    sorted(_FIXTURE_DIRECTORY.glob("*.json")),
    ids=lambda fixture_path: fixture_path.stem,
)
def test_golden_fixture(fixture_path: Path) -> None:
    fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
    speech_parse_rows = _read_fixture_rows(fixture)

    for expected in fixture["expected_questions"]:
        division_question = get_division_question(
            speech_parse_rows,
            expected["count_ordinal"],
            expected["previous_count_ordinal"],
        )

        assert division_question.question_text == expected["question_text"]
        assert (
            division_question.question_speech_ordinal
            == expected["question_speech_ordinal"]
        )
        assert division_question.question_source == DivisionQuestionSource(
            expected["question_source"]
        )
        assert (
            division_question.question_referred_text
            == expected["question_referred_text"]
        )
        assert (
            division_question.question_referred_speech_ordinal
            == expected["question_referred_speech_ordinal"]
        )


def test_bill_750_divisions_read_different_questions() -> None:
    fixture = json.loads(
        (_FIXTURE_DIRECTORY / _BILL_750_FIXTURE).read_text(encoding="utf-8")
    )
    speech_parse_rows = _read_fixture_rows(fixture)
    second_reading, third_reading = fixture["expected_questions"]

    second_reading_question = get_division_question(
        speech_parse_rows, second_reading["count_ordinal"], None
    )
    third_reading_question = get_division_question(
        speech_parse_rows,
        third_reading["count_ordinal"],
        second_reading["count_ordinal"],
    )

    assert (
        second_reading_question.question_text
        == 'Question put, "That the Bill be now read a Second time."'
    )
    assert (
        third_reading_question.question_text
        == 'Question put, "That the Bill be now read a Third time."'
    )


@pytest.mark.parametrize(
    ("kind", "transcript"),
    [
        (
            SpeechKind.PROCEDURAL,
            'Question, "That clause 2 stand part", put and agreed to.',
        ),
        (SpeechKind.PROCEDURAL, "_Question put and agreed to._"),
        (SpeechKind.PROCEDURAL, "Bill accordingly read a Second time."),
    ],
)
def test_question_decided_on_the_voices_ends_the_window(
    kind: SpeechKind, transcript: str
) -> None:
    speech_parse_rows = [
        _build_speech_parse_row(
            1, SpeechKind.PROCEDURAL, None, 'Question put, "That the Bill be now read."'
        ),
        _build_speech_parse_row(2, kind, None, transcript),
        _build_speech_parse_row(3, SpeechKind.SPEECH, "Mr Speaker", "Ring the bells."),
        _build_speech_parse_row(
            4, SpeechKind.PROCEDURAL, None, "Division taken: Ayes, 60; Noes, 2."
        ),
    ]

    division_question = get_division_question(speech_parse_rows, 4, None)

    assert division_question.question_source == DivisionQuestionSource.NOT_READ
    assert division_question.question_text is None


def test_count_row_opening_with_question_put_keeps_only_the_put_words() -> None:
    speech_parse_rows = [
        _build_speech_parse_row(
            192,
            SpeechKind.PROCEDURAL,
            None,
            "Question put: Ayes, 33; Noes, 1 ; Abstentions, 1.",
        )
    ]

    division_question = get_division_question(speech_parse_rows, 192, None)

    assert division_question.question_source == DivisionQuestionSource.PUT_LINE
    assert division_question.question_text == "Question put"
    assert division_question.question_referred_text is None


def test_count_ordinal_missing_from_rows_is_not_read() -> None:
    speech_parse_rows = [
        _build_speech_parse_row(1, SpeechKind.PROCEDURAL, None, "Question put.")
    ]

    division_question = get_division_question(speech_parse_rows, 9, None)

    assert division_question.question_source == DivisionQuestionSource.NOT_READ


def test_put_line_wins_over_the_chair_restating_it_with_the_count() -> None:
    # Division 9, 15 Aug 2016: the Speaker restates the question when declaring the count
    put_line_ordinal = 239
    speech_parse_rows = [
        _build_speech_parse_row(
            put_line_ordinal,
            SpeechKind.PROCEDURAL,
            None,
            'Question put, "That the Bill be now read a Third time."',
        ),
        _build_speech_parse_row(
            240,
            SpeechKind.SPEECH,
            "Mdm Speaker",
            "Mr Low, you have claimed a division. Would you like to proceed?",
        ),
        _build_speech_parse_row(
            247,
            SpeechKind.SPEECH,
            "Mdm Speaker",
            'The question is, "That the Bill be read a Third time." There are 72 "Ayes", 9 "Noes", and no "Abstentions".',
        ),
    ]

    division_question = get_division_question(speech_parse_rows, 247, None)

    assert division_question.question_source == DivisionQuestionSource.PUT_LINE
    assert (
        division_question.question_text
        == 'Question put, "That the Bill be now read a Third time."'
    )
    assert division_question.question_speech_ordinal == put_line_ordinal


def test_chair_statement_wins_over_a_bare_put_line_before_it() -> None:
    chair_statement_ordinal = 2
    speech_parse_rows = [
        _build_speech_parse_row(1, SpeechKind.PROCEDURAL, None, "Question put."),
        _build_speech_parse_row(
            chair_statement_ordinal,
            SpeechKind.SPEECH,
            "Mr Speaker",
            'The Question is, "That the Bill be now read a Second time."',
        ),
        _build_speech_parse_row(
            3, SpeechKind.PROCEDURAL, None, "The House divided: Ayes, 30; Noes, 2."
        ),
    ]

    division_question = get_division_question(speech_parse_rows, 3, None)

    assert division_question.question_source == DivisionQuestionSource.CHAIR_STATEMENT
    assert division_question.question_speech_ordinal == chair_statement_ordinal


def _read_referred_motion(
    mover_rows: list[tuple[str, str]],
) -> tuple[Optional[str], Optional[int]]:
    speech_parse_rows = [
        _build_speech_parse_row(ordinal, SpeechKind.SPEECH, speaker, transcript)
        for ordinal, (speaker, transcript) in enumerate(mover_rows, start=1)
    ]
    count_ordinal = len(mover_rows) + 2
    speech_parse_rows += [
        _build_speech_parse_row(
            count_ordinal - 1, SpeechKind.PROCEDURAL, None, "Question put."
        ),
        _build_speech_parse_row(
            count_ordinal,
            SpeechKind.PROCEDURAL,
            None,
            "The House divided: Ayes, 29; Noes, 17.",
        ),
    ]
    division_question = get_division_question(speech_parse_rows, count_ordinal, None)
    assert division_question.question_text == "Question put."
    return (
        division_question.question_referred_text,
        division_question.question_referred_speech_ordinal,
    )


@pytest.mark.parametrize(
    ("mover_rows", "expected_text", "expected_ordinal"),
    [
        pytest.param(
            [
                ("Dr Toh Chin Chye", "Mr Speaker, I beg to move,"),
                (
                    "Dr Toh Chin Chye",
                    "That the proceedings on the business set down on the Order Paper this day he exempted from the provisions of Standing Order No. 1 until twelve midnight.",
                ),
            ],
            "That the proceedings on the business set down on the Order Paper this day he exempted from the provisions of Standing Order No. 1 until twelve midnight.",
            2,
            id="motion_on_the_row_below_1962_04_17",
        ),
        pytest.param(
            [
                ("Mr Jeyaretnam", "Sir, I beg to move,"),
                (
                    "Mr Jeyaretnam",
                    'In page 3, line 19, to leave out "Minister" and insert "High Court by Originating Motion".',
                ),
                ("Mr Jeyaretnam", "The object of this amendment, Sir, is to give"),
            ],
            'In page 3, line 19, to leave out "Minister" and insert "High Court by Originating Motion".',
            2,
            id="amendment_on_the_row_below_1982_12_03",
        ),
        pytest.param(
            [
                ("Mr Lee Kuan Yew", "Sir, I formally move,"),
                (
                    "Mr Lee Kuan Yew",
                    "To reduce by $10 the sum to be allotted in respect of sub-head 5, Entertainment Expenses, on page 44 of the Estimates.",
                ),
            ],
            "To reduce by $10 the sum to be allotted in respect of sub-head 5, Entertainment Expenses, on page 44 of the Estimates.",
            2,
            id="reduction_moved_formally_1955_11_23",
        ),
        pytest.param(
            [
                (
                    "Mr Hart",
                    "Now, Sir, I am sorry to have taken up so much time and I formally move that the Bill be read a Second time.",
                ),
            ],
            "that the Bill be read a Second time.",
            1,
            id="formally_move_that_1955_11_21",
        ),
        pytest.param(
            [
                (
                    "The Minister",
                    "Mr Speaker, Sir, I now formally move the motion standing in my name,",
                ),
                (
                    "The Minister",
                    "That this Assembly is of the opinion that a Committee should be appointed and in particular:",
                ),
                ("The Minister", "(a) to enquire into District Councils;"),
                (
                    "The Minister",
                    "and to report in accordance with the foregoing provisions.",
                ),
                ("The Minister", "Sir, the Rendel Commission recommended"),
            ],
            "That this Assembly is of the opinion that a Committee should be appointed and in particular:\n(a) to enquire into District Councils;\nand to report in accordance with the foregoing provisions.",
            2,
            id="motion_listed_over_rows_1955_05_25",
        ),
        pytest.param(
            [
                ("Mr Rajah", "Sir, I beg to move simpliciter."),
                ("Mr Rajah", "That is all I have to say."),
            ],
            None,
            None,
            id="nothing_moved_after_the_words",
        ),
    ],
)
def test_referred_motion_is_read_from_the_mover(
    mover_rows: list[tuple[str, str]],
    expected_text: Optional[str],
    expected_ordinal: Optional[int],
) -> None:
    assert _read_referred_motion(mover_rows) == (expected_text, expected_ordinal)


def test_referred_motion_is_read_from_the_chair_quoting_it() -> None:
    # Division 198, 30 Jan 1962: the Speaker reads out the Original Question as further amended
    motion_ordinal = 219
    motion = '"That, in pursuance of the national objective of a united Malayan nation, this House declares its support."'
    speech_parse_rows = [
        _build_speech_parse_row(
            217, SpeechKind.PROCEDURAL, None, "Amendment accordingly agreed to."
        ),
        _build_speech_parse_row(
            218,
            SpeechKind.SPEECH,
            "Mr Speaker",
            "The question now is the Original Question as further amended:",
        ),
        _build_speech_parse_row(
            motion_ordinal, SpeechKind.SPEECH, "Mr Speaker", motion
        ),
        _build_speech_parse_row(220, SpeechKind.PROCEDURAL, None, "Question put."),
        _build_speech_parse_row(
            222,
            SpeechKind.PROCEDURAL,
            None,
            "The House divided: Ayes, 35; Noes, 13; Absent, 3; Abstentions, Nil.",
        ),
    ]

    division_question = get_division_question(speech_parse_rows, 222, None)

    assert division_question.question_text == "Question put."
    assert division_question.question_referred_text == motion
    assert division_question.question_referred_speech_ordinal == motion_ordinal


def test_chair_saying_that_is_not_a_motion() -> None:
    speech_parse_rows = [
        _build_speech_parse_row(
            58, SpeechKind.SPEECH, "The Chairman", "That is not a point of order."
        ),
        _build_speech_parse_row(61, SpeechKind.PROCEDURAL, None, "Question put."),
        _build_speech_parse_row(
            64,
            SpeechKind.PROCEDURAL,
            None,
            "The House divided: Ayes, 8; Noes, 15; Abstentions, 6.",
        ),
    ]

    division_question = get_division_question(speech_parse_rows, 64, None)

    assert division_question.question_referred_text is None


def test_motion_block_runs_over_rows_that_each_end_a_sentence() -> None:
    # Division 271, 5 Apr 1956: the motion is printed as three rows below the put line
    speech_parse_rows = [
        _build_speech_parse_row(185, SpeechKind.PROCEDURAL, None, "Question put,"),
        _build_speech_parse_row(
            186,
            SpeechKind.DOCUMENT_TEXT,
            None,
            "That this Assembly affirms its belief in the principle, on the 1st of February, 1956;",
        ),
        _build_speech_parse_row(
            187,
            SpeechKind.UNCLASSIFIED,
            None,
            "And its belief that the long term welfare of Singapore lies in close cooperation.",
        ),
        _build_speech_parse_row(
            188,
            SpeechKind.UNCLASSIFIED,
            None,
            "Therefore the Assembly instructs its All-Party Delegation.",
        ),
        _build_speech_parse_row(
            189, SpeechKind.SPEECH, "The Chief Minister", "Division, Sir."
        ),
        _build_speech_parse_row(
            191,
            SpeechKind.PROCEDURAL,
            None,
            "The House divided: Ayes, 27; Noes, Nil; Abstentions, 4.",
        ),
    ]

    division_question = get_division_question(speech_parse_rows, 191, None)

    assert division_question.question_text == (
        "Question put,\n"
        "That this Assembly affirms its belief in the principle, on the 1st of February, 1956;\n"
        "And its belief that the long term welfare of Singapore lies in close cooperation.\n"
        "Therefore the Assembly instructs its All-Party Delegation."
    )
