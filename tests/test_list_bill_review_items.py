import json
from datetime import date, datetime, timezone
from typing import Optional

import pytest
from sqlmodel import Session, select

from database.act import Act, ActHistoryEntry
from database.acts_supplement import ActsSupplementCapture, ActsSupplementEntry
from database.bill import Bill, BillReport
from database.bill_assent import BillAssent
from database.bill_stage_line import BillStageLine
from database.bills_supplement import BillsSupplementCapture, BillsSupplementEntry
from database.egazette_supplement import EgazetteSupplement
from database.minutes import Minutes
from database.repealed_acts import RepealedActEntry, RepealedActsCapture
from database.report import Report
from database.select_committee_report import SelectCommitteeReport
from database.select_committee_report_bill import SelectCommitteeReportBill
from database.sitting import Sitting
from enums import (
    ActHistoryEntryKind,
    ActNumberSource,
    BillAssentDateKind,
    BillAssentSource,
    BillEra,
    BillLinkSource,
    BillReportRole,
    BillResidueKind,
    BillResidueReason,
    BillResidueStatus,
    BillReviewItemKind,
    BillStage,
    EgazetteSupplementKind,
    MinutesStatus,
    RepealedActUrlSource,
    ReportType,
    ReportVersion,
    SelectCommitteeLinkRule,
)
from exceptions import HansardHandKeptEntryError
from schemas.bill_review_list import BillEraDoneTests, BillResidueRow
from schemas.bill_review_ruling import BillReviewRuling
from schemas.hand_kept_bill import HandKeptBill
from schemas.hand_kept_passed_bill import HandKeptPassedBill
from scripts.list_bill_review_items import (
    get_bill_era,
    get_bill_review_list,
    get_summary_lines,
    get_supplement_bill_number_count,
)
from tests.bill_seed import seed_bill_report

_FIRST_READING_LINE = "Bill read a First time."
_THIRD_READING_LINE = "Bill read a Third time and passed."


def _seed_bill(
    session: Session,
    report_id: str,
    title: str,
    first_reading_date: datetime,
    third_reading_date: Optional[datetime],
) -> list[int]:
    report_ids = [
        seed_bill_report(
            session,
            f"{report_id}-first",
            ReportType.BILL_INTRODUCTION,
            first_reading_date,
            title,
            [_FIRST_READING_LINE],
        )
    ]
    if third_reading_date is not None:
        report_ids.append(
            seed_bill_report(
                session,
                f"{report_id}-third",
                ReportType.BILL,
                third_reading_date,
                title,
                [_THIRD_READING_LINE],
            )
        )
    return report_ids


def _seed_listing_entries(
    session: Session, entries: list[tuple[str, str, date]]
) -> None:
    capture = BillsSupplementCapture(
        original_url="https://sso.agc.gov.sg/Browse/Bills-Supp/Published/2024",
        archive_timestamp="20250109044700",
        capture_url="https://web.archive.org/web/20250109044700id_/https://sso.agc.gov.sg/Browse/Bills-Supp/Published/2024",
        content="<html></html>",
    )
    session.add(capture)
    session.flush()
    assert capture.id is not None
    session.add_all(
        BillsSupplementEntry(
            printed_title=printed_title,
            printed_number=f"Bill {bill_number.replace('/', ' of ')}",
            link=f"/Bills-Supp/{bill_number.replace('/', '-')}/Published/{publication_date:%Y%m%d}",
            bill_number=bill_number,
            publication_date=publication_date,
            capture_id=capture.id,
        )
        for printed_title, bill_number, publication_date in entries
    )
    session.commit()


def _seed_acts_listing_entries(
    session: Session, entries: list[tuple[str, str, date]]
) -> None:
    capture = session.exec(select(ActsSupplementCapture)).first() or (
        ActsSupplementCapture(
            original_url="https://sso.agc.gov.sg/Browse/Acts-Supp/Published/2024",
            archive_timestamp="20250109044700",
            capture_url="https://web.archive.org/web/20250109044700id_/https://sso.agc.gov.sg/Browse/Acts-Supp/Published/2024",
            content="<html></html>",
        )
    )
    session.add(capture)
    session.flush()
    assert capture.id is not None
    session.add_all(
        ActsSupplementEntry(
            printed_title=printed_title,
            printed_number=f"Act {act_number.replace('/', ' of ')}",
            link=f"/Acts-Supp/{act_number.replace('/', '-')}/Published/{publication_date:%Y%m%d}?DocDate={publication_date:%Y%m%d}",
            act_number=act_number,
            publication_date=publication_date,
            capture_id=capture.id,
        )
        for printed_title, act_number, publication_date in entries
    )
    session.commit()


def test_the_eras_split_at_1961_and_2006() -> None:
    assert get_bill_era(1955) == BillEra.YEARS_1955_TO_1960
    assert get_bill_era(1960) == BillEra.YEARS_1955_TO_1960
    assert get_bill_era(1961) == BillEra.YEARS_1961_TO_2005
    assert get_bill_era(2005) == BillEra.YEARS_1961_TO_2005
    assert get_bill_era(2006) == BillEra.YEARS_2006_ON


def test_the_bill_numbers_before_1966_count_by_series() -> None:
    bill_numbers = ["124/1961", "158/1961", "214/1963", "1/1963", "70/1965", "60/1966"]

    assert (
        get_supplement_bill_number_count(bill_numbers, BillEra.YEARS_1961_TO_2005)
        == 91 + 70 + 60
    )
    assert get_supplement_bill_number_count(bill_numbers, BillEra.YEARS_2006_ON) == 0


def test_the_supplement_items_and_the_done_tests(scratch_session: Session) -> None:
    _seed_bill(
        scratch_session,
        "alpha",
        "Alpha Bill",
        datetime(2024, 3, 4),
        datetime(2024, 4, 10),
    )
    beta_report_ids = _seed_bill(
        scratch_session, "beta", "Beta Bill", datetime(2024, 3, 11), None
    )
    _seed_bill(scratch_session, "second-beta", "Beta Bill", datetime(2024, 9, 2), None)
    _seed_bill(
        scratch_session,
        "gamma",
        "Gamma Bill",
        datetime(2024, 3, 18),
        datetime(2024, 4, 10),
    )
    road_report_ids = _seed_bill(
        scratch_session,
        "road",
        "Road Traffic (Amendment) Bill",
        datetime(2024, 6, 1),
        None,
    )
    epsilon_report_ids = _seed_bill(
        scratch_session,
        "epsilon",
        "Epsilon Bill",
        datetime(2024, 7, 1),
        datetime(2024, 8, 1),
    )
    _seed_listing_entries(
        scratch_session,
        [
            ("Alpha Bill", "10/2024", date(2024, 3, 5)),
            ("Beta Bill", "11/2024", date(2024, 5, 1)),
            ("Gamma Bill", "12/2024", date(2024, 3, 19)),
            ("Delta Bill", "13/2024", date(2023, 1, 15)),
            ("Road Traffic (Amendmeent) Bill", "14/2024", date(2024, 6, 3)),
        ],
    )

    review_list = get_bill_review_list(scratch_session, [], [], [], [], [])

    kind_to_items = {
        kind: [item for item in review_list.items if item.kind == kind]
        for kind in BillReviewItemKind
    }
    (beta_item,) = [
        item
        for item in kind_to_items[BillReviewItemKind.SUPPLEMENT_ENTRY_UNPLACED]
        if item.bill_number == "11/2024"
    ]
    assert beta_item.report_ids == beta_report_ids
    assert "R1b proposes the bill read on 2024-03-11" in beta_item.detail
    (delta_item,) = [
        item
        for item in kind_to_items[BillReviewItemKind.SUPPLEMENT_ENTRY_UNPLACED]
        if item.bill_number == "13/2024"
    ]
    assert delta_item.report_ids == []
    assert "no numbered neighbour on one side" in delta_item.detail
    (misprint_item,) = kind_to_items[BillReviewItemKind.MISPRINTED_PUBLICATION_DATE]
    assert misprint_item.bill_number == "13/2024"
    (loose_item,) = kind_to_items[
        BillReviewItemKind.SUPPLEMENT_LINK_BY_LOOSE_OR_SIMILAR_TITLE
    ]
    assert loose_item.bill_number == "14/2024"
    assert loose_item.report_ids == road_report_ids
    (passed_item,) = kind_to_items[
        BillReviewItemKind.PASSED_BILL_WITHOUT_SUPPLEMENT_ENTRY
    ]
    assert passed_item.report_ids == epsilon_report_ids
    assert kind_to_items[BillReviewItemKind.SUPPLEMENT_ENTRY_WITH_TWO_CANDIDATES] == []
    assert sorted(item.kind for item in review_list.items) == sorted(
        [
            BillReviewItemKind.SUPPLEMENT_ENTRY_UNPLACED,
            BillReviewItemKind.SUPPLEMENT_ENTRY_UNPLACED,
            BillReviewItemKind.MISPRINTED_PUBLICATION_DATE,
            BillReviewItemKind.SUPPLEMENT_LINK_BY_LOOSE_OR_SIMILAR_TITLE,
            BillReviewItemKind.PASSED_BILL_WITHOUT_SUPPLEMENT_ENTRY,
        ]
    )

    assert review_list.done_tests[-1] == BillEraDoneTests(
        era=BillEra.YEARS_2006_ON,
        hansard_bill_count=6,
        supplement_bill_number_count=14,
        numbered_bill_count=2,
        ruled_bill_number_count=0,
        debate_complete_bill_count=2,
        third_reading_date_count=0,
        third_reading_date_on_report_count=0,
        third_reading_date_settled_count=0,
        passed_bill_count=3,
        outcome_resolved_bill_count=0,
        unclassed_passed_bill_count=3,
        unclassed_outcome_resolved_bill_count=0,
        repealed_act_linked_bill_count=0,
        repealed_act_only_resolved_bill_count=0,
        budget_report_count=0,
        budget_report_linked_count=0,
        residue_row_count=20,
        open_fact_count=15,
        awaiting_gazette_fact_count=0,
        resolved_fact_count=1,
        ruled_fact_count=0,
    )
    assert (
        "2006 on, test 1 bill completeness: 2 of 14 (14.3%) Supplement numbers held, 0 of them by ruling; 6 bills from Hansard"
        in get_summary_lines(review_list)
    )


def test_the_egazette_rows_count_in_the_done_tests(scratch_session: Session) -> None:
    alpha_report_ids = _seed_bill(
        scratch_session,
        "alpha",
        "Alpha Bill",
        datetime(2024, 3, 4),
        datetime(2024, 4, 10),
    )
    _seed_listing_entries(
        scratch_session, [("Alpha Bill", "10/2024", date(2024, 3, 5))]
    )
    stored_bill = Bill(
        title="Alpha Bill",
        title_key="alphabill",
        first_sitting_date=datetime(2024, 3, 4),
        last_sitting_date=datetime(2024, 4, 10),
        is_passed=True,
    )
    scratch_session.add(stored_bill)
    scratch_session.flush()
    assert stored_bill.id is not None
    scratch_session.add_all(
        BillReport(
            bill_id=stored_bill.id,
            report_id=report_id,
            role=BillReportRole.READING,
        )
        for report_id in alpha_report_ids
    )
    scratch_session.add_all(
        [
            EgazetteSupplement(
                url="https://assets.egazette.gov.sg/2024/Legislative%20Supplements/Bills%20Supplement/12.pdf",
                year=2024,
                supplement_kind=EgazetteSupplementKind.BILLS,
                number=12,
                file_path="2024/bills/12.pdf",
                size_bytes=1,
                sha256="0" * 64,
                printed_title="Zeta Bill",
                printed_bill_number="12/2024",
                bill_number="12/2024",
                first_reading_date=date(2024, 5, 6),
                fetched_at=datetime(2026, 11, 8, tzinfo=timezone.utc),
            ),
            EgazetteSupplement(
                url="https://assets.egazette.gov.sg/2024/Legislative%20Supplements/Acts%20Supplement/09.pdf",
                year=2024,
                supplement_kind=EgazetteSupplementKind.ACTS,
                number=9,
                file_path="2024/acts/09.pdf",
                size_bytes=1,
                sha256="1" * 64,
                printed_title="Alpha Bill",
                printed_bill_number="10/2024",
                bill_number="10/2024",
                first_reading_date=date(2024, 3, 4),
                passing_date=date(2024, 4, 10),
                fetched_at=datetime(2026, 11, 8, tzinfo=timezone.utc),
                bill_link_source=BillLinkSource.BILL_NUMBER_PASSING_DATE,
                bill_id=stored_bill.id,
            ),
        ]
    )
    scratch_session.commit()

    review_list = get_bill_review_list(scratch_session, [], [], [], [], [])

    assert review_list.items == []
    assert review_list.done_tests[-1] == BillEraDoneTests(
        era=BillEra.YEARS_2006_ON,
        hansard_bill_count=1,
        supplement_bill_number_count=12,
        numbered_bill_count=1,
        ruled_bill_number_count=0,
        debate_complete_bill_count=1,
        third_reading_date_count=0,
        third_reading_date_on_report_count=0,
        third_reading_date_settled_count=0,
        passed_bill_count=1,
        outcome_resolved_bill_count=1,
        unclassed_passed_bill_count=1,
        unclassed_outcome_resolved_bill_count=1,
        repealed_act_linked_bill_count=0,
        repealed_act_only_resolved_bill_count=0,
        budget_report_count=0,
        budget_report_linked_count=0,
        residue_row_count=11,
        open_fact_count=11,
        awaiting_gazette_fact_count=0,
        resolved_fact_count=0,
        ruled_fact_count=0,
    )


def test_two_same_title_bills_in_the_window_make_one_item(
    scratch_session: Session,
) -> None:
    _seed_bill(scratch_session, "one", "Twin Bill", datetime(2024, 3, 4), None)
    _seed_bill(scratch_session, "two", "Twin Bill", datetime(2024, 3, 6), None)
    _seed_listing_entries(scratch_session, [("Twin Bill", "10/2024", date(2024, 3, 7))])

    review_list = get_bill_review_list(scratch_session, [], [], [], [], [])

    (item,) = review_list.items
    assert item.kind == BillReviewItemKind.SUPPLEMENT_ENTRY_WITH_TWO_CANDIDATES
    assert item.bill_number == "10/2024"


