import hashlib
from pathlib import Path

import pytest

import scripts.fetch_egazette_supplements as fetch_egazette_supplements_script
from schemas.egazette_fetch import EgazetteFetchRecords
from schemas.egazette_supplement_response import EgazetteSupplementResponse
from scripts.fetch_egazette_supplements import fetch_egazette_supplements

_ASSETS_URL = "https://assets.egazette.gov.sg"
_BILL_URL = (
    f"{_ASSETS_URL}/2026/Legislative%20Supplements/Bills%20Supplement/26bills15.pdf"
)
_ACT_URL = (
    f"{_ASSETS_URL}/2026/Legislative%20Supplements/Acts%20Supplement/26acts20.pdf"
)
_LISTING_HTML = (
    '"referenceLinkHref":"/2026/Legislative Supplements/Bills Supplement/26bills15.pdf"'
    '"referenceLinkHref":"/2026/Legislative Supplements/Acts Supplement/26acts20.pdf"'
)
_PDF_BYTES = b"%PDF-1.4 bill"


class _LogRecorder:
    def __init__(self):
        self.messages: list[str] = []

    def info(self, message: str) -> None:
        self.messages.append(message)


@pytest.fixture
def requested_paths(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    paths: list[str] = []

    def _get_response(path: str) -> EgazetteSupplementResponse:
        paths.append(path)
        url = fetch_egazette_supplements_script.get_egazette_supplement_url(path)
        if path.endswith("26acts20.pdf"):
            return EgazetteSupplementResponse(url=url, status_code=403, content=b"")
        return EgazetteSupplementResponse(url=url, status_code=200, content=_PDF_BYTES)

    monkeypatch.setattr(
        fetch_egazette_supplements_script,
        "get_egazette_supplement_response",
        _get_response,
    )
    monkeypatch.setattr(fetch_egazette_supplements_script.time, "sleep", lambda _: None)
    monkeypatch.setattr(fetch_egazette_supplements_script, "logger", _LogRecorder())
    return paths


def test_fetch_takes_paths_from_the_listing_and_records_a_403_as_no_file(
    requested_paths: list[str], tmp_path: Path
) -> None:
    listing_file = tmp_path / "listing.html"
    listing_file.write_text(_LISTING_HTML)
    output_directory = tmp_path / "harvest"

    fetch_egazette_supplements(output_directory, listing_file)

    fetch_records = EgazetteFetchRecords.model_validate_json(
        (output_directory / "fetches.json").read_text()
    ).root
    assert [
        (fetch_record.url, fetch_record.number, fetch_record.status_code)
        for fetch_record in fetch_records
    ] == [(_ACT_URL, 20, 403), (_BILL_URL, 15, 200)]
    assert fetch_records[1].file_path == "2026/bills/26bills15.pdf"
    assert fetch_records[1].sha256 == hashlib.sha256(_PDF_BYTES).hexdigest()
    assert (output_directory / "2026/bills/26bills15.pdf").read_bytes() == _PDF_BYTES
    assert fetch_records[0].file_path is None


def test_a_second_run_fetches_only_the_files_without_a_200(
    requested_paths: list[str], tmp_path: Path
) -> None:
    listing_file = tmp_path / "listing.html"
    listing_file.write_text(_LISTING_HTML)
    output_directory = tmp_path / "harvest"
    fetch_egazette_supplements(output_directory, listing_file)

    fetch_egazette_supplements(output_directory, listing_file)

    assert requested_paths == [
        "/2026/Legislative Supplements/Acts Supplement/26acts20.pdf",
        "/2026/Legislative Supplements/Bills Supplement/26bills15.pdf",
        "/2026/Legislative Supplements/Acts Supplement/26acts20.pdf",
    ]
