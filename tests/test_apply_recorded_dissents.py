import json
import re
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlmodel import Session, func, select

import scripts.apply_recorded_dissents as apply_recorded_dissents_script
from database.minutes import Minutes
from database.minutes_recorded_dissent import MinutesRecordedDissent
from database.recorded_dissent import RecordedDissent
from database.recorded_dissent_member import RecordedDissentMember
from database.report import Report
from database.speaker import Speaker
from database.speech import Speech
from enums import (
    DivisionListStatus,
    DivisionQuestionSource,
    DivisionVoteNameRule,
    MinutesRecordedDissentPairing,
    MinutesStatus,
    RecordedDissentChoice,
    RecordedDissentSource,
    SpeechKind,
)
from exceptions import HansardWriteCheckError, HansardWriteTargetError
from populate.recorded_dissents import populate_recorded_dissents
from schemas.recorded_dissent_plan import RecordedDissentPlan
from scripts.apply_recorded_dissents import apply_recorded_dissents
from tests.division_seed import add_division_report, add_division_speech_rows

_PROTECTED_DATABASE_URL = "postgresql://u:p@localhost:5432/x"
_SITTING_DATE = datetime(2026, 5, 7)
_PARLIAMENT_NUMBER = 15
_REPORT_ID = "bill-799#"
_OTHER_REPORT_ID = "bill-800#"
_SPEAKER_NAMES = ["Pritam Singh", "Sylvia Lim"]
_PUT_LINE = 'Question, "That the Bill be now read a Second time", put, and agreed to.'
_DISSENT_LINE = (
    "Hon Members Mr Pritam Singh, Ms Sylvia Lim and Mr Nobody Known "
    "rose for their dissent to be recorded."
)
_ABSTENTION_REQUEST = "Can I have a show of hands as to who is abstaining?"
_HANDS_LINE = "[_Hon Members Mr Pritam Singh and Ms Sylvia Lim raised their hands._]"
_NAMELESS_LINE = "Hon Members indicated dissent."
_UNREAD_LINE = "Hon Members rose for their dissent and abstentions to be recorded."
_THIRD_READING_LINE = "Question for Third Reading put, and agreed to."
_SHORT_DISSENT_LINE = "Hon Member Mr Pritam Singh rose for his dissent to be recorded."
_TAKEN_AGAIN_REPORT_ID = "bill-282#"
_TAKEN_AGAIN_LINE_ORDINAL = 6
_TAKEN_AGAIN_DISSENT_NUMBER = 2
_DISSENT_LINE_ORDINAL = 2
_HANDS_DISSENT_NUMBER = 2
_HANDS_LINE_ORDINAL = 4
_FIRST_REPORT_DISSENT_COUNT = 2
_DISSENT_LINE_MEMBER_COUNT = 3
_HANDS_LINE_MEMBER_COUNT = 2
_STORED_MEMBER_COUNT = 2 * _DISSENT_LINE_MEMBER_COUNT + _HANDS_LINE_MEMBER_COUNT
_RECORDED_DISSENT_TABLE_NAME = "recorded_dissent"
_RECORDED_DISSENT_MEMBER_TABLE_NAME = "recorded_dissent_member"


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
    monkeypatch.setattr(apply_recorded_dissents_script, "engine", scratch_engine)
    monkeypatch.setattr(apply_recorded_dissents_script, "logger", recorder)
    monkeypatch.setattr(
        apply_recorded_dissents_script,
        "vacuum_analyze_written_tables",
        _VacuumRecorder(),
    )
    return recorder


def _seed_report(session: Session) -> Report:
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
        session, _REPORT_ID, _SITTING_DATE, parliament_number=_PARLIAMENT_NUMBER
    )
    add_division_speech_rows(
        session,
        report,
        [
            (SpeechKind.PROCEDURAL, None, _PUT_LINE),
            (SpeechKind.PROCEDURAL, None, _DISSENT_LINE),
            (SpeechKind.SPEECH, "Mr Speaker", _ABSTENTION_REQUEST),
            (SpeechKind.CHAMBER_EVENT, None, _HANDS_LINE),
            (SpeechKind.PROCEDURAL, None, _NAMELESS_LINE),
            (SpeechKind.PROCEDURAL, None, _UNREAD_LINE),
        ],
    )
    other_report = add_division_report(
        session,
        _OTHER_REPORT_ID,
        _SITTING_DATE,
        parliament_number=_PARLIAMENT_NUMBER,
    )
    add_division_speech_rows(
        session, other_report, [(SpeechKind.PROCEDURAL, None, _DISSENT_LINE)]
    )
    session.commit()
    return report