def test_the_history_items_compare_the_stored_link_with_the_number_rule(
    scratch_session: Session,
) -> None:
    alpha_report_ids = _seed_bill(
        scratch_session,
        "alpha",
        "Alpha Bill",
        datetime(2024, 3, 4),
        datetime(2024, 4, 10),
    )
    _seed_listing_entries(
        scratch_session, [("Alpha Bill", "10/2024", date(2024, 3, 5))]
    )
    stored_bill = Bill(
        title="Alpha Bill",
        title_key="alphabill",
        first_sitting_date=datetime(2024, 3, 4),
        last_sitting_date=datetime(2024, 4, 10),
        is_passed=True,
    )
    act = Act(sso_code="AA2024", title="Alpha Act 2024")
    scratch_session.add_all([stored_bill, act])
    scratch_session.flush()
    assert stored_bill.id is not None
    assert act.id is not None
    scratch_session.add_all(
        BillReport(
            bill_id=stored_bill.id,
            report_id=report_id,
            role=BillReportRole.READING,
        )
        for report_id in alpha_report_ids
    )
    scratch_session.add_all(
        [
            ActHistoryEntry(
                ordinal=1,
                printed_text="Act 5 of 2024",
                printed_law_number="Act 5 of 2024",
                printed_title="Alpha Act 2024",
                printed_bill_number="10/2024",
                first_reading_date=date(2024, 3, 4),
                third_reading_date=date(2024, 4, 10),
                kind=ActHistoryEntryKind.ACT,
                act_id=act.id,
            ),
            ActHistoryEntry(
                ordinal=2,
                printed_text="Act 9 of 2024",
                printed_law_number="Act 9 of 2024",
                printed_title="Alpha (Amendment) Act 2024",
                first_reading_date=date(2024, 8, 1),
                third_reading_date=date(2024, 9, 1),
                kind=ActHistoryEntryKind.ACT,
                bill_link_source=BillLinkSource.HAND_KEPT,
                act_id=act.id,
                bill_id=stored_bill.id,
            ),
        ]
    )
    scratch_session.commit()

    review_list = get_bill_review_list(scratch_session, [], [], [], [], [])

    assert [(item.kind, item.report_ids) for item in review_list.items] == [
        (BillReviewItemKind.HISTORY_LINK_BY_NUMBER_ONLY, alpha_report_ids),
        (
            BillReviewItemKind.HISTORY_LINK_WITHOUT_THIRD_READING_REPORT,
            alpha_report_ids,
        ),
    ]
    assert review_list.done_tests[-1] == BillEraDoneTests(
        era=BillEra.YEARS_2006_ON,
        hansard_bill_count=1,
        supplement_bill_number_count=10,
        numbered_bill_count=1,
        ruled_bill_number_count=0,
        debate_complete_bill_count=1,
        third_reading_date_count=1,
        third_reading_date_on_report_count=0,
        third_reading_date_settled_count=0,
        passed_bill_count=1,
        outcome_resolved_bill_count=1,
        unclassed_passed_bill_count=1,
        unclassed_outcome_resolved_bill_count=1,
        repealed_act_linked_bill_count=0,
        repealed_act_only_resolved_bill_count=0,
        budget_report_count=0,
        budget_report_linked_count=0,
        residue_row_count=11,
        open_fact_count=10,
        awaiting_gazette_fact_count=0,
        resolved_fact_count=1,
        ruled_fact_count=0,
    )


def _seed_history_entry_linked_to_bill(
    session: Session,
    title: str,
    report_ids: list[int],
    law_number: int,
    third_reading_date: date,
) -> None:
    stored_bill = Bill(
        title=title,
        title_key=title.lower().replace(" ", ""),
        first_sitting_date=datetime(2024, 3, 4),
        last_sitting_date=datetime(2024, 4, 10),
        is_passed=True,
    )
    act = Act(sso_code=f"{law_number}A2024", title=f"{title} Act")
    session.add_all([stored_bill, act])
    session.flush()
    assert stored_bill.id is not None
    assert act.id is not None
    session.add_all(
        BillReport(
            bill_id=stored_bill.id,
            report_id=report_id,
            role=BillReportRole.READING,
        )
        for report_id in report_ids
    )
    session.add(
        ActHistoryEntry(
            ordinal=law_number,
            printed_text=f"Act {law_number} of 2024",
            printed_law_number=f"Act {law_number} of 2024",
            printed_title=f"{title} Act",
            third_reading_date=third_reading_date,
            kind=ActHistoryEntryKind.ACT,
            bill_link_source=BillLinkSource.HAND_KEPT,
            act_id=act.id,
            bill_id=stored_bill.id,
        )
    )
    session.commit()


def test_a_printed_third_reading_date_must_sit_on_a_report_of_the_group(
    scratch_session: Session,
) -> None:
    on_report_ids = _seed_bill(
        scratch_session,
        "alpha",
        "Alpha Bill",
        datetime(2024, 3, 4),
        datetime(2024, 4, 10),
    )
    one_day_off_ids = _seed_bill(
        scratch_session,
        "beta",
        "Beta Bill",
        datetime(2024, 3, 11),
        datetime(2024, 4, 10),
    )
    missing_report_ids = _seed_bill(
        scratch_session, "gamma", "Gamma Bill", datetime(2024, 3, 18), None
    )
    _seed_history_entry_linked_to_bill(
        scratch_session, "Alpha Bill", on_report_ids, 1, date(2024, 4, 10)
    )
    _seed_history_entry_linked_to_bill(
        scratch_session, "Beta Bill", one_day_off_ids, 2, date(2024, 4, 11)
    )
    _seed_history_entry_linked_to_bill(
        scratch_session, "Gamma Bill", missing_report_ids, 3, date(2024, 4, 10)
    )

    review_list = get_bill_review_list(scratch_session, [], [], [], [], [])

    assert [
        (miss.bill_title, miss.printed_law_number, miss.third_reading_date)
        for miss in review_list.third_reading_date_misses
    ] == [
        ("Beta Bill", "Act 2 of 2024", date(2024, 4, 11)),
        ("Gamma Bill", "Act 3 of 2024", date(2024, 4, 10)),
    ]
    assert (
        review_list.done_tests[-1].third_reading_date_count,
        review_list.done_tests[-1].third_reading_date_on_report_count,
    ) == (3, 1)
    assert [
        item.bill_title
        for item in review_list.items
        if item.kind == BillReviewItemKind.HISTORY_LINK_WITHOUT_THIRD_READING_REPORT
    ] == ["Gamma Bill"]
    assert (
        "2006 on, test 2 printed third reading: 1 of 3 (33.3%) bill and date pairs, where a linked history entry prints a third-reading date, sit on a report in the bill's group; a stored source settles 0 of the 2 that miss"
        in get_summary_lines(review_list)
    )


def test_the_acts_supplement_items_and_the_act_number_in_test_3(
    scratch_session: Session,
) -> None:
    alpha_report_ids = _seed_bill(
        scratch_session,
        "alpha",
        "Alpha Bill",
        datetime(2024, 3, 4),
        datetime(2024, 4, 10),
    )
    twin_report_ids = _seed_bill(
        scratch_session,
        "twin",
        "Supplementary Supply (FY 2024) Bill",
        datetime(2024, 11, 4),
        datetime(2024, 12, 5),
    )
    _seed_acts_listing_entries(
        scratch_session,
        [
            ("Alpha Act 2024", "10/2024", date(2024, 5, 3)),
            ("Supplementary Supply (FY 2024) Act 2024", "42/2024", date(2024, 12, 31)),
            ("Supplementary Supply (FY 2024) Act 2025", "3/2025", date(2025, 2, 14)),
            ("Alpha (Amendment) Act 2024", "11/2024", date(2024, 9, 20)),
            ("Omega Act 2024", "12/2024", date(2024, 9, 20)),
        ],
    )
    stored_bill = Bill(
        title="Alpha Bill",
        title_key="alphabill",
        first_sitting_date=datetime(2024, 3, 4),
        last_sitting_date=datetime(2024, 4, 10),
        is_passed=True,
        act_number="10/2024",
        act_number_source=ActNumberSource.ACTS_SUPPLEMENT_LISTING,
    )
    scratch_session.add(stored_bill)
    scratch_session.flush()
    assert stored_bill.id is not None
    scratch_session.add_all(
        BillReport(
            bill_id=stored_bill.id,
            report_id=report_id,
            role=BillReportRole.READING,
        )
        for report_id in alpha_report_ids
    )
    scratch_session.commit()

    review_list = get_bill_review_list(scratch_session, [], [], [], [], [])

    assert [
        (item.kind, item.report_ids, item.detail)
        for item in review_list.items
        if item.kind != BillReviewItemKind.PASSED_BILL_WITHOUT_SUPPLEMENT_ENTRY
    ] == [
        (
            BillReviewItemKind.ACTS_SUPPLEMENT_BILL_WITH_TWO_ACT_NUMBERS,
            twin_report_ids,
            "Last debated 2024-12-05; Acts Supplement entries of the title within the window: 3/2025, 42/2024",
        ),
        (
            BillReviewItemKind.ACTS_SUPPLEMENT_ENTRY_UNPLACED,
            twin_report_ids,
            "Act 42/2024 published 2024-12-31; the nearest passed bill of this title was last debated 2024-12-05, 26 days before",
        ),
        (
            BillReviewItemKind.ACTS_SUPPLEMENT_ENTRY_UNPLACED,
            twin_report_ids,
            "Act 3/2025 published 2025-02-14; the nearest passed bill of this title was last debated 2024-12-05, 71 days before",
        ),
        (
            BillReviewItemKind.ACTS_SUPPLEMENT_ENTRY_UNPLACED,
            [],
            "Act 11/2024 published 2024-09-20; no passed bill of this title",
        ),
        (
            BillReviewItemKind.ACTS_SUPPLEMENT_ENTRY_UNPLACED,
            [],
            "Act 12/2024 published 2024-09-20; no passed bill of this title",
        ),
    ]
    assert review_list.done_tests[-1] == BillEraDoneTests(
        era=BillEra.YEARS_2006_ON,
        hansard_bill_count=2,
        supplement_bill_number_count=0,
        numbered_bill_count=0,
        ruled_bill_number_count=0,
        debate_complete_bill_count=0,
        third_reading_date_count=0,
        third_reading_date_on_report_count=0,
        third_reading_date_settled_count=0,
        passed_bill_count=2,
        outcome_resolved_bill_count=2,
        unclassed_passed_bill_count=1,
        unclassed_outcome_resolved_bill_count=1,
        repealed_act_linked_bill_count=0,
        repealed_act_only_resolved_bill_count=0,
        budget_report_count=0,
        budget_report_linked_count=0,
        residue_row_count=7,
        open_fact_count=5,
        awaiting_gazette_fact_count=0,
        resolved_fact_count=2,
        ruled_fact_count=0,
    )
    assert (
        "2006 on, test 3 outcome resolved: 2 of 2 (100.0%) passed bills link to an Act, an Act number, an assent notice or a repealed Act's page or carry a class; 1 of 1 (100.0%) passed bills of no class link to an Act, an Act number, an assent notice or a repealed Act's page; 0 passed bills link to a repealed Act's page, 0 of them resolved by that link alone"
        in get_summary_lines(review_list)
    )


def test_an_act_number_a_linked_history_entry_prints_is_placed(
    scratch_session: Session,
) -> None:
    alpha_report_ids = _seed_bill(
        scratch_session,
        "alpha",
        "Alpha Bill",
        datetime(2024, 3, 4),
        datetime(2024, 4, 10),
    )
    beta_report_ids = _seed_bill(
        scratch_session,
        "beta",
        "Beta Bill",
        datetime(2024, 3, 11),
        datetime(2024, 4, 10),
    )
    _seed_acts_listing_entries(
        scratch_session,
        [
            ("Delta Act 2024", "10/2024", date(2024, 5, 3)),
            ("Epsilon Act 2024", "11/2024", date(2024, 5, 3)),
            ("Gamma Act 2024", "12/2024", date(2024, 5, 3)),
        ],
    )
    _seed_history_entry_linked_to_bill(
        scratch_session, "Alpha Bill", alpha_report_ids, 10, date(2024, 4, 10)
    )
    _seed_history_entry_linked_to_bill(
        scratch_session, "Beta Bill", beta_report_ids, 99, date(2024, 4, 10)
    )
    unlinked_act = Act(sso_code="GA2024", title="Gamma Act")
    scratch_session.add(unlinked_act)
    scratch_session.flush()
    assert unlinked_act.id is not None
    scratch_session.add(
        ActHistoryEntry(
            ordinal=1,
            printed_text="Act 12 of 2024",
            printed_law_number="Act 12 of 2024",
            printed_title="Gamma Act 2024",
            kind=ActHistoryEntryKind.ACT,
            act_id=unlinked_act.id,
        )
    )
    scratch_session.commit()

    review_list = get_bill_review_list(scratch_session, [], [], [], [], [])

    assert [
        item.detail.split(" published ")[0]
        for item in review_list.items
        if item.kind == BillReviewItemKind.ACTS_SUPPLEMENT_ENTRY_UNPLACED
    ] == ["Act 11/2024", "Act 12/2024"]


def _seed_repealed_act_entries(
    session: Session, entries: list[tuple[str, str, int, date]]
) -> None:
    capture = session.exec(select(RepealedActsCapture)).first() or (
        RepealedActsCapture(
            original_url="https://sso.agc.gov.sg/Browse/Acts/Repealed",
            archive_timestamp="20250109044700",
            capture_url="https://web.archive.org/web/20250109044700id_/https://sso.agc.gov.sg/Browse/Acts/Repealed",
            content="<html></html>",
        )
    )
    session.add(capture)
    session.flush()
    assert capture.id is not None
    session.add_all(
        RepealedActEntry(
            printed_title=printed_title,
            link=f"/Act/{sso_code}/Repealed/{repeal_date:%Y%m%d}?DocDate={repeal_date:%Y%m%d}",
            sso_code=sso_code,
            enactment_year=enactment_year,
            repeal_date=repeal_date,
            last_version_date=repeal_date,
            capture_id=capture.id,
        )
        for printed_title, sso_code, enactment_year, repeal_date in entries
    )
    session.commit()


