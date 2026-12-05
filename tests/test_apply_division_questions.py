from datetime import date, datetime
from pathlib import Path

import pytest
from sqlalchemy import update
from sqlalchemy.engine import Engine
from sqlmodel import Session, col, select

import scripts.apply_division_questions as apply_division_questions_script
from database.division import Division
from enums import (
    DivisionCountSource,
    DivisionListStatus,
    DivisionQuestionSource,
    SpeechKind,
)
from exceptions import HansardWriteCheckError
from populate.divisions import populate_divisions
from schemas.division_question_plan import DivisionQuestionPlan
from scripts.apply_division_questions import apply_division_questions
from tests.division_seed import add_division_report, add_division_speech_rows

_SITTING_DATE = datetime(2025, 2, 4)
_REPORT_ID = "bill-750#"
_SECOND_READING = 'Question put, "That the Bill be now read a Second time."'
_THIRD_READING = 'Question put, "That the Bill be now read a Third time."'
_STALE_PRINTED_COUNTS = "The House divided: Ayes, 1; Noes, 1"


class _LogRecorder:
    def __init__(self):
        self.messages: list[str] = []

    def info(self, message: str) -> None:
        self.messages.append(message)


class _VacuumRecorder:
    def __init__(self):
        self.table_names: list[list[str]] = []

    def __call__(self, session: Session, table_names: list[str]) -> None:
        self.table_names.append(table_names)


def _seed_divisions_without_questions(session: Session) -> None:
    report = add_division_report(session, _REPORT_ID, _SITTING_DATE)
    add_division_speech_rows(
        session,
        report,
        [
            (SpeechKind.PROCEDURAL, None, _SECOND_READING),
            (SpeechKind.SPEECH, "Mr Speaker", "Clerk, ring the Division bells."),
            (SpeechKind.PROCEDURAL, None, "The House divided: Ayes, 78; Noes, 7."),
            (SpeechKind.PROCEDURAL, None, _THIRD_READING),
            (SpeechKind.PROCEDURAL, None, "The House divided: Ayes, 78; Noes, 7."),
        ],
    )
    assert report.id is not None
    populate_divisions(session, [report.id])
    session.execute(
        update(Division).values(
            question_text=None,
            question_speech_ordinal=None,
            question_source=DivisionQuestionSource.NOT_READ,
        )
    )
    session.add(
        Division(
            sitting_date=date(2025, 2, 4),
            parliament_number=14,
            report_division_number=3,
            speech_ordinal=9,
            count_source=DivisionCountSource.PRINTED_LINE,
            printed_counts=_STALE_PRINTED_COUNTS,
            list_status=DivisionListStatus.NOT_PRINTED,
            sprs_report_id=_REPORT_ID,
        )
    )
    session.commit()


def _get_stored_questions(session: Session) -> list[tuple[str, DivisionQuestionSource]]:
    session.expire_all()
    return [
        (division.printed_counts, division.question_source)
        for division in session.exec(select(Division).order_by(col(Division.id))).all()
    ]


@pytest.fixture
def log_recorder(
    scratch_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> _LogRecorder:
    recorder = _LogRecorder()
    monkeypatch.setattr(apply_division_questions_script, "engine", scratch_engine)
    monkeypatch.setattr(apply_division_questions_script, "logger", recorder)
    monkeypatch.setattr(
        apply_division_questions_script,
        "vacuum_analyze_written_tables",
        _VacuumRecorder(),
    )
    return recorder


def test_commit_updates_only_the_question_and_a_second_commit_writes_nothing(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    _seed_divisions_without_questions(scratch_session)
    plan_path = tmp_path / "plan.json"

    apply_division_questions([], plan_path, is_commit=False)
    apply_division_questions([], plan_path, is_commit=True)
    apply_division_questions([], plan_path, is_commit=True)

    plan = DivisionQuestionPlan.model_validate_json(plan_path.read_text())
    assert [
        planned_division_question.question_text
        for planned_division_question in plan.division_questions
    ] == [_SECOND_READING, _THIRD_READING]
    assert len(plan.unmatched_division_ids) == 1
    assert _get_stored_questions(scratch_session) == [
        ("The House divided: Ayes, 78; Noes, 7", DivisionQuestionSource.PUT_LINE),
        ("The House divided: Ayes, 78; Noes, 7", DivisionQuestionSource.PUT_LINE),
        (_STALE_PRINTED_COUNTS, DivisionQuestionSource.NOT_READ),
    ]
    assert "Committed: 2 divisions updated" in log_recorder.messages
    assert "Committed: 0 divisions updated" in log_recorder.messages


def test_commit_refuses_a_plan_that_differs_from_the_reviewed_plan(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    _seed_divisions_without_questions(scratch_session)
    plan_path = tmp_path / "plan.json"
    apply_division_questions([], plan_path, is_commit=False)
    plan_path.write_text(plan_path.read_text().replace("Second time", "Third time", 1))

    with pytest.raises(HansardWriteCheckError):
        apply_division_questions([], plan_path, is_commit=True)

    assert [
        question_source for _, question_source in _get_stored_questions(scratch_session)
    ] == [DivisionQuestionSource.NOT_READ] * 3
