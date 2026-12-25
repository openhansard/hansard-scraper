from datetime import datetime
from types import SimpleNamespace

import pytest
from sqlalchemy.engine import Engine
from sqlmodel import Session, select

import populate.budget_reports as populate_budget_reports_module
import scripts.apply_budget_reports as apply_budget_reports_script
from crud.budget_line import CRUDBudgetLine
from crud.budget_report import CRUDBudgetReport
from database.bill import Bill
from database.budget import BudgetReport
from enums import (
    BillClass,
    BillReportRole,
    BudgetReportKind,
    ReportType,
    SpeechKind,
)
from exceptions import (
    HansardHandKeptEntryError,
    HansardWriteCheckError,
    HansardWriteTargetError,
)
from schemas.hand_kept_budget_kind import HandKeptBudgetKind
from scripts.apply_budget_reports import apply_budget_reports
from tests.bill_seed import seed_bill
from tests.put_forward_seed import seed_report

_PROTECTED_DATABASE_URL = "postgresql://user:password@localhost:5432/hansard"
_VOTE_LINE = (
    "The sum of $20,035,377,700 for Head O ordered to stand part of the Main Estimates."
)
_STORED_REPORT_COUNT = 2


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
    monkeypatch.setattr(apply_budget_reports_script, "engine", scratch_engine)
    monkeypatch.setattr(apply_budget_reports_script, "logger", recorder)
    monkeypatch.setattr(
        apply_budget_reports_script, "vacuum_analyze_written_tables", lambda *_: None
    )
    monkeypatch.setattr(
        populate_budget_reports_module, "get_hand_kept_budget_kinds", list
    )
    return recorder


@pytest.fixture
def seeded_reports(scratch_session: Session) -> None:
    seed_report(
        scratch_session,
        "budget-1#",
        ReportType.BUDGET,
        datetime(2026, 3, 2),
        "Committee of Supply – Head O",
        [(_VOTE_LINE, SpeechKind.SPEECH, None)],
    )
    bill_report_id = seed_report(
        scratch_session,
        "bill-1#",
        ReportType.BILL,
        datetime(2026, 3, 6),
        "SUPPLY BILL",
        [("Read a Second time.", SpeechKind.SPEECH, None)],
    )
    bill_id = seed_bill(
        scratch_session, "SUPPLY BILL", {bill_report_id: BillReportRole.READING}
    )
    bill = scratch_session.get_one(Bill, bill_id)
    bill.bill_class = BillClass.SUPPLY
    scratch_session.add(bill)
    scratch_session.commit()


def test_dry_run_logs_the_plan_and_writes_nothing(
    scratch_session: Session, log_recorder: _LogRecorder, seeded_reports: None
) -> None:
    apply_budget_reports(is_commit=False)

    assert "FY2026: 1 reports of a main Budget, 2 rows" in log_recorder.messages
    assert "HEAD_VOTE none: 1 budget lines" in log_recorder.messages
    assert log_recorder.messages[-1] == "Dry run: nothing written"
    assert CRUDBudgetReport(scratch_session).get_rows() == []


def test_commit_writes_both_tables_and_a_dry_run_after_it_shows_no_difference(
    scratch_session: Session, log_recorder: _LogRecorder, seeded_reports: None
) -> None:
    apply_budget_reports(is_commit=True)
    apply_budget_reports(is_commit=False)

    assert [
        (row.sprs_report_id, row.financial_year, row.kind, row.head_code)
        for row in CRUDBudgetReport(scratch_session).get_rows()
    ] == [
        ("bill-1#", 2026, BudgetReportKind.SUPPLY_BILL, None),
        ("budget-1#", 2026, BudgetReportKind.HEAD_DEBATE, "O"),
    ]
    assert [
        (row.sprs_report_id, row.head_code, row.amount_printed)
        for row in CRUDBudgetLine(scratch_session).get_rows()
    ] == [("budget-1#", "O", "$20,035,377,700")]
    for label in ("Budget reports", "Budget lines"):
        assert (
            f"{label}: 0 to add, 0 to remove, 0 to change; involved: none"
            in log_recorder.messages
        )


