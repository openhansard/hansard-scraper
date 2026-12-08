from datetime import date, datetime
from pathlib import Path

import pytest
from sqlmodel import Session

from database.minutes import Minutes
from enums import BillReviewItemKind, MinutesStatus, ReportType
from exceptions import HansardHandKeptEntryError
from populate.act_links import get_act_link_plan
from schemas.hand_kept_budget_debate import HandKeptBudgetDebate
from scripts.list_bill_review_items import get_bill_review_list
from tests.bill_seed import seed_bill_report, write_harvest

_DEBATE_REPORT_ID = "estimates-2019"
_PASSED_BILL_REPORT_ID = "passed-third"
_PAPER = "Cmd. 25 of 2020"
_FINANCIAL_YEAR = "1 April 2019 to 31 March 2020"
_DEBATE_MINUTES = (
    "2 Supplementary  Estimates  of  Expenditure  for  the  financial  year "
    "1 April 2019\\n to 31 March 2020 (Paper  Cmd.  25  of  2020) – Committee of Supply"
).replace("\\n", "\n")
_BILL_MINUTES = (
    '4 Supplementary Supply (FY 2019) Bill – "to make supplementary provision to meet '
    'additional expenditure for the\n financial year 1 April 2019 to 31 March 2020"'
)
_PASSING_LINE = "Bill read a Third time and passed."


def _build_hand_kept_budget_debate(
    report_id: str = _DEBATE_REPORT_ID,
    bill_report_id: str = _PASSED_BILL_REPORT_ID,
    paper: str = _PAPER,
) -> HandKeptBudgetDebate:
    return HandKeptBudgetDebate(
        report_id=report_id,
        bill_report_id=bill_report_id,
        paper=paper,
        financial_year=_FINANCIAL_YEAR,
        reason="A reason.",
    )


def _seed_minutes(session: Session, sitting_date: date, extracted_text: str) -> None:
    session.add(
        Minutes(
            sitting_date=sitting_date,
            status=MinutesStatus.TEXT_STORED,
            extracted_text=extracted_text,
        )
    )
    session.commit()


def _seed_two_supplementary_windows_holding_a_debate(
    session: Session, bill_minutes: str
) -> None:
    seed_bill_report(
        session,
        "passed-first",
        ReportType.BILL_INTRODUCTION,
        datetime(2020, 2, 26),
        "Supplementary Supply (FY 2019) Bill",
        ["Bill read a First time."],
    )
    seed_bill_report(
        session,
        _PASSED_BILL_REPORT_ID,
        ReportType.BILL,
        datetime(2020, 3, 6),
        "Supplementary Supply (FY 2019) Bill",
        [_PASSING_LINE],
    )
    seed_bill_report(
        session,
        "withdrawn-first",
        ReportType.BILL_INTRODUCTION,
        datetime(2020, 3, 26),
        "Supplementary Supply (FY 2020) Bill",
        ["Bill read a First time."],
    )
    seed_bill_report(
        session,
        _DEBATE_REPORT_ID,
        ReportType.BUDGET,
        datetime(2020, 3, 2),
        "Supplementary Estimates of Expenditure for FY2019/2020",
        ["Sir, I beg to move."],
    )
    _seed_minutes(session, date(2020, 3, 2), _DEBATE_MINUTES)
    _seed_minutes(session, date(2020, 2, 26), bill_minutes)


def _get_plan_links(
    session: Session,
    tmp_path: Path,
    hand_kept_budget_debates: list[HandKeptBudgetDebate],
) -> list[tuple[int, str]]:
    write_harvest(tmp_path)
    plan = get_act_link_plan(session, tmp_path, [], [], hand_kept_budget_debates, [])
    return [
        (budget_report_link.report_id, plan.bills[budget_report_link.bill_index].title)
        for budget_report_link in plan.budget_report_links
    ]


def test_a_hand_kept_debate_attaches_where_two_supplementary_windows_hold_it(
    scratch_session: Session, tmp_path: Path
) -> None:
    _seed_two_supplementary_windows_holding_a_debate(scratch_session, _BILL_MINUTES)

    assert _get_plan_links(scratch_session, tmp_path, []) == []
    assert [
        title
        for _, title in _get_plan_links(
            scratch_session, tmp_path, [_build_hand_kept_budget_debate()]
        )
    ] == ["Supplementary Supply (FY 2019) Bill"]


def test_the_review_list_raises_no_two_supply_bills_row_for_a_hand_kept_debate(
    scratch_session: Session,
) -> None:
    _seed_two_supplementary_windows_holding_a_debate(scratch_session, _BILL_MINUTES)

    def has_two_supply_bills_row(
        hand_kept_budget_debates: list[HandKeptBudgetDebate],
    ) -> bool:
        return any(
            residue_row.subject.startswith(
                f"{BillReviewItemKind.BUDGET_REPORT_WITH_TWO_SUPPLY_BILLS.value}:"
            )
            for residue_row in get_bill_review_list(
                scratch_session, [], [], hand_kept_budget_debates, [], []
            ).residue_rows
        )

    assert has_two_supply_bills_row([])
    assert not has_two_supply_bills_row([_build_hand_kept_budget_debate()])


@pytest.mark.parametrize(
    ("hand_kept_budget_debates", "message"),
    [
        (
            [_build_hand_kept_budget_debate(paper="Cmd. 26 of 2020")],
            "minutes of 2020-03-02 print no 'financial year 1 April 2019 to 31 March 2020 \\(Paper Cmd. 26 of 2020\\)'",
        ),
        (
            [_build_hand_kept_budget_debate(bill_report_id="withdrawn-first")],
            "'Supplementary Supply \\(FY 2020\\) Bill' is not a passed Supply Bill",
        ),
        (
            [_build_hand_kept_budget_debate(report_id="passed-first")],
            "report passed-first is not a budget report outside every bill",
        ),
        (
            [_build_hand_kept_budget_debate(), _build_hand_kept_budget_debate()],
            "report estimates-2019 is listed twice",
        ),
    ],
)
def test_a_hand_kept_debate_the_minutes_or_the_bills_do_not_bear_out_is_refused(
    scratch_session: Session,
    tmp_path: Path,
    hand_kept_budget_debates: list[HandKeptBudgetDebate],
    message: str,
) -> None:
    _seed_two_supplementary_windows_holding_a_debate(scratch_session, _BILL_MINUTES)

    with pytest.raises(HansardHandKeptEntryError, match=message):
        _get_plan_links(scratch_session, tmp_path, hand_kept_budget_debates)


def test_a_bill_whose_minutes_print_another_financial_year_is_refused(
    scratch_session: Session, tmp_path: Path
) -> None:
    _seed_two_supplementary_windows_holding_a_debate(
        scratch_session, _BILL_MINUTES.replace("2019", "2018")
    )

    with pytest.raises(
        HansardHandKeptEntryError,
        match="minutes of 'Supplementary Supply \\(FY 2019\\) Bill' print no 'additional expenditure for the financial year 1 April 2019 to 31 March 2020'",
    ):
        _get_plan_links(scratch_session, tmp_path, [_build_hand_kept_budget_debate()])
