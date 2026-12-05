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
    speech_parse_rows = [
        _build_speech_parse_row(
            239,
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
    assert division_question.question_speech_ordinal == 239


def test_chair_statement_wins_over_a_bare_put_line_before_it() -> None:
    speech_parse_rows = [
        _build_speech_parse_row(1, SpeechKind.PROCEDURAL, None, "Question put."),
        _build_speech_parse_row(
            2,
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
    assert division_question.question_speech_ordinal == 2