def test_the_two_repealed_acts_item_and_the_repealed_act_counts_in_test_3(
    scratch_session: Session,
) -> None:
    alpha_report_ids = _seed_bill(
        scratch_session,
        "alpha",
        "Alpha Bill",
        datetime(1987, 3, 4),
        datetime(1987, 4, 10),
    )
    twin_report_ids = _seed_bill(
        scratch_session,
        "twin",
        "Twin (Amendment) Bill",
        datetime(1987, 7, 28),
        datetime(1987, 12, 1),
    )
    _seed_repealed_act_entries(
        scratch_session,
        [
            ("Alpha Act (Repealed)", "AA1987", 1987, date(2020, 1, 1)),
            ("Twin Act (Repealed)", "TA1963", 1963, date(1995, 1, 1)),
            ("Twin Act 1987 (Repealed)", "TA1987", 1987, date(2021, 1, 1)),
        ],
    )
    stored_bill = Bill(
        title="Alpha Bill",
        title_key="alphabill",
        first_sitting_date=datetime(1987, 3, 4),
        last_sitting_date=datetime(1987, 4, 10),
        is_passed=True,
        repealed_act_url="https://sso.agc.gov.sg/Act/AA1987/Repealed/20200101?DocDate=20200101",
        repealed_act_url_source=RepealedActUrlSource.REPEALED_ACTS_LISTING,
    )
    scratch_session.add(stored_bill)
    scratch_session.flush()
    assert stored_bill.id is not None
    scratch_session.add_all(
        BillReport(
            bill_id=stored_bill.id,
            report_id=report_id,
            role=BillReportRole.READING,
        )
        for report_id in alpha_report_ids
    )
    scratch_session.commit()

    review_list = get_bill_review_list(scratch_session, [], [], [], [], [])

    assert [
        (item.kind, item.report_ids, item.detail)
        for item in review_list.items
        if item.kind == BillReviewItemKind.REPEALED_ACT_BILL_WITH_TWO_ACTS
    ] == [
        (
            BillReviewItemKind.REPEALED_ACT_BILL_WITH_TWO_ACTS,
            twin_report_ids,
            "First debated 1987-07-28, last 1987-12-01; repealed Acts of the title that fit: TA1963, TA1987",
        )
    ]
    done_tests = review_list.done_tests[1]
    assert done_tests.era == BillEra.YEARS_1961_TO_2005
    assert done_tests.repealed_act_linked_bill_count == 1
    assert done_tests.repealed_act_only_resolved_bill_count == 1
    assert done_tests.outcome_resolved_bill_count == 1
    assert (
        "1961 to 2005, test 3 outcome resolved: 1 of 2 (50.0%) passed bills link to an Act, an Act number, an assent notice or a repealed Act's page or carry a class; 1 of 2 (50.0%) passed bills of no class link to an Act, an Act number, an assent notice or a repealed Act's page; 1 passed bills link to a repealed Act's page, 1 of them resolved by that link alone"
        in get_summary_lines(review_list)
    )


def test_a_stored_assent_resolves_a_passed_bill_in_test_3(
    scratch_session: Session,
) -> None:
    alpha_report_ids = _seed_bill(
        scratch_session,
        "alpha",
        "Alpha Bill",
        datetime(1987, 3, 4),
        datetime(1987, 4, 10),
    )
    stored_bill = Bill(
        title="Alpha Bill",
        title_key="alphabill",
        first_sitting_date=datetime(1987, 3, 4),
        last_sitting_date=datetime(1987, 4, 10),
        is_passed=True,
    )
    scratch_session.add(stored_bill)
    scratch_session.flush()
    assert stored_bill.id is not None
    scratch_session.add_all(
        BillReport(
            bill_id=stored_bill.id,
            report_id=report_id,
            role=BillReportRole.READING,
        )
        for report_id in alpha_report_ids
    )
    scratch_session.add(
        BillAssent(
            printed_title="The Alpha Bill",
            printed_date="2nd May, 1987",
            assent_date=date(1987, 5, 2),
            assent_date_kind=BillAssentDateKind.ASSENT_DAY,
            source=BillAssentSource.ASSENTS_TO_BILLS_PASSED,
            bill_id=stored_bill.id,
            report_id=alpha_report_ids[0],
        )
    )
    scratch_session.commit()

    review_list = get_bill_review_list(scratch_session, [], [], [], [], [])

    done_tests = review_list.done_tests[1]
    assert done_tests.era == BillEra.YEARS_1961_TO_2005
    assert done_tests.outcome_resolved_bill_count == 1
    assert done_tests.unclassed_outcome_resolved_bill_count == 1


def test_a_refused_assent_line_makes_one_item(scratch_session: Session) -> None:
    notice = Report(
        volumeNo=1,
        parlNo=6,
        sittingNo=None,
        sittingDate=datetime(1987, 5, 11),
        sno=1,
        original_title="ASSENTS TO BILLS PASSED",
        title="ASSENTS TO BILLS PASSED",
        reportId="assents-1987",
        reportType=ReportType.ATBP.value,
        content="<p>notice</p>",
        markdown_content=(
            "Section Name:| ASSENTS TO BILLS PASSED\n"
            "The following Bills were assented to by the President on the dates stated:\n\n"
            "2nd May, 1987\n\n(i) Gamma Bill.\n"
        ),
        htmlFileName=None,
        reportVersion=ReportVersion.SPRS2,
    )
    scratch_session.add(notice)
    scratch_session.commit()

    review_list = get_bill_review_list(scratch_session, [], [], [], [], [])

    (item,) = [
        item
        for item in review_list.items
        if item.kind == BillReviewItemKind.ASSENT_LINE_REFUSED
    ]
    assert item.era == BillEra.YEARS_1961_TO_2005
    assert item.printed_title == "Gamma Bill"
    assert item.report_ids == [notice.id]
    assert item.detail.startswith("Refused NO_BILL_PASSED_BEFORE, assented 1987-05-02")


def test_an_undated_assent_refusal_reads_on_or_before(
    scratch_session: Session,
) -> None:
    notice = Report(
        volumeNo=1,
        parlNo=0,
        sittingNo=None,
        sittingDate=datetime(1956, 8, 29),
        sno=1,
        original_title="ASSENTS TO BILLS PASSED",
        title="ASSENTS TO BILLS PASSED",
        reportId="assents-1956",
        reportType=ReportType.ATBP.value,
        content="<p>notice</p>",
        markdown_content=(
            "Section Name:| ASSENTS TO BILLS PASSED\n"
            "**Mr Speaker:** I have received two messages from His Excellency the "
            "Governor informing me that His Excellency has assented to the "
            "following Bills: (i) Hotels (Amendment) Bill.\n"
        ),
        htmlFileName=None,
        reportVersion=ReportVersion.SPRS2,
    )
    scratch_session.add(notice)
    scratch_session.commit()

    review_list = get_bill_review_list(scratch_session, [], [], [], [], [])

    (item,) = [
        item
        for item in review_list.items
        if item.kind == BillReviewItemKind.ASSENT_LINE_REFUSED
    ]
    assert item.detail.startswith(
        "Refused NO_ASSENT_DATE_PRINTED, assented on or before 1956-08-29"
    )


def test_a_refused_a2b_line_on_a_textless_notice_makes_a_residue_row(
    scratch_session: Session,
) -> None:
    notice = Report(
        volumeNo=13,
        parlNo=13,
        sittingNo=None,
        sittingDate=datetime(2017, 4, 3),
        sno=1,
        original_title="ASSENTS TO BILLS PASSED",
        title="ASSENTS TO BILLS PASSED",
        reportId="assents-2017",
        reportType=ReportType.ATBP.value,
        content=None,
        markdown_content=None,
        htmlFileName=None,
        reportVersion=ReportVersion.SPRS2,
    )
    scratch_session.add(notice)
    scratch_session.add(
        Sitting(
            parlement_no=13,
            sitting_date="3-4-2017",
            a2b=json.dumps(
                [
                    {
                        "date": "13 March 2017",
                        "bill": " i. Parks and Trees (Amendment) Bill",
                        "atbpPreviewText": "null",
                    }
                ]
            ),
        )
    )
    scratch_session.commit()

    review_list = get_bill_review_list(scratch_session, [], [], [], [], [])

    assert [
        residue_row.reason
        for residue_row in review_list.residue_rows
        if residue_row.kind == BillResidueKind.REVIEW_ITEM
        and "PARKS AND TREES" in residue_row.subject.upper()
    ] == [BillResidueReason.REFUSED_LINE_FITS_NO_PASSED_BILL_IN_ITS_WINDOW]


def test_a_budget_report_with_two_supply_bills_makes_one_item(
    scratch_session: Session,
) -> None:
    _seed_bill(
        scratch_session,
        "supply",
        "Supply Bill",
        datetime(2025, 3, 1),
        datetime(2025, 3, 20),
    )
    _seed_bill(
        scratch_session,
        "supply-fy",
        "Supply FY2025 Bill",
        datetime(2025, 3, 5),
        datetime(2025, 3, 25),
    )
    budget_report_id = seed_bill_report(
        scratch_session,
        "budget",
        ReportType.BUDGET,
        datetime(2025, 3, 10),
        "BUDGET, Head B",
        ["Sir, I beg to move."],
    )

    review_list = get_bill_review_list(scratch_session, [], [], [], [], [])

    (item,) = [
        item
        for item in review_list.items
        if item.kind == BillReviewItemKind.BUDGET_REPORT_WITH_TWO_SUPPLY_BILLS
    ]
    assert item.report_ids == [budget_report_id]
    assert item.printed_title == "BUDGET, Head B"
    assert item.era == BillEra.YEARS_2006_ON
    assert "Supply Bill (first debated 2025-03-01)" in item.detail
    assert "Supply FY2025 Bill (first debated 2025-03-05)" in item.detail


def test_the_budget_items_and_the_budget_count_in_test_5(
    scratch_session: Session,
) -> None:
    reading_report_ids = _seed_bill(
        scratch_session,
        "supply",
        "Supply Bill",
        datetime(2025, 3, 1),
        datetime(2025, 3, 20),
    )
    linked_report_id = seed_bill_report(
        scratch_session,
        "budget-linked",
        ReportType.BUDGET,
        datetime(2025, 3, 10),
        "BUDGET, Head B",
        ["Sir, I beg to move."],
    )
    near_report_id = seed_bill_report(
        scratch_session,
        "budget-near",
        ReportType.BUDGET,
        datetime(2025, 7, 1),
        "Estimates of Expenditure",
        ["Sir, I beg to move."],
    )
    far_report_id = seed_bill_report(
        scratch_session,
        "budget-far",
        ReportType.BUDGET,
        datetime(2026, 6, 1),
        "BUDGET, Head C",
        ["Sir, I beg to move."],
    )
    stored_bill = Bill(
        title="Supply Bill",
        title_key="supplybill",
        first_sitting_date=datetime(2025, 3, 1),
        last_sitting_date=datetime(2025, 3, 20),
        is_passed=True,
    )
    scratch_session.add(stored_bill)
    scratch_session.flush()
    assert stored_bill.id is not None
    scratch_session.add_all(
        BillReport(
            bill_id=stored_bill.id,
            report_id=report_id,
            role=BillReportRole.READING,
        )
        for report_id in reading_report_ids
    )
    scratch_session.add(
        BillReport(
            bill_id=stored_bill.id,
            report_id=linked_report_id,
            role=BillReportRole.BUDGET_DEBATE,
        )
    )
    scratch_session.commit()

    review_list = get_bill_review_list(scratch_session, [], [], [], [], [])

    near_item, far_item = [
        item
        for item in review_list.items
        if item.kind == BillReviewItemKind.BUDGET_REPORT_WITHOUT_SUPPLY_BILL
    ]
    assert near_item.report_ids == [near_report_id]
    assert "Supply Bill" in near_item.detail
    assert "103 days" in near_item.detail
    assert far_item.report_ids == [far_report_id]
    assert "no supply bill has a report within 120 days" in far_item.detail
    assert (
        review_list.done_tests[-1].budget_report_count,
        review_list.done_tests[-1].budget_report_linked_count,
    ) == (3, 1)
    assert (
        "2006 on, budget debates attached: 1 of 3 (33.3%) budget reports attach to a Supply Bill"
        in get_summary_lines(review_list)
    )


def _seed_stored_bill(
    session: Session,
    title: str,
    report_ids: list[int],
    is_passed: bool,
    act_number: Optional[str] = None,
) -> int:
    stored_bill = Bill(
        title=title,
        title_key=title.lower().replace(" ", ""),
        first_sitting_date=datetime(2024, 3, 4),
        last_sitting_date=datetime(2024, 4, 10),
        is_passed=is_passed,
        act_number=act_number,
        act_number_source=None
        if act_number is None
        else ActNumberSource.ACTS_SUPPLEMENT_LISTING,
    )
    session.add(stored_bill)
    session.flush()
    assert stored_bill.id is not None
    session.add_all(
        BillReport(
            bill_id=stored_bill.id,
            report_id=report_id,
            role=BillReportRole.READING,
        )
        for report_id in report_ids
    )
    session.commit()
    return stored_bill.id


def _seed_act_history_entry(
    session: Session,
    sso_code: str,
    printed_title: str,
    printed_bill_number: Optional[str],
    first_reading_date: Optional[date],
    third_reading_date: Optional[date],
    bill_id: Optional[int],
) -> None:
    act = Act(sso_code=sso_code, title=printed_title)
    session.add(act)
    session.flush()
    assert act.id is not None
    session.add(
        ActHistoryEntry(
            ordinal=1,
            printed_text=f"Act 1 of {sso_code}",
            printed_law_number=f"Act 1 of {sso_code}",
            printed_title=printed_title,
            printed_bill_number=printed_bill_number,
            first_reading_date=first_reading_date,
            third_reading_date=third_reading_date,
            kind=ActHistoryEntryKind.ACT,
            bill_link_source=None if bill_id is None else BillLinkSource.HAND_KEPT,
            act_id=act.id,
            bill_id=bill_id,
        )
    )
    session.commit()


def _seed_assent_notice(
    session: Session, report_id: str, sitting_date: datetime, assent_lines: str
) -> int:
    notice = Report(
        volumeNo=1,
        parlNo=6,
        sittingNo=None,
        sittingDate=sitting_date,
        sno=1,
        original_title="ASSENTS TO BILLS PASSED",
        title="ASSENTS TO BILLS PASSED",
        reportId=report_id,
        reportType=ReportType.ATBP.value,
        content="<p>notice</p>",
        markdown_content=(
            "Section Name:| ASSENTS TO BILLS PASSED\n"
            "The following Bills were assented to by the President on the dates stated:\n\n"
            f"{assent_lines}\n"
        ),
        htmlFileName=None,
        reportVersion=ReportVersion.SPRS2,
    )
    session.add(notice)
    session.commit()
    assert notice.id is not None
    return notice.id


def _get_subject_to_reason(
    session: Session, kind: BillResidueKind
) -> dict[str, BillResidueReason]:
    return {
        residue_row.subject: residue_row.reason
        for residue_row in get_bill_review_list(
            session, [], [], [], [], []
        ).residue_rows
        if residue_row.kind == kind
    }


