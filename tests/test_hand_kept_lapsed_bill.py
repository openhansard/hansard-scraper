from datetime import datetime
from typing import Optional

import pytest

from crud.bill import BillPassedBillRow, BillRow
from crud.bill_report import BillReportSittingDateReportTypeRow
from enums import BillReportRole
from exceptions import HansardHandKeptEntryError
from schemas.hand_kept_lapsed_bill import HandKeptLapsedBill
from schemas.lapsed_bill_plan import LapsedBillPlan, PlannedLapsedBillLink
from services.hand_kept_lapsed_bill import get_lapsed_bill_plan

_TITLE = "MUSLIMS BILL"
_LAPSED_BILL_ID = 33
_PASSED_BILL_ID = 69
_LAPSED_FIRST_REPORT_ID = "lapsed-first"
_PASSED_FIRST_REPORT_ID = "passed-first"
_LAPSED_FIRST_DAY = datetime(1955, 11, 21)
_LAPSED_LAST_DAY = datetime(1956, 2, 8)
_PASSED_FIRST_DAY = datetime(1956, 10, 3)
_PASSED_LAST_DAY = datetime(1957, 4, 26)


def _build_bill(
    bill_id: int,
    title: str,
    first_sitting_date: datetime,
    last_sitting_date: datetime,
    is_passed: bool,
) -> BillRow:
    return BillRow(
        id=bill_id,
        title=title,
        title_key=title.lower(),
        first_sitting_date=first_sitting_date,
        last_sitting_date=last_sitting_date,
        is_passed=is_passed,
        bill_number=None,
        bill_number_source=None,
        bill_class=None,
        act_number=None,
        act_number_source=None,
        repealed_act_url=None,
        repealed_act_url_source=None,
        bill_text_url=None,
    )


def _build_bill_report(
    bill_id: int, sprs_report_id: str, sitting_date: datetime
) -> BillReportSittingDateReportTypeRow:
    return BillReportSittingDateReportTypeRow(
        bill_id=bill_id,
        report_id=bill_id * 10,
        sprs_report_id=sprs_report_id,
        sitting_date=sitting_date,
        report_type="bill",
        role=BillReportRole.READING,
    )


def _build_entry(**fields: str) -> HandKeptLapsedBill:
    return HandKeptLapsedBill(
        **{
            "lapsed_first_report_id": _LAPSED_FIRST_REPORT_ID,
            "lapsed_title": _TITLE,
            "passed_first_report_id": _PASSED_FIRST_REPORT_ID,
            "passed_title": _TITLE,
            "reason": "A reason.",
            **fields,
        }
    )


def _get_plan(
    entries: Optional[list[HandKeptLapsedBill]] = None,
    bill_rows: Optional[list[BillRow]] = None,
    bill_report_rows: Optional[list[BillReportSittingDateReportTypeRow]] = None,
    stored_passed_bill_ids: Optional[dict[int, Optional[int]]] = None,
) -> LapsedBillPlan:
    bill_rows = (
        [
            _build_bill(
                _LAPSED_BILL_ID, _TITLE, _LAPSED_FIRST_DAY, _LAPSED_LAST_DAY, False
            ),
            _build_bill(
                _PASSED_BILL_ID, _TITLE, _PASSED_FIRST_DAY, _PASSED_LAST_DAY, True
            ),
        ]
        if bill_rows is None
        else bill_rows
    )
    stored_passed_bill_ids = stored_passed_bill_ids or {}
    return get_lapsed_bill_plan(
        [_build_entry()] if entries is None else entries,
        bill_rows,
        (
            [
                _build_bill_report(
                    _LAPSED_BILL_ID, _LAPSED_FIRST_REPORT_ID, _LAPSED_FIRST_DAY
                ),
                _build_bill_report(_LAPSED_BILL_ID, "lapsed-last", _LAPSED_LAST_DAY),
                _build_bill_report(
                    _PASSED_BILL_ID, _PASSED_FIRST_REPORT_ID, _PASSED_FIRST_DAY
                ),
            ]
            if bill_report_rows is None
            else bill_report_rows
        ),
        [
            BillPassedBillRow(bill_row.id, stored_passed_bill_ids.get(bill_row.id))
            for bill_row in bill_rows
        ],
    )


def test_a_listed_pair_is_planned_by_the_two_first_reports() -> None:
    assert _get_plan() == LapsedBillPlan(
        links=[
            PlannedLapsedBillLink(
                lapsed_bill_id=_LAPSED_BILL_ID,
                passed_bill_id=_PASSED_BILL_ID,
                stored_passed_bill_id=None,
            )
        ],
        unlisted_bill_ids=[],
    )


