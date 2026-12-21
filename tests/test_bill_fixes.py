from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Optional

import pytest
from sqlmodel import Session

from crud.bill import CRUDBill
from crud.bill_key import CRUDBillKey
from crud.bill_report import CRUDBillReport
from crud.select_committee_report_bill import CRUDSelectCommitteeReportBill
from database.act import Act, ActHistoryEntry
from database.bill import Bill, BillReport
from database.bill_assent import BillAssent
from database.egazette_supplement import EgazetteSupplement
from database.select_committee_report import SelectCommitteeReport
from database.select_committee_report_bill import SelectCommitteeReportBill
from enums import (
    ActHistoryEntryKind,
    BillAssentDateKind,
    BillAssentSource,
    BillNumberSource,
    BillReportRole,
    EgazetteSupplementKind,
    ReportType,
    SelectCommitteeLinkRule,
    SpeechKind,
)
from exceptions import HansardHandKeptEntryError, HansardWriteCheckError
from populate.bill_fixes import get_bill_fix_plan, write_bill_fix_plan
from schemas.bill_title_correction import BillTitleCorrection
from schemas.hand_kept_passed_bill import HandKeptPassedBill
from services.bill import (
    BillGroup,
    PrintedBillNumber,
    SupplementBillNumber,
    fix_bill_groups,
    get_bill_number_of_printed_bill_number,
)
from tests.bill_seed import seed_bill_report, seed_speech, seed_stored_bill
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


_COMMITTEE_REPORT_ID = "muslims-committee"
_COMMITTEE_CORRECTION = BillTitleCorrection(
    report_id=_COMMITTEE_REPORT_ID,
    printed_title="SELECT COMMITTEE ON MUSLIMS BILL",
    corrected_title="MUSLIMS BILL",
    reason="The motion names the Bill's own Select Committee.",
)


@dataclass(frozen=True)
class _SeededFragment:
    survivor_id: int
    fragment_id: int
    first_report_id: int
    committee_report_id: int
    third_report_id: int


def _seed_bill_and_committee_fragment(session: Session) -> _SeededFragment:
    first_report_id = seed_bill_report(
        session,
        "muslims-first",
        ReportType.BILL_INTRODUCTION,
        datetime(1956, 10, 3),
        "MUSLIMS BILL",
        [_FIRST_READING_LINE],
    )
    committee_report_id = seed_bill_report(
        session,
        _COMMITTEE_REPORT_ID,
        ReportType.BILL,
        datetime(1956, 11, 5),
        "SELECT COMMITTEE ON MUSLIMS BILL",
        ["The House instructs the Select Committee."],
    )
    third_report_id = seed_bill_report(
        session,
        "muslims-third",
        ReportType.BILL,
        datetime(1957, 4, 26),
        "MUSLIMS BILL",
        [_PRINTED_PASSED_LINE],
    )
    survivor_id = seed_stored_bill(
        session,
        "MUSLIMS BILL",
        [first_report_id, third_report_id],
        datetime(1956, 10, 3),
        datetime(1957, 4, 26),
        True,
        "muslims-first",
    )
    fragment_id = seed_stored_bill(
        session,
        "SELECT COMMITTEE ON MUSLIMS BILL",
        [committee_report_id],
        datetime(1956, 11, 5),
        datetime(1956, 11, 5),
        False,
        _COMMITTEE_REPORT_ID,
    )
    return _SeededFragment(
        survivor_id,
        fragment_id,
        first_report_id,
        committee_report_id,
        third_report_id,
    )


def _seed_act(session: Session, bill_id: Optional[int]) -> int:
    act = Act(sso_code="MA1957", title="Muslims Act", bill_id=bill_id)
    session.add(act)
    session.commit()
    assert act.id is not None
    return act.id


def _seed_act_pointing_at_the_fragment(
    session: Session, seeded: _SeededFragment
) -> None:
    _seed_act(session, seeded.fragment_id)


def _seed_history_entry_pointing_at_the_fragment(
    session: Session, seeded: _SeededFragment
) -> None:
    session.add(
        ActHistoryEntry(
            ordinal=1,
            printed_text="Muslims Bill",
            printed_law_number="1",
            printed_title="Muslims Act",
            kind=ActHistoryEntryKind.ACT,
            act_id=_seed_act(session, None),
            bill_id=seeded.fragment_id,
        )
    )
    session.commit()