def test_a_history_entry_printing_a_missing_number_on_an_unnumbered_bill_settles_it(
    scratch_session: Session,
) -> None:
    _seed_bill(scratch_session, "alpha", "Alpha Bill", datetime(2024, 3, 4), None)
    beta_report_ids = _seed_bill(
        scratch_session, "beta", "Beta Bill", datetime(2023, 12, 20), None
    )
    _seed_bill(scratch_session, "gamma", "Gamma Bill", datetime(2024, 3, 18), None)
    _seed_listing_entries(
        scratch_session,
        [
            ("Alpha Bill", "1/2024", date(2024, 3, 5)),
            ("Gamma Bill", "3/2024", date(2024, 3, 19)),
        ],
    )

    assert _get_subject_to_reason(
        scratch_session, BillResidueKind.SUPPLEMENT_NUMBER_WITHOUT_BILL
    ) == {"2 of the 2024 series": BillResidueReason.PRINTED_BY_NO_STORED_SOURCE}

    _seed_act_history_entry(
        scratch_session, "BA2024", "Beta Act 2024", "2/2024", None, None, None
    )

    assert _get_subject_to_reason(
        scratch_session, BillResidueKind.SUPPLEMENT_NUMBER_WITHOUT_BILL
    ) == {"2/2024": BillResidueReason.PRINTED_ONLY_IN_A_HISTORY_ENTRY}

    _seed_act_history_entry(
        scratch_session,
        "BB2024",
        "Beta Act 2024",
        "2/2024",
        None,
        None,
        _seed_stored_bill(scratch_session, "Beta Bill", beta_report_ids, False),
    )

    assert _get_subject_to_reason(
        scratch_session, BillResidueKind.SUPPLEMENT_NUMBER_WITHOUT_BILL
    ) == {"2/2024": BillResidueReason.HISTORY_PRINTS_THE_NUMBER_ON_AN_UNNUMBERED_BILL}


def _get_passed_bill_reason(session: Session) -> BillResidueReason:
    (reason,) = _get_subject_to_reason(
        session, BillResidueKind.PASSED_BILL_WITHOUT_OUTCOME
    ).values()
    return reason


def test_each_stored_source_takes_a_passed_bill_out_of_its_open_class(
    scratch_session: Session,
) -> None:
    alpha_report_ids = _seed_bill(
        scratch_session,
        "alpha",
        "Alpha Bill",
        datetime(2024, 3, 4),
        datetime(2024, 4, 10),
    )
    _seed_stored_bill(scratch_session, "Alpha Bill", alpha_report_ids, True)
    _seed_listing_entries(scratch_session, [("Alpha Bill", "1/2024", date(2024, 3, 5))])
    reasons = [_get_passed_bill_reason(scratch_session)]
    _seed_acts_listing_entries(
        scratch_session, [("Omega Act 2024", "1/2024", date(2024, 1, 5))]
    )
    reasons.append(_get_passed_bill_reason(scratch_session))
    _seed_acts_listing_entries(
        scratch_session, [("Psi Act 2024", "2/2024", date(2024, 6, 5))]
    )
    reasons.append(_get_passed_bill_reason(scratch_session))
    scratch_session.add(
        EgazetteSupplement(
            url="https://assets.egazette.gov.sg/2024/Legislative%20Supplements/Acts%20Supplement/03.pdf",
            year=2024,
            supplement_kind=EgazetteSupplementKind.ACTS,
            number=3,
            file_path="2024/acts/03.pdf",
            size_bytes=1,
            sha256="1" * 64,
            printed_title="Alpha Bill",
            printed_bill_number="1/2024",
            bill_number="1/2024",
            first_reading_date=date(2024, 3, 4),
            passing_date=date(2024, 4, 10),
            fetched_at=datetime(2026, 11, 8, tzinfo=timezone.utc),
        )
    )
    scratch_session.commit()
    reasons.append(_get_passed_bill_reason(scratch_session))
    _seed_repealed_act_entries(
        scratch_session,
        [("Alpha Act (Repealed)", "AA2024", 2024, date(2025, 1, 1))],
    )
    reasons.append(_get_passed_bill_reason(scratch_session))
    _seed_acts_listing_entries(
        scratch_session,
        [
            ("Alpha Act 2024", "3/2024", date(2024, 5, 3)),
            ("Alpha Act 2024", "4/2024", date(2024, 5, 3)),
        ],
    )
    reasons.append(_get_passed_bill_reason(scratch_session))
    _seed_act_history_entry(
        scratch_session, "AB2024", "Alpha Act 2024", "1/2024", None, None, None
    )
    reasons.append(_get_passed_bill_reason(scratch_session))
    scratch_session.add(
        BillStageLine(
            stage=BillStage.THIRD_READING,
            printed_text=_THIRD_READING_LINE,
            ordinal=1,
            sprs_report_id="alpha-third",
        )
    )
    _seed_assent_notice(
        scratch_session,
        "assents-2024",
        datetime(2024, 5, 6),
        "2nd May, 2024\n\n(i) Alpha Bill.",
    )
    reasons.append(_get_passed_bill_reason(scratch_session))

    assert reasons == [
        BillResidueReason.NO_STORED_SOURCE_COVERS_ITS_DATE,
        BillResidueReason.PASSED_AFTER_THE_LATEST_STORED_ACT,
        BillResidueReason.NO_TEST_FINDS_IT_IN_THE_SOURCES_COVERING_ITS_DATE,
        BillResidueReason.EGAZETTE_PRINTS_THE_ACT,
        BillResidueReason.REPEALED_LIST_PRINTS_AN_ACT_OF_THE_TITLE,
        BillResidueReason.ACTS_LISTING_PRINTS_AN_ACT_OF_THE_TITLE,
        BillResidueReason.UNLINKED_HISTORY_ENTRY_NAMES_THE_BILL,
        BillResidueReason.ASSENT_PLANNED_FROM_A_NOTICE,
    ]


def _get_review_item_reasons(
    session: Session,
    hand_kept_bills: list[HandKeptBill],
    hand_kept_passed_bills: list[HandKeptPassedBill],
    bill_review_rulings: list[BillReviewRuling],
) -> dict[str, BillResidueReason]:
    return {
        residue_row.subject: residue_row.reason
        for residue_row in get_bill_review_list(
            session,
            [],
            hand_kept_bills,
            [],
            hand_kept_passed_bills,
            bill_review_rulings,
        ).residue_rows
        if residue_row.kind == BillResidueKind.REVIEW_ITEM
    }


def test_a_hand_kept_bill_or_history_dates_on_both_parts_confirm_a_merge(
    scratch_session: Session,
) -> None:
    head_report_ids = _seed_bill(
        scratch_session, "omega", "Omega Bill", datetime(2024, 3, 4), None
    )
    tail_report_id = seed_bill_report(
        scratch_session,
        "omega-tail",
        ReportType.BILL,
        datetime(2025, 6, 2),
        "Omega Bill",
        [_THIRD_READING_LINE],
    )
    merge_subject = "SPLIT_BILL_MERGE: Omega Bill"

    assert (
        _get_review_item_reasons(scratch_session, [], [], [])[merge_subject]
        == BillResidueReason.MERGE_CONFIRMED_BY_NO_STORED_SOURCE
    )
    assert (
        _get_review_item_reasons(
            scratch_session,
            [
                HandKeptBill(
                    title="Omega Bill",
                    report_ids=["omega-first", "omega-tail"],
                    reason="A reason.",
                )
            ],
            [],
            [],
        )[merge_subject]
        == BillResidueReason.MERGE_IS_A_HAND_KEPT_BILL
    )

    _seed_act_history_entry(
        scratch_session,
        "OA2025",
        "Omega Act 2025",
        None,
        date(2024, 3, 4),
        date(2025, 6, 2),
        _seed_stored_bill(
            scratch_session, "Omega Bill", head_report_ids + [tail_report_id], True
        ),
    )

    assert (
        _get_review_item_reasons(scratch_session, [], [], [])[merge_subject]
        == BillResidueReason.HISTORY_DATES_FALL_ON_BOTH_PARTS_OF_THE_MERGE
    )


def test_a_bill_holding_the_number_settles_a_supplement_item(
    scratch_session: Session,
) -> None:
    _seed_bill(scratch_session, "alpha", "Alpha Bill", datetime(2024, 3, 4), None)
    epsilon_report_ids = _seed_bill(
        scratch_session, "epsilon", "Epsilon Bill", datetime(2024, 5, 6), None
    )
    _seed_bill(scratch_session, "gamma", "Gamma Bill", datetime(2024, 3, 18), None)
    _seed_listing_entries(
        scratch_session,
        [
            ("Alpha Bill", "1/2024", date(2024, 3, 5)),
            ("Delta Bill", "2/2024", date(2023, 3, 12)),
            ("Gamma Bill", "3/2024", date(2024, 3, 19)),
        ],
    )
    misprint_subject = "MISPRINTED_PUBLICATION_DATE: Delta Bill"

    assert (
        _get_review_item_reasons(scratch_session, [], [], [])[misprint_subject]
        == BillResidueReason.NUMBER_HAS_NO_BILL
    )

    _seed_act_history_entry(
        scratch_session,
        "EA2024",
        "Epsilon Act 2024",
        "2/2024",
        None,
        None,
        _seed_stored_bill(scratch_session, "Epsilon Bill", epsilon_report_ids, False),
    )

    assert (
        _get_review_item_reasons(scratch_session, [], [], [])[misprint_subject]
        == BillResidueReason.NUMBER_HELD_BY_A_BILL
    )


def test_an_act_number_of_the_last_reading_year_settles_two_act_numbers(
    scratch_session: Session,
) -> None:
    _seed_bill(
        scratch_session,
        "twin",
        "Supplementary Supply (FY 2024) Bill",
        datetime(2024, 11, 4),
        datetime(2024, 12, 5),
    )
    two_subject = (
        "ACTS_SUPPLEMENT_BILL_WITH_TWO_ACT_NUMBERS: Supplementary Supply (FY 2024) Bill"
    )
    reasons: list[Optional[BillResidueReason]] = []
    for act_number, publication_date in [
        ("3/2025", date(2025, 2, 14)),
        ("4/2025", date(2025, 2, 21)),
        ("42/2024", date(2024, 12, 31)),
        ("43/2024", date(2024, 12, 31)),
    ]:
        _seed_acts_listing_entries(
            scratch_session,
            [
                (
                    "Supplementary Supply (FY 2024) Act",
                    act_number,
                    publication_date,
                )
            ],
        )
        reasons.append(
            _get_review_item_reasons(scratch_session, [], [], []).get(two_subject)
        )

    assert reasons == [
        None,
        BillResidueReason.NO_ACT_NUMBER_OF_THE_LAST_READING_YEAR,
        BillResidueReason.ONE_ACT_NUMBER_OF_THE_LAST_READING_YEAR,
        BillResidueReason.SEVERAL_ACT_NUMBERS_OF_THE_LAST_READING_YEAR,
    ]


def test_one_passed_bill_of_the_title_in_the_act_year_settles_an_unplaced_act(
    scratch_session: Session,
) -> None:
    _seed_acts_listing_entries(
        scratch_session, [("Omega Act 2024", "50/2024", date(2024, 9, 20))]
    )
    unplaced_subject = "ACTS_SUPPLEMENT_ENTRY_UNPLACED: Omega Act 2024"
    reasons = [_get_review_item_reasons(scratch_session, [], [], [])[unplaced_subject]]
    _seed_bill(
        scratch_session,
        "omega",
        "Omega Bill",
        datetime(2024, 1, 2),
        datetime(2024, 1, 10),
    )
    reasons.append(
        _get_review_item_reasons(scratch_session, [], [], [])[unplaced_subject]
    )
    _seed_bill(
        scratch_session,
        "second-omega",
        "Omega Bill",
        datetime(2024, 2, 5),
        datetime(2024, 2, 20),
    )
    reasons.append(
        _get_review_item_reasons(scratch_session, [], [], [])[unplaced_subject]
    )

    assert reasons == [
        BillResidueReason.NO_PASSED_BILL_OF_THE_TITLE_IN_THE_ACT_YEAR,
        BillResidueReason.ONE_PASSED_BILL_OF_THE_TITLE_IN_THE_ACT_YEAR,
        BillResidueReason.SEVERAL_PASSED_BILLS_OR_ACTS_OF_THE_TITLE_IN_THE_ACT_YEAR,
    ]


def test_one_repealed_act_under_the_exact_title_settles_two_repealed_acts(
    scratch_session: Session,
) -> None:
    _seed_bill(
        scratch_session,
        "twin",
        "Twin (Amendment) Bill",
        datetime(1987, 7, 28),
        datetime(1987, 12, 1),
    )
    _seed_repealed_act_entries(
        scratch_session,
        [
            ("Twin Act (Repealed)", "TA1963", 1963, date(1995, 1, 1)),
            ("Twin Act 1987 (Repealed)", "TA1987", 1987, date(2021, 1, 1)),
        ],
    )
    repealed_subject = "REPEALED_ACT_BILL_WITH_TWO_ACTS: Twin (Amendment) Bill"
    reasons = [_get_review_item_reasons(scratch_session, [], [], [])[repealed_subject]]
    _seed_repealed_act_entries(
        scratch_session,
        [("Twin (Amendment) Act 1987 (Repealed)", "TAA1987", 1987, date(2021, 1, 1))],
    )
    reasons.append(
        _get_review_item_reasons(scratch_session, [], [], [])[repealed_subject]
    )
    _seed_repealed_act_entries(
        scratch_session,
        [("Twin (Amendment) Act (Repealed)", "TAB1987", 1985, date(2022, 1, 1))],
    )
    reasons.append(
        _get_review_item_reasons(scratch_session, [], [], [])[repealed_subject]
    )

    assert reasons == [
        BillResidueReason.NO_REPEALED_ACT_UNDER_THE_EXACT_TITLE,
        BillResidueReason.ONE_REPEALED_ACT_UNDER_THE_EXACT_TITLE,
        BillResidueReason.SEVERAL_REPEALED_ACTS_UNDER_THE_EXACT_TITLE,
    ]