def test_the_plan_holds_the_stored_link_and_names_a_stored_link_no_entry_lists() -> (
    None
):
    plan = _get_plan(
        stored_passed_bill_ids={_LAPSED_BILL_ID: _PASSED_BILL_ID, 5: _PASSED_BILL_ID},
        bill_rows=[
            _build_bill(
                _LAPSED_BILL_ID, _TITLE, _LAPSED_FIRST_DAY, _LAPSED_LAST_DAY, False
            ),
            _build_bill(
                _PASSED_BILL_ID, _TITLE, _PASSED_FIRST_DAY, _PASSED_LAST_DAY, True
            ),
            _build_bill(5, "OTHER BILL", _LAPSED_FIRST_DAY, _LAPSED_LAST_DAY, False),
        ],
    )

    assert plan.links[0].stored_passed_bill_id == _PASSED_BILL_ID
    assert plan.unlisted_bill_ids == [5]


def test_a_title_that_differs_from_the_stored_one_names_no_bill() -> None:
    with pytest.raises(HansardHandKeptEntryError, match="which 0 Bills hold"):
        _get_plan([_build_entry(lapsed_title="MUSLIM BILL")])


def test_a_report_no_bill_holds_names_no_bill() -> None:
    with pytest.raises(HansardHandKeptEntryError, match="which 0 Bills hold"):
        _get_plan([_build_entry(passed_first_report_id="no-such-report")])


def test_a_report_that_is_not_the_first_of_its_bill_names_no_bill() -> None:
    with pytest.raises(HansardHandKeptEntryError, match="which 0 Bills hold"):
        _get_plan([_build_entry(lapsed_first_report_id="lapsed-last")])


def test_a_title_and_report_two_bills_hold_names_two_bills() -> None:
    twin = _build_bill(7, _TITLE, _LAPSED_FIRST_DAY, _LAPSED_LAST_DAY, False)
    bill_report_rows = [
        _build_bill_report(_LAPSED_BILL_ID, _LAPSED_FIRST_REPORT_ID, _LAPSED_FIRST_DAY),
        _build_bill_report(7, _LAPSED_FIRST_REPORT_ID, _LAPSED_FIRST_DAY),
        _build_bill_report(_PASSED_BILL_ID, _PASSED_FIRST_REPORT_ID, _PASSED_FIRST_DAY),
    ]

    with pytest.raises(HansardHandKeptEntryError, match="which 2 Bills hold"):
        _get_plan(
            bill_rows=[
                _build_bill(
                    _LAPSED_BILL_ID, _TITLE, _LAPSED_FIRST_DAY, _LAPSED_LAST_DAY, False
                ),
                twin,
                _build_bill(
                    _PASSED_BILL_ID, _TITLE, _PASSED_FIRST_DAY, _PASSED_LAST_DAY, True
                ),
            ],
            bill_report_rows=bill_report_rows,
        )


def test_a_lapsed_bill_stored_as_passed_is_refused() -> None:
    with pytest.raises(HansardHandKeptEntryError, match="stored as passed"):
        _get_plan(
            bill_rows=[
                _build_bill(
                    _LAPSED_BILL_ID, _TITLE, _LAPSED_FIRST_DAY, _LAPSED_LAST_DAY, True
                ),
                _build_bill(
                    _PASSED_BILL_ID, _TITLE, _PASSED_FIRST_DAY, _PASSED_LAST_DAY, True
                ),
            ]
        )


def test_a_passed_bill_stored_as_not_passed_is_refused() -> None:
    with pytest.raises(HansardHandKeptEntryError, match="stored as not passed"):
        _get_plan(
            bill_rows=[
                _build_bill(
                    _LAPSED_BILL_ID, _TITLE, _LAPSED_FIRST_DAY, _LAPSED_LAST_DAY, False
                ),
                _build_bill(
                    _PASSED_BILL_ID, _TITLE, _PASSED_FIRST_DAY, _PASSED_LAST_DAY, False
                ),
            ]
        )


@pytest.mark.parametrize(
    "passed_first_day", [datetime(1956, 2, 8), datetime(1956, 1, 1)]
)
def test_a_passed_bill_that_starts_before_the_lapsed_one_ends_is_refused(
    passed_first_day: datetime,
) -> None:
    with pytest.raises(HansardHandKeptEntryError, match="not after"):
        _get_plan(
            bill_rows=[
                _build_bill(
                    _LAPSED_BILL_ID, _TITLE, _LAPSED_FIRST_DAY, _LAPSED_LAST_DAY, False
                ),
                _build_bill(
                    _PASSED_BILL_ID, _TITLE, passed_first_day, _PASSED_LAST_DAY, True
                ),
            ],
            bill_report_rows=[
                _build_bill_report(
                    _LAPSED_BILL_ID, _LAPSED_FIRST_REPORT_ID, _LAPSED_FIRST_DAY
                ),
                _build_bill_report(
                    _PASSED_BILL_ID, _PASSED_FIRST_REPORT_ID, passed_first_day
                ),
            ],
        )


def test_two_entries_for_one_lapsed_bill_are_refused() -> None:
    with pytest.raises(HansardHandKeptEntryError, match="same lapsed Bill"):
        _get_plan([_build_entry(), _build_entry(reason="Another.")])
