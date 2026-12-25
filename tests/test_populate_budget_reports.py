from datetime import datetime

import pytest
from sqlmodel import Session

import populate.budget_reports as populate_budget_reports_module
from crud.budget_line import CRUDBudgetLine
from crud.budget_report import CRUDBudgetReport
from database.bill import Bill
from database.budget import BudgetLine
from enums import (
    BillClass,
    BillReportRole,
    BudgetReportKind,
    ReportType,
    SpeechKind,
)
from populate.budget_reports import BudgetRefresh, populate_budget_reports
from tests.bill_seed import seed_bill
from tests.put_forward_seed import seed_report

_VOTE_LINE = (
    "The sum of $20,035,377,700 for Head O ordered to stand part of the Main Estimates."
)
_UNREAD_LINE = "The sum ot $100 for Head O ordered to stand part of the Main Estimates."


@pytest.fixture
def report_ids(scratch_session: Session) -> list[int]:
    return [
        seed_report(
            scratch_session,
            "budget-1#",
            ReportType.BUDGET,
            datetime(2026, 3, 2),
            "Committee of Supply – Head O",
            [
                (_VOTE_LINE, SpeechKind.SPEECH, None),
                (_UNREAD_LINE, SpeechKind.SPEECH, None),
            ],
        ),
        seed_report(
            scratch_session,
            "motion-1#",
            ReportType.MOTION,
            datetime(2026, 3, 2),
            "Committee of Supply – Head O",
            [(_VOTE_LINE, SpeechKind.SPEECH, None)],
        ),
    ]


def test_a_second_run_adds_nothing(
    scratch_session: Session, report_ids: list[int]
) -> None:
    first_refresh = populate_budget_reports(scratch_session, report_ids)
    second_refresh = populate_budget_reports(scratch_session, report_ids)

    assert first_refresh == second_refresh == BudgetRefresh([report_ids[0]], None)
    assert [
        (row.sprs_report_id, row.financial_year, row.kind)
        for row in CRUDBudgetReport(scratch_session).get_rows()
    ] == [("budget-1#", 2026, BudgetReportKind.HEAD_DEBATE)]
    assert len(CRUDBudgetLine(scratch_session).get_rows()) == 1


def test_the_daily_step_stores_the_period_of_an_estimates_report(
    scratch_session: Session,
) -> None:
    report_id = seed_report(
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

    populate_budget_reports(scratch_session, [report_id])

    assert [
        row.period_printed for row in CRUDBudgetReport(scratch_session).get_rows()
    ] == ["1st April, 2006 to 31st March, 2007"]


def test_a_failure_adds_no_budget_row_and_leaves_the_transaction_usable(
    scratch_session: Session, monkeypatch: pytest.MonkeyPatch, report_ids: list[int]
) -> None:
    def add_nothing_and_fail(
        self: CRUDBudgetLine, budget_lines: list[BudgetLine]
    ) -> None:
        raise ValueError("no lines")

    monkeypatch.setattr(CRUDBudgetLine, "add_many", add_nothing_and_fail)

    budget_refresh = populate_budget_reports(scratch_session, report_ids)

    assert budget_refresh == BudgetRefresh([], "ValueError")
    assert CRUDBudgetReport(scratch_session).get_rows() == []
    scratch_session.commit()


def test_the_day_is_read_whole_and_only_the_new_report_is_stored(
    scratch_session: Session,
) -> None:
    _, new_report_id = [
        seed_report(
            scratch_session,
            sprs_report_id,
            ReportType.BUDGET,
            datetime(1961, 12, 18),
            "BUDGET, MINISTRY OF EDUCATION",
            [(transcript, SpeechKind.SPEECH, None)],
        )
        for sprs_report_id, transcript in (
            (
                "budget-1#",
                "That the sum of $100 shall be supplied to the Government on account under the heads of expenditure for part of the year 1963.",
            ),
            ("budget-2#", "Sir, I beg to move."),
        )
    ]

    populate_budget_reports(scratch_session, [new_report_id])

    assert [
        (row.sprs_report_id, row.financial_year, row.is_on_account)
        for row in CRUDBudgetReport(scratch_session).get_rows()
    ] == [("budget-2#", 1963, True)]


def test_a_new_supply_bill_reading_gets_a_row(scratch_session: Session) -> None:
    report_id = seed_report(
        scratch_session,
        "bill-1#",
        ReportType.BILL,
        datetime(2026, 3, 6),
        "SUPPLY BILL",
        [("Read a Second time.", SpeechKind.SPEECH, None)],
    )
    bill_id = seed_bill(
        scratch_session, "SUPPLY BILL", {report_id: BillReportRole.READING}
    )
    bill = scratch_session.get_one(Bill, bill_id)
    bill.bill_class = BillClass.SUPPLY
    scratch_session.add(bill)
    scratch_session.flush()

    populate_budget_reports(scratch_session, [report_id])

    assert [
        (row.sprs_report_id, row.kind)
        for row in CRUDBudgetReport(scratch_session).get_rows()
    ] == [("bill-1#", BudgetReportKind.SUPPLY_BILL)]


def test_the_daily_step_stores_the_head_sum_a_supply_bill_reading_prints(
    scratch_session: Session,
) -> None:
    report_id = seed_report(
        scratch_session,
        "bill-1#",
        ReportType.BILL,
        datetime(2026, 3, 6),
        "SUPPLY BILL",
        [(_VOTE_LINE, SpeechKind.SPEECH, None)],
    )
    bill_id = seed_bill(
        scratch_session, "SUPPLY BILL", {report_id: BillReportRole.READING}
    )
    bill = scratch_session.get_one(Bill, bill_id)
    bill.bill_class = BillClass.SUPPLY
    scratch_session.add(bill)
    scratch_session.flush()

    populate_budget_reports(scratch_session, [report_id])

    assert [
        (row.sprs_report_id, row.head_code)
        for row in CRUDBudgetLine(scratch_session).get_rows()
    ] == [("bill-1#", "O")]


def test_a_day_with_no_budget_report_reads_neither_table(
    scratch_session: Session, monkeypatch: pytest.MonkeyPatch, report_ids: list[int]
) -> None:
    def fail(*_: object) -> None:
        raise ValueError("budget_report does not exist")

    monkeypatch.setattr(CRUDBudgetReport, "get_rows_by_sprs_report_ids", fail)

    assert populate_budget_reports(scratch_session, report_ids[1:]) == BudgetRefresh(
        [], None
    )


def test_a_failure_is_logged_with_its_name_and_message(
    scratch_session: Session, monkeypatch: pytest.MonkeyPatch, report_ids: list[int]
) -> None:
    def fail(*_: object) -> None:
        raise ValueError("no lines")

    messages: list[str] = []
    monkeypatch.setattr(CRUDBudgetLine, "add_many", fail)
    monkeypatch.setattr(populate_budget_reports_module.logger, "error", messages.append)

    populate_budget_reports(scratch_session, report_ids)

    assert messages == [
        "Budget: the step failed and added nothing: ValueError: no lines"
    ]