def test_printed_dates_on_the_numbered_bill_settle_a_link_by_number_only(
    scratch_session: Session,
) -> None:
    _seed_bill(
        scratch_session,
        "alpha",
        "Alpha Bill",
        datetime(2024, 3, 4),
        datetime(2024, 4, 10),
    )
    _seed_listing_entries(scratch_session, [("Alpha Bill", "1/2024", date(2024, 3, 5))])
    _seed_act_history_entry(
        scratch_session,
        "AA2024",
        "Alpha Act 2024",
        "1/2024",
        date(2024, 3, 5),
        date(2024, 4, 11),
        None,
    )
    number_subject = "HISTORY_LINK_BY_NUMBER_ONLY: Alpha Act 2024"
    reasons = [_get_review_item_reasons(scratch_session, [], [], [])[number_subject]]
    entry_row = scratch_session.exec(select(ActHistoryEntry)).one()
    entry_row.third_reading_date = date(2024, 4, 10)
    scratch_session.add(entry_row)
    scratch_session.commit()
    reasons.append(
        _get_review_item_reasons(scratch_session, [], [], [])[number_subject]
    )

    assert reasons == [
        BillResidueReason.PRINTED_DATES_MISS_THE_NUMBERED_BILL,
        BillResidueReason.PRINTED_DATES_FALL_ON_THE_NUMBERED_BILL,
    ]


def test_a_printed_third_reading_settles_a_disagreeing_link_before_a_ruling(
    scratch_session: Session,
) -> None:
    _seed_bill(
        scratch_session,
        "alpha",
        "Alpha Bill",
        datetime(2024, 3, 4),
        datetime(2024, 4, 10),
    )
    beta_report_ids = _seed_bill(
        scratch_session,
        "beta",
        "Beta Bill",
        datetime(2024, 3, 11),
        datetime(2024, 4, 17),
    )
    _seed_listing_entries(
        scratch_session,
        [
            ("Alpha Bill", "1/2024", date(2024, 3, 5)),
            ("Beta Bill", "2/2024", date(2024, 3, 12)),
        ],
    )
    _seed_act_history_entry(
        scratch_session,
        "BA2024",
        "Beta Act 2024",
        "1/2024",
        date(2024, 3, 4),
        date(2024, 4, 24),
        _seed_stored_bill(scratch_session, "Beta Bill", beta_report_ids, True),
    )
    disagree_subject = "HISTORY_LINK_RULES_DISAGREE: Beta Act 2024"
    ruling = BillReviewRuling(
        kind=BillReviewItemKind.HISTORY_LINK_RULES_DISAGREE,
        sso_code="BA2024",
        ordinal=1,
        ruling_date=date(2026, 11, 8),
        ruling="The title link stands.",
    )

    assert (
        _get_review_item_reasons(scratch_session, [], [], [])[disagree_subject]
        == BillResidueReason.PRINTED_DATES_DO_NOT_SETTLE_THE_LINK
    )
    assert (
        _get_review_item_reasons(scratch_session, [], [], [ruling])[disagree_subject]
        == BillResidueReason.RULING_IN_THE_RULINGS_FILE
    )

    entry_row = scratch_session.exec(select(ActHistoryEntry)).one()
    entry_row.third_reading_date = date(2024, 4, 17)
    scratch_session.add(entry_row)
    scratch_session.commit()

    assert (
        _get_review_item_reasons(scratch_session, [], [], [])[disagree_subject]
        == BillResidueReason.PRINTED_THIRD_READING_PICKS_THE_LINKED_BILL
    )
    with pytest.raises(HansardHandKeptEntryError):
        get_bill_review_list(scratch_session, [], [], [], [], [ruling])


def test_a_hand_kept_third_reading_on_the_printed_date_settles_a_history_item(
    scratch_session: Session,
) -> None:
    gamma_report_ids = _seed_bill(
        scratch_session, "gamma", "Gamma Bill", datetime(2024, 3, 18), None
    )
    _seed_bill(
        scratch_session,
        "omnibus",
        "Omnibus Bill",
        datetime(2024, 3, 25),
        datetime(2024, 4, 10),
    )
    _seed_history_entry_linked_to_bill(
        scratch_session, "Gamma Bill", gamma_report_ids, 3, date(2024, 4, 10)
    )
    history_subject = "HISTORY_LINK_WITHOUT_THIRD_READING_REPORT: Gamma Bill Act"

    assert (
        _get_review_item_reasons(scratch_session, [], [], [])[history_subject]
        == BillResidueReason.PRINTED_DATE_ON_NO_REPORT_OF_THE_BILL
    )
    assert (
        _get_review_item_reasons(
            scratch_session,
            [],
            [
                HandKeptPassedBill(
                    report_id="gamma-first",
                    title="Gamma Bill",
                    third_reading_report_id="omnibus-third",
                    printed_line=_THIRD_READING_LINE,
                    reason="A reason.",
                )
            ],
            [],
        )[history_subject]
        == BillResidueReason.HAND_KEPT_THIRD_READING_ON_THE_PRINTED_DATE
    )


def test_a_ruling_settles_a_budget_item_and_a_ruling_that_settles_none_raises(
    scratch_session: Session,
) -> None:
    _seed_bill(
        scratch_session,
        "supply",
        "Supply Bill",
        datetime(2025, 3, 1),
        datetime(2025, 3, 20),
    )
    _seed_bill(
        scratch_session,
        "supply-fy",
        "Supply FY2025 Bill",
        datetime(2025, 3, 5),
        datetime(2025, 3, 25),
    )
    seed_bill_report(
        scratch_session,
        "budget",
        ReportType.BUDGET,
        datetime(2025, 3, 10),
        "BUDGET, Head B",
        ["Sir, I beg to move."],
    )
    budget_subject = "BUDGET_REPORT_WITH_TWO_SUPPLY_BILLS: BUDGET, Head B"
    two_bill_ruling = BillReviewRuling(
        kind=BillReviewItemKind.BUDGET_REPORT_WITH_TWO_SUPPLY_BILLS,
        report_id="budget",
        ruling_date=date(2026, 11, 9),
        ruling="Leave the debate unattached.",
    )

    assert (
        _get_review_item_reasons(scratch_session, [], [], [])[budget_subject]
        == BillResidueReason.TWO_SUPPLY_BILL_WINDOWS_HOLD_THE_DEBATE
    )
    unruled_done_tests = get_bill_review_list(
        scratch_session, [], [], [], [], []
    ).done_tests[-1]
    review_list = get_bill_review_list(
        scratch_session, [], [], [], [], [two_bill_ruling]
    )
    assert {
        residue_row.subject: residue_row.reason
        for residue_row in review_list.residue_rows
        if residue_row.kind == BillResidueKind.REVIEW_ITEM
    }[budget_subject] == BillResidueReason.RULING_IN_THE_RULINGS_FILE
    assert (
        review_list.done_tests[-1].open_fact_count,
        review_list.done_tests[-1].ruled_fact_count,
    ) == (unruled_done_tests.open_fact_count - 1, 1)
    with pytest.raises(HansardHandKeptEntryError):
        get_bill_review_list(
            scratch_session,
            [],
            [],
            [],
            [],
            [
                two_bill_ruling.model_copy(
                    update={
                        "kind": BillReviewItemKind.BUDGET_REPORT_WITHOUT_SUPPLY_BILL
                    }
                )
            ],
        )


def _get_residue_row(
    session: Session,
    subject: str,
    hand_kept_bills: list[HandKeptBill],
    hand_kept_passed_bills: list[HandKeptPassedBill],
) -> BillResidueRow:
    (residue_row,) = [
        residue_row
        for residue_row in get_bill_review_list(
            session, [], hand_kept_bills, [], hand_kept_passed_bills, []
        ).residue_rows
        if residue_row.subject == subject
    ]
    return residue_row


def _seed_minutes(session: Session, sitting_date: date, extracted_text: str) -> None:
    session.add(
        Minutes(
            sitting_date=sitting_date,
            status=MinutesStatus.TEXT_STORED,
            extracted_text=extracted_text,
        )
    )
    session.commit()


def test_a_listing_title_printing_ordinance_settles_its_number(
    scratch_session: Session,
) -> None:
    _seed_bill(scratch_session, "alpha", "Alpha Bill", datetime(1963, 12, 4), None)
    trade_union_report_ids = _seed_bill(
        scratch_session,
        "trade-unions",
        "TRADE UNIONS (AMENDMENT) BILL",
        datetime(1963, 12, 18),
        None,
    )
    _seed_bill(scratch_session, "gamma", "Gamma Bill", datetime(1963, 12, 20), None)
    _seed_listing_entries(
        scratch_session,
        [
            ("Alpha Bill", "1/1963", date(1963, 12, 5)),
            ("Trade Unions (Amendment) Ordinance Bill", "2/1963", date(1963, 12, 18)),
            ("Gamma Bill", "3/1963", date(1963, 12, 21)),
        ],
    )

    number_row = _get_residue_row(scratch_session, "2/1963", [], [])

    assert number_row.status == BillResidueStatus.RESOLVED_BY_STORED_SOURCE
    assert (
        number_row.reason
        == BillResidueReason.LISTING_NAMES_ONE_UNNUMBERED_BILL_READ_IN_ITS_WINDOW
    )
    assert number_row.report_ids == trade_union_report_ids

    _seed_bill(
        scratch_session,
        "second-trade-unions",
        "TRADE UNIONS (AMENDMENT) BILL",
        datetime(1963, 12, 16),
        None,
    )

    assert (
        _get_residue_row(scratch_session, "2/1963", [], []).reason
        == BillResidueReason.LISTING_TITLE_FITS_SEVERAL_UNNUMBERED_BILLS_IN_ITS_WINDOW
    )


def test_a_listing_entry_settles_a_bill_first_read_the_year_before(
    scratch_session: Session,
) -> None:
    _seed_bill(scratch_session, "alpha", "Alpha Bill", datetime(1961, 12, 6), None)
    rehabilitation_report_ids = _seed_bill(
        scratch_session,
        "rehabilitation",
        "1946 REHABILITATION LOAN APPROPRIATION (REPEAL) BILL",
        datetime(1961, 12, 20),
        None,
    )
    _seed_bill(scratch_session, "gamma", "Gamma Bill", datetime(1962, 1, 10), None)
    _seed_listing_entries(
        scratch_session,
        [
            ("Alpha Bill", "124/1961", date(1961, 12, 7)),
            (
                "Rehabilitation Loan Appropriation (Repeal) Ordinance",
                "125/1962",
                date(1962, 1, 2),
            ),
            ("Gamma Bill", "126/1962", date(1962, 1, 11)),
        ],
    )

    number_row = _get_residue_row(scratch_session, "125/1962", [], [])

    assert number_row.status == BillResidueStatus.RESOLVED_BY_STORED_SOURCE
    assert (
        number_row.reason
        == BillResidueReason.LISTING_NAMES_ONE_UNNUMBERED_BILL_READ_IN_ITS_WINDOW
    )
    assert number_row.report_ids == rehabilitation_report_ids


def test_an_unnumbered_passed_bill_of_1961_names_the_gap_it_was_read_in(
    scratch_session: Session,
) -> None:
    _seed_bill(scratch_session, "alpha", "Alpha Bill", datetime(1961, 3, 1), None)
    _seed_bill(
        scratch_session,
        "beta",
        "Beta Bill",
        datetime(1961, 3, 10),
        datetime(1961, 3, 15),
    )
    _seed_bill(scratch_session, "gamma", "Gamma Bill", datetime(1961, 3, 20), None)
    _seed_bill(
        scratch_session,
        "zeta",
        "Zeta Bill",
        datetime(1961, 4, 10),
        datetime(1961, 4, 20),
    )
    _seed_listing_entries(
        scratch_session,
        [
            ("Alpha Bill", "124/1961", date(1961, 3, 2)),
            ("Gamma Bill", "126/1961", date(1961, 3, 21)),
        ],
    )

    beta_row = _get_residue_row(
        scratch_session, "PASSED_BILL_WITHOUT_SUPPLEMENT_ENTRY: Beta Bill", [], []
    )

    assert beta_row.status == BillResidueStatus.OPEN
    assert (
        beta_row.reason == BillResidueReason.FIRST_READ_IN_THE_GAP_OF_A_MISSING_NUMBER
    )
    assert (
        _get_residue_row(
            scratch_session, "PASSED_BILL_WITHOUT_SUPPLEMENT_ENTRY: Zeta Bill", [], []
        ).reason
        == BillResidueReason.FIRST_READ_IN_NO_GAP_OF_A_MISSING_NUMBER
    )
    number_row = _get_residue_row(scratch_session, "125 of the 1961 series", [], [])
    assert number_row.reason == BillResidueReason.PRINTED_BY_NO_STORED_SOURCE
    assert "Beta Bill" in number_row.detail


def test_a_select_committee_report_links_an_unnumbered_bill_to_its_numbered_half(
    scratch_session: Session,
) -> None:
    recovery_report_ids = _seed_bill(
        scratch_session,
        "recovery",
        "RECOVERY OF POSSESSION OF CONTROLLED PREMISES (SPECIAL PROVISIONS) BILL",
        datetime(1968, 11, 6),
        None,
    )
    premises_report_ids = _seed_bill(
        scratch_session,
        "premises",
        "CONTROLLED PREMISES (SPECIAL PROVISIONS) BILL",
        datetime(1969, 9, 3),
        datetime(1969, 10, 15),
    )
    _seed_listing_entries(
        scratch_session,
        [
            (
                "Recovery of Possession of Controlled Premises (Special Provisions) Bill",
                "1/1968",
                date(1968, 11, 7),
            )
        ],
    )
    premises_subject = "PASSED_BILL_WITHOUT_SUPPLEMENT_ENTRY: CONTROLLED PREMISES (SPECIAL PROVISIONS) BILL"

    assert (
        _get_residue_row(scratch_session, premises_subject, [], []).status
        == BillResidueStatus.OPEN
    )

    select_committee_report = SelectCommitteeReport(
        parliament_report_id=184,
        printed_title="Report of the Select Committee on the Recovery of Possession of Controlled Premises (Special Provisions) Bill",
        presentation_date=date(1969, 8, 1),
        printed_parliament="2nd Parliament",
        printed_session="1st Session",
    )
    scratch_session.add(select_committee_report)
    scratch_session.flush()
    assert select_committee_report.id is not None
    scratch_session.add_all(
        SelectCommitteeReportBill(
            rule=SelectCommitteeLinkRule.HAND_KEPT,
            select_committee_report_id=select_committee_report.id,
            bill_id=_seed_stored_bill(scratch_session, title, report_ids, is_passed),
        )
        for title, report_ids, is_passed in [
            ("Recovery Bill", recovery_report_ids, False),
            ("Premises Bill", premises_report_ids, True),
        ]
    )
    scratch_session.commit()

    premises_row = _get_residue_row(scratch_session, premises_subject, [], [])
    assert premises_row.status == BillResidueStatus.RESOLVED_BY_STORED_SOURCE
    assert (
        premises_row.reason
        == BillResidueReason.SELECT_COMMITTEE_REPORT_LINKS_IT_TO_A_NUMBERED_BILL
    )


