from datetime import date, timedelta
from typing import Optional

import pytest

from enums import SelectCommitteeLinkRule
from exceptions import HansardHandKeptEntryError
from schemas.hand_kept_select_committee_report import HandKeptSelectCommitteeReport
from services.select_committee_link import (
    CandidateBill,
    SelectCommitteeLink,
    SelectCommitteeLinkPlan,
    SelectCommitteeReportToLink,
    get_select_committee_links,
    validate_can_find_hand_kept_select_committee_reports,
)

_FIRST_SITTING = date(1989, 3, 1)
_LAST_SITTING = date(1989, 6, 1)
_PRESENTED = date(1989, 9, 15)
_DAYS_BEFORE = timedelta(days=30)
_DAYS_AFTER = timedelta(days=400)
_ONE_DAY = timedelta(days=1)


def _build_bill(
    bill_id: int, title: str, bill_number: Optional[str] = None
) -> CandidateBill:
    return CandidateBill(bill_id, title, bill_number, _FIRST_SITTING, _LAST_SITTING)


def _build_report(
    printed_title: str,
    presentation_date: date = _PRESENTED,
    parliament_report_id: int = 296,
) -> SelectCommitteeReportToLink:
    return SelectCommitteeReportToLink(
        parliament_report_id, printed_title, presentation_date
    )


def _build_hand_kept_entry(
    select_committee_report_id: int, bill_title: str, bill_first_report_id: str
) -> HandKeptSelectCommitteeReport:
    return HandKeptSelectCommitteeReport(
        select_committee_report_id=select_committee_report_id,
        bill_title=bill_title,
        bill_first_report_id=bill_first_report_id,
        reason="The title names two Bills.",
    )


def _get_links(
    reports: list[SelectCommitteeReportToLink],
    bills: list[CandidateBill],
    hand_kept: Optional[list[HandKeptSelectCommitteeReport]] = None,
    bill_id_to_sprs_report_ids: Optional[dict[int, frozenset[str]]] = None,
) -> SelectCommitteeLinkPlan:
    return get_select_committee_links(
        reports,
        bills,
        [] if hand_kept is None else hand_kept,
        {} if bill_id_to_sprs_report_ids is None else bill_id_to_sprs_report_ids,
    )


def test_the_number_rule_links_a_printed_two_digit_year_as_19yy() -> None:
    plan = _get_links(
        [
            _build_report(
                "REPORT OF THE SELECT COMMITTEE ON THE CONSTITUTION OF THE REPUBLIC "
                "OF SINGAPORE (AMENDMENT NO. 2) BILL BILL NO. 41/89"
            )
        ],
        [_build_bill(7, "Something Else Bill", "41/1989")],
    )

    assert plan.links == [
        SelectCommitteeLink(296, 7, SelectCommitteeLinkRule.BILL_NUMBER)
    ]
    assert plan.unlinked_parliament_report_ids == []


def test_a_report_printing_three_numbers_links_each_bill() -> None:
    first_sitting = date(1991, 2, 1)
    last_sitting = date(1991, 5, 1)
    bills = [
        CandidateBill(
            bill_id, f"Bill {bill_id}", bill_number, first_sitting, last_sitting
        )
        for bill_id, bill_number in [(3, "11/1991"), (1, "9/1991"), (2, "10/1991")]
    ]

    plan = _get_links(
        [
            _build_report(
                "REPORT OF THE SELECT COMMITTEE ON THE FIRST BILL BILL NO. 9/91, "
                "THE SECOND BILL BILL NO. 10/91 AND THE THIRD BILL BILL NO. 11/91",
                date(1991, 8, 1),
            )
        ],
        bills,
    )

    assert plan.links == [
        SelectCommitteeLink(296, 1, SelectCommitteeLinkRule.BILL_NUMBER),
        SelectCommitteeLink(296, 2, SelectCommitteeLinkRule.BILL_NUMBER),
        SelectCommitteeLink(296, 3, SelectCommitteeLinkRule.BILL_NUMBER),
    ]
    assert plan.unlinked_parliament_report_ids == []


