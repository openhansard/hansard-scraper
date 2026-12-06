from datetime import date
from pathlib import Path

from sqlmodel import Session

from crud.bills_supplement_capture import CRUDBillsSupplementCapture
from crud.bills_supplement_entry import CRUDBillsSupplementEntry
from database.bills_supplement import BillsSupplementCapture, BillsSupplementEntry
from schemas.bills_supplement_capture import BillsSupplementCaptureManifest
from schemas.bills_supplement_plan import (
    BillsSupplementPlan,
    PlannedBillsSupplementCapture,
    PlannedBillsSupplementEntry,
)
from services.bills_supplement import build_planned_entry, get_first_planned_entries
from utils.sso_listing import parse_sso_listing_rows

_MANIFEST_FILE_NAME = "captures.json"


def get_bills_supplement_plan(captures_directory: Path) -> BillsSupplementPlan:
    manifest = BillsSupplementCaptureManifest.model_validate_json(
        (captures_directory / _MANIFEST_FILE_NAME).read_bytes()
    )
    planned_captures: list[PlannedBillsSupplementCapture] = []
    planned_entries: list[PlannedBillsSupplementEntry] = []
    for manifest_entry in manifest.root:
        listing_rows = parse_sso_listing_rows(
            (captures_directory / manifest_entry.file_name).read_text()
        )
        planned_captures.append(
            PlannedBillsSupplementCapture(
                file_name=manifest_entry.file_name,
                original_url=manifest_entry.original_url,
                archive_timestamp=manifest_entry.archive_timestamp,
                capture_url=manifest_entry.capture_url,
                row_count=len(listing_rows),
            )
        )
        planned_entries.extend(
            build_planned_entry(listing_row, manifest_entry.capture_url)
            for listing_row in listing_rows
        )
    distinct_entries = get_first_planned_entries(planned_entries)
    return BillsSupplementPlan(
        captures=planned_captures,
        entries=distinct_entries,
        duplicate_count=len(planned_entries) - len(distinct_entries),
    )


def get_publication_date_corrections(
    session: Session, plan: BillsSupplementPlan
) -> dict[int, date]:
    bill_number_and_link_to_publication_date = {
        (planned_entry.bill_number, planned_entry.link): planned_entry.publication_date
        for planned_entry in plan.entries
    }
    entry_id_to_publication_date: dict[int, date] = {}
    for entry_row in CRUDBillsSupplementEntry(session).get_rows():
        planned_publication_date = bill_number_and_link_to_publication_date.get(
            (entry_row.bill_number, entry_row.link)
        )
        if planned_publication_date is None:
            continue
        if planned_publication_date == entry_row.publication_date:
            continue
        entry_id_to_publication_date[entry_row.id] = planned_publication_date
    return entry_id_to_publication_date


def write_bills_supplement_plan(
    session: Session, plan: BillsSupplementPlan, captures_directory: Path
) -> None:
    stored_capture_urls = {
        capture_row.capture_url
        for capture_row in CRUDBillsSupplementCapture(session).get_rows()
    }
    CRUDBillsSupplementCapture(session).add_many(
        [
            BillsSupplementCapture(
                original_url=planned_capture.original_url,
                archive_timestamp=planned_capture.archive_timestamp,
                capture_url=planned_capture.capture_url,
                content=(captures_directory / planned_capture.file_name).read_text(),
            )
            for planned_capture in plan.captures
            if planned_capture.capture_url not in stored_capture_urls
        ]
    )
    capture_url_to_id = {
        capture_row.capture_url: capture_row.id
        for capture_row in CRUDBillsSupplementCapture(session).get_rows()
    }
    stored_bill_numbers_and_links = {
        (entry_row.bill_number, entry_row.link)
        for entry_row in CRUDBillsSupplementEntry(session).get_rows()
    }
    CRUDBillsSupplementEntry(session).set_publication_dates_bulk(
        get_publication_date_corrections(session, plan)
    )
    CRUDBillsSupplementEntry(session).add_many(
        [
            BillsSupplementEntry(
                printed_title=planned_entry.printed_title,
                printed_number=planned_entry.printed_number,
                link=planned_entry.link,
                pdf_link=planned_entry.pdf_link,
                pdf_size=planned_entry.pdf_size,
                bill_number=planned_entry.bill_number,
                publication_date=planned_entry.publication_date,
                capture_id=capture_url_to_id[planned_entry.capture_url],
            )
            for planned_entry in plan.entries
            if (planned_entry.bill_number, planned_entry.link)
            not in stored_bill_numbers_and_links
        ]
    )