def _seed_assent_pointing_at_the_fragment(
    session: Session, seeded: _SeededFragment
) -> None:
    session.add(
        BillAssent(
            printed_title="Muslims Bill",
            printed_date="1 May 1957",
            assent_date=date(1957, 5, 1),
            assent_date_kind=BillAssentDateKind.ASSENT_DAY,
            source=BillAssentSource.ASSENTS_TO_BILLS_PASSED,
            bill_id=seeded.fragment_id,
            report_id=seeded.committee_report_id,
        )
    )
    session.commit()


def _seed_supplement_pointing_at_the_fragment(
    session: Session, seeded: _SeededFragment
) -> None:
    session.add(
        EgazetteSupplement(
            url="https://example.org/muslims",
            year=1957,
            supplement_kind=EgazetteSupplementKind.ACTS,
            number=1,
            file_path="muslims.pdf",
            size_bytes=1,
            sha256="0",
            printed_title="Muslims Act",
            printed_bill_number="68/56",
            bill_number="68/1956",
            first_reading_date=date(1956, 10, 3),
            fetched_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
            bill_id=seeded.fragment_id,
        )
    )
    session.commit()


def _seed_budget_debate_pointing_at_the_fragment(
    session: Session, seeded: _SeededFragment
) -> None:
    session.add(
        BillReport(
            role=BillReportRole.BUDGET_DEBATE,
            bill_id=seeded.fragment_id,
            report_id=seeded.first_report_id,
        )
    )
    session.commit()


def _seed_select_committee_link_pointing_at_the_fragment(
    session: Session, seeded: _SeededFragment
) -> None:
    select_committee_report = SelectCommitteeReport(
        parliament_report_id=1,
        printed_title="Report of the Select Committee on the Muslims Bill",
        presentation_date=date(1957, 3, 5),
        printed_parliament="1",
        printed_session="1",
    )
    session.add(select_committee_report)
    session.flush()
    assert select_committee_report.id is not None
    session.add(
        SelectCommitteeReportBill(
            rule=SelectCommitteeLinkRule.HAND_KEPT,
            select_committee_report_id=select_committee_report.id,
            bill_id=seeded.fragment_id,
        )
    )
    session.commit()


def _seed_lapsed_bill_pointing_at_the_fragment(
    session: Session, seeded: _SeededFragment
) -> None:
    session.add(
        Bill(
            title="EARLIER MUSLIMS BILL",
            title_key=get_title_key("EARLIER MUSLIMS BILL"),
            first_sitting_date=datetime(1955, 11, 21),
            last_sitting_date=datetime(1956, 2, 8),
            is_passed=False,
            passed_bill_id=seeded.fragment_id,
        )
    )
    session.commit()


def test_a_fragment_bill_is_retired_into_the_bill_its_title_correction_names(
    scratch_session: Session,
) -> None:
    seeded = _seed_bill_and_committee_fragment(scratch_session)

    plan = get_bill_fix_plan(scratch_session, [_COMMITTEE_CORRECTION], [], [], [])

    (planned_retirement,) = plan.retired_bills
    assert planned_retirement.bill_id == seeded.fragment_id
    assert planned_retirement.into_bill_id == seeded.survivor_id
    assert planned_retirement.report_ids == [seeded.committee_report_id]
    (planned_bill_fix,) = plan.bill_fixes
    assert planned_bill_fix.bill_id == seeded.survivor_id
    assert planned_bill_fix.added_report_ids == [seeded.committee_report_id]
    assert plan.regrouped_report_ids == []
    assert plan.unmatched_stored_bill_ids == []

    write_bill_fix_plan(scratch_session, plan)
    scratch_session.commit()

    assert [bill_row.id for bill_row in CRUDBill(scratch_session).get_rows()] == [
        seeded.survivor_id
    ]
    assert sorted(
        bill_report_row.report_id
        for bill_report_row in CRUDBillReport(scratch_session).get_rows()
        if bill_report_row.bill_id == seeded.survivor_id
    ) == [seeded.first_report_id, seeded.committee_report_id, seeded.third_report_id]
    assert [
        bill_key_row.bill_id for bill_key_row in CRUDBillKey(scratch_session).get_rows()
    ] == [seeded.survivor_id]
    next_plan = get_bill_fix_plan(scratch_session, [_COMMITTEE_CORRECTION], [], [], [])
    assert next_plan.bill_fixes == []
    assert next_plan.retired_bills == []