def test_a_bill_whose_report_is_another_bills_hand_kept_third_reading_is_settled(
    scratch_session: Session,
) -> None:
    _seed_bill(scratch_session, "supply", "SUPPLY BILL", datetime(1970, 3, 4), None)
    seed_bill_report(
        scratch_session,
        "consideration-third",
        ReportType.BILL,
        datetime(1970, 3, 25),
        "CONSIDERATION OF MORE THAN ONE ITEM OF SUPPLY BILL",
        [_THIRD_READING_LINE],
    )
    hand_kept_passed_bills = [
        HandKeptPassedBill(
            report_id="supply-first",
            title="SUPPLY BILL",
            third_reading_report_id="consideration-third",
            printed_line=_THIRD_READING_LINE,
            reason="A reason.",
        )
    ]
    consideration_title = "CONSIDERATION OF MORE THAN ONE ITEM OF SUPPLY BILL"

    passed_row = _get_residue_row(
        scratch_session, consideration_title, [], hand_kept_passed_bills
    )
    item_row = _get_residue_row(
        scratch_session,
        f"PASSED_BILL_WITHOUT_SUPPLEMENT_ENTRY: {consideration_title}",
        [],
        hand_kept_passed_bills,
    )

    assert passed_row.status == BillResidueStatus.RESOLVED_BY_STORED_SOURCE
    assert item_row.status == BillResidueStatus.RESOLVED_BY_STORED_SOURCE
    assert (
        passed_row.reason
        == item_row.reason
        == BillResidueReason.HAND_KEPT_LIST_GIVES_ITS_REPORTS_TO_ANOTHER_BILL
    )


def test_a_notice_printing_the_title_without_a_date_settles_a_passed_bill(
    scratch_session: Session,
) -> None:
    title = "RETIREMENT FROM THE PUBLIC SERVICE (COMPENSATION) BILL"
    _seed_bill(
        scratch_session,
        "retirement",
        title,
        datetime(1956, 12, 5),
        datetime(1956, 12, 6),
    )
    _seed_assent_notice(
        scratch_session,
        "assents-1957",
        datetime(1957, 1, 9),
        "I have received three messages dated 10th, 13th and 18th December, 1956, assented to the following Bills:\n\n"
        "i) Criminal Procedure Code (Amendment) Bill;\n\n"
        "vii) Retirement from the Public Service (Compensation) Bill",
    )

    passed_row = _get_residue_row(scratch_session, title, [], [])

    assert passed_row.status == BillResidueStatus.RESOLVED_BY_STORED_SOURCE
    assert passed_row.reason == BillResidueReason.ASSENT_NOTICE_PRINTS_ITS_TITLE

    _seed_bill(
        scratch_session,
        "second-retirement",
        title,
        datetime(1956, 11, 7),
        datetime(1956, 11, 8),
    )

    assert {
        residue_row.reason
        for residue_row in get_bill_review_list(
            scratch_session, [], [], [], [], []
        ).residue_rows
        if residue_row.subject == title
    } == {
        BillResidueReason.REFUSED_ASSENT_LINE_FITS_IT_AND_ANOTHER_BILL_WITHOUT_AN_OUTCOME
    }


def test_a_notice_printing_the_changed_to_title_settles_a_passed_bill(
    scratch_session: Session,
) -> None:
    title = "QUEEN STREET AND SILAT ROAD SIKH GURDAWARAS BILL"
    report_ids = _seed_bill(
        scratch_session, "sikh", title, datetime(1961, 3, 8), datetime(1961, 4, 26)
    )
    report = scratch_session.get(Report, report_ids[-1])
    assert report is not None
    report.subtitle = "(changed to Central Sikh Gurdwara Board Bill)"
    scratch_session.add(report)
    scratch_session.commit()
    _seed_assent_notice(
        scratch_session,
        "assents-1961",
        datetime(1961, 5, 24),
        "assented to the following Bills:\n\n(vii) Central Sikh Gurdwara Board Bill",
    )

    passed_row = _get_residue_row(scratch_session, title, [], [])

    assert passed_row.status == BillResidueStatus.RESOLVED_BY_STORED_SOURCE
    assert passed_row.reason == BillResidueReason.ASSENT_NOTICE_PRINTS_ITS_TITLE


def test_a_refused_line_of_a_misprinted_title_fits_the_one_bill_without_an_outcome(
    scratch_session: Session,
) -> None:
    title = "RURAL BOARD (UNAUTHORISED BUILDINGS) BILL"
    _seed_bill(
        scratch_session, "rural", title, datetime(1963, 3, 6), datetime(1963, 4, 8)
    )
    _seed_assent_notice(
        scratch_session,
        "assents-1963",
        datetime(1963, 4, 24),
        "18th April, 1963\n\n(i) Rural Boad (Unauthorised Buildings) Bill.",
    )

    passed_row = _get_residue_row(scratch_session, title, [], [])
    line_row = _get_residue_row(
        scratch_session,
        "ASSENT_LINE_REFUSED: Rural Boad (Unauthorised Buildings) Bill",
        [],
        [],
    )

    assert passed_row.status == BillResidueStatus.RESOLVED_BY_STORED_SOURCE
    assert line_row.status == BillResidueStatus.RESOLVED_BY_STORED_SOURCE
    assert passed_row.reason == BillResidueReason.REFUSED_ASSENT_LINE_FITS_IT_ALONE
    assert (
        line_row.reason
        == BillResidueReason.REFUSED_LINE_FITS_ONE_BILL_WITHOUT_AN_OUTCOME
    )


def test_a_refused_line_fitting_two_bills_waits_until_one_has_an_outcome(
    scratch_session: Session,
) -> None:
    customs_report_ids = _seed_bill(
        scratch_session,
        "customs",
        "CUSTOMS (AMENDMENT) BILL",
        datetime(1958, 12, 3),
        datetime(1959, 1, 21),
    )
    _seed_bill(
        scratch_session,
        "customs-three",
        "CUSTOMS (AMENDMENT NO. 3) BILL",
        datetime(1958, 12, 4),
        datetime(1959, 1, 22),
    )
    _seed_assent_notice(
        scratch_session,
        "assents-1959",
        datetime(1959, 2, 11),
        "6th February, 1959\n\n(i) Customs (Amendmnt) Bill.",
    )
    line_subject = "ASSENT_LINE_REFUSED: Customs (Amendmnt) Bill"
    third_title = "CUSTOMS (AMENDMENT NO. 3) BILL"

    assert (
        _get_residue_row(scratch_session, line_subject, [], []).reason
        == BillResidueReason.REFUSED_LINE_FITS_SEVERAL_BILLS_WITHOUT_AN_OUTCOME
    )
    assert (
        _get_residue_row(scratch_session, third_title, [], []).reason
        == BillResidueReason.REFUSED_ASSENT_LINE_FITS_IT_AND_ANOTHER_BILL_WITHOUT_AN_OUTCOME
    )

    _seed_act_history_entry(
        scratch_session,
        "CA1959",
        "Customs (Amendment) Ordinance 1959",
        None,
        date(1958, 12, 3),
        date(1959, 1, 21),
        _seed_stored_bill(
            scratch_session, "Customs (Amendment) Bill", customs_report_ids, True
        ),
    )

    assert (
        _get_residue_row(scratch_session, line_subject, [], []).reason
        == BillResidueReason.REFUSED_LINE_FITS_ONE_BILL_WITHOUT_AN_OUTCOME
    )
    assert (
        _get_residue_row(scratch_session, third_title, [], []).reason
        == BillResidueReason.REFUSED_ASSENT_LINE_FITS_IT_ALONE
    )


def test_a_long_title_line_holding_the_title_words_fits_the_bill(
    scratch_session: Session,
) -> None:
    title = "WAR DAMAGE (WINDING UP) BILL"
    _seed_bill(
        scratch_session, "war", title, datetime(1956, 2, 8), datetime(1956, 3, 7)
    )
    _seed_assent_notice(
        scratch_session,
        "assents-1956",
        datetime(1956, 6, 6),
        "The second message is dated 16th May, 1956: I have this day assented to the Bill intituled: -\n\n"
        "An Ordinance to make provision for the winding up of the War Damage Fund.",
    )

    passed_row = _get_residue_row(scratch_session, title, [], [])

    assert passed_row.status == BillResidueStatus.RESOLVED_BY_STORED_SOURCE
    assert passed_row.reason == BillResidueReason.REFUSED_ASSENT_LINE_FITS_IT_ALONE


def test_the_minutes_settle_a_printed_third_reading_one_field_off(
    scratch_session: Session,
) -> None:
    title = "CareShield Life and Long-Term Care Bill"
    report_ids = _seed_bill(
        scratch_session, "careshield", title, datetime(2019, 8, 5), datetime(2019, 9, 2)
    )
    _seed_act_history_entry(
        scratch_session,
        "CLLTCA2019",
        "CareShield Life and Long-Term Care Act 2019",
        None,
        date(2019, 8, 5),
        date(2020, 9, 2),
        _seed_stored_bill(scratch_session, title, report_ids, True),
    )
    history_subject = "HISTORY_LINK_WITHOUT_THIRD_READING_REPORT: CareShield Life and Long-Term Care Act 2019"

    assert (
        _get_residue_row(scratch_session, history_subject, [], []).reason
        == BillResidueReason.PRINTED_DATE_ONE_FIELD_FROM_A_REPORT
    )

    _seed_minutes(
        scratch_session,
        date(2019, 9, 2),
        "4 CareShield Life and Long-Term Care Bill – read a second time and committed"
        " to a Committee of the whole House. Bill reported, without amendment; read a"
        " third time and passed.",
    )
    history_row = _get_residue_row(scratch_session, history_subject, [], [])

    assert history_row.status == BillResidueStatus.RESOLVED_BY_STORED_SOURCE
    assert (
        history_row.reason
        == BillResidueReason.MINUTES_READ_THE_BILL_A_THIRD_TIME_ON_A_REPORT_DATE
    )


def test_the_minutes_naming_the_bill_on_both_parts_confirm_a_merge(
    scratch_session: Session,
) -> None:
    title = "Second Supplementary Supply (FY 2021) Bill"
    _seed_bill(scratch_session, "second-supply", title, datetime(2022, 2, 28), None)
    seed_bill_report(
        scratch_session,
        "second-supply-tail",
        ReportType.BILL,
        datetime(2023, 3, 11),
        title,
        [_THIRD_READING_LINE],
    )
    merge_subject = f"SPLIT_BILL_MERGE: {title}"

    assert (
        _get_residue_row(scratch_session, merge_subject, [], []).reason
        == BillResidueReason.MERGE_CONFIRMED_BY_NO_STORED_SOURCE
    )

    _seed_minutes(
        scratch_session,
        date(2022, 2, 28),
        f'5 {title} – "to make supplementary provision" – presented by the Second'
        " Minister for Finance; read the first time.",
    )
    _seed_minutes(
        scratch_session,
        date(2023, 3, 11),
        f"2 {title} – read a second and third time.",
    )
    merge_row = _get_residue_row(scratch_session, merge_subject, [], [])

    assert merge_row.status == BillResidueStatus.RESOLVED_BY_STORED_SOURCE
    assert merge_row.reason == BillResidueReason.MINUTES_NAME_THE_BILL_ON_BOTH_PARTS


def test_a_bill_passed_within_the_grace_period_awaits_the_gazette(
    scratch_session: Session,
) -> None:
    title = "Maritime and Port Authority of Singapore (Amendment) Bill"
    _seed_bill(
        scratch_session, "mpa", title, datetime(2026, 10, 14), datetime(2026, 11, 3)
    )
    egazette_act = EgazetteSupplement(
        url="https://assets.egazette.gov.sg/2026/Legislative%20Supplements/Acts%20Supplement/31.pdf",
        year=2026,
        supplement_kind=EgazetteSupplementKind.ACTS,
        number=31,
        file_path="2026/acts/31.pdf",
        size_bytes=1,
        sha256="1" * 64,
        printed_title="Omega Bill",
        printed_bill_number="23/2026",
        bill_number="23/2026",
        first_reading_date=date(2026, 9, 9),
        passing_date=date(2026, 11, 4),
        fetched_at=datetime(2026, 12, 6, tzinfo=timezone.utc),
    )
    scratch_session.add(egazette_act)
    scratch_session.commit()

    passed_row = _get_residue_row(scratch_session, title, [], [])

    assert passed_row.status == BillResidueStatus.OPEN
    assert passed_row.reason == BillResidueReason.AWAITING_THE_GAZETTE

    egazette_act.fetched_at = datetime(2027, 4, 1, tzinfo=timezone.utc)
    scratch_session.add(egazette_act)
    scratch_session.commit()

    assert (
        _get_residue_row(scratch_session, title, [], []).reason
        == BillResidueReason.NO_TEST_FINDS_IT_IN_THE_SOURCES_COVERING_ITS_DATE
    )


def test_a_supplementary_provision_report_far_from_supply_bills_or_typed_motion_is_listed(
    scratch_session: Session,
) -> None:
    seed_bill_report(
        scratch_session,
        "provision-budget",
        ReportType.BUDGET,
        datetime(1955, 6, 1),
        "SUPPLEMENTARY PROVISION",
        ["Sir, I beg to move."],
    )
    seed_bill_report(
        scratch_session,
        "provision-motion",
        ReportType.MOTION,
        datetime(1956, 6, 6),
        "SUPPLEMENTARY PROVISION (No. 2)",
        ["Sir, I beg to move."],
    )

    reasons = _get_review_item_reasons(scratch_session, [], [], [])

    assert (
        reasons["BUDGET_REPORT_WITHOUT_SUPPLY_BILL: SUPPLEMENTARY PROVISION"]
        == BillResidueReason.NO_SUPPLY_BILL_WINDOW_HOLDS_THE_DEBATE
    )
    assert (
        reasons[
            "SUPPLEMENTARY_PROVISION_REPORT_TYPED_MOTION: SUPPLEMENTARY PROVISION (No. 2)"
        ]
        == BillResidueReason.TYPED_MOTION_SO_THE_BUDGET_RULE_NEVER_READS_IT
    )