def test_a_misprinted_year_sends_the_report_to_the_title_rule() -> None:
    plan = _get_links(
        [
            _build_report(
                "REPORT OF THE SELECT COMMITTEE ON THE EMPLOYMENT (AMENDMENT) BILL "
                "BILL NO. 22/721"
            )
        ],
        [_build_bill(4, "Employment (Amendment) Bill", "22/1972")],
    )

    assert plan.links == [
        SelectCommitteeLink(296, 4, SelectCommitteeLinkRule.TITLE_DATE)
    ]
    assert plan.unlinked_parliament_report_ids == []


def test_a_number_with_no_stored_bill_sends_the_report_to_the_title_rule() -> None:
    plan = _get_links(
        [
            _build_report(
                "REPORT OF THE SELECT COMMITTEE ON THE LUXURY TAX BILL BILL NO. 3/88"
            )
        ],
        [_build_bill(5, "Luxury Tax Bill", "4/1988")],
    )

    assert plan.links == [
        SelectCommitteeLink(296, 5, SelectCommitteeLinkRule.TITLE_DATE)
    ]
    assert plan.unlinked_parliament_report_ids == []


def test_a_number_held_by_two_bills_in_the_window_links_nothing_by_number() -> None:
    plan = _get_links(
        [
            _build_report(
                "REPORT OF THE SELECT COMMITTEE ON THE LUXURY TAX BILL BILL NO. 41/89"
            )
        ],
        [
            _build_bill(1, "Something Else Bill", "41/1989"),
            _build_bill(2, "Another Bill", "41/1989"),
        ],
    )

    assert plan.links == []
    assert plan.unlinked_parliament_report_ids == [296]


@pytest.mark.parametrize(
    ("printed_title", "bill", "rule"),
    [
        (
            "REPORT OF THE SELECT COMMITTEE ON THE LUXURY TAX BILL",
            _build_bill(8, "Luxury Tax Bill"),
            SelectCommitteeLinkRule.TITLE_DATE,
        ),
        (
            "REPORT OF THE SELECT COMMITTEE ON THE LUXURY TAX BILL BILL NO. 41/89",
            _build_bill(8, "Something Else Bill", "41/1989"),
            SelectCommitteeLinkRule.BILL_NUMBER,
        ),
    ],
)
@pytest.mark.parametrize(
    ("presentation_date", "is_linked"),
    [
        (_FIRST_SITTING - _DAYS_BEFORE, True),
        (_LAST_SITTING + _DAYS_AFTER, True),
        (_FIRST_SITTING - _DAYS_BEFORE - _ONE_DAY, False),
        (_LAST_SITTING + _DAYS_AFTER + _ONE_DAY, False),
    ],
)
def test_the_window_is_inclusive_at_both_ends(
    printed_title: str,
    bill: CandidateBill,
    rule: SelectCommitteeLinkRule,
    presentation_date: date,
    is_linked: bool,
) -> None:
    plan = _get_links([_build_report(printed_title, presentation_date)], [bill])

    if is_linked:
        assert plan.links == [SelectCommitteeLink(296, 8, rule)]
        assert plan.unlinked_parliament_report_ids == []
    else:
        assert plan.links == []
        assert plan.unlinked_parliament_report_ids == [296]


def test_a_leading_the_is_dropped_on_both_sides() -> None:
    plan = _get_links(
        [
            _build_report(
                "REPORT FROM THE SELECT COMMITTEE ON THE KWONG-WAI-SHIU FREE HOSPITAL BILL"
            )
        ],
        [_build_bill(9, "The Kwong-Wai-Shiu Free Hospital Bill")],
    )

    assert plan.links == [
        SelectCommitteeLink(296, 9, SelectCommitteeLinkRule.TITLE_DATE)
    ]


@pytest.mark.parametrize(
    "printed_title",
    [
        "SPECIAL REPORT FROM THE SELECT COMMITTEE ON THE LUXURY TAX BILL",
        "REPORT FROM THE SELECT COMMITTEE ON THE LUXURY TAX BILL",
        "REPORT OF THE SELECT COMMITTEE ON LUXURY TAX BILL",
        "WRITTEN REPRESENTATIONS AND ORAL EVIDENCE SUBMITTED TO THE SELECT COMMITTEE ON THE LUXURY TAX BILL",
    ],
)
def test_the_four_report_prefixes_are_stripped(printed_title: str) -> None:
    plan = _get_links(
        [_build_report(printed_title)], [_build_bill(10, "Luxury Tax Bill")]
    )

    assert plan.links == [
        SelectCommitteeLink(296, 10, SelectCommitteeLinkRule.TITLE_DATE)
    ]


