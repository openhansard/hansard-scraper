from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Optional

import pytest
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

import scripts.apply_hand_kept_lapsed_bills as apply_hand_kept_lapsed_bills_script
from crud.bill import CRUDBill
from database.bill import Bill
from enums import ReportType
from exceptions import (
    HansardHandKeptEntryError,
    HansardWriteCheckError,
    HansardWriteTargetError,
)
from schemas.hand_kept_lapsed_bill import HandKeptLapsedBill
from scripts.apply_hand_kept_lapsed_bills import apply_hand_kept_lapsed_bills
from tests.bill_seed import seed_bill_report, seed_stored_bill

_PROTECTED_DATABASE_URL = "postgresql://user:password@localhost:5432/hansard"
_TITLE = "MUSLIMS BILL"
_LAPSED_FIRST_REPORT_ID = "lapsed-first"
_PASSED_FIRST_REPORT_ID = "passed-first"
_LAPSED_FIRST_DAY = datetime(1955, 11, 21)
_LAPSED_LAST_DAY = datetime(1956, 2, 8)
_PASSED_FIRST_DAY = datetime(1956, 10, 3)


class _LogRecorder:
    def __init__(self):
        self.messages: list[str] = []

    def info(self, message: str) -> None:
        self.messages.append(message)


@dataclass(frozen=True)
class _SeededBills:
    lapsed_bill_id: int
    passed_bill_id: int
    unrelated_bill_id: int


def _seed_bills(session: Session) -> _SeededBills:
    lapsed_first_report_id = seed_bill_report(
        session,
        _LAPSED_FIRST_REPORT_ID,
        ReportType.BILL,
        _LAPSED_FIRST_DAY,
        _TITLE,
        ["Bill read a first time."],
    )
    passed_first_report_id = seed_bill_report(
        session,
        _PASSED_FIRST_REPORT_ID,
        ReportType.BILL,
        _PASSED_FIRST_DAY,
        _TITLE,
        ["Bill read a first time."],
    )
    unrelated_report_id = seed_bill_report(
        session,
        "unrelated-first",
        ReportType.BILL,
        _LAPSED_FIRST_DAY,
        "OTHER BILL",
        ["Bill read a first time."],
    )
    return _SeededBills(
        lapsed_bill_id=seed_stored_bill(
            session,
            _TITLE,
            [lapsed_first_report_id],
            _LAPSED_FIRST_DAY,
            _LAPSED_LAST_DAY,
            False,
            None,
        ),
        passed_bill_id=seed_stored_bill(
            session,
            _TITLE,
            [passed_first_report_id],
            _PASSED_FIRST_DAY,
            _PASSED_FIRST_DAY,
            True,
            None,
        ),
        unrelated_bill_id=seed_stored_bill(
            session,
            "OTHER BILL",
            [unrelated_report_id],
            _LAPSED_FIRST_DAY,
            _LAPSED_FIRST_DAY,
            False,
            None,
        ),
    )


def _build_entry() -> HandKeptLapsedBill:
    return HandKeptLapsedBill(
        lapsed_first_report_id=_LAPSED_FIRST_REPORT_ID,
        lapsed_title=_TITLE,
        passed_first_report_id=_PASSED_FIRST_REPORT_ID,
        passed_title=_TITLE,
        reason="Test.",
    )


def _get_stored_passed_bill_id(session: Session, bill_id: int) -> Optional[int]:
    session.expire_all()
    bill = session.get(Bill, bill_id)
    assert bill is not None
    return bill.passed_bill_id


