from datetime import date
from typing import Optional

import pytest
import requests

from enums import ReportType, ReportVersion
from exceptions import HansardGatewayError, HansardSearchRangeError
from gateway import hansard_search
from gateway.hansard_search import (
    get_all_hansard_search_results,
    get_hansard_search_results,
    get_hansard_search_status_response,
    get_window_hansard_search_results,
)
from gateway.http import CRAWL_PACER, NO_RESULTS_TEXT
from schemas.hansard_search_result import HansardSearchResult

_FROM_DATE = date(2025, 4, 1)
_TO_DATE = date(2025, 4, 30)
_ACCEPTED_STATUS = 202


class _FakeResponse:
    status_code = 200

    def __init__(self, body: object, text: str = ""):
        self.body = body
        self.text = text
        self.headers: dict[str, str] = {}

    def raise_for_status(self) -> None:
        pass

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


def _build_search_result(max_result: Optional[str]) -> HansardSearchResult:
    return HansardSearchResult(
        volume_no="95",
        report_type=ReportType.ORAL_ANSWER,
        report_version=ReportVersion.SPRS3,
        title="Example title",
        column_start="1",
        parl_no="14",
        column_end="2",
        report_id="oral-answer-1234",
        sno="1",
        sitting_date="1-4-2025",
        max_result=max_result,
    )


def _post_body(monkeypatch: pytest.MonkeyPatch, body: object, text: str = "") -> None:
    def fake_post(**keyword_arguments: object) -> _FakeResponse:
        return _FakeResponse(body, text)

    monkeypatch.setattr(requests, "post", fake_post)


def _serve_first_page(
    monkeypatch: pytest.MonkeyPatch, max_result: Optional[str]
) -> None:
    def fake_get_page(
        start_index: int, from_date: date, to_date: date
    ) -> list[HansardSearchResult]:
        return [_build_search_result(max_result)]

    monkeypatch.setattr(hansard_search, "_get_page_with_retries", fake_get_page)


def test_hit_that_is_not_an_object_raises_gateway_error(
    monkeypatch: pytest.MonkeyPatch, no_op_pacer: None
) -> None:
    _post_body(monkeypatch, [1])

    with pytest.raises(HansardGatewayError):
        get_hansard_search_results(0, 19, _FROM_DATE, _TO_DATE)


def test_body_that_is_not_a_list_raises_gateway_error(
    monkeypatch: pytest.MonkeyPatch, no_op_pacer: None
) -> None:
    _post_body(monkeypatch, {})

    with pytest.raises(HansardGatewayError):
        get_hansard_search_results(0, 19, _FROM_DATE, _TO_DATE)


def test_no_results_body_with_status_200_is_an_empty_page(
    monkeypatch: pytest.MonkeyPatch, no_op_pacer: None
) -> None:
    _post_body(monkeypatch, {"description": NO_RESULTS_TEXT}, NO_RESULTS_TEXT)

    assert get_hansard_search_results(0, 19, _FROM_DATE, _TO_DATE) == []


def test_first_hit_without_a_total_raises_gateway_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _serve_first_page(monkeypatch, None)

    with pytest.raises(HansardGatewayError):
        get_window_hansard_search_results(_FROM_DATE, _TO_DATE)


def test_first_hit_with_a_total_that_is_not_a_number_raises_gateway_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _serve_first_page(monkeypatch, "many")

    with pytest.raises(HansardGatewayError):
        get_window_hansard_search_results(_FROM_DATE, _TO_DATE)


def test_range_that_starts_after_it_ends_raises_search_range_error() -> None:
    with pytest.raises(HansardSearchRangeError):
        get_all_hansard_search_results(_TO_DATE, _FROM_DATE)


def test_the_status_response_carries_the_first_page_total(
    monkeypatch: pytest.MonkeyPatch, no_op_pacer: None
) -> None:
    response = _FakeResponse([_build_search_result("5128").model_dump(by_alias=True)])
    response.headers = {"x-cache": "Miss from cloudfront"}
    monkeypatch.setattr(requests, "post", lambda **keyword_arguments: response)

    search_status_response = get_hansard_search_status_response(_FROM_DATE, _TO_DATE)

    assert search_status_response.cache_status == "Miss from cloudfront"
    assert search_status_response.hansard_search_results is not None
    assert search_status_response.hansard_search_results[0].max_result == "5128"


def test_the_status_response_of_a_challenge_holds_no_results(
    monkeypatch: pytest.MonkeyPatch, no_op_pacer: None
) -> None:
    response = _FakeResponse(None)
    response.status_code = _ACCEPTED_STATUS
    response.headers = {"x-amzn-waf-action": "challenge"}
    monkeypatch.setattr(requests, "post", lambda **keyword_arguments: response)

    search_status_response = get_hansard_search_status_response(_FROM_DATE, _TO_DATE)

    assert search_status_response.status_code == _ACCEPTED_STATUS
    assert search_status_response.waf_action == "challenge"
    assert search_status_response.hansard_search_results is None


def test_a_status_response_with_a_body_that_is_no_list_raises(
    monkeypatch: pytest.MonkeyPatch, no_op_pacer: None
) -> None:
    response = _FakeResponse({"errorCode": 0})
    monkeypatch.setattr(requests, "post", lambda **keyword_arguments: response)

    with pytest.raises(HansardGatewayError):
        get_hansard_search_status_response(_FROM_DATE, _TO_DATE)
