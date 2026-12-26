import re
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlmodel import Session, col, select

import scripts.apply_minutes_recorded_dissents as apply_minutes_script
from database.minutes import Minutes
from database.minutes_recorded_dissent import MinutesRecordedDissent
from database.recorded_dissent import RecordedDissent
from database.recorded_dissent_member import RecordedDissentMember
from database.speaker import Speaker
from enums import (
    MinutesRecordedDissentPairing,
    MinutesStatus,
    RecordedDissentChoice,
    RecordedDissentSource,
    SpeechKind,
)
from exceptions import HansardWriteTargetError
from populate.minutes_recorded_dissents import populate_minutes_recorded_dissents
from populate.recorded_dissents import populate_recorded_dissents
from scripts.apply_minutes_recorded_dissents import apply_minutes_recorded_dissents
from tests.division_seed import add_division_report, add_division_speech_rows

_PROTECTED_DATABASE_URL = "postgresql://u:p@localhost:5432/x"
_SITTING_DATE = date(2026, 5, 7)
_PARLIAMENT_NUMBER = 15
_REPORT_ID = "bill-799#"
_SPEAKER_NAMES = ["Pritam Singh", "Sylvia Lim", "Leon Perera"]
_DISSENT_LINE = "Hon Members Mr Pritam Singh and Ms Sylvia Lim rose for their dissent to be recorded."
_MINUTES_TEXT = """
1        Bill – Motion made, and Question proposed, "That the Bill be now read a second time.".

         Question put, and agreed to with the following Members dissenting:-

         Mr Pritam Singh (Aljunied)
         Ms Sylvia Lim (Aljunied)

         Bill read a second time.

         Question put, and agreed to with the following Member abstaining:-

         Mr Leon Perera (Aljunied)

         Bill read a third time.
"""
_MINUTES_ROW_COUNT = 2
_MINUTES_MEMBER_COUNT = 3
_RECORDED_DISSENT_COUNT = 2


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


