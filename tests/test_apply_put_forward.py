from datetime import datetime
from types import SimpleNamespace

import pytest
from sqlalchemy.engine import Engine
from sqlmodel import Session

import scripts.apply_put_forward as apply_put_forward_script
from crud.put_forward import CRUDPutForward
from enums import PutForwardKind, ReportType, SpeechKind
from exceptions import HansardWriteCheckError, HansardWriteTargetError
from scripts.apply_put_forward import apply_put_forward
from tests.put_forward_seed import (
    MATTER_LINE,
    MOTION_LINE,
    seed_report,
    seed_speaker,
)

_PROTECTED_DATABASE_URL = "postgresql://user:password@localhost:5432/hansard"
_STORED_ROW_COUNT = 2


class _LogRecorder:
    def __init__(self):
        self.messages: list[str] = []

    def info(self, message: str) -> None:
        self.messages.append(message)


@pytest.fixture
def log_recorder(
    scratch_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> _LogRecorder:
    recorder = _LogRecorder()
    monkeypatch.setattr(apply_put_forward_script, "engine", scratch_engine)
    monkeypatch.setattr(apply_put_forward_script, "logger", recorder)
    monkeypatch.setattr(
        apply_put_forward_script, "vacuum_analyze_written_tables", lambda *_: None
    )
    return recorder


@pytest.fixture
def report_ids(scratch_session: Session) -> list[int]:
    speaker_id = seed_speaker(scratch_session, "Louis Ng Kok Kwang")
    motion_id = seed_report(
        scratch_session,
        "motion-1#",
        ReportType.MOTION,
        datetime(2020, 3, 6),
        "REVIEW OF THE MATTER",
        [(MOTION_LINE, SpeechKind.SPEECH, speaker_id)],
    )
    matter_id = seed_report(
        scratch_session,
        "matter-adj-1#",
        ReportType.ADJOURNMENT_MATTER,
        datetime(2020, 3, 6),
        "A MATTER",
        [
            (
                "Mr Speaker, Sir, I beg to move, That Parliament do now adjourn.",
                SpeechKind.SPEECH,
                None,
            ),
            (MATTER_LINE, SpeechKind.SPEECH, speaker_id),
        ],
    )
    return [motion_id, matter_id]


def test_dry_run_logs_the_plan_and_writes_nothing(
    scratch_session: Session, log_recorder: _LogRecorder, report_ids: list[int]
) -> None:
    apply_put_forward([], is_commit=False)

    assert "MOTION MOVER SPEECH_LINK: 1 put forwards" in log_recorder.messages
    assert "Put forwards with no speaker: 0" in log_recorder.messages
    assert log_recorder.messages[-1] == "Dry run: nothing written"
    assert CRUDPutForward(scratch_session).get_rows() == []


def test_commit_writes_the_planned_rows_and_a_dry_run_after_it_shows_no_difference(
    scratch_session: Session, log_recorder: _LogRecorder, report_ids: list[int]
) -> None:
    apply_put_forward([], is_commit=True)
    apply_put_forward([], is_commit=False)

    assert {
        put_forward_row.kind
        for put_forward_row in CRUDPutForward(scratch_session).get_rows()
    } == {PutForwardKind.MOTION, PutForwardKind.ADJOURNMENT_MATTER}
    assert (
        "Put forwards: 0 to add, 0 to remove, 0 to change; involved: none"
        in log_recorder.messages
    )


def test_commit_with_report_ids_writes_only_those_reports(
    scratch_session: Session, log_recorder: _LogRecorder, report_ids: list[int]
) -> None:
    apply_put_forward([report_ids[1]], is_commit=True)

    assert [
        put_forward_row.kind
        for put_forward_row in CRUDPutForward(scratch_session).get_rows()
    ] == [PutForwardKind.ADJOURNMENT_MATTER]


def test_commit_refuses_the_protected_port_before_any_row_is_written(
    scratch_session: Session,
    log_recorder: _LogRecorder,
    monkeypatch: pytest.MonkeyPatch,
    report_ids: list[int],
) -> None:
    monkeypatch.setattr(
        apply_put_forward_script,
        "settings",
        SimpleNamespace(database_url=_PROTECTED_DATABASE_URL),
    )

    with pytest.raises(HansardWriteTargetError, match="local port 5432"):
        apply_put_forward([], is_commit=True)

    assert CRUDPutForward(scratch_session).get_rows() == []


def test_commit_refuses_a_short_delete_count_and_keeps_the_rows(
    scratch_session: Session,
    log_recorder: _LogRecorder,
    monkeypatch: pytest.MonkeyPatch,
    report_ids: list[int],
) -> None:
    apply_put_forward([], is_commit=True)
    real_delete_all = CRUDPutForward.delete_all

    def delete_all_one_short(self: CRUDPutForward) -> int:
        return real_delete_all(self) - 1

    monkeypatch.setattr(CRUDPutForward, "delete_all", delete_all_one_short)

    with pytest.raises(HansardWriteCheckError, match="Deleted 1 put forwards, read 2"):
        apply_put_forward([], is_commit=True)

    assert len(CRUDPutForward(scratch_session).get_rows()) == _STORED_ROW_COUNT
