from datetime import datetime
from typing import Optional

import pytest
from sqlmodel import Session

from database.bill import Bill
from enums import BillNumberSource, ReportType
from exceptions import HansardHandKeptEntryError, HansardWriteCheckError
from populate.bill_fixes import get_bill_fix_plan, write_bill_fix_plan
from schemas.hand_kept_passed_bill import HandKeptPassedBill
from services.bill import (
    BillGroup,
    PrintedBillNumber,
    SupplementBillNumber,
    fix_bill_groups,
    get_bill_number_of_printed_bill_number,
)
from tests.bill_seed import seed_bill_report, seed_stored_bill
from utils.title_key import get_title_key

_LISTING_URL = "https://sso.agc.gov.sg/Bills-Supp/3-1970/Published/19700203"
_FIRST_READING_LINE = "Bill read a First time."
_PRINTED_PASSED_LINE = "Bill reported without amendment; read a Third time and passed."


def _build_bill_group(
    title: str, first_sitting_date: datetime, bill_number: Optional[str] = None
) -> BillGroup:
    return BillGroup(
        title=title,
        title_key=get_title_key(title),
        first_sitting_date=first_sitting_date,
        last_sitting_date=first_sitting_date,
        is_passed=False,
        report_ids=[1],
        bill_number=bill_number,
        bill_number_source=None
        if bill_number is None
        else BillNumberSource.BILLS_SUPPLEMENT_LISTING,
        bill_class=None,
        act_number=None,
        act_number_source=None,
        repealed_act_url=None,
        repealed_act_url_source=None,
        bill_text_url=None,
    )


def _build_listing_bill_number(bill_number: str, title: str) -> SupplementBillNumber:
    return SupplementBillNumber(bill_number, get_title_key(title), _LISTING_URL)


def _fix_bill_groups(
    bill_groups: list[BillGroup],
    printed_bill_numbers: list[PrintedBillNumber] = [],
    listing_bill_numbers: list[SupplementBillNumber] = [],
    passed_bill_indexes: frozenset[int] = frozenset(),
) -> list[BillGroup]:
    return fix_bill_groups(
        bill_groups,
        passed_bill_indexes,
        printed_bill_numbers,
        listing_bill_numbers,
        [],
        [],
        [],
    )


def test_a_two_digit_printed_year_reads_as_the_1900s_and_a_leading_zero_drops() -> None:
    assert get_bill_number_of_printed_bill_number("16/66") == "16/1966"
    assert get_bill_number_of_printed_bill_number("05/2004") == "5/2004"


def test_a_history_number_numbers_a_bill_first_read_in_its_year() -> None:
    bill_groups = [_build_bill_group("Food Bill", datetime(1970, 3, 9))]

    (bill_group,) = _fix_bill_groups(
        bill_groups,
        printed_bill_numbers=[PrintedBillNumber(0, "3/70")],
        listing_bill_numbers=[_build_listing_bill_number("3/1970", "Food Bill")],
    )

    assert bill_group.bill_number == "3/1970"
    assert bill_group.bill_number_source == BillNumberSource.LEGISLATIVE_HISTORY
    assert bill_group.bill_text_url == _LISTING_URL


def test_a_history_number_numbers_a_bill_of_the_years_before_the_listing() -> None:
    bill_groups = [_build_bill_group("Food Bill", datetime(1958, 4, 22))]

    (bill_group,) = _fix_bill_groups(
        bill_groups,
        printed_bill_numbers=[PrintedBillNumber(0, "130/58")],
    )

    assert bill_group.bill_number == "130/1958"
    assert bill_group.bill_number_source == BillNumberSource.LEGISLATIVE_HISTORY
    assert bill_group.bill_text_url is None


