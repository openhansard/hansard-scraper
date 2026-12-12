from typing import cast

import pytest
from sqlmodel import Session

import populate.refresh_runs as refresh_runs
from crud.report import ReportColumnRow
from crud.speech import SpeechRow
from database.speaker import Speaker

_PARTY = "People's Action Party"
_REPORT_ID_IN_PARLIAMENT_15 = 101
_REPORT_ID_IN_PARLIAMENT_9 = 102
_NO_SESSION = cast(Session, None)
_LAU_LABEL = "The Acting Minister for Manpower (Jasmin Lau)"
_SPEAKERS = [
    Speaker(
        id=1,
        name="Jasmin Lau",
        party=_PARTY,
        is_legislative_assembly=False,
        parliament_number=15,
    ),
]


def _speech_row(speech_id: int, report_id: int, speaker: str) -> SpeechRow:
    return SpeechRow(speech_id, speech_id, speaker, "Text.", report_id, None)


class _FakeReports:
    def __init__(self, session: Session) -> None:
        pass

    def get_column_rows_by_ids(self, report_ids: list[int]) -> list[ReportColumnRow]:
        return [
            ReportColumnRow(_REPORT_ID_IN_PARLIAMENT_15, 15, None, None),
            ReportColumnRow(_REPORT_ID_IN_PARLIAMENT_9, 9, None, None),
        ]


class _FakeSpeakers:
    def __init__(self, session: Session) -> None:
        pass

    def get_all(self) -> list[Speaker]:
        return _SPEAKERS


class _FakeSpeeches:
    def __init__(self, session: Session) -> None:
        pass

    def get_rows_by_report_ids(self, report_ids: list[int]) -> list[SpeechRow]:
        return [
            _speech_row(1, _REPORT_ID_IN_PARLIAMENT_15, _LAU_LABEL),
            _speech_row(2, _REPORT_ID_IN_PARLIAMENT_15, "The Chairman"),
            _speech_row(3, _REPORT_ID_IN_PARLIAMENT_9, "Jasmin Lau"),
        ]


@pytest.fixture(autouse=True)
def _fake_crud(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(refresh_runs, "CRUDReport", _FakeReports)
    monkeypatch.setattr(refresh_runs, "CRUDSpeaker", _FakeSpeakers)
    monkeypatch.setattr(refresh_runs, "CRUDSpeech", _FakeSpeeches)


def test_new_row_counts_name_the_labels_that_hold_a_roster_name() -> None:
    new_row_counts = refresh_runs._get_new_row_counts(_NO_SESSION, [])

    assert new_row_counts.label_to_row_count == {
        _LAU_LABEL: 1,
        "The Chairman": 1,
        "Jasmin Lau": 1,
    }
    assert new_row_counts.whole_name_labels == {_LAU_LABEL}


def test_a_label_is_tested_against_the_roster_of_its_own_parliament() -> None:
    new_row_counts = refresh_runs._get_new_row_counts(_NO_SESSION, [])

    assert "Jasmin Lau" not in new_row_counts.whole_name_labels