@pytest.fixture
def log_recorder(
    scratch_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> _LogRecorder:
    recorder = _LogRecorder()
    monkeypatch.setattr(apply_hand_kept_lapsed_bills_script, "engine", scratch_engine)
    monkeypatch.setattr(apply_hand_kept_lapsed_bills_script, "logger", recorder)
    return recorder


@pytest.fixture
def seeded_bills(
    scratch_session: Session, monkeypatch: pytest.MonkeyPatch
) -> _SeededBills:
    seeded_bills = _seed_bills(scratch_session)
    monkeypatch.setattr(
        apply_hand_kept_lapsed_bills_script,
        "get_hand_kept_lapsed_bills",
        lambda: [_build_entry()],
    )
    return seeded_bills


def test_dry_run_writes_the_plan_file_and_no_link(
    scratch_session: Session,
    seeded_bills: _SeededBills,
    log_recorder: _LogRecorder,
    tmp_path: Path,
) -> None:
    plan_path = tmp_path / "plan.json"

    apply_hand_kept_lapsed_bills(plan_path, is_commit=False)

    assert str(seeded_bills.passed_bill_id) in plan_path.read_text()
    assert (
        "Plan: 1 listed pairs, 1 to set or change, 0 already stored, 0 stored links to clear"
        in log_recorder.messages
    )
    assert log_recorder.messages[-1] == "Dry run: nothing written"
    assert (
        _get_stored_passed_bill_id(scratch_session, seeded_bills.lapsed_bill_id) is None
    )


def test_commit_stores_the_passed_bill_on_the_lapsed_bill_only(
    scratch_session: Session,
    seeded_bills: _SeededBills,
    log_recorder: _LogRecorder,
    tmp_path: Path,
) -> None:
    plan_path = tmp_path / "plan.json"
    apply_hand_kept_lapsed_bills(plan_path, is_commit=False)

    apply_hand_kept_lapsed_bills(plan_path, is_commit=True)

    assert (
        _get_stored_passed_bill_id(scratch_session, seeded_bills.lapsed_bill_id)
        == seeded_bills.passed_bill_id
    )
    assert (
        _get_stored_passed_bill_id(scratch_session, seeded_bills.passed_bill_id) is None
    )
    assert (
        _get_stored_passed_bill_id(scratch_session, seeded_bills.unrelated_bill_id)
        is None
    )
    assert log_recorder.messages[-1] == "Committed"


def test_commit_on_a_rerun_changes_nothing(
    scratch_session: Session,
    seeded_bills: _SeededBills,
    log_recorder: _LogRecorder,
    tmp_path: Path,
) -> None:
    plan_path = tmp_path / "plan.json"
    apply_hand_kept_lapsed_bills(plan_path, is_commit=False)
    apply_hand_kept_lapsed_bills(plan_path, is_commit=True)
    rows_after_first_run = CRUDBill(scratch_session).get_passed_bill_id_rows()
    log_recorder.messages.clear()

    apply_hand_kept_lapsed_bills(plan_path, is_commit=False)
    apply_hand_kept_lapsed_bills(plan_path, is_commit=True)

    assert (
        "Plan: 1 listed pairs, 0 to set or change, 1 already stored, 0 stored links to clear"
        in log_recorder.messages
    )
    scratch_session.expire_all()
    assert CRUDBill(scratch_session).get_passed_bill_id_rows() == rows_after_first_run


def test_commit_clears_a_stored_link_the_file_does_not_list(
    scratch_session: Session,
    seeded_bills: _SeededBills,
    log_recorder: _LogRecorder,
    tmp_path: Path,
) -> None:
    unrelated_bill = scratch_session.get(Bill, seeded_bills.unrelated_bill_id)
    assert unrelated_bill is not None
    unrelated_bill.passed_bill_id = seeded_bills.passed_bill_id
    scratch_session.commit()
    plan_path = tmp_path / "plan.json"
    apply_hand_kept_lapsed_bills(plan_path, is_commit=False)

    apply_hand_kept_lapsed_bills(plan_path, is_commit=True)

    assert (
        _get_stored_passed_bill_id(scratch_session, seeded_bills.unrelated_bill_id)
        is None
    )
    assert (
        _get_stored_passed_bill_id(scratch_session, seeded_bills.lapsed_bill_id)
        == seeded_bills.passed_bill_id
    )


def test_commit_refuses_a_plan_that_differs_from_the_reviewed_one(
    scratch_session: Session,
    seeded_bills: _SeededBills,
    log_recorder: _LogRecorder,
    tmp_path: Path,
) -> None:
    plan_path = tmp_path / "plan.json"
    apply_hand_kept_lapsed_bills(plan_path, is_commit=False)
    unrelated_bill = scratch_session.get(Bill, seeded_bills.unrelated_bill_id)
    assert unrelated_bill is not None
    unrelated_bill.passed_bill_id = seeded_bills.passed_bill_id
    scratch_session.commit()

    with pytest.raises(HansardWriteCheckError, match="differs from the reviewed plan"):
        apply_hand_kept_lapsed_bills(plan_path, is_commit=True)

    assert (
        _get_stored_passed_bill_id(scratch_session, seeded_bills.lapsed_bill_id) is None
    )


def test_commit_refuses_a_short_write_and_keeps_the_rows(
    scratch_session: Session,
    seeded_bills: _SeededBills,
    log_recorder: _LogRecorder,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    plan_path = tmp_path / "plan.json"
    apply_hand_kept_lapsed_bills(plan_path, is_commit=False)
    monkeypatch.setattr(
        CRUDBill, "set_passed_bill_ids", lambda self, bill_id_to_passed_bill_id: None
    )

    with pytest.raises(HansardWriteCheckError, match="after the write"):
        apply_hand_kept_lapsed_bills(plan_path, is_commit=True)

    scratch_session.rollback()
    assert (
        _get_stored_passed_bill_id(scratch_session, seeded_bills.lapsed_bill_id) is None
    )


def test_a_pair_that_fails_a_check_stops_the_dry_run(
    seeded_bills: _SeededBills,
    log_recorder: _LogRecorder,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(
        apply_hand_kept_lapsed_bills_script,
        "get_hand_kept_lapsed_bills",
        lambda: [
            HandKeptLapsedBill(
                lapsed_first_report_id=_PASSED_FIRST_REPORT_ID,
                lapsed_title=_TITLE,
                passed_first_report_id=_LAPSED_FIRST_REPORT_ID,
                passed_title=_TITLE,
                reason="Test.",
            )
        ],
    )

    with pytest.raises(HansardHandKeptEntryError, match="stored as passed"):
        apply_hand_kept_lapsed_bills(tmp_path / "plan.json", is_commit=False)

    assert not (tmp_path / "plan.json").exists()


def test_commit_refuses_the_protected_port_before_any_row_is_written(
    scratch_session: Session,
    seeded_bills: _SeededBills,
    log_recorder: _LogRecorder,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    plan_path = tmp_path / "plan.json"
    apply_hand_kept_lapsed_bills(plan_path, is_commit=False)
    monkeypatch.setattr(
        apply_hand_kept_lapsed_bills_script,
        "settings",
        SimpleNamespace(database_url=_PROTECTED_DATABASE_URL),
    )

    with pytest.raises(HansardWriteTargetError, match="local port 5432"):
        apply_hand_kept_lapsed_bills(plan_path, is_commit=True)

    assert (
        _get_stored_passed_bill_id(scratch_session, seeded_bills.lapsed_bill_id) is None
    )


def test_a_passed_bill_cannot_be_deleted_while_a_lapsed_bill_points_at_it(
    scratch_session: Session, seeded_bills: _SeededBills
) -> None:
    lapsed_bill = scratch_session.get(Bill, seeded_bills.lapsed_bill_id)
    assert lapsed_bill is not None
    lapsed_bill.passed_bill_id = seeded_bills.passed_bill_id
    scratch_session.commit()

    with pytest.raises(IntegrityError, match="passed_bill_id"):
        CRUDBill(scratch_session).delete_by_ids([seeded_bills.passed_bill_id])
        scratch_session.commit()
    scratch_session.rollback()
