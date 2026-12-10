from dataclasses import dataclass
from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Optional

import pytest
from sqlalchemy import event
from sqlalchemy.engine import Connection, Engine
from sqlmodel import Session, col, select

import populate.report_asker_repeats as report_asker_repeats_module
import scripts.apply_report_asker_repeats as apply_report_asker_repeats_script
import scripts.apply_report_askers as apply_report_askers_script
from crud.report_asker_repeat import CRUDReportAskerRepeat
from database.person import Person
from database.report import Report
from database.report_asker import ReportAsker
from database.report_asker_repeat import ReportAskerRepeat
from database.speaker import Speaker
from database.speech import Speech
from enums import (
    RepeatKind,
    RepeatRule,
    ReportAskerSource,
    ReportType,
    ReportVersion,
    SpeechKind,
)
from exceptions import HansardWriteCheckError, HansardWriteTargetError
from populate.report_asker_repeats import (
    get_report_asker_repeat_plan,
    populate_report_asker_repeats,
    write_report_asker_repeat_plan,
)
from schemas.hand_kept_question_repeat import HandKeptQuestionRepeat
from scripts.apply_report_asker_repeats import apply_report_asker_repeats
from scripts.apply_report_askers import apply_report_askers

_PARLIAMENT_NUMBER = 14
_FIRST_SITTING_DATE = datetime(2025, 4, 2)
_QUESTION = (
    "To ask the Minister for Health whether the wait for a polyclinic appointment "
    "has changed since the last review of the appointment system."
)
_DEFERRAL = "Sir, I ask that this question be deferred."
_ANSWER = " ".join(["word"] * 40)
_PROTECTED_DATABASE_URL = "postgresql://user:password@localhost:5432/hansard"
_DAYS_APART = 7
_PLAN_LOG = (
    "Plan: 1 report asker repeats for 1 credits of 1 people;"
    " by rule: SAME_TEXT 1; by kind: DEFERRED 1"
)


@dataclass(frozen=True)
class _SeededReports:
    person_id: int
    first_report: Report
    second_report: Report
    first_credit: ReportAsker
    second_credit: ReportAsker
    first_report_id: int
    second_report_id: int
    first_credit_id: int
    second_credit_id: int


class _LogRecorder:
    def __init__(self):
        self.messages: list[str] = []

    def info(self, message: str) -> None:
        self.messages.append(message)


def _build_report(report_id: str, sitting_date: datetime) -> Report:
    return Report(
        volumeNo=_PARLIAMENT_NUMBER,
        parlNo=_PARLIAMENT_NUMBER,
        sittingNo=None,
        sittingDate=sitting_date,
        sno=1,
        original_title="Polyclinic Waiting Times",
        title="Polyclinic Waiting Times",
        reportId=report_id,
        reportType=ReportType.ORAL_ANSWER,
        content=None,
        htmlFileName=None,
        reportVersion=ReportVersion.SPRS3,
    )


def _build_speech(
    report: Report,
    ordinal: int,
    speaker: str,
    speaker_id: Optional[int],
    transcript: str,
) -> Speech:
    assert report.id is not None
    return Speech(
        ordinal=ordinal,
        speaker=speaker,
        transcript=transcript,
        kind=SpeechKind.SPEECH,
        speaker_id=speaker_id,
        sitting_date=report.sitting_date,
        report_type=report.report_type,
        report_id=report.id,
    )


def _build_credit(report: Report, speaker: Speaker) -> ReportAsker:
    assert report.id is not None
    return ReportAsker(
        ordinal=1,
        printed_name="Mr Louis Chua",
        source=ReportAskerSource.TO_ASK_LINE,
        report_id=report.id,
        speaker_id=speaker.id,
    )