def test_a_question_13_ruling_settles_a_supplementary_provision_motion_and_a_detached_debate(
    scratch_session: Session,
) -> None:
    seed_bill_report(
        scratch_session,
        "final-first",
        ReportType.BILL_INTRODUCTION,
        datetime(1956, 12, 1),
        "FINAL SUPPLY (1955) BILL",
        ["Bill read a First time."],
    )
    seed_bill_report(
        scratch_session,
        "final-third",
        ReportType.BILL,
        datetime(1957, 1, 9),
        "FINAL SUPPLY (1955) BILL",
        ["Bill read a Third time and passed."],
    )
    seed_bill_report(
        scratch_session,
        "provision-budget",
        ReportType.BUDGET,
        datetime(1956, 12, 5),
        "SUPPLEMENTARY PROVISION",
        ["Sir, I beg to move."],
    )
    seed_bill_report(
        scratch_session,
        "provision-motion",
        ReportType.MOTION,
        datetime(1957, 4, 25),
        "SUPPLEMENTARY PROVISION",
        ["Sir, I beg to move."],
    )
    rulings = [
        BillReviewRuling(
            kind=kind,
            report_id=report_id,
            ruling_date=date(2026, 12, 9),
            ruling="The Assembly voted supplementary provision by resolution, so these are not bills (build report question 13)",
        )
        for kind, report_id in [
            (BillReviewItemKind.BUDGET_REPORT_WITHOUT_SUPPLY_BILL, "provision-budget"),
            (
                BillReviewItemKind.SUPPLEMENTARY_PROVISION_REPORT_TYPED_MOTION,
                "provision-motion",
            ),
        ]
    ]

    unruled_reasons = _get_review_item_reasons(scratch_session, [], [], [])
    ruled_reasons = _get_review_item_reasons(scratch_session, [], [], rulings)

    assert [
        unruled_reasons[subject]
        for subject in (
            "BUDGET_REPORT_WITHOUT_SUPPLY_BILL: SUPPLEMENTARY PROVISION",
            "SUPPLEMENTARY_PROVISION_REPORT_TYPED_MOTION: SUPPLEMENTARY PROVISION",
        )
    ] == [
        BillResidueReason.NO_SUPPLY_BILL_WINDOW_HOLDS_THE_DEBATE,
        BillResidueReason.TYPED_MOTION_SO_THE_BUDGET_RULE_NEVER_READS_IT,
    ]
    assert {
        ruled_reasons[subject]
        for subject in (
            "BUDGET_REPORT_WITHOUT_SUPPLY_BILL: SUPPLEMENTARY PROVISION",
            "SUPPLEMENTARY_PROVISION_REPORT_TYPED_MOTION: SUPPLEMENTARY PROVISION",
        )
    } == {BillResidueReason.RULING_IN_THE_RULINGS_FILE}


def test_reports_left_out_for_no_reading_line_get_a_fragment_row_until_ruled(
    scratch_session: Session,
) -> None:
    for report_id, title in [
        ("appendix", "APPENDIX - ABORTION BILL"),
        ("accountants", "ACCOUNTANTS (AMENDMENT) BILL"),
    ]:
        seed_bill_report(
            scratch_session,
            report_id,
            ReportType.BILL,
            datetime(2006, 1, 16),
            title,
            ["The second reading is deferred."],
        )
    ruling = BillReviewRuling(
        kind=BillReviewItemKind.NOT_PASSED_BILL_WITHOUT_FIRST_READING,
        report_id="accountants",
        ruling_date=date(2026, 12, 9),
        ruling="The record says the Bill was not introduced, so it is no Bill",
    )

    unruled_reasons = _get_review_item_reasons(scratch_session, [], [], [])
    ruled_reasons = _get_review_item_reasons(scratch_session, [], [], [ruling])

    for subject in (
        "NOT_PASSED_BILL_WITHOUT_FIRST_READING: APPENDIX - ABORTION BILL",
        "NOT_PASSED_BILL_WITHOUT_FIRST_READING: ACCOUNTANTS (AMENDMENT) BILL",
    ):
        assert (
            unruled_reasons[subject]
            == BillResidueReason.LEFT_OUT_OF_BILLS_FOR_NO_READING_LINE
        )
    assert (
        ruled_reasons[
            "NOT_PASSED_BILL_WITHOUT_FIRST_READING: ACCOUNTANTS (AMENDMENT) BILL"
        ]
        == BillResidueReason.RULING_IN_THE_RULINGS_FILE
    )
    assert (
        ruled_reasons["NOT_PASSED_BILL_WITHOUT_FIRST_READING: APPENDIX - ABORTION BILL"]
        == BillResidueReason.LEFT_OUT_OF_BILLS_FOR_NO_READING_LINE
    )


def test_a_bill_with_a_second_reading_and_no_first_reading_still_gets_a_fragment_row(
    scratch_session: Session,
) -> None:
    for report_id, title in [
        ("appendix", "APPENDIX - ABORTION BILL"),
        ("accountants", "ACCOUNTANTS (AMENDMENT) BILL"),
    ]:
        seed_bill_report(
            scratch_session,
            report_id,
            ReportType.BILL,
            datetime(2006, 1, 16),
            title,
            ["Order for Second Reading read."],
        )

    reasons = _get_review_item_reasons(scratch_session, [], [], [])

    assert (
        reasons["NOT_PASSED_BILL_WITHOUT_FIRST_READING: APPENDIX - ABORTION BILL"]
        == BillResidueReason.TITLE_IS_A_HEADING_NOT_A_BILL_TITLE
    )
    assert (
        reasons["NOT_PASSED_BILL_WITHOUT_FIRST_READING: ACCOUNTANTS (AMENDMENT) BILL"]
        == BillResidueReason.NO_REPORT_OF_IT_HOLDS_A_FIRST_READING
    )


def test_an_act_title_equal_to_a_report_title_of_a_merged_bill_settles_the_act(
    scratch_session: Session,
) -> None:
    seed_bill_report(
        scratch_session,
        "gd-first",
        ReportType.BILL_INTRODUCTION,
        datetime(2022, 1, 10),
        "Delta Bill",
        [_FIRST_READING_LINE],
    )
    seed_bill_report(
        scratch_session,
        "gd-third",
        ReportType.BILL,
        datetime(2022, 2, 14),
        "Gamma and Delta Bill",
        [_THIRD_READING_LINE],
    )
    hand_kept_bills = [
        HandKeptBill(
            title="Gamma and Delta Bill",
            report_ids=["gd-first", "gd-third"],
            reason="A reason.",
        )
    ]
    _seed_acts_listing_entries(
        scratch_session,
        [("Gamma and Delta (Amendment) Act 2022", "12/2022", date(2022, 3, 1))],
    )

    assert (
        _get_review_item_reasons(scratch_session, hand_kept_bills, [], [])[
            "ACTS_SUPPLEMENT_ENTRY_UNPLACED: Gamma and Delta (Amendment) Act 2022"
        ]
        == BillResidueReason.PASSED_BILL_OF_A_LOOSE_TITLE_IN_THE_ACT_YEAR
    )

    _seed_acts_listing_entries(
        scratch_session, [("Delta Act 2022", "13/2022", date(2022, 3, 1))]
    )
    act_row = _get_residue_row(
        scratch_session,
        "ACTS_SUPPLEMENT_ENTRY_UNPLACED: Delta Act 2022",
        hand_kept_bills,
        [],
    )

    assert act_row.status == BillResidueStatus.RESOLVED_BY_STORED_SOURCE
    assert (
        act_row.reason == BillResidueReason.ONE_PASSED_BILL_OF_THE_TITLE_IN_THE_ACT_YEAR
    )


def test_a_repealed_list_printing_one_act_twice_settles_two_repealed_acts(
    scratch_session: Session,
) -> None:
    _seed_bill(
        scratch_session,
        "supply",
        "Supply Bill",
        datetime(2008, 2, 15),
        datetime(2008, 3, 6),
    )
    _seed_repealed_act_entries(
        scratch_session,
        [
            ("Supply Act 2008 (Expired)", "7-2008", 2008, date(2009, 4, 1)),
            ("Supply Act 2008 (Spent)", "SA2008", 2008, date(2009, 4, 1)),
        ],
    )

    repealed_row = _get_residue_row(
        scratch_session, "REPEALED_ACT_BILL_WITH_TWO_ACTS: Supply Bill", [], []
    )

    assert repealed_row.status == BillResidueStatus.RESOLVED_BY_STORED_SOURCE
    assert repealed_row.reason == BillResidueReason.REPEALED_LIST_PRINTS_ONE_TITLE_TWICE


def test_test_4_counts_one_fact_once_and_can_reach_zero(
    scratch_session: Session,
) -> None:
    title = "CareShield Life and Long-Term Care Bill"
    report_ids = _seed_bill(
        scratch_session, "careshield", title, datetime(2019, 8, 5), datetime(2019, 9, 2)
    )
    _seed_listing_entries(scratch_session, [(title, "1/2019", date(2019, 8, 6))])
    stored_bill_id = _seed_stored_bill(scratch_session, title, report_ids, True)
    for sso_code in ["CLLTCA2019", "MSA1953"]:
        act = Act(sso_code=sso_code, title=sso_code)
        scratch_session.add(act)
        scratch_session.flush()
        assert act.id is not None
        scratch_session.add(
            ActHistoryEntry(
                ordinal=1,
                printed_text="Act 26 of 2019",
                printed_law_number="Act 26 of 2019",
                printed_title="CareShield Life and Long-Term Care Act 2019",
                printed_bill_number="1/2019",
                first_reading_date=date(2019, 8, 5),
                third_reading_date=date(2020, 9, 2),
                kind=ActHistoryEntryKind.ACT,
                bill_link_source=BillLinkSource.HAND_KEPT,
                act_id=act.id,
                bill_id=stored_bill_id,
            )
        )
    scratch_session.commit()

    done_tests = get_bill_review_list(scratch_session, [], [], [], [], []).done_tests[
        -1
    ]

    assert (
        done_tests.residue_row_count,
        done_tests.open_fact_count,
        done_tests.resolved_fact_count,
        done_tests.third_reading_date_settled_count,
    ) == (2, 1, 0, 0)

    _seed_minutes(
        scratch_session,
        date(2019, 9, 2),
        f"4 {title} – read a second time and committed to a Committee of the whole"
        " House. Bill reported, without amendment; read a third time and passed.",
    )
    review_list = get_bill_review_list(scratch_session, [], [], [], [], [])
    done_tests = review_list.done_tests[-1]

    assert (
        done_tests.residue_row_count,
        done_tests.open_fact_count,
        done_tests.resolved_fact_count,
        done_tests.third_reading_date_settled_count,
    ) == (2, 0, 1, 1)
    assert (
        "2006 on, test 4 residue facts: 0 open, 0 of them awaiting the Gazette; 1 resolved by a stored source and 0 ruled, apart; from 2 residue rows, where rows that restate one fact count once"
        in get_summary_lines(review_list)
    )


def _build_urgent_ruling(
    report_id: str, series_year: int, ordinal: int
) -> BillReviewRuling:
    return BillReviewRuling(
        kind=BillReviewItemKind.SUPPLEMENT_NUMBER_OF_AN_URGENT_BILL,
        report_id=report_id,
        series_year=series_year,
        ordinal=ordinal,
        ruling_date=date(2026, 12, 9),
        ruling="An urgent Bill whose number no public source prints.",
    )


def _seed_two_urgent_bills_in_a_gap(session: Session) -> None:
    _seed_bill(session, "alpha", "Alpha Bill", datetime(1961, 3, 1), None)
    _seed_bill(
        session, "beta", "Beta Bill", datetime(1961, 3, 10), datetime(1961, 3, 15)
    )
    _seed_bill(
        session,
        "epsilon",
        "Epsilon Bill",
        datetime(1961, 3, 12),
        datetime(1961, 3, 16),
    )
    _seed_bill(session, "gamma", "Gamma Bill", datetime(1961, 3, 20), None)
    _seed_bill(
        session, "zeta", "Zeta Bill", datetime(1961, 4, 10), datetime(1961, 4, 20)
    )
    _seed_listing_entries(
        session,
        [
            ("Alpha Bill", "124/1961", date(1961, 3, 2)),
            ("Gamma Bill", "127/1961", date(1961, 3, 21)),
        ],
    )


def test_a_ruling_numbers_an_urgent_bill_and_closes_its_number_in_tests_1_and_4(
    scratch_session: Session,
) -> None:
    _seed_two_urgent_bills_in_a_gap(scratch_session)
    open_done_tests = get_bill_review_list(
        scratch_session, [], [], [], [], []
    ).done_tests[1]
    rulings = [
        _build_urgent_ruling("epsilon-first", 1961, 125),
        _build_urgent_ruling("beta-first", 1961, 126),
    ]

    review_list = get_bill_review_list(scratch_session, [], [], [], [], rulings)

    number_rows = {
        residue_row.fact: residue_row
        for residue_row in review_list.residue_rows
        if residue_row.kind == BillResidueKind.SUPPLEMENT_NUMBER_WITHOUT_BILL
    }
    assert {
        fact: (residue_row.status, residue_row.reason)
        for fact, residue_row in number_rows.items()
    } == {
        "Supplement number 125 of the 1961 series": (
            BillResidueStatus.RULED,
            BillResidueReason.RULING_IN_THE_RULINGS_FILE,
        ),
        "Supplement number 126 of the 1961 series": (
            BillResidueStatus.RULED,
            BillResidueReason.RULING_IN_THE_RULINGS_FILE,
        ),
    }
    assert (
        "Ruled 2026-12-09: An urgent Bill"
        in number_rows["Supplement number 125 of the 1961 series"].detail
    )
    bill_row_facts = {
        residue_row.subject: (
            residue_row.fact,
            residue_row.status,
            residue_row.reason,
        )
        for residue_row in review_list.residue_rows
        if residue_row.kind == BillResidueKind.REVIEW_ITEM
        and residue_row.subject.startswith("PASSED_BILL_WITHOUT_SUPPLEMENT_ENTRY")
    }
    assert bill_row_facts["PASSED_BILL_WITHOUT_SUPPLEMENT_ENTRY: Epsilon Bill"] == (
        "Supplement number 125 of the 1961 series",
        BillResidueStatus.RULED,
        BillResidueReason.NUMBER_PLACED_BY_RULING,
    )
    assert bill_row_facts["PASSED_BILL_WITHOUT_SUPPLEMENT_ENTRY: Beta Bill"] == (
        "Supplement number 126 of the 1961 series",
        BillResidueStatus.RULED,
        BillResidueReason.NUMBER_PLACED_BY_RULING,
    )
    done_tests = review_list.done_tests[1]
    assert (
        done_tests.numbered_bill_count,
        done_tests.ruled_bill_number_count,
        done_tests.open_fact_count,
        done_tests.ruled_fact_count,
    ) == (
        open_done_tests.numbered_bill_count,
        2,
        open_done_tests.open_fact_count - 2,
        2,
    )
    assert (
        "1961 to 2005, test 1 bill completeness: 4 of 4 (100.0%) Supplement numbers held, 2 of them by ruling; 5 bills from Hansard"
        in get_summary_lines(review_list)
    )


