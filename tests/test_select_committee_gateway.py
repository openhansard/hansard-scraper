from datetime import date
from typing import Optional

import pytest
import requests

from exceptions import HansardGatewayError, HansardSelectCommitteeListUnavailableError
from gateway.http import CRAWL_PACER, get_crawl_headers
from gateway.select_committee import get_select_committee_search_rows
from settings import settings

_TO_DATE = date(2026, 11, 30)
_OK_STATUS = 200
_ACCEPTED_STATUS = 202
_FIRST_REPORT_ID = 336
_SECOND_REPORT_ID = 184


class _FakeResponse:
    def __init__(
        self,
        status_code: int,
        body: object,
        headers: Optional[dict[str, str]] = None,
    ):
        self.status_code = status_code
        self.body = body
        self.text = ""
        self.headers = {} if headers is None else headers

    def json(self) -> object:
        return self.body


def _get_zero_time() -> float:
    return 0.0


def _skip_sleep(seconds: float) -> None:
    pass


async def _skip_async_sleep(seconds: float) -> None:
    pass


@pytest.fixture
def no_op_pacer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(CRAWL_PACER, "clock", _get_zero_time)
    monkeypatch.setattr(CRAWL_PACER, "sleep", _skip_sleep)
    monkeypatch.setattr(CRAWL_PACER, "async_sleep", _skip_async_sleep)
    monkeypatch.setattr(CRAWL_PACER, "last_request_ended_at", None)


def _build_row(report_id: int, presentation_date: str) -> dict[str, object]:
    return {
        "reportId": report_id,
        "reportTitle": "REPORT OF THE SELECT COMMITTEE ON THE WOMEN'S CHARTER (AMENDMENT) BILL",
        "presentationDate": presentation_date,
        "parlText": "Eighth Parliament",
        "sessionText": "2",
        "reportPath": "ignored",
        "fileSize": "1 MB",
    }


def _build_body(rows: list[dict[str, object]], last_page: int) -> dict[str, object]:
    return {"searchResult": rows, "lastPage": last_page}


def test_the_search_body_carries_the_keys_the_site_expects(
    monkeypatch: pytest.MonkeyPatch, no_op_pacer: None
) -> None:
    def fake_post(**kwargs: object) -> _FakeResponse:
        assert kwargs["url"] == settings.select_committee_search_url
        assert kwargs["headers"] == get_crawl_headers()
        assert kwargs["json"] == {
            "reportTitle": "",
            "commiteeType": "Select Committee on Bills",
            "parlNO": [],
            "fromDate": "01/01/1955",
            "toDate": "11/30/2026",
            "reqPageNo": 1,
            "parlType": "",
        }
        return _FakeResponse(_OK_STATUS, _build_body([], 1))

    monkeypatch.setattr(requests, "post", fake_post)

    assert get_select_committee_search_rows(_TO_DATE) == []


def test_every_page_up_to_last_page_is_read_and_the_rows_are_joined(
    monkeypatch: pytest.MonkeyPatch, no_op_pacer: None
) -> None:
    page_numbers: list[object] = []
    page_number_to_body = {
        1: _build_body([_build_row(_FIRST_REPORT_ID, "15-08-1996")], 2),
        2: _build_body([_build_row(_SECOND_REPORT_ID, "17-01-2024")], 2),
    }

    def fake_post(**kwargs: object) -> _FakeResponse:
        body = kwargs["json"]
        assert isinstance(body, dict)
        page_numbers.append(body["reqPageNo"])
        return _FakeResponse(_OK_STATUS, page_number_to_body[body["reqPageNo"]])

    monkeypatch.setattr(requests, "post", fake_post)

    search_rows = get_select_committee_search_rows(_TO_DATE)

    assert page_numbers == [1, 2]
    assert [search_row.report_id for search_row in search_rows] == [
        _FIRST_REPORT_ID,
        _SECOND_REPORT_ID,
    ]


def test_a_printed_date_becomes_a_date(
    monkeypatch: pytest.MonkeyPatch, no_op_pacer: None
) -> None:
    def fake_post(**kwargs: object) -> _FakeResponse:
        return _FakeResponse(
            _OK_STATUS, _build_body([_build_row(_FIRST_REPORT_ID, "17-01-2024")], 1)
        )

    monkeypatch.setattr(requests, "post", fake_post)

    (search_row,) = get_select_committee_search_rows(_TO_DATE)

    assert search_row.presentation_date == date(2024, 1, 17)


def test_a_status_of_202_raises_the_unavailable_error_naming_the_waf_action(
    monkeypatch: pytest.MonkeyPatch, no_op_pacer: None
) -> None:
    def fake_post(**kwargs: object) -> _FakeResponse:
        return _FakeResponse(_ACCEPTED_STATUS, {}, {"x-amzn-waf-action": "challenge"})

    monkeypatch.setattr(requests, "post", fake_post)

    with pytest.raises(
        HansardSelectCommitteeListUnavailableError, match="202"
    ) as error:
        get_select_committee_search_rows(_TO_DATE)

    assert "challenge" in str(error.value)


def test_a_network_failure_raises_gateway_error_naming_the_page(
    monkeypatch: pytest.MonkeyPatch, no_op_pacer: None
) -> None:
    def fake_post(**kwargs: object) -> _FakeResponse:
        raise requests.exceptions.ConnectionError("down")

    monkeypatch.setattr(requests, "post", fake_post)

    with pytest.raises(HansardGatewayError, match="page 1"):
        get_select_committee_search_rows(_TO_DATE)


def test_a_malformed_date_raises_gateway_error(
    monkeypatch: pytest.MonkeyPatch, no_op_pacer: None
) -> None:
    def fake_post(**kwargs: object) -> _FakeResponse:
        return _FakeResponse(
            _OK_STATUS, _build_body([_build_row(_FIRST_REPORT_ID, "2024-01-17")], 1)
        )

    monkeypatch.setattr(requests, "post", fake_post)

    with pytest.raises(HansardGatewayError, match="page 1"):
        get_select_committee_search_rows(_TO_DATE)