def test_a_dry_run_shows_a_stored_report_that_lacks_its_period(
    scratch_session: Session, log_recorder: _LogRecorder
) -> None:
    seed_report(
        scratch_session,
        "budget-1#",
        ReportType.BUDGET,
        datetime(2006, 3, 8),
        "Estimates",
        [
            (
                "The Estimates for the financial year 1st April, 2006 to 31st March, 2007.",
                SpeechKind.SPEECH,
                None,
            )
        ],
    )
    scratch_session.commit()
    apply_budget_reports(is_commit=True)
    stored_report = scratch_session.exec(select(BudgetReport)).one()
    assert stored_report.period_printed == "1st April, 2006 to 31st March, 2007"
    stored_report.period_printed = None
    scratch_session.add(stored_report)
    scratch_session.commit()
    log_recorder.messages.clear()

    apply_budget_reports(is_commit=False)

    assert (
        "Budget reports: 0 to add, 0 to remove, 1 to change; involved: budget-1#"
        in log_recorder.messages
    )


def test_a_hand_kept_id_with_no_stored_report_stops_the_plan(
    log_recorder: _LogRecorder,
    monkeypatch: pytest.MonkeyPatch,
    seeded_reports: None,
) -> None:
    monkeypatch.setattr(
        populate_budget_reports_module,
        "get_hand_kept_budget_kinds",
        lambda: [
            HandKeptBudgetKind(
                sprs_report_id="budget-9#", kind=None, reason="A supplementary vote."
            )
        ],
    )

    with pytest.raises(HansardHandKeptEntryError, match="budget-9#"):
        apply_budget_reports(is_commit=False)


def test_commit_refuses_the_protected_port_before_any_row_is_written(
    scratch_session: Session,
    log_recorder: _LogRecorder,
    monkeypatch: pytest.MonkeyPatch,
    seeded_reports: None,
) -> None:
    monkeypatch.setattr(
        apply_budget_reports_script,
        "settings",
        SimpleNamespace(database_url=_PROTECTED_DATABASE_URL),
    )

    with pytest.raises(HansardWriteTargetError, match="local port 5432"):
        apply_budget_reports(is_commit=True)

    assert CRUDBudgetReport(scratch_session).get_rows() == []


def test_commit_refuses_a_short_delete_count_and_keeps_the_rows(
    scratch_session: Session,
    log_recorder: _LogRecorder,
    monkeypatch: pytest.MonkeyPatch,
    seeded_reports: None,
) -> None:
    apply_budget_reports(is_commit=True)
    real_delete_all = CRUDBudgetReport.delete_all

    def delete_all_one_short(self: CRUDBudgetReport) -> int:
        return real_delete_all(self) - 1

    monkeypatch.setattr(CRUDBudgetReport, "delete_all", delete_all_one_short)

    with pytest.raises(
        HansardWriteCheckError, match="Deleted 1 budget reports, read 2"
    ):
        apply_budget_reports(is_commit=True)

    assert len(CRUDBudgetReport(scratch_session).get_rows()) == _STORED_REPORT_COUNT


def test_commit_gives_a_debate_with_no_number_the_number_of_its_body(
    scratch_session: Session, log_recorder: _LogRecorder
) -> None:
    for sprs_report_id, transcript in (
        ("budget-1#", "Head 56 -"),
        ("budget-2#", "Sir, I beg to move."),
    ):
        seed_report(
            scratch_session,
            sprs_report_id,
            ReportType.BUDGET,
            datetime(1971, 3, 8),
            "BUDGET, MINISTRY OF EDUCATION",
            [(transcript, SpeechKind.SPEECH, None)],
        )
    scratch_session.commit()

    apply_budget_reports(is_commit=True)

    assert [row.head_code for row in CRUDBudgetReport(scratch_session).get_rows()] == [
        "56",
        "56",
    ]


def test_commit_refuses_a_line_that_was_not_stored(
    scratch_session: Session,
    log_recorder: _LogRecorder,
    monkeypatch: pytest.MonkeyPatch,
    seeded_reports: None,
) -> None:
    monkeypatch.setattr(CRUDBudgetLine, "add_many", lambda *_: None)

    with pytest.raises(HansardWriteCheckError, match="Stored budget lines"):
        apply_budget_reports(is_commit=True)

    scratch_session.rollback()
    assert CRUDBudgetReport(scratch_session).get_rows() == []
