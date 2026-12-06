import re
from datetime import date, datetime

from exceptions import HansardBillsSupplementError
from schemas.bills_supplement_plan import PlannedBillsSupplementEntry
from utils.sso_listing import ListingRow

_PRINTED_NUMBER_PATTERN = re.compile(r"Bill (\d+) of (\d{4})")
_PUBLICATION_DATE_PATTERN = re.compile(r"[?&]DocDate=(\d{8})(?:\D|$)")
_PUBLICATION_DATE_FORMAT = "%Y%m%d"
_BILL_NUMBER_SEPARATOR = "/"


def get_bill_number(printed_number: str) -> str:
    match = _PRINTED_NUMBER_PATTERN.fullmatch(printed_number)
    if match is None:
        raise HansardBillsSupplementError(
            f"The printed number {printed_number!r} is not 'Bill N of YYYY'"
        )
    return _BILL_NUMBER_SEPARATOR.join(match.groups())


def get_publication_date(link: str) -> date:
    match = _PUBLICATION_DATE_PATTERN.search(link)
    if match is None:
        raise HansardBillsSupplementError(f"The link {link} holds no publication date")
    try:
        return datetime.strptime(match.group(1), _PUBLICATION_DATE_FORMAT).date()
    except ValueError as error:
        raise HansardBillsSupplementError(
            f"The link {link} holds an impossible publication date"
        ) from error


def build_planned_entry(
    listing_row: ListingRow, capture_url: str
) -> PlannedBillsSupplementEntry:
    return PlannedBillsSupplementEntry(
        printed_title=listing_row.printed_title,
        printed_number=listing_row.printed_number,
        link=listing_row.link,
        pdf_link=listing_row.pdf_link,
        pdf_size=listing_row.pdf_size,
        bill_number=get_bill_number(listing_row.printed_number),
        publication_date=get_publication_date(listing_row.link),
        capture_url=capture_url,
    )


def get_first_planned_entries(
    planned_entries: list[PlannedBillsSupplementEntry],
) -> list[PlannedBillsSupplementEntry]:
    bill_number_and_link_to_entry: dict[
        tuple[str, str], PlannedBillsSupplementEntry
    ] = {}
    for planned_entry in planned_entries:
        bill_number_and_link_to_entry.setdefault(
            (planned_entry.bill_number, planned_entry.link), planned_entry
        )
    return list(bill_number_and_link_to_entry.values())