def test_a_title_naming_two_bills_is_not_split() -> None:
    plan = _get_links(
        [
            _build_report(
                "REPORT OF THE SELECT COMMITTEE ON THE TARIFF ADVISORY COMMISSION BILL "
                "AND CUSTOMS (AMENDMENT) BILL"
            )
        ],
        [
            _build_bill(11, "Tariff Advisory Commission Bill"),
            _build_bill(12, "Customs (Amendment) Bill"),
        ],
    )

    assert plan.links == []
    assert plan.unlinked_parliament_report_ids == [296]


def test_two_in_window_bills_with_the_same_title_link_nothing_by_title() -> None:
    plan = _get_links(
        [_build_report("REPORT OF THE SELECT COMMITTEE ON THE LUXURY TAX BILL")],
        [_build_bill(13, "Luxury Tax Bill"), _build_bill(14, "Luxury Tax Bill")],
    )

    assert plan.links == []
    assert plan.unlinked_parliament_report_ids == [296]


def test_a_hand_kept_entry_overrides_the_rules_and_links_each_named_bill() -> None:
    plan = _get_links(
        [
            _build_report(
                "REPORT OF THE SELECT COMMITTEE ON THE LUXURY TAX BILL",
                parliament_report_id=184,
            )
        ],
        [
            _build_bill(15, "Luxury Tax Bill"),
            _build_bill(16, "Customs (Amendment) Bill"),
        ],
        [
            _build_hand_kept_entry(184, "Customs (Amendment) Bill", "1600"),
            _build_hand_kept_entry(184, "Luxury Tax Bill", "1500"),
        ],
        {15: frozenset({"1500", "1501"}), 16: frozenset({"1600"})},
    )

    assert plan.links == [
        SelectCommitteeLink(184, 16, SelectCommitteeLinkRule.HAND_KEPT),
        SelectCommitteeLink(184, 15, SelectCommitteeLinkRule.HAND_KEPT),
    ]
    assert plan.unlinked_parliament_report_ids == []


def test_a_hand_kept_entry_that_names_no_bill_raises() -> None:
    with pytest.raises(HansardHandKeptEntryError, match="which no Bill holds"):
        _get_links(
            [_build_report("REPORT OF THE SELECT COMMITTEE ON THE LUXURY TAX BILL")],
            [_build_bill(15, "Luxury Tax Bill")],
            [_build_hand_kept_entry(296, "Luxury Tax Bill", "9999")],
            {15: frozenset({"1500"})},
        )


def test_a_hand_kept_entry_that_names_two_bills_raises() -> None:
    with pytest.raises(HansardHandKeptEntryError, match="which 2 Bills hold"):
        _get_links(
            [_build_report("REPORT OF THE SELECT COMMITTEE ON THE LUXURY TAX BILL")],
            [_build_bill(15, "Luxury Tax Bill"), _build_bill(16, "Luxury Tax Bill")],
            [_build_hand_kept_entry(296, "Luxury Tax Bill", "1500")],
            {15: frozenset({"1500"}), 16: frozenset({"1500"})},
        )


def test_two_entries_that_name_one_bill_raise() -> None:
    with pytest.raises(
        HansardHandKeptEntryError, match="two entries that name the same Bill"
    ):
        _get_links(
            [_build_report("REPORT OF THE SELECT COMMITTEE ON THE LUXURY TAX BILL")],
            [_build_bill(15, "Luxury Tax Bill")],
            [
                _build_hand_kept_entry(296, "Luxury Tax Bill", "1500"),
                _build_hand_kept_entry(296, "Luxury Tax Bill", "1500"),
            ],
            {15: frozenset({"1500"})},
        )


def test_the_validator_refuses_an_entry_for_a_report_not_in_the_list() -> None:
    with pytest.raises(
        HansardHandKeptEntryError,
        match="report 184 is not in Parliament's Select Committee list",
    ):
        validate_can_find_hand_kept_select_committee_reports(
            [_build_hand_kept_entry(184, "Luxury Tax Bill", "1500")], {183, 185}
        )