def test_an_urgent_number_ruling_that_settles_no_number_or_no_bill_raises(
    scratch_session: Session,
) -> None:
    _seed_two_urgent_bills_in_a_gap(scratch_session)

    with pytest.raises(HansardHandKeptEntryError):
        get_bill_review_list(
            scratch_session,
            [],
            [],
            [],
            [],
            [_build_urgent_ruling("beta-first", 1961, 130)],
        )
    with pytest.raises(HansardHandKeptEntryError):
        get_bill_review_list(
            scratch_session,
            [],
            [],
            [],
            [],
            [_build_urgent_ruling("alpha-first", 1961, 125)],
        )


def test_the_series_checkpoint_replaces_the_bare_count_in_test_1_of_1955_to_1960(
    scratch_session: Session,
) -> None:
    stored_bill_ids = []
    for report_id, title, first_reading_date in [
        ("first", "First Bill", datetime(1957, 2, 1)),
        ("second", "Second Bill", datetime(1957, 3, 1)),
        ("third", "Third Bill", datetime(1957, 4, 1)),
    ]:
        report_ids = _seed_bill(
            scratch_session,
            report_id,
            title,
            first_reading_date,
            first_reading_date.replace(day=15),
        )
        stored_bill_ids.append(
            _seed_stored_bill(scratch_session, title, report_ids, True)
        )
    for sso_code, title, bill_number, stored_bill_id in [
        ("FA1957", "First Act 1957", "1/1957", stored_bill_ids[0]),
        ("TA1957", "Third Act 1957", "4/1957", stored_bill_ids[2]),
    ]:
        _seed_act_history_entry(
            scratch_session, sso_code, title, bill_number, None, None, stored_bill_id
        )
    seed_bill_report(
        scratch_session,
        "appendix",
        ReportType.BILL,
        datetime(1957, 5, 1),
        "APPENDIX - ABORTION BILL",
        ["The second reading is deferred."],
    )

    review_list = get_bill_review_list(scratch_session, [], [], [], [], [])

    first_checkpoint, second_checkpoint = review_list.series_checkpoints
    assert (
        first_checkpoint.bill_count,
        first_checkpoint.known_number_count,
        first_checkpoint.top_known_number,
        len(first_checkpoint.misses),
    ) == (3, 2, 4, 1)
    assert second_checkpoint.bill_count == 0
    lines = get_summary_lines(review_list)
    assert (
        "1955 to 1960, test 1 bill completeness: April 1955 to March 1959, 3 bills against numbers known up to 4, 1 of 2 known numbers miss the checkpoint; July 1959 to December 1960, 0 bills against 123 numbers, the Bills Supplement listing opening at 124, 0 of 0 known numbers miss the checkpoint; 3 bills from Hansard; fragment bills left out of the checkpoint: 0"
        in lines
    )
    assert not any("no outside list" in line for line in lines)
    assert (
        "Test 1 series checkpoint missed, April 1955 to March 1959: fewer bills than the number, Third Bill (number 4, first read 1957-04-01), 3 bills first read on or before it against at least 4"
        in lines
    )


def _get_residue_rows_of_kind(
    session: Session,
    kind: BillResidueKind,
    hand_kept_passed_bills: list[HandKeptPassedBill],
    bill_review_rulings: list[BillReviewRuling],
) -> list[BillResidueRow]:
    return [
        residue_row
        for residue_row in get_bill_review_list(
            session, [], [], [], hand_kept_passed_bills, bill_review_rulings
        ).residue_rows
        if residue_row.kind == kind
    ]


def _seed_numbered_bill_without_its_first_reading(session: Session) -> None:
    report_ids = [
        seed_bill_report(
            session,
            "alpha-second",
            ReportType.BILL,
            datetime(2024, 3, 4),
            "Alpha Bill",
            ["Order for Second Reading read."],
        ),
        seed_bill_report(
            session,
            "alpha-third",
            ReportType.BILL,
            datetime(2024, 3, 18),
            "Alpha Bill",
            [_THIRD_READING_LINE],
        ),
    ]
    _seed_act_history_entry(
        session,
        "AA2024",
        "Alpha Act 2024",
        "1/2024",
        None,
        None,
        _seed_stored_bill(session, "Alpha Bill", report_ids, True),
    )


def _build_miss_ruling(kind: BillReviewItemKind, report_id: str) -> BillReviewRuling:
    return BillReviewRuling(
        kind=kind,
        report_id=report_id,
        ruling_date=date(2026, 12, 9),
        ruling="The record prints no such reading.",
    )


def test_a_numbered_bill_without_a_first_reading_is_listed_until_a_source_places_it(
    scratch_session: Session,
) -> None:
    _seed_numbered_bill_without_its_first_reading(scratch_session)

    review_list = get_bill_review_list(scratch_session, [], [], [], [], [])
    (miss_row,) = [
        residue_row
        for residue_row in review_list.residue_rows
        if residue_row.kind == BillResidueKind.NUMBERED_BILL_WITHOUT_A_READING
    ]
    third_era_tests = next(
        done_tests
        for done_tests in review_list.done_tests
        if done_tests.era == BillEra.YEARS_2006_ON
    )

    assert (miss_row.subject, miss_row.era, miss_row.status, miss_row.reason) == (
        "1/2024",
        BillEra.YEARS_2006_ON,
        BillResidueStatus.OPEN,
        BillResidueReason.NO_STORED_SOURCE_PLACES_THE_FIRST_READING_ON_A_REPORT_DATE,
    )
    assert (
        third_era_tests.numbered_bill_count - third_era_tests.debate_complete_bill_count
        == 1
    )

    _seed_minutes(
        scratch_session, date(2024, 3, 4), "3 Alpha Bill – read the first time."
    )
    minutes_row = _get_residue_rows_of_kind(
        scratch_session, BillResidueKind.NUMBERED_BILL_WITHOUT_A_READING, [], []
    )[0]

    assert minutes_row.status == BillResidueStatus.RESOLVED_BY_STORED_SOURCE
    assert (
        minutes_row.reason
        == BillResidueReason.MINUTES_READ_THE_BILL_A_FIRST_TIME_ON_A_REPORT_DATE
    )

    history_entry = scratch_session.exec(select(ActHistoryEntry)).one()
    history_entry.first_reading_date = date(2024, 3, 4)
    scratch_session.commit()
    history_row = _get_residue_rows_of_kind(
        scratch_session, BillResidueKind.NUMBERED_BILL_WITHOUT_A_READING, [], []
    )[0]

    assert history_row.status == BillResidueStatus.RESOLVED_BY_STORED_SOURCE
    assert (
        history_row.reason
        == BillResidueReason.HISTORY_PRINTS_THE_READING_ON_A_REPORT_DATE
    )


def test_a_passed_bill_without_a_third_reading_is_listed_until_a_source_places_it(
    scratch_session: Session,
) -> None:
    gamma_report_ids = _seed_bill(
        scratch_session, "gamma", "Gamma Bill", datetime(2024, 3, 4), None
    )
    gamma_report_ids.append(
        seed_bill_report(
            scratch_session,
            "gamma-second",
            ReportType.BILL,
            datetime(2024, 3, 18),
            "Gamma Bill",
            ["Order for Second Reading read."],
        )
    )
    _seed_act_history_entry(
        scratch_session,
        "GA2024",
        "Gamma Act 2024",
        "1/2024",
        None,
        date(2024, 4, 10),
        _seed_stored_bill(scratch_session, "Gamma Bill", gamma_report_ids, True),
    )
    _seed_bill(
        scratch_session,
        "omnibus",
        "Omnibus Bill",
        datetime(2024, 3, 25),
        datetime(2024, 4, 10),
    )
    passed_by_history = HandKeptPassedBill(
        report_id="gamma-first",
        title="Gamma Bill",
        sso_code="GA2024",
        ordinal=1,
        reason="A reason.",
    )
    passed_by_third_reading_report = HandKeptPassedBill(
        report_id="gamma-first",
        title="Gamma Bill",
        third_reading_report_id="omnibus-third",
        printed_line=_THIRD_READING_LINE,
        reason="A reason.",
    )

    (open_row,) = _get_residue_rows_of_kind(
        scratch_session,
        BillResidueKind.NUMBERED_BILL_WITHOUT_A_READING,
        [passed_by_history],
        [],
    )
    (hand_kept_row,) = _get_residue_rows_of_kind(
        scratch_session,
        BillResidueKind.NUMBERED_BILL_WITHOUT_A_READING,
        [passed_by_third_reading_report],
        [],
    )

    assert open_row.status == BillResidueStatus.OPEN
    assert (
        open_row.reason
        == BillResidueReason.NO_STORED_SOURCE_PLACES_THE_THIRD_READING_ON_A_REPORT_DATE
    )
    assert hand_kept_row.status == BillResidueStatus.RESOLVED_BY_STORED_SOURCE
    assert (
        hand_kept_row.reason
        == BillResidueReason.HAND_KEPT_LIST_NAMES_THE_THIRD_READING_REPORT
    )

    _seed_minutes(
        scratch_session,
        date(2024, 3, 18),
        "3 Gamma Bill – read a second time and committed to a Committee of the whole House. Bill reported, without amendment; read a third time and passed.",
    )
    (minutes_row,) = _get_residue_rows_of_kind(
        scratch_session,
        BillResidueKind.NUMBERED_BILL_WITHOUT_A_READING,
        [passed_by_history],
        [],
    )

    assert (
        minutes_row.reason
        == BillResidueReason.MINUTES_READ_THE_BILL_A_THIRD_TIME_ON_A_REPORT_DATE
    )

    history_entry = scratch_session.exec(select(ActHistoryEntry)).one()
    history_entry.third_reading_date = date(2024, 3, 18)
    scratch_session.commit()
    (history_row,) = _get_residue_rows_of_kind(
        scratch_session,
        BillResidueKind.NUMBERED_BILL_WITHOUT_A_READING,
        [passed_by_history],
        [],
    )

    assert (
        history_row.reason
        == BillResidueReason.HISTORY_PRINTS_THE_READING_ON_A_REPORT_DATE
    )


def test_a_ruling_settles_a_numbered_bill_without_a_reading_only_when_no_source_does(
    scratch_session: Session,
) -> None:
    _seed_numbered_bill_without_its_first_reading(scratch_session)
    ruling = _build_miss_ruling(
        BillReviewItemKind.NUMBERED_BILL_WITHOUT_A_READING, "alpha-third"
    )

    (ruled_row,) = _get_residue_rows_of_kind(
        scratch_session, BillResidueKind.NUMBERED_BILL_WITHOUT_A_READING, [], [ruling]
    )

    assert ruled_row.status == BillResidueStatus.RULED
    assert ruled_row.reason == BillResidueReason.RULING_IN_THE_RULINGS_FILE

    history_entry = scratch_session.exec(select(ActHistoryEntry)).one()
    history_entry.first_reading_date = date(2024, 3, 4)
    scratch_session.commit()

    with pytest.raises(HansardHandKeptEntryError):
        get_bill_review_list(scratch_session, [], [], [], [], [ruling])


def test_every_series_checkpoint_miss_makes_one_residue_row_until_ruled(
    scratch_session: Session,
) -> None:
    stored_bill_ids = []
    for report_id, title, first_reading_date in [
        ("first", "First Bill", datetime(1957, 2, 1)),
        ("second", "Second Bill", datetime(1957, 3, 1)),
        ("third", "Third Bill", datetime(1957, 4, 1)),
    ]:
        report_ids = _seed_bill(
            scratch_session,
            report_id,
            title,
            first_reading_date,
            first_reading_date.replace(day=15),
        )
        stored_bill_ids.append(
            _seed_stored_bill(scratch_session, title, report_ids, True)
        )
    for sso_code, title, bill_number, stored_bill_id in [
        ("SA1957", "Second Act 1957", "1/1957", stored_bill_ids[1]),
        ("TA1957", "Third Act 1957", "4/1957", stored_bill_ids[2]),
    ]:
        _seed_act_history_entry(
            scratch_session, sso_code, title, bill_number, None, None, stored_bill_id
        )
    ruling = _build_miss_ruling(
        BillReviewItemKind.SERIES_CHECKPOINT_MISS, "third-first"
    )

    review_list = get_bill_review_list(scratch_session, [], [], [], [], [])
    miss_rows = {
        residue_row.subject: residue_row
        for residue_row in review_list.residue_rows
        if residue_row.kind == BillResidueKind.SERIES_CHECKPOINT_MISS
    }
    ruled_rows = _get_residue_rows_of_kind(
        scratch_session, BillResidueKind.SERIES_CHECKPOINT_MISS, [], [ruling]
    )

    assert len(miss_rows) == sum(
        len(checkpoint.misses) for checkpoint in review_list.series_checkpoints
    )
    assert {
        subject: (miss_row.era, miss_row.status, miss_row.reason)
        for subject, miss_row in miss_rows.items()
    } == {
        "Second Bill (number 1)": (
            BillEra.YEARS_1955_TO_1960,
            BillResidueStatus.OPEN,
            BillResidueReason.MORE_BILLS_FIRST_READ_BEFORE_IT_THAN_ITS_NUMBER_ALLOWS,
        ),
        "Third Bill (number 4)": (
            BillEra.YEARS_1955_TO_1960,
            BillResidueStatus.OPEN,
            BillResidueReason.FEWER_BILLS_FIRST_READ_BY_ITS_DATE_THAN_ITS_NUMBER_NEEDS,
        ),
    }
    assert {
        residue_row.subject: (residue_row.status, residue_row.reason)
        for residue_row in ruled_rows
    } == {
        "Second Bill (number 1)": (
            BillResidueStatus.OPEN,
            BillResidueReason.MORE_BILLS_FIRST_READ_BEFORE_IT_THAN_ITS_NUMBER_ALLOWS,
        ),
        "Third Bill (number 4)": (
            BillResidueStatus.RULED,
            BillResidueReason.RULING_IN_THE_RULINGS_FILE,
        ),
    }