def test_a_merged_group_keeps_the_stored_bill_that_holds_its_first_report_and_its_number(
    scratch_session: Session,
) -> None:
    seeded = _seed_bill_and_committee_fragment(scratch_session)
    scratch_session.add(
        ActHistoryEntry(
            ordinal=1,
            printed_text="Muslims Bill",
            printed_law_number="1",
            printed_title="Muslims Act",
            printed_bill_number="68/56",
            kind=ActHistoryEntryKind.ACT,
            act_id=_seed_act(scratch_session, seeded.survivor_id),
            bill_id=seeded.survivor_id,
        )
    )
    scratch_session.commit()

    plan = get_bill_fix_plan(scratch_session, [_COMMITTEE_CORRECTION], [], [], [])

    (planned_bill_fix,) = plan.bill_fixes
    assert planned_bill_fix.bill_id == seeded.survivor_id
    assert planned_bill_fix.bill_number == "68/1956"
    assert planned_bill_fix.bill_number_source == BillNumberSource.LEGISLATIVE_HISTORY


@pytest.mark.parametrize(
    ("table", "seed_dependent"),
    [
        pytest.param("act", _seed_act_pointing_at_the_fragment, id="act"),
        pytest.param(
            "acthistoryentry",
            _seed_history_entry_pointing_at_the_fragment,
            id="history entry",
        ),
        pytest.param("bill_assent", _seed_assent_pointing_at_the_fragment, id="assent"),
        pytest.param(
            "egazettesupplement",
            _seed_supplement_pointing_at_the_fragment,
            id="Gazette supplement",
        ),
        pytest.param(
            "select_committee_report_bill",
            _seed_select_committee_link_pointing_at_the_fragment,
            id="select committee link",
        ),
        pytest.param(
            "billreport",
            _seed_budget_debate_pointing_at_the_fragment,
            id="budget debate",
        ),
        pytest.param(
            "bill",
            _seed_lapsed_bill_pointing_at_the_fragment,
            id="lapsed bill",
        ),
    ],
)
def test_a_merge_with_rows_pointing_at_two_of_its_bills_is_refused(
    scratch_session: Session,
    table: str,
    seed_dependent: Callable[[Session, _SeededFragment], None],
) -> None:
    seeded = _seed_bill_and_committee_fragment(scratch_session)
    seed_dependent(scratch_session, seeded)
    scratch_session.add(
        Act(
            sso_code="MAA1958",
            title="Muslims (Amendment) Act",
            bill_id=seeded.survivor_id,
        )
    )
    scratch_session.commit()

    with pytest.raises(HansardWriteCheckError, match=f"rows of {table} point at it"):
        get_bill_fix_plan(scratch_session, [_COMMITTEE_CORRECTION], [], [], [])


def test_a_merge_drops_a_select_committee_link_the_surviving_bill_also_holds(
    scratch_session: Session,
) -> None:
    seeded = _seed_bill_and_committee_fragment(scratch_session)
    _seed_select_committee_link_pointing_at_the_fragment(scratch_session, seeded)
    (fragment_link,) = CRUDSelectCommitteeReportBill(scratch_session).get_rows()
    scratch_session.add(
        SelectCommitteeReportBill(
            rule=SelectCommitteeLinkRule.HAND_KEPT,
            select_committee_report_id=fragment_link.select_committee_report_id,
            bill_id=seeded.survivor_id,
        )
    )
    scratch_session.commit()

    plan = get_bill_fix_plan(scratch_session, [_COMMITTEE_CORRECTION], [], [], [])
    write_bill_fix_plan(scratch_session, plan)
    scratch_session.commit()

    (planned_retirement,) = plan.retired_bills
    assert planned_retirement.bill_id == seeded.fragment_id
    (remaining_link,) = CRUDSelectCommitteeReportBill(scratch_session).get_rows()
    assert remaining_link.bill_id == seeded.survivor_id