def _get_recorded_dissents(session: Session) -> list[RecordedDissent]:
    session.expire_all()
    return list(
        session.exec(select(RecordedDissent).order_by(RecordedDissent.id)).all()
    )


def _get_members(session: Session) -> list[RecordedDissentMember]:
    session.expire_all()
    return list(
        session.exec(
            select(RecordedDissentMember).order_by(
                RecordedDissentMember.recorded_dissent_id,
                RecordedDissentMember.ordinal,
            )
        ).all()
    )


def _get_statement_effects(statement: str) -> tuple[str, str]:
    verb = statement.split()[0].upper()
    table_match = re.search(
        r"\b(?:FROM|INTO|UPDATE)\s+\"?(\w+)\"?", statement, re.IGNORECASE
    )
    if table_match is None:
        return verb, ""
    return verb, table_match.group(1).lower()


def _dry_run_and_commit(report_ids: list[int], plan_path: Path) -> None:
    apply_recorded_dissents(report_ids, plan_path, is_commit=False)
    apply_recorded_dissents(report_ids, plan_path, is_commit=True)


def test_dry_run_logs_the_plan_and_writes_the_plan_file_only(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    _seed_report(scratch_session)
    plan_path = tmp_path / "plan.json"

    apply_recorded_dissents([], plan_path, is_commit=False)

    assert log_recorder.messages == [
        "Plan: 3 recorded dissents in 2 of 2 reports, 2 lines not read",
        "Recorded dissents by year and choice: 2026 ABSTENTION 1, 2026 DISSENT 2",
        "Recorded dissents by list status: STORED 3",
        "Recorded dissents by question source: NOT_READ 2, PUT_LINE 1",
        "Hansard dissent members by choice and link: ABSTENTION linked 2, DISSENT unlinked 2, DISSENT linked 4",
        f"Line not read: report {_REPORT_ID}, row 5: {_NAMELESS_LINE!r}",
        f"Line not read: report {_REPORT_ID}, row 6: {_UNREAD_LINE!r}",
        "Against stored: 0 kept or updated, 3 added, 0 deleted",
        "Dry run: nothing written",
    ]
    assert _get_recorded_dissents(scratch_session) == []
    plan = RecordedDissentPlan.model_validate_json(plan_path.read_text())
    assert [planned.sprs_report_id for planned in plan.recorded_dissents] == [
        _REPORT_ID,
        _REPORT_ID,
        _OTHER_REPORT_ID,
    ]


def test_commit_stores_the_line_question_and_linked_names(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    report = _seed_report(scratch_session)
    assert report.id is not None

    _dry_run_and_commit([report.id], tmp_path / "plan.json")

    first, hands = _get_recorded_dissents(scratch_session)
    assert first.source == RecordedDissentSource.HANSARD
    assert first.choice == RecordedDissentChoice.DISSENT
    assert first.list_status == DivisionListStatus.STORED
    assert first.printed_list == _DISSENT_LINE
    assert first.report_dissent_number == 1
    assert first.speech_ordinal == _DISSENT_LINE_ORDINAL
    assert first.question_source == DivisionQuestionSource.PUT_LINE
    assert first.question_text == _PUT_LINE
    assert first.question_speech_ordinal == 1
    assert hands.choice == RecordedDissentChoice.ABSTENTION
    assert hands.list_status == DivisionListStatus.STORED
    assert hands.printed_list == _HANDS_LINE
    assert hands.report_dissent_number == _HANDS_DISSENT_NUMBER
    assert hands.speech_ordinal == _HANDS_LINE_ORDINAL
    assert hands.question_source == DivisionQuestionSource.NOT_READ
    members = _get_members(scratch_session)
    assert [
        (member.printed_name, member.speaker_id is not None, member.name_rule)
        for member in members
    ] == [
        ("Mr Pritam Singh", True, DivisionVoteNameRule.EXACT),
        ("Ms Sylvia Lim", True, DivisionVoteNameRule.EXACT),
        ("Mr Nobody Known", False, None),
        ("Mr Pritam Singh", True, DivisionVoteNameRule.EXACT),
        ("Ms Sylvia Lim", True, DivisionVoteNameRule.EXACT),
    ]
    assert {member.list_source for member in members} == {RecordedDissentSource.HANSARD}


def test_a_second_commit_keeps_the_ids_and_writes_the_same_rows(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    _seed_report(scratch_session)
    plan_path = tmp_path / "plan.json"
    _dry_run_and_commit([], plan_path)
    first_ids = [row.id for row in _get_recorded_dissents(scratch_session)]

    _dry_run_and_commit([], plan_path)

    assert [row.id for row in _get_recorded_dissents(scratch_session)] == first_ids
    assert len(_get_members(scratch_session)) == _STORED_MEMBER_COUNT
    assert "Against stored: 3 kept or updated, 0 added, 0 deleted" in (
        log_recorder.messages
    )


def test_commit_refuses_a_plan_that_differs_from_the_reviewed_plan(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    _seed_report(scratch_session)
    plan_path = tmp_path / "plan.json"
    apply_recorded_dissents([], plan_path, is_commit=False)
    reviewed_plan = json.loads(plan_path.read_text())
    reviewed_plan["recorded_dissents"][0]["printed_list"] = "Changed"
    plan_path.write_text(json.dumps(reviewed_plan))

    with pytest.raises(HansardWriteCheckError, match="differs from the reviewed plan"):
        apply_recorded_dissents([], plan_path, is_commit=True)

    assert _get_recorded_dissents(scratch_session) == []


def test_commit_refuses_the_protected_port_before_any_row_is_read(
    scratch_session: Session,
    log_recorder: _LogRecorder,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _seed_report(scratch_session)
    plan_path = tmp_path / "plan.json"
    apply_recorded_dissents([], plan_path, is_commit=False)
    monkeypatch.setattr(
        apply_recorded_dissents_script,
        "settings",
        SimpleNamespace(database_url=_PROTECTED_DATABASE_URL),
    )
    monkeypatch.setattr(apply_recorded_dissents_script, "engine", None)

    with pytest.raises(HansardWriteTargetError, match="local port 5432"):
        apply_recorded_dissents([], plan_path, is_commit=True)

    assert _get_recorded_dissents(scratch_session) == []


def test_a_line_that_has_gone_deletes_its_row_and_members(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    report = _seed_report(scratch_session)
    assert report.id is not None
    plan_path = tmp_path / "plan.json"
    _dry_run_and_commit([report.id], plan_path)
    speech = scratch_session.exec(
        select(Speech).where(Speech.transcript == _HANDS_LINE)
    ).one()
    speech.transcript = "Question put, and agreed to."
    scratch_session.commit()

    _dry_run_and_commit([report.id], plan_path)

    assert [row.speech_ordinal for row in _get_recorded_dissents(scratch_session)] == [
        _DISSENT_LINE_ORDINAL
    ]
    assert len(_get_members(scratch_session)) == _DISSENT_LINE_MEMBER_COUNT


def test_a_list_taken_again_replaces_the_list_before_it(
    scratch_session: Session,
) -> None:
    taken_again_report = add_division_report(
        scratch_session,
        _TAKEN_AGAIN_REPORT_ID,
        _SITTING_DATE,
        parliament_number=_PARLIAMENT_NUMBER,
    )
    assert taken_again_report.id is not None
    add_division_speech_rows(
        scratch_session,
        taken_again_report,
        [
            (SpeechKind.PROCEDURAL, None, "Question put, and agreed to."),
            (SpeechKind.PROCEDURAL, None, _DISSENT_LINE),
            (SpeechKind.PROCEDURAL, None, _THIRD_READING_LINE),
            (SpeechKind.PROCEDURAL, None, _SHORT_DISSENT_LINE),
            (SpeechKind.SPEECH, "Mdm Speaker", "Can you put up your hands again?"),
            (SpeechKind.PROCEDURAL, None, _DISSENT_LINE),
        ],
    )
    scratch_session.commit()

    populate_recorded_dissents(scratch_session, [taken_again_report.id])

    second_reading, third_reading = _get_recorded_dissents(scratch_session)
    assert second_reading.speech_ordinal == _DISSENT_LINE_ORDINAL
    assert third_reading.speech_ordinal == _TAKEN_AGAIN_LINE_ORDINAL
    assert third_reading.report_dissent_number == _TAKEN_AGAIN_DISSENT_NUMBER
    assert third_reading.printed_list == _DISSENT_LINE
    assert third_reading.question_text == _THIRD_READING_LINE


def test_a_changed_list_is_refused_when_a_minutes_row_pairs_with_it(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    report = _seed_report(scratch_session)
    assert report.id is not None
    plan_path = tmp_path / "plan.json"
    _dry_run_and_commit([report.id], plan_path)
    first = _get_recorded_dissents(scratch_session)[0]
    minutes = Minutes(sitting_date=date(2026, 5, 7), status=MinutesStatus.TEXT_STORED)
    scratch_session.add(minutes)
    scratch_session.flush()
    assert minutes.id is not None and first.id is not None
    scratch_session.add(
        MinutesRecordedDissent(
            ordinal=1,
            choice=RecordedDissentChoice.DISSENT,
            printed_decision="Bill read a Second time",
            printed_list="Mr Pritam Singh (Aljunied)",
            list_status=DivisionListStatus.STORED,
            pairing=MinutesRecordedDissentPairing.PAIRED,
            minutes_id=minutes.id,
            recorded_dissent_id=first.id,
        )
    )
    speech = scratch_session.exec(
        select(Speech).where(
            Speech.transcript == _DISSENT_LINE, Speech.report_id == report.id
        )
    ).one()
    speech.transcript = "Question put, and agreed to."
    scratch_session.commit()
    apply_recorded_dissents([report.id], plan_path, is_commit=False)

    with pytest.raises(HansardWriteCheckError, match="minutes rows of minutes"):
        apply_recorded_dissents([report.id], plan_path, is_commit=True)

    assert len(_get_recorded_dissents(scratch_session)) == _FIRST_REPORT_DISSENT_COUNT


def test_commit_vacuums_the_recorded_dissent_tables(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    _seed_report(scratch_session)

    _dry_run_and_commit([], tmp_path / "plan.json")

    vacuum_recorder = apply_recorded_dissents_script.vacuum_analyze_written_tables
    assert isinstance(vacuum_recorder, _VacuumRecorder)
    assert vacuum_recorder.table_names == [
        [_RECORDED_DISSENT_TABLE_NAME, _RECORDED_DISSENT_MEMBER_TABLE_NAME]
    ]


def test_populate_recorded_dissents_inserts_rows_and_emits_no_delete(
    scratch_session: Session, scratch_engine: Engine
) -> None:
    report = _seed_report(scratch_session)
    assert report.id is not None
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
        populate_recorded_dissents(scratch_session, [report.id])
        scratch_session.commit()
    finally:
        event.remove(scratch_engine, "before_cursor_execute", record_statement)

    effects = {_get_statement_effects(statement) for statement in statements}
    assert (
        "INSERT",
        _RECORDED_DISSENT_MEMBER_TABLE_NAME,
    ) in effects
    assert {verb for verb, _ in effects} <= {"SELECT", "INSERT"}
    assert len(_get_recorded_dissents(scratch_session)) == _FIRST_REPORT_DISSENT_COUNT
    assert (
        scratch_session.exec(
            select(func.count()).select_from(RecordedDissentMember)
        ).one()
        == _DISSENT_LINE_MEMBER_COUNT + _HANDS_LINE_MEMBER_COUNT
    )