@pytest.mark.parametrize(
    ("bill_groups", "printed_bill_numbers"),
    [
        pytest.param(
            [_build_bill_group("Food Bill", datetime(1971, 1, 5))],
            [PrintedBillNumber(0, "3/70")],
            id="first read in another year",
        ),
        pytest.param(
            [_build_bill_group("Food Bill", datetime(1954, 3, 9))],
            [PrintedBillNumber(0, "3/54")],
            id="before the Legislative Assembly",
        ),
        pytest.param(
            [_build_bill_group("Printing Presses Bill", datetime(1959, 12, 29))],
            [PrintedBillNumber(0, "53/60")],
            id="first read in the last days of the year before its printed year",
        ),
        pytest.param(
            [
                _build_bill_group("Food Bill", datetime(1970, 3, 9)),
                _build_bill_group("Water Bill", datetime(1970, 3, 9), "3/1970"),
            ],
            [PrintedBillNumber(0, "3/70")],
            id="held by another bill",
        ),
        pytest.param(
            [
                _build_bill_group("Food Bill", datetime(1970, 3, 9)),
                _build_bill_group("Water Bill", datetime(1970, 3, 9)),
            ],
            [PrintedBillNumber(0, "3/70"), PrintedBillNumber(1, "3/70")],
            id="printed for two bills",
        ),
        pytest.param(
            [_build_bill_group("Food Bill", datetime(1970, 3, 9))],
            [PrintedBillNumber(0, "3/70"), PrintedBillNumber(0, "4/70")],
            id="two numbers printed for one bill",
        ),
    ],
)
def test_a_history_number_that_is_not_free_is_left_out(
    bill_groups: list[BillGroup], printed_bill_numbers: list[PrintedBillNumber]
) -> None:
    fixed_bill_groups = _fix_bill_groups(
        bill_groups, printed_bill_numbers=printed_bill_numbers
    )

    assert fixed_bill_groups[0].bill_number is None


def test_a_listing_number_numbers_the_one_bill_of_its_title_and_year() -> None:
    bill_groups = [_build_bill_group("Food (Amendment) Bill", datetime(1970, 3, 9))]

    (bill_group,) = _fix_bill_groups(
        bill_groups,
        listing_bill_numbers=[
            _build_listing_bill_number("4/1970", "Food (Amendment) Bill")
        ],
    )

    assert bill_group.bill_number == "4/1970"
    assert (
        bill_group.bill_number_source
        == BillNumberSource.BILLS_SUPPLEMENT_TITLE_AND_YEAR
    )
    assert bill_group.bill_text_url == _LISTING_URL


@pytest.mark.parametrize(
    ("bill_groups", "listing_bill_numbers"),
    [
        pytest.param(
            [_build_bill_group("Food (Amendment) Bill", datetime(1971, 1, 5))],
            [_build_listing_bill_number("4/1970", "Food (Amendment) Bill")],
            id="year shifted by one",
        ),
        pytest.param(
            [
                _build_bill_group("Food (Amendment) Bill", datetime(1970, 3, 9)),
                _build_bill_group("Food (Amendment) Bill", datetime(1970, 9, 2)),
            ],
            [_build_listing_bill_number("4/1970", "Food (Amendment) Bill")],
            id="two bills of the title in the year",
        ),
        pytest.param(
            [_build_bill_group("Food (Amendment) Bill", datetime(1970, 3, 9))],
            [
                _build_listing_bill_number("4/1970", "Food (Amendment) Bill"),
                _build_listing_bill_number("40/1970", "Food (Amendment) Bill"),
            ],
            id="two numbers of the title in the year",
        ),
        pytest.param(
            [_build_bill_group("Food (Amendment) Bill", datetime(1970, 3, 9))],
            [
                _build_listing_bill_number("4/1970", "Food (Amendment) Bill"),
                _build_listing_bill_number("4/1970", "Water Bill"),
            ],
            id="one number listed under two titles",
        ),
    ],
)
def test_a_listing_number_without_one_bill_of_its_title_and_year_is_left_out(
    bill_groups: list[BillGroup], listing_bill_numbers: list[SupplementBillNumber]
) -> None:
    fixed_bill_groups = _fix_bill_groups(
        bill_groups, listing_bill_numbers=listing_bill_numbers
    )

    assert all(bill_group.bill_number is None for bill_group in fixed_bill_groups)


def test_a_history_number_comes_before_a_listing_number_by_title_and_year() -> None:
    bill_groups = [_build_bill_group("Food Bill", datetime(1970, 3, 9))]

    (bill_group,) = _fix_bill_groups(
        bill_groups,
        printed_bill_numbers=[PrintedBillNumber(0, "3/70")],
        listing_bill_numbers=[_build_listing_bill_number("5/1970", "Food Bill")],
    )

    assert bill_group.bill_number == "3/1970"


