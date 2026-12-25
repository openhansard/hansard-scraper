import json
from datetime import datetime
from pathlib import Path

import pytest

from schemas.listed_turn import ListedTurn
from services.speech import (
    apply_class_headings,
    drop_repeated_question_headers,
    get_speeches,
    get_start_of_speech_line,
)
from utils.markdown_parser import get_cleaned_report_markdown

_FIXTURE_PATHS = sorted((Path(__file__).parent / "fixtures").glob("*.json"))
_LISTED_FIXTURE_PATHS = [
    fixture_path
    for fixture_path in _FIXTURE_PATHS
    if "listed_turns" in json.loads(fixture_path.read_text(encoding="utf-8"))
]


def _parse_fixture(fixture: dict, listed_turns: list[ListedTurn]) -> list:
    markdown = get_cleaned_report_markdown(fixture["html"], fixture["report_version"])
    start_of_speech_line = get_start_of_speech_line(
        markdown,
        fixture["title"],
        fixture["subtitle"],
        fixture["original_title"],
        fixture["report_type"],
        fixture["report_version"],
    )
    assert start_of_speech_line is not None

    speeches = get_speeches(
        markdown,
        start_of_speech_line,
        fixture["report_type"],
        fixture["report_version"],
        listed_turns,
    )
    speeches = apply_class_headings(speeches, fixture["report_type"], fixture["html"])
    if "sitting_date" not in fixture:
        return speeches
    return drop_repeated_question_headers(
        speeches,
        fixture["report_type"],
        fixture["title"],
        fixture["subtitle"],
        datetime.fromisoformat(fixture["sitting_date"]),
    )


@pytest.mark.parametrize(
    "fixture_path", _FIXTURE_PATHS, ids=lambda fixture_path: fixture_path.stem
)
def test_speeches_match_golden_fixture(fixture_path: Path) -> None:
    fixture = json.loads(fixture_path.read_text(encoding="utf-8"))

    speeches = _parse_fixture(
        fixture,
        [
            ListedTurn.model_validate(listed_turn)
            for listed_turn in fixture.get("listed_turns", [])
        ],
    )

    assert [
        [speech.speaker, speech.transcript, speech.kind] for speech in speeches
    ] == fixture["expected_rows"]
    if "expected_language_notes" in fixture:
        assert [speech.language_note for speech in speeches] == fixture[
            "expected_language_notes"
        ]


@pytest.mark.parametrize(
    "fixture_path", _LISTED_FIXTURE_PATHS, ids=lambda fixture_path: fixture_path.stem
)
def test_listed_turn_fixture_fails_without_its_list(fixture_path: Path) -> None:
    fixture = json.loads(fixture_path.read_text(encoding="utf-8"))

    speeches = _parse_fixture(fixture, [])

    assert [
        [speech.speaker, speech.transcript, speech.kind] for speech in speeches
    ] != fixture["expected_rows"]
