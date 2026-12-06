import argparse
import hashlib
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Optional

from enums import EgazetteSupplementKind
from exceptions import HansardEgazetteSupplementError
from gateway.egazette import (
    get_egazette_listing_response,
    get_egazette_supplement_response,
    get_egazette_supplement_url,
)
from logs import logger
from schemas.egazette_fetch import EgazetteFetchRecord, EgazetteFetchRecords
from services.egazette_listing import EgazetteListingItem, get_egazette_listing_items

_FETCH_RECORDS_FILE = "fetches.json"
_HTTP_OK = 200
_HTTP_FORBIDDEN = 403
_REQUEST_GAP_SECONDS = 3.0
_SUPPLEMENT_KIND_TO_DIRECTORY = {
    EgazetteSupplementKind.BILLS: "bills",
    EgazetteSupplementKind.ACTS: "acts",
}


def _read_fetch_records(output_directory: Path) -> list[EgazetteFetchRecord]:
    try:
        return EgazetteFetchRecords.model_validate_json(
            (output_directory / _FETCH_RECORDS_FILE).read_text(encoding="utf8")
        ).root
    except FileNotFoundError:
        return []


def _write_fetch_records(
    output_directory: Path, fetch_records: list[EgazetteFetchRecord]
) -> None:
    (output_directory / _FETCH_RECORDS_FILE).write_text(
        EgazetteFetchRecords(fetch_records).model_dump_json(indent=1), encoding="utf8"
    )


def _read_listing_html(listing_file: Optional[Path]) -> str:
    if listing_file is not None:
        return listing_file.read_text(encoding="utf8")
    listing_response = get_egazette_listing_response()
    if listing_response.status_code != _HTTP_OK:
        raise HansardEgazetteSupplementError(
            f"The eGazette listing {listing_response.url} answered {listing_response.status_code}"
        )
    time.sleep(_REQUEST_GAP_SECONDS)
    return listing_response.content


def _fetch_supplement(
    output_directory: Path, listing_item: EgazetteListingItem
) -> EgazetteFetchRecord:
    supplement_response = get_egazette_supplement_response(listing_item.path)
    fetched_at = datetime.now(timezone.utc)
    if supplement_response.status_code != _HTTP_OK:
        return EgazetteFetchRecord(
            url=supplement_response.url,
            year=listing_item.year,
            supplement_kind=listing_item.supplement_kind,
            number=listing_item.number,
            status_code=supplement_response.status_code,
            fetched_at=fetched_at,
            file_path=None,
            size_bytes=None,
            sha256=None,
        )
    file_directory = (
        output_directory
        / str(listing_item.year)
        / _SUPPLEMENT_KIND_TO_DIRECTORY[listing_item.supplement_kind]
    )
    file_directory.mkdir(parents=True, exist_ok=True)
    file_path = file_directory / PurePosixPath(listing_item.path).name
    file_path.write_bytes(supplement_response.content)
    return EgazetteFetchRecord(
        url=supplement_response.url,
        year=listing_item.year,
        supplement_kind=listing_item.supplement_kind,
        number=listing_item.number,
        status_code=supplement_response.status_code,
        fetched_at=fetched_at,
        file_path=str(file_path.relative_to(output_directory)),
        size_bytes=len(supplement_response.content),
        sha256=hashlib.sha256(supplement_response.content).hexdigest(),
    )


def fetch_egazette_supplements(
    output_directory: Path, listing_file: Optional[Path]
) -> None:
    output_directory.mkdir(parents=True, exist_ok=True)
    fetch_records = _read_fetch_records(output_directory)
    fetched_urls = {
        fetch_record.url
        for fetch_record in fetch_records
        if fetch_record.status_code == _HTTP_OK
    }
    listing_items = get_egazette_listing_items(_read_listing_html(listing_file))
    logger.info(
        f"Bills and Acts Supplement files in the listing: {len(listing_items):,}"
    )
    status_to_count: Counter[int] = Counter()
    for listing_item in sorted(
        listing_items,
        key=lambda listing_item: (
            listing_item.year,
            listing_item.supplement_kind,
            listing_item.number,
        ),
    ):
        if get_egazette_supplement_url(listing_item.path) in fetched_urls:
            continue
        fetch_record = _fetch_supplement(output_directory, listing_item)
        status_to_count[fetch_record.status_code] += 1
        fetch_records.append(fetch_record)
        _write_fetch_records(output_directory, fetch_records)
        if fetch_record.status_code == _HTTP_FORBIDDEN:
            logger.info(f"{fetch_record.url}: 403, not at this name")
        else:
            logger.info(
                f"{fetch_record.url}: {fetch_record.status_code}, {fetch_record.size_bytes} bytes"
            )
        time.sleep(_REQUEST_GAP_SECONDS)
    logger.info(
        f"Requests to assets.egazette.gov.sg this run: {sum(status_to_count.values())}; by status: {dict(sorted(status_to_count.items()))}"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Read the eGazette listing once, then fetch each Bills Supplement and Acts Supplement PDF it names that the harvest directory lacks, 3 seconds apart; a 403 means no file at that name"
    )
    parser.add_argument("--output-directory", type=Path, required=True)
    parser.add_argument(
        "--listing-file",
        type=Path,
        help="a saved copy of the eGazette listing, read in place of fetching it",
    )
    arguments = parser.parse_args()
    fetch_egazette_supplements(arguments.output_directory, arguments.listing_file)