def _seed_reports(session: Session) -> _SeededReports:
    person = Person(canonical_name="Louis Chua")
    session.add(person)
    session.flush()
    speaker = Speaker(
        name="Louis Chua",
        party="WP",
        is_legislative_assembly=False,
        parliament_number=_PARLIAMENT_NUMBER,
        person_id=person.id,
    )
    first_report = _build_report("first", _FIRST_SITTING_DATE)
    second_report = _build_report(
        "second", _FIRST_SITTING_DATE + timedelta(days=_DAYS_APART)
    )
    session.add_all([speaker, first_report, second_report])
    session.flush()
    session.add_all(
        [
            _build_speech(first_report, 1, "Mr Louis Chua", speaker.id, _QUESTION),
            _build_speech(first_report, 2, "The Minister for Health", None, _DEFERRAL),
            _build_speech(second_report, 1, "Mr Louis Chua", speaker.id, _QUESTION),
            _build_speech(second_report, 2, "The Minister for Health", None, _ANSWER),
        ]
    )
    first_credit = _build_credit(first_report, speaker)
    second_credit = _build_credit(second_report, speaker)
    session.add_all([first_credit, second_credit])
    session.commit()
    assert person.id is not None
    assert first_report.id is not None
    assert second_report.id is not None
    assert first_credit.id is not None
    assert second_credit.id is not None
    return _SeededReports(
        person.id,
        first_report,
        second_report,
        first_credit,
        second_credit,
        first_report.id,
        second_report.id,
        first_credit.id,
        second_credit.id,
    )


def _get_stored_rows(session: Session) -> list[tuple]:
    session.expire_all()
    return [
        (row.report_asker_id, row.kept_report_id, row.rule, row.kind)
        for row in CRUDReportAskerRepeat(session).get_rows()
    ]


def _build_expected_rows(seeded_reports: _SeededReports) -> list[tuple]:
    return [
        (
            seeded_reports.first_credit_id,
            seeded_reports.second_report_id,
            RepeatRule.SAME_TEXT,
            RepeatKind.DEFERRED,
        )
    ]


@pytest.fixture(autouse=True)
def _use_no_hand_kept_repeats(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        report_asker_repeats_module, "get_hand_kept_question_repeats", lambda: []
    )


