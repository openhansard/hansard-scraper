import json
import re
from pathlib import Path
from typing import Optional

import pytest

from crud.speech import SpeechParseRow
from enums import DivisionQuestionSource, RecordedDissentChoice, SpeechKind
from services.division_question import get_recorded_dissent_question
from services.recorded_dissent import (
    LINE_FILTER_PATTERN,
    get_recorded_dissent_line,
    get_requested_choice,
)

_FIXTURE_DIRECTORY = Path(__file__).parent / "division_fixtures" / "dissents"
_REPORT_ID = 1
_MOTION_2786_NAME_COUNT = 11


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
    transcript_by_ordinal = {row.ordinal: row.transcript for row in speech_parse_rows}

    for unread_ordinal in fixture.get("expected_unread_ordinals", []):
        assert get_recorded_dissent_line(transcript_by_ordinal[unread_ordinal]) is None

    for expected in fixture["expected_dissents"]:
        transcript = transcript_by_ordinal[expected["dissent_ordinal"]]
        line = get_recorded_dissent_line(transcript)
        question = get_recorded_dissent_question(
            speech_parse_rows,
            expected["dissent_ordinal"],
            expected["previous_anchor_ordinal"],
        )

        assert re.match(LINE_FILTER_PATTERN, transcript, re.IGNORECASE)
        assert line is not None
        assert (
            line.choice
            or get_requested_choice(
                [
                    row.transcript
                    for row in speech_parse_rows
                    if row.ordinal < expected["dissent_ordinal"]
                ]
            )
        ) == RecordedDissentChoice(expected["choice"])
        assert line.printed_names == expected["printed_names"]
        assert question.question_text == expected["question_text"]
        assert question.question_speech_ordinal == expected["question_speech_ordinal"]
        assert question.question_source == DivisionQuestionSource(
            expected["question_source"]
        )
        assert question.question_referred_text == expected["question_referred_text"]
        assert (
            question.question_referred_speech_ordinal
            == expected["question_referred_speech_ordinal"]
        )


def test_motion_2786_names_eleven_members_without_eileen_chong() -> None:
    line = get_recorded_dissent_line(
        "Hon Members Mr Abdul Muhaimin Abdul Malik, Mr Chua Kheng Wee Louis, "
        "Mr Fadli Fawzi, Mr Gerald Giam Yean Song, Ms He Ting Ru, "
        "Assoc Prof Jamus Jerome Lim, Ms Sylvia Lim, Mr Low Wu Yang Andre, "
        "Mr Pritam Singh, Mr Dennis Tan Lip Fong and Mr Kenneth Tiong Boon Kiat "
        "rose for their dissent to be recorded."
    )

    assert line is not None
    assert line.choice == RecordedDissentChoice.DISSENT
    assert len(line.printed_names) == _MOTION_2786_NAME_COUNT
    assert line.printed_names[-1] == "Mr Kenneth Tiong Boon Kiat"
    assert "Ms Eileen Chong Pei Shan" not in line.printed_names


@pytest.mark.parametrize(
    ("transcript", "choice", "printed_names"),
    [
        (
            "Hon Members Mr Low Thia Khiang and Ms Sylvia Lim stood to have their abstentions recorded.",
            RecordedDissentChoice.ABSTENTION,
            ["Mr Low Thia Khiang", "Ms Sylvia Lim"],
        ),
        (
            "Hon Members Mr Leong Mun Wai, and Ms Hazel Poa raised their hands to indicate their dissent.",
            RecordedDissentChoice.DISSENT,
            ["Mr Leong Mun Wai", "Ms Hazel Poa"],
        ),
        (
            "Hon Member Mr Pritam Singh rose for his dissent to be recorded.",
            RecordedDissentChoice.DISSENT,
            ["Mr Pritam Singh"],
        ),
        (
            "[_Hon. Member Mr Low Thia Khiang stood up to indicate his dissent._]",
            RecordedDissentChoice.DISSENT,
            ["Mr Low Thia Khiang"],
        ),
        (
            "[_Hon Members Mr Low Thia Khiang, Ms Sylvia Lim and Mr Dennis Tan raised their hands._]",
            None,
            ["Mr Low Thia Khiang", "Ms Sylvia Lim", "Mr Dennis Tan"],
        ),
    ],
)
def test_line_reads_choice_and_names(
    transcript: str,
    choice: Optional[RecordedDissentChoice],
    printed_names: list[str],
) -> None:
    line = get_recorded_dissent_line(transcript)

    assert re.match(LINE_FILTER_PATTERN, transcript, re.IGNORECASE)
    assert line is not None
    assert line.choice == choice
    assert line.printed_names == printed_names


@pytest.mark.parametrize(
    "transcript",
    [
        "Hon Members: Aye.",
        "Hon Members indicated dissent.",
        "Hon Members rose for their dissent and abstentions to be recorded.",
        "Hon Members Mr Pritam Singh and Ms Sylvia Lim rose for their dissent and abstentions to be recorded.",
        "Mr Pritam Singh: I would like to record our dissent.",
    ],
)
def test_line_not_read(transcript: str) -> None:
    assert get_recorded_dissent_line(transcript) is None


@pytest.mark.parametrize(
    ("transcripts_before_line", "choice"),
    [
        (
            [
                "We would like our dissent recorded, Madam.",
                "Can I have a show of hands on who wants to have their dissent recorded?",
            ],
            RecordedDissentChoice.DISSENT,
        ),
        (
            [
                "Since our objection on paragraph (c) has been recorded, we will abstain from voting, instead of objecting.",
                "Can I have a show of hands as to who is abstaining, for us to record?",
            ],
            RecordedDissentChoice.ABSTENTION,
        ),
        (
            [
                "How many Members wish to have their objection to clause 5 recorded? Please put up your hands."
            ],
            RecordedDissentChoice.DISSENT,
        ),
        (
            [
                "Can I have a show of hands on who wants to have their dissent recorded?",
                "Okay.",
                "Mr Low, please proceed.",
                "Thank you, Mr Speaker.",
            ],
            None,
        ),
        (
            ["Members who wish to record their dissent or abstention, please rise."],
            None,
        ),
    ],
)
def test_requested_choice_reads_the_nearest_request(
    transcripts_before_line: list[str], choice: Optional[RecordedDissentChoice]
) -> None:
    assert get_requested_choice(transcripts_before_line) == choice


def test_dissent_ordinal_missing_from_rows_is_not_read() -> None:
    speech_parse_rows = [
        _build_speech_parse_row(
            1, SpeechKind.PROCEDURAL, None, "Question put, and agreed to."
        )
    ]

    question = get_recorded_dissent_question(speech_parse_rows, 2, None)

    assert question.question_source == DivisionQuestionSource.NOT_READ
    assert question.question_text is None