def test_a_merge_keeps_the_one_stored_bill_a_row_points_at(
    scratch_session: Session,
) -> None:
    seeded = _seed_bill_and_committee_fragment(scratch_session)
    _seed_history_entry_pointing_at_the_fragment(scratch_session, seeded)

    plan = get_bill_fix_plan(scratch_session, [_COMMITTEE_CORRECTION], [], [], [])

    (planned_retirement,) = plan.retired_bills
    assert planned_retirement.bill_id == seeded.survivor_id
    assert planned_retirement.into_bill_id == seeded.fragment_id


def test_a_stored_bill_whose_reports_the_rule_leaves_out_is_retired_with_no_target(
    scratch_session: Session,
) -> None:
    deferral_report_id = seed_bill_report(
        scratch_session,
        "betting-deferral",
        ReportType.BILL,
        datetime(1960, 3, 2),
        "BETTING BILL",
        ["The introduction of the Bill is deferred."],
    )
    fragment_id = seed_stored_bill(
        scratch_session,
        "BETTING BILL",
        [deferral_report_id],
        datetime(1960, 3, 2),
        datetime(1960, 3, 2),
        False,
        "betting-deferral",
    )
    water_report_id = seed_bill_report(
        scratch_session,
        "water-third",
        ReportType.BILL,
        datetime(1960, 3, 9),
        "Water Bill",
        [_PRINTED_PASSED_LINE],
    )
    water_bill_id = seed_stored_bill(
        scratch_session,
        "Water Bill",
        [water_report_id],
        datetime(1960, 3, 9),
        datetime(1960, 3, 9),
        True,
        None,
    )

    plan = get_bill_fix_plan(scratch_session, [], [], [], [])

    (planned_retirement,) = plan.retired_bills
    assert planned_retirement.bill_id == fragment_id
    assert planned_retirement.into_bill_id is None
    assert planned_retirement.report_ids == [deferral_report_id]
    assert plan.bill_fixes == []

    write_bill_fix_plan(scratch_session, plan)
    scratch_session.commit()

    assert [bill_row.id for bill_row in CRUDBill(scratch_session).get_rows()] == [
        water_bill_id
    ]
    assert [
        bill_report_row.report_id
        for bill_report_row in CRUDBillReport(scratch_session).get_rows()
    ] == [water_report_id]
    assert CRUDBillKey(scratch_session).get_rows() == []


@pytest.mark.parametrize(
    ("report_id", "title", "kind", "transcript"),
    [
        pytest.param(
            "securities-first",
            "SECURITIES INDUSTRY BILL",
            SpeechKind.SPEECH,
            "Sir, I beg to present a Bill for the regulation of the industry. Bill read the First time.",
            id="first reading printed inside a speech row (Securities Industry Bill 1/1986)",
        ),
        pytest.param(
            "utilities-second",
            "PUBLIC UTILITIES BILL",
            SpeechKind.PROCEDURAL,
            "Order for Second Reading read.",
            id="second reading only (Public Utilities Bill 179/1962)",
        ),
    ],
)
def test_a_bill_with_a_reading_line_in_any_speech_row_is_not_retired(
    scratch_session: Session,
    report_id: str,
    title: str,
    kind: SpeechKind,
    transcript: str,
) -> None:
    report_row_id = seed_bill_report(
        scratch_session,
        report_id,
        ReportType.BILL,
        datetime(1986, 1, 10),
        title,
        [],
    )
    seed_speech(scratch_session, report_row_id, 1, None, None, kind, transcript)
    seed_stored_bill(
        scratch_session,
        title,
        [report_row_id],
        datetime(1986, 1, 10),
        datetime(1986, 1, 10),
        False,
        report_id,
    )

    plan = get_bill_fix_plan(scratch_session, [], [], [], [])

    assert plan.retired_bills == []
    assert plan.unmatched_stored_bill_ids == []
    assert plan.regrouped_report_ids == []
