from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from crud.bill import BillPassedBillRow, BillRow
from crud.bill_report import BillReportSittingDateReportTypeRow
from exceptions import HansardHandKeptEntryError
from schemas.hand_kept_lapsed_bill import HandKeptLapsedBill
from schemas.lapsed_bill_plan import LapsedBillPlan, PlannedLapsedBillLink


@dataclass(frozen=True)
class _HeldReport:
    bill_id: int
    sitting_date: datetime


def _get_bill_row(
    entry_number: int,
    side: str,
    title: str,
    first_report_id: str,
    sprs_report_id_to_held_reports: dict[str, list[_HeldReport]],
    bill_id_to_row: dict[int, BillRow],
) -> BillRow:
    bill_rows = [
        bill_id_to_row[held_report.bill_id]
        for held_report in sprs_report_id_to_held_reports.get(first_report_id, [])
        if bill_id_to_row[held_report.bill_id].title == title
        and held_report.sitting_date
        == bill_id_to_row[held_report.bill_id].first_sitting_date
    ]
    if len(bill_rows) != 1:
        raise HansardHandKeptEntryError(
            f"hand_kept_lapsed_bills.json: entry {entry_number} names the {side} Bill {title!r} "
            f"with first report {first_report_id}, which {len(bill_rows)} Bills hold"
        )
    return bill_rows[0]


def get_lapsed_bill_plan(
    hand_kept_lapsed_bills: list[HandKeptLapsedBill],
    bill_rows: list[BillRow],
    bill_report_rows: list[BillReportSittingDateReportTypeRow],
    passed_bill_id_rows: list[BillPassedBillRow],
) -> LapsedBillPlan:
    bill_id_to_row = {bill_row.id: bill_row for bill_row in bill_rows}
    sprs_report_id_to_held_reports: dict[str, list[_HeldReport]] = {}
    for bill_report_row in bill_report_rows:
        sprs_report_id_to_held_reports.setdefault(
            bill_report_row.sprs_report_id, []
        ).append(_HeldReport(bill_report_row.bill_id, bill_report_row.sitting_date))
    bill_id_to_stored_passed_bill_id: dict[int, Optional[int]] = {
        passed_bill_id_row.id: passed_bill_id_row.passed_bill_id
        for passed_bill_id_row in passed_bill_id_rows
    }
    links: list[PlannedLapsedBillLink] = []
    for entry_number, hand_kept_lapsed_bill in enumerate(
        hand_kept_lapsed_bills, start=1
    ):
        lapsed_bill_row = _get_bill_row(
            entry_number,
            "lapsed",
            hand_kept_lapsed_bill.lapsed_title,
            hand_kept_lapsed_bill.lapsed_first_report_id,
            sprs_report_id_to_held_reports,
            bill_id_to_row,
        )
        passed_bill_row = _get_bill_row(
            entry_number,
            "passed",
            hand_kept_lapsed_bill.passed_title,
            hand_kept_lapsed_bill.passed_first_report_id,
            sprs_report_id_to_held_reports,
            bill_id_to_row,
        )
        if lapsed_bill_row.is_passed:
            raise HansardHandKeptEntryError(
                f"hand_kept_lapsed_bills.json: entry {entry_number} names the lapsed Bill {lapsed_bill_row.title!r}, which is stored as passed"
            )
        if not passed_bill_row.is_passed:
            raise HansardHandKeptEntryError(
                f"hand_kept_lapsed_bills.json: entry {entry_number} names the passed Bill {passed_bill_row.title!r}, which is stored as not passed"
            )
        if passed_bill_row.first_sitting_date <= lapsed_bill_row.last_sitting_date:
            raise HansardHandKeptEntryError(
                f"hand_kept_lapsed_bills.json: entry {entry_number} names a passed Bill that starts on "
                f"{passed_bill_row.first_sitting_date.date()}, not after the lapsed Bill ends on {lapsed_bill_row.last_sitting_date.date()}"
            )
        links.append(
            PlannedLapsedBillLink(
                lapsed_bill_id=lapsed_bill_row.id,
                passed_bill_id=passed_bill_row.id,
                stored_passed_bill_id=bill_id_to_stored_passed_bill_id[
                    lapsed_bill_row.id
                ],
            )
        )
    lapsed_bill_ids = [link.lapsed_bill_id for link in links]
    listed_bill_ids = set(lapsed_bill_ids)
    if len(listed_bill_ids) != len(lapsed_bill_ids):
        raise HansardHandKeptEntryError(
            "hand_kept_lapsed_bills.json: two entries name the same lapsed Bill"
        )
    return LapsedBillPlan(
        links=sorted(links, key=lambda link: link.lapsed_bill_id),
        unlisted_bill_ids=sorted(
            bill_id
            for bill_id, stored_passed_bill_id in bill_id_to_stored_passed_bill_id.items()
            if stored_passed_bill_id is not None and bill_id not in listed_bill_ids
        ),
    )
