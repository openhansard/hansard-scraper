from datetime import datetime
from types import SimpleNamespace

import pytest
from sqlalchemy.engine import Engine
from sqlmodel import Session

import scripts.apply_amendments as apply_amendments_script
from crud.amendment import CRUDAmendment
from enums import ReportType, SpeechKind
from exceptions import HansardWriteTargetError
from scripts.apply_amendments import apply_amendments
from tests.put_forward_seed import seed_report, seed_speaker

_PROTECTED_DATABASE_URL = "postgresql://user:password@localhost:5432/hansard"


class _LogRecorder:
    def __init__(self):
        self.messages: list[str] = []

    def info(self, message: str) -> None:
        self.messages.append(message)


@pytest.fixture
def log_recorder(
    scratch_engine: Engine, scratch_session: Session, monkeypatch: pytest.MonkeyPatch
) -> _LogRecorder:
    recorder = _LogRecorder()
    monkeypatch.setattr(apply_amendments_script, "engine", scratch_engine)
    monkeypatch.setattr(apply_amendments_script, "logger", recorder)
    monkeypatch.setattr(
        apply_amendments_script, "vacuum_analyze_written_tables", lambda *_: None
    )
    monkeypatch.setattr("populate.amendments.get_hand_read_amendments", lambda: ())
    monkeypatch.setattr("populate.amendments.get_hand_read_motion_results", lambda: ())
    seed_report(
        scratch_session,
        "bill-1#",
        ReportType.BILL,
        datetime(2026, 11, 9),
        "A BILL",
        [
            ("Bill considered in Committee.", SpeechKind.PROCEDURAL, None),
            (
                "Sir, I beg to move the amendment.",
                SpeechKind.SPEECH,
                seed_speaker(scratch_session, "Louis Ng Kok Kwang"),
            ),
            ("In page 5: to leave out line 8.", SpeechKind.PROCEDURAL, None),
            ("Amendment agreed to.", SpeechKind.PROCEDURAL, None),
        ],
    )
    return recorder


def test_dry_run_logs_the_plan_and_writes_nothing(
    scratch_session: Session, log_recorder: _LogRecorder
) -> None:
    apply_amendments(is_commit=False)

    assert "BILL amendments AGREED: 1" in log_recorder.messages
    assert "Amendments: 1 to add, 0 to remove, 0 unchanged" in log_recorder.messages
    assert log_recorder.messages[-1] == "Dry run: nothing written"
    assert CRUDAmendment(scratch_session).get_rows() == []


def test_commit_stores_the_plan_and_a_rerun_changes_nothing(
    scratch_session: Session, log_recorder: _LogRecorder
) -> None:
    apply_amendments(is_commit=True)
    apply_amendments(is_commit=True)

    assert "Amendments: 0 to add, 0 to remove, 1 unchanged" in log_recorder.messages
    assert len(CRUDAmendment(scratch_session).get_rows()) == 1


def test_commit_refuses_a_protected_write_target(
    scratch_session: Session,
    log_recorder: _LogRecorder,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        apply_amendments_script,
        "settings",
        SimpleNamespace(database_url=_PROTECTED_DATABASE_URL),
    )

    with pytest.raises(HansardWriteTargetError):
        apply_amendments(is_commit=True)

    assert CRUDAmendment(scratch_session).get_rows() == []