@pytest.fixture
def log_recorder(
    scratch_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> _LogRecorder:
    recorder = _LogRecorder()
    monkeypatch.setattr(apply_report_asker_repeats_script, "engine", scratch_engine)
    monkeypatch.setattr(apply_report_asker_repeats_script, "logger", recorder)
    monkeypatch.setattr(apply_report_askers_script, "engine", scratch_engine)
    return recorder


def test_dry_run_logs_the_plan_and_writes_nothing(
    scratch_session: Session, log_recorder: _LogRecorder
) -> None:
    _seed_reports(scratch_session)

    apply_report_asker_repeats(is_commit=False)

    assert _PLAN_LOG in log_recorder.messages
    assert log_recorder.messages[-1] == "Dry run: nothing written"
    assert _get_stored_rows(scratch_session) == []


def test_commit_marks_the_credit_whose_question_is_held_in_the_answered_report(
    scratch_session: Session, log_recorder: _LogRecorder
) -> None:
    seeded_reports = _seed_reports(scratch_session)

    apply_report_asker_repeats(is_commit=True)

    assert log_recorder.messages[-1] == "Committed"
    assert _get_stored_rows(scratch_session) == _build_expected_rows(seeded_reports)


def test_commit_on_a_rerun_leaves_the_same_rows(
    scratch_session: Session, log_recorder: _LogRecorder
) -> None:
    seeded_reports = _seed_reports(scratch_session)
    apply_report_asker_repeats(is_commit=True)

    apply_report_asker_repeats(is_commit=True)

    assert _get_stored_rows(scratch_session) == _build_expected_rows(seeded_reports)


def test_a_question_asked_by_the_same_member_far_apart_is_not_marked(
    scratch_session: Session, log_recorder: _LogRecorder
) -> None:
    seeded_reports = _seed_reports(scratch_session)
    seeded_reports.second_report.sitting_date = _FIRST_SITTING_DATE + timedelta(days=60)
    scratch_session.commit()

    apply_report_asker_repeats(is_commit=True)

    assert _get_stored_rows(scratch_session) == []


def test_commit_refuses_the_protected_port_before_any_row_is_written(
    scratch_session: Session,
    log_recorder: _LogRecorder,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _seed_reports(scratch_session)
    monkeypatch.setattr(
        apply_report_asker_repeats_script,
        "settings",
        SimpleNamespace(database_url=_PROTECTED_DATABASE_URL),
    )

    with pytest.raises(HansardWriteTargetError, match="local port 5432"):
        apply_report_asker_repeats(is_commit=True)

    assert _get_stored_rows(scratch_session) == []


def test_commit_refuses_stored_rows_that_differ_from_the_plan(
    scratch_session: Session,
    log_recorder: _LogRecorder,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _seed_reports(scratch_session)
    monkeypatch.setattr(CRUDReportAskerRepeat, "add_many", lambda self, rows: None)

    with pytest.raises(
        HansardWriteCheckError, match="Stored 0 report asker repeats, the plan has 1"
    ):
        apply_report_asker_repeats(is_commit=True)


def test_the_plan_refuses_a_hand_kept_repeat_that_matches_no_stored_question(
    scratch_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed_reports(scratch_session)
    monkeypatch.setattr(
        report_asker_repeats_module,
        "get_hand_kept_question_repeats",
        lambda: [
            HandKeptQuestionRepeat(
                person_id=1,
                first_report_id="first",
                first_question_position=1,
                second_report_id="missing",
                second_question_position=1,
                reason="the second print has a different wording",
                source="Official Report, 2 April 2025",
            )
        ],
    )

    with pytest.raises(HansardWriteCheckError, match="reports first and missing"):
        get_report_asker_repeat_plan(scratch_session)


def test_a_hand_kept_repeat_marks_a_credit_whose_question_is_worded_differently(
    scratch_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    seeded_reports = _seed_reports(scratch_session)
    for speech in scratch_session.exec(
        select(Speech).where(col(Speech.report_id) == seeded_reports.first_report_id)
    ).all():
        if speech.ordinal == 1:
            speech.transcript = _QUESTION.replace("polyclinic", "hospital")
    scratch_session.commit()
    monkeypatch.setattr(
        report_asker_repeats_module,
        "get_hand_kept_question_repeats",
        lambda: [
            HandKeptQuestionRepeat(
                person_id=seeded_reports.person_id,
                first_report_id="first",
                first_question_position=1,
                second_report_id="second",
                second_question_position=1,
                reason="the second print words the question differently",
                source="Official Report, 9 April 2025",
            )
        ],
    )

    write_report_asker_repeat_plan(
        scratch_session, get_report_asker_repeat_plan(scratch_session)
    )

    assert _get_stored_rows(scratch_session) == [
        (
            seeded_reports.first_credit_id,
            seeded_reports.second_report_id,
            RepeatRule.HAND_KEPT,
            RepeatKind.DEFERRED,
        )
    ]


def test_the_write_function_stores_the_planned_rows(
    scratch_session: Session,
) -> None:
    seeded_reports = _seed_reports(scratch_session)

    write_report_asker_repeat_plan(
        scratch_session, get_report_asker_repeat_plan(scratch_session)
    )
    scratch_session.commit()

    assert _get_stored_rows(scratch_session) == _build_expected_rows(seeded_reports)


def test_rewriting_the_askers_of_one_report_draws_its_repeat_rows_again(
    scratch_session: Session, log_recorder: _LogRecorder
) -> None:
    seeded_reports = _seed_reports(scratch_session)
    apply_report_asker_repeats(is_commit=True)

    apply_report_askers([seeded_reports.second_report_id], is_commit=True)

    assert _get_stored_rows(scratch_session) == _build_expected_rows(seeded_reports)


def test_rewriting_every_asker_draws_the_repeat_rows_again(
    scratch_session: Session, log_recorder: _LogRecorder
) -> None:
    seeded_reports = _seed_reports(scratch_session)
    apply_report_asker_repeats(is_commit=True)

    apply_report_askers([], is_commit=True)

    scratch_session.expire_all()
    stored_repeats = CRUDReportAskerRepeat(scratch_session).get_rows()
    credit_id_to_report_id = {
        credit.id: credit.report_id
        for credit in scratch_session.exec(select(ReportAsker)).all()
    }
    assert [
        (
            credit_id_to_report_id[stored_repeat.report_asker_id],
            stored_repeat.kept_report_id,
            stored_repeat.rule,
            stored_repeat.kind,
        )
        for stored_repeat in stored_repeats
    ] == [
        (
            seeded_reports.first_report_id,
            seeded_reports.second_report_id,
            RepeatRule.SAME_TEXT,
            RepeatKind.DEFERRED,
        )
    ]


def test_populate_inserts_the_mark_of_a_new_report_and_issues_no_delete(
    scratch_engine: Engine, scratch_session: Session
) -> None:
    seeded_reports = _seed_reports(scratch_session)
    statements: list[str] = []

    def record_statement(
        connection: Connection,
        cursor: object,
        statement: str,
        parameters: object,
        context: object,
        is_many: bool,
    ) -> None:
        statements.append(statement)

    event.listen(scratch_engine, "before_cursor_execute", record_statement)
    try:
        populate_report_asker_repeats(
            scratch_session, [seeded_reports.second_report_id]
        )
        scratch_session.commit()
    finally:
        event.remove(scratch_engine, "before_cursor_execute", record_statement)

    assert any(
        statement.startswith("INSERT INTO report_asker_repeat")
        for statement in statements
    )
    assert not [
        statement
        for statement in statements
        if statement.lstrip().upper().startswith(("DELETE", "UPDATE"))
    ]
    assert _get_stored_rows(scratch_session) == _build_expected_rows(seeded_reports)


def test_populate_leaves_a_credit_that_already_has_a_mark_alone(
    scratch_session: Session,
) -> None:
    seeded_reports = _seed_reports(scratch_session)
    stored_report_asker_repeats = [
        ReportAskerRepeat(
            rule=RepeatRule.HAND_KEPT,
            kind=RepeatKind.CONTINUED,
            report_asker_id=seeded_reports.first_credit_id,
            kept_report_id=seeded_reports.second_report_id,
        )
    ]
    CRUDReportAskerRepeat(scratch_session).add_many(stored_report_asker_repeats)
    scratch_session.commit()

    populate_report_asker_repeats(scratch_session, [seeded_reports.second_report_id])
    scratch_session.commit()

    assert _get_stored_rows(scratch_session) == [
        (
            seeded_reports.first_credit_id,
            seeded_reports.second_report_id,
            RepeatRule.HAND_KEPT,
            RepeatKind.CONTINUED,
        )
    ]


def test_populate_marks_a_credit_that_a_later_report_cites_by_date(
    scratch_session: Session,
) -> None:
    seeded_reports = _seed_reports(scratch_session)
    for speech in scratch_session.exec(
        select(Speech).where(col(Speech.report_id) == seeded_reports.second_report_id)
    ).all():
        if speech.ordinal == 1:
            speech.transcript = _QUESTION.replace("polyclinic", "hospital")
    scratch_session.add(
        _build_speech(
            seeded_reports.second_report,
            3,
            "The Minister for Health",
            None,
            "The Question stood on the Order Paper of 2nd April, 2025.",
        )
    )
    scratch_session.commit()

    populate_report_asker_repeats(scratch_session, [seeded_reports.second_report_id])
    scratch_session.commit()

    assert _get_stored_rows(scratch_session) == [
        (
            seeded_reports.first_credit_id,
            seeded_reports.second_report_id,
            RepeatRule.CITATION,
            RepeatKind.DEFERRED,
        )
    ]


def test_populate_counts_a_mark_between_two_stored_reports_as_left_for_a_supervised_run(
    scratch_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    person = Person(canonical_name="Louis Chua")
    scratch_session.add(person)
    scratch_session.flush()
    speaker = Speaker(
        name="Louis Chua",
        party="WP",
        is_legislative_assembly=False,
        parliament_number=_PARLIAMENT_NUMBER,
        person_id=person.id,
    )
    scratch_session.add(speaker)
    reports = [
        _build_report(report_id, _FIRST_SITTING_DATE + timedelta(days=days))
        for report_id, days in (("old", 0), ("new", 28), ("answered", 56))
    ]
    scratch_session.add_all(reports)
    scratch_session.flush()
    for report in reports:
        scratch_session.add(
            _build_speech(report, 1, "Mr Louis Chua", speaker.id, _QUESTION)
        )
        scratch_session.add(
            _build_speech(
                report,
                2,
                "The Minister for Health",
                None,
                _ANSWER if report.report_id == "answered" else _DEFERRAL,
            )
        )
        scratch_session.add(_build_credit(report, speaker))
    scratch_session.commit()
    new_report = reports[1]
    assert new_report.id is not None
    recorder = _LogRecorder()
    monkeypatch.setattr(report_asker_repeats_module, "logger", recorder)

    populate_report_asker_repeats(scratch_session, [new_report.id])
    scratch_session.commit()

    assert [row[1] for row in _get_stored_rows(scratch_session)] == [reports[2].id]
    assert recorder.messages == [
        "Report asker repeats: added 1 rows, left 1 for a supervised run"
    ]


def test_populate_adds_nothing_for_a_report_without_a_credit(
    scratch_session: Session,
) -> None:
    seeded_reports = _seed_reports(scratch_session)
    scratch_session.delete(seeded_reports.second_credit)
    scratch_session.commit()

    populate_report_asker_repeats(scratch_session, [seeded_reports.second_report_id])
    scratch_session.commit()

    assert _get_stored_rows(scratch_session) == []
    assert scratch_session.exec(select(ReportAskerRepeat)).all() == []