def test_a_passed_bill_index_marks_the_bill_passed() -> None:
    bill_groups = [_build_bill_group("Food Bill", datetime(1970, 3, 9))]

    (bill_group,) = _fix_bill_groups(bill_groups, passed_bill_indexes=frozenset({0}))

    assert bill_group.is_passed


def _seed_unpassed_bill_and_other_report(session: Session) -> tuple[int, int]:
    first_reading_report_id = seed_bill_report(
        session,
        "food-first",
        ReportType.BILL_INTRODUCTION,
        datetime(1965, 12, 13),
        "Food Bill",
        [_FIRST_READING_LINE],
    )
    water_report_id = seed_bill_report(
        session,
        "water-third",
        ReportType.BILL,
        datetime(1965, 12, 22),
        "Water Bill",
        [_PRINTED_PASSED_LINE],
    )
    bill_id = seed_stored_bill(
        session,
        "Food Bill",
        [first_reading_report_id],
        datetime(1965, 12, 13),
        datetime(1965, 12, 13),
        False,
        None,
    )
    seed_stored_bill(
        session,
        "Water Bill",
        [water_report_id],
        datetime(1965, 12, 22),
        datetime(1965, 12, 22),
        True,
        None,
    )
    return bill_id, first_reading_report_id


def _build_hand_kept_passed_bill(title: str, printed_line: str) -> HandKeptPassedBill:
    return HandKeptPassedBill(
        report_id="food-first",
        title=title,
        third_reading_report_id="water-third",
        printed_line=printed_line,
        reason="The third reading of the Food Bill is printed in the Water Bill report.",
    )


def test_a_hand_kept_passed_bill_is_planned_and_written_once(
    scratch_session: Session,
) -> None:
    bill_id, _ = _seed_unpassed_bill_and_other_report(scratch_session)
    hand_kept_passed_bills = [
        _build_hand_kept_passed_bill("Food Bill", _PRINTED_PASSED_LINE)
    ]

    plan = get_bill_fix_plan(scratch_session, [], [], [], hand_kept_passed_bills)
    write_bill_fix_plan(scratch_session, plan)
    scratch_session.commit()

    (planned_bill_fix,) = plan.bill_fixes
    assert planned_bill_fix.bill_id == bill_id
    assert planned_bill_fix.changed_fields == ["is_passed"]
    stored_bill = scratch_session.get(Bill, bill_id)
    assert stored_bill is not None and stored_bill.is_passed
    assert (
        get_bill_fix_plan(
            scratch_session, [], [], [], hand_kept_passed_bills
        ).bill_fixes
        == []
    )


@pytest.mark.parametrize(
    ("title", "printed_line", "message"),
    [
        pytest.param(
            "Water Bill", _PRINTED_PASSED_LINE, "is in the bill", id="wrong title"
        ),
        pytest.param(
            "Food Bill",
            "Bill read a Third time and passed with amendments.",
            "does not print",
            id="line not printed",
        ),
    ],
)
def test_a_hand_kept_passed_bill_the_record_does_not_back_is_refused(
    scratch_session: Session, title: str, printed_line: str, message: str
) -> None:
    _seed_unpassed_bill_and_other_report(scratch_session)

    with pytest.raises(HansardHandKeptEntryError, match=message):
        get_bill_fix_plan(
            scratch_session,
            [],
            [],
            [],
            [_build_hand_kept_passed_bill(title, printed_line)],
        )


def test_a_plan_with_a_regrouped_bill_is_refused(scratch_session: Session) -> None:
    _, first_reading_report_id = _seed_unpassed_bill_and_other_report(scratch_session)
    seed_stored_bill(
        scratch_session,
        "Food Bill",
        [first_reading_report_id],
        datetime(1965, 12, 13),
        datetime(1965, 12, 13),
        False,
        None,
    )

    plan = get_bill_fix_plan(scratch_session, [], [], [], [])

    with pytest.raises(HansardWriteCheckError, match="apply_act_links"):
        write_bill_fix_plan(scratch_session, plan)