@pytest.fixture
def log_recorder(
    scratch_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> _LogRecorder:
    recorder = _LogRecorder()
    monkeypatch.setattr(apply_minutes_script, "engine", scratch_engine)
    monkeypatch.setattr(apply_minutes_script, "logger", recorder)
    monkeypatch.setattr(
        apply_minutes_script, "vacuum_analyze_written_tables", _VacuumRecorder()
    )
    return recorder


def _seed(session: Session) -> int:
    session.add_all(
        Speaker(
            name=name,
            party="WP",
            is_legislative_assembly=False,
            parliament_number=_PARLIAMENT_NUMBER,
        )
        for name in _SPEAKER_NAMES
    )
    report = add_division_report(
        session,
        _REPORT_ID,
        datetime.combine(_SITTING_DATE, datetime.min.time()),
        parliament_number=_PARLIAMENT_NUMBER,
    )
    add_division_speech_rows(
        session,
        report,
        [
            (SpeechKind.PROCEDURAL, None, "Question put, and agreed to."),
            (SpeechKind.PROCEDURAL, None, _DISSENT_LINE),
        ],
    )
    assert report.id is not None
    populate_recorded_dissents(session, [report.id])
    minutes = Minutes(
        sitting_date=_SITTING_DATE,
        status=MinutesStatus.TEXT_STORED,
        extracted_text=_MINUTES_TEXT,
    )
    session.add(minutes)
    session.commit()
    assert minutes.id is not None
    return minutes.id


def _get_minutes_rows(session: Session) -> list[MinutesRecordedDissent]:
    session.expire_all()
    return list(
        session.exec(
            select(MinutesRecordedDissent).order_by(col(MinutesRecordedDissent.ordinal))
        ).all()
    )


def _get_recorded_dissents(session: Session) -> list[RecordedDissent]:
    session.expire_all()
    return list(
        session.exec(select(RecordedDissent).order_by(col(RecordedDissent.id))).all()
    )


def _get_minutes_members(session: Session) -> list[RecordedDissentMember]:
    session.expire_all()
    return list(
        session.exec(
            select(RecordedDissentMember).where(
                RecordedDissentMember.list_source == RecordedDissentSource.MINUTES
            )
        ).all()
    )


def test_dry_run_logs_the_plan_and_writes_nothing(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    minutes_id = _seed(scratch_session)

    apply_minutes_recorded_dissents([minutes_id], tmp_path / "plan.json", False)

    assert log_recorder.messages == [
        "Plan: 2 minutes recorded dissents in 1 of 1 minutes files, 0 mentions not read",
        "Minutes recorded dissents by year and choice: 2026 ABSTENTION 1, 2026 DISSENT 1",
        "Minutes recorded dissents by choice, list status and pairing: ABSTENTION STORED NO_MATCHING_DISSENT 1, DISSENT STORED PAIRED 1",
        "Minutes recorded dissents by question: none 1, quoted 1",
        "Minutes dissent members by choice and link: ABSTENTION linked 1, DISSENT linked 2",
        "Minutes-only recorded dissent: minutes 1 (2026-05-07), list 2, ABSTENTION: report bill-799#",
        "Against stored: 0 minutes recorded dissents replaced, 1 minutes-only recorded dissents added",
        "Dry run: nothing written",
    ]
    assert _get_minutes_rows(scratch_session) == []


def test_commit_pairs_the_hansard_row_and_adds_a_minutes_only_row(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    minutes_id = _seed(scratch_session)
    plan_path = tmp_path / "plan.json"
    apply_minutes_recorded_dissents([minutes_id], plan_path, False)

    apply_minutes_recorded_dissents([minutes_id], plan_path, True)

    hansard_row, minutes_only_row = _get_recorded_dissents(scratch_session)
    dissent_row, abstention_row = _get_minutes_rows(scratch_session)
    assert dissent_row.pairing == MinutesRecordedDissentPairing.PAIRED
    assert dissent_row.recorded_dissent_id == hansard_row.id
    assert dissent_row.question_text == "That the Bill be now read a second time."
    assert dissent_row.printed_decision == "Question put, and agreed to"
    assert abstention_row.pairing == MinutesRecordedDissentPairing.NO_MATCHING_DISSENT
    assert abstention_row.recorded_dissent_id == minutes_only_row.id
    assert minutes_only_row.source == RecordedDissentSource.MINUTES
    assert minutes_only_row.choice == RecordedDissentChoice.ABSTENTION
    assert minutes_only_row.sprs_report_id == _REPORT_ID
    assert minutes_only_row.report_dissent_number is None
    assert len(_get_minutes_members(scratch_session)) == _MINUTES_MEMBER_COUNT


def test_a_second_commit_replaces_the_rows_and_keeps_the_hansard_row(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    minutes_id = _seed(scratch_session)
    plan_path = tmp_path / "plan.json"
    apply_minutes_recorded_dissents([minutes_id], plan_path, False)
    apply_minutes_recorded_dissents([minutes_id], plan_path, True)
    hansard_id = _get_recorded_dissents(scratch_session)[0].id

    apply_minutes_recorded_dissents([minutes_id], plan_path, False)
    apply_minutes_recorded_dissents([minutes_id], plan_path, True)

    recorded_dissents = _get_recorded_dissents(scratch_session)
    assert len(recorded_dissents) == _RECORDED_DISSENT_COUNT
    assert recorded_dissents[0].id == hansard_id
    assert len(_get_minutes_rows(scratch_session)) == _MINUTES_ROW_COUNT
    assert len(_get_minutes_members(scratch_session)) == _MINUTES_MEMBER_COUNT
    assert (
        "Against stored: 2 minutes recorded dissents replaced, 1 minutes-only recorded dissents added"
        in log_recorder.messages
    )


def test_commit_refuses_the_protected_port_before_any_row_is_read(
    scratch_session: Session,
    log_recorder: _LogRecorder,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    minutes_id = _seed(scratch_session)
    plan_path = tmp_path / "plan.json"
    apply_minutes_recorded_dissents([minutes_id], plan_path, False)
    monkeypatch.setattr(
        apply_minutes_script,
        "settings",
        SimpleNamespace(database_url=_PROTECTED_DATABASE_URL),
    )
    monkeypatch.setattr(apply_minutes_script, "engine", None)

    with pytest.raises(HansardWriteTargetError, match="local port 5432"):
        apply_minutes_recorded_dissents([minutes_id], plan_path, True)

    assert _get_minutes_rows(scratch_session) == []


def test_populate_minutes_recorded_dissents_inserts_rows_and_emits_no_delete(
    scratch_session: Session, scratch_engine: Engine
) -> None:
    minutes_id = _seed(scratch_session)
    statements: list[str] = []

    def record_statement(
        connection: object,
        cursor: object,
        statement: str,
        parameters: object,
        context: object,
        is_many: bool,
    ) -> None:
        statements.append(statement)

    event.listen(scratch_engine, "before_cursor_execute", record_statement)
    try:
        populate_minutes_recorded_dissents(scratch_session, minutes_id)
        scratch_session.commit()
    finally:
        event.remove(scratch_engine, "before_cursor_execute", record_statement)

    verbs = {statement.split()[0].upper() for statement in statements}
    assert verbs <= {"SELECT", "INSERT"}
    assert any(
        re.match(r"INSERT INTO minutes_recorded_dissent\b", statement)
        for statement in statements
    )
    assert len(_get_minutes_rows(scratch_session)) == _MINUTES_ROW_COUNT
