from collections import defaultdict
from dataclasses import dataclass
from datetime import date

from sqlmodel import Session

from crud.bill import CRUDBill
from crud.bill_report import CRUDBillReport
from crud.select_committee_report import CRUDSelectCommitteeReport
from crud.select_committee_report_bill import CRUDSelectCommitteeReportBill
from database.select_committee_report_bill import SelectCommitteeReportBill
from enums import SelectCommitteeLinkRule
from gateway.select_committee import get_select_committee_search_rows
from schemas.select_committee_search_response import SelectCommitteeSearchRow
from services.select_committee_link import (
    CandidateBill,
    SelectCommitteeLink,
    SelectCommitteeReportToLink,
    get_select_committee_links,
    validate_can_find_hand_kept_select_committee_reports,
)
from services.select_committee_report import build_select_committee_report
from utils.data_files import get_hand_kept_select_committee_reports


@dataclass(frozen=True)
class LinkedSelectCommitteeReport:
    parliament_report_id: int
    printed_title: str
    bill_title: str
    rule: SelectCommitteeLinkRule


@dataclass(frozen=True)
class UnlinkedSelectCommitteeReport:
    parliament_report_id: int
    printed_title: str
    is_new: bool


@dataclass(frozen=True)
class SelectCommitteeReportPlan:
    listed_report_count: int
    stored_report_count: int
    search_rows_to_insert: list[SelectCommitteeSearchRow]
    links: list[SelectCommitteeLink]
    linked_reports: list[LinkedSelectCommitteeReport]
    unlinked_reports: list[UnlinkedSelectCommitteeReport]


def get_select_committee_report_plan(
    session: Session, today: date
) -> SelectCommitteeReportPlan:
    search_rows = get_select_committee_search_rows(today)
    stored_report_rows = CRUDSelectCommitteeReport(session).get_rows()
    stored_parliament_report_ids = {
        stored_report_row.parliament_report_id
        for stored_report_row in stored_report_rows
    }
    search_rows_to_insert = [
        search_row
        for search_row in search_rows
        if search_row.report_id not in stored_parliament_report_ids
    ]
    stored_id_to_parliament_report_id = {
        stored_report_row.id: stored_report_row.parliament_report_id
        for stored_report_row in stored_report_rows
    }
    stored_link_pairs = {
        (
            stored_id_to_parliament_report_id[link_row.select_committee_report_id],
            link_row.bill_id,
        )
        for link_row in CRUDSelectCommitteeReportBill(session).get_rows()
    }
    reports_to_link = [
        SelectCommitteeReportToLink(
            stored_report_row.parliament_report_id,
            stored_report_row.printed_title,
            stored_report_row.presentation_date,
        )
        for stored_report_row in stored_report_rows
    ] + [
        SelectCommitteeReportToLink(
            search_row.report_id, search_row.report_title, search_row.presentation_date
        )
        for search_row in search_rows_to_insert
    ]
    candidate_bills = [
        CandidateBill(
            bill_row.id,
            bill_row.title,
            bill_row.bill_number,
            bill_row.first_sitting_date.date(),
            bill_row.last_sitting_date.date(),
        )
        for bill_row in CRUDBill(session).get_rows()
    ]
    bill_id_to_sprs_report_id_set: dict[int, set[str]] = defaultdict(set)
    for bill_report_row in CRUDBillReport(session).get_sitting_date_report_type_rows():
        bill_id_to_sprs_report_id_set[bill_report_row.bill_id].add(
            bill_report_row.sprs_report_id
        )
    new_parliament_report_ids = {
        search_row.report_id for search_row in search_rows_to_insert
    }
    hand_kept_select_committee_reports = get_hand_kept_select_committee_reports()
    validate_can_find_hand_kept_select_committee_reports(
        hand_kept_select_committee_reports,
        stored_parliament_report_ids | new_parliament_report_ids,
    )
    link_plan = get_select_committee_links(
        reports_to_link,
        candidate_bills,
        hand_kept_select_committee_reports,
        {
            bill_id: frozenset(sprs_report_ids)
            for bill_id, sprs_report_ids in bill_id_to_sprs_report_id_set.items()
        },
    )
    links_to_insert = [
        link
        for link in link_plan.links
        if (link.parliament_report_id, link.bill_id) not in stored_link_pairs
    ]
    parliament_report_id_to_printed_title = {
        report_to_link.parliament_report_id: report_to_link.printed_title
        for report_to_link in reports_to_link
    }
    bill_id_to_title = {
        candidate_bill.id: candidate_bill.title for candidate_bill in candidate_bills
    }
    return SelectCommitteeReportPlan(
        listed_report_count=len(search_rows),
        stored_report_count=len(stored_report_rows),
        search_rows_to_insert=search_rows_to_insert,
        links=links_to_insert,
        linked_reports=[
            LinkedSelectCommitteeReport(
                link.parliament_report_id,
                parliament_report_id_to_printed_title[link.parliament_report_id],
                bill_id_to_title[link.bill_id],
                link.rule,
            )
            for link in links_to_insert
        ],
        unlinked_reports=[
            UnlinkedSelectCommitteeReport(
                parliament_report_id,
                parliament_report_id_to_printed_title[parliament_report_id],
                parliament_report_id in new_parliament_report_ids,
            )
            for parliament_report_id in link_plan.unlinked_parliament_report_ids
        ],
    )


def write_select_committee_report_plan(
    session: Session, plan: SelectCommitteeReportPlan
) -> None:
    CRUDSelectCommitteeReport(session).add_many(
        [
            build_select_committee_report(search_row)
            for search_row in plan.search_rows_to_insert
        ]
    )
    parliament_report_id_to_id = {
        stored_report_row.parliament_report_id: stored_report_row.id
        for stored_report_row in CRUDSelectCommitteeReport(session).get_rows()
    }
    CRUDSelectCommitteeReportBill(session).add_many(
        [
            SelectCommitteeReportBill(
                rule=link.rule,
                select_committee_report_id=parliament_report_id_to_id[
                    link.parliament_report_id
                ],
                bill_id=link.bill_id,
            )
            for link in plan.links
        ]
    )
