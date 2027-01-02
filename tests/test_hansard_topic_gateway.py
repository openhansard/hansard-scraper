import asyncio
import json
from typing import Optional

import httpx
import pytest
import requests

from exceptions import HansardGatewayError
from gateway.hansard_topic import (
    REQUEST_TIMEOUT_SECONDS,
    get_hansard_topic_response,
    get_hansard_topic_response_async,
    get_hansard_topic_status_response,
)
from gateway.http import CRAWL_PACER, get_crawl_headers
from settings import settings

_REPORT_ID = "oral-answer-1234"
_OK_STATUS = 200
_ACCEPTED_STATUS = 202
_WAF_HEADERS = {"x-amzn-waf-action": "challenge", "x-cache": "Error from cloudfront"}


class _FakeResponse:
    def __init__(
        self,
        body: object,
        status_code: int = _OK_STATUS,
        headers: Optional[dict[str, str]] = None,
    ):
        self.body = body
        self.status_code = status_code
        self.text = ""
        self.headers = {} if headers is None else headers

    def json(self) -> object:
        return self.body


class _UnreadableResponse(_FakeResponse):
    def __init__(self, status_code: int, headers: dict[str, str], error: Exception):
        super().__init__(None, status_code, headers)
        self.error = error

    def json(self) -> object:
        raise self.error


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


@pytest.mark.parametrize("body", [None, []])
def test_body_that_is_not_an_object_raises_gateway_error(
    body: object, monkeypatch: pytest.MonkeyPatch, no_op_pacer: None
) -> None:
    def fake_post(**kwargs: object) -> _FakeResponse:
        assert kwargs["timeout"] == REQUEST_TIMEOUT_SECONDS
        return _FakeResponse(body)

    monkeypatch.setattr(requests, "post", fake_post)

    with pytest.raises(HansardGatewayError):
        get_hansard_topic_response(_REPORT_ID)


@pytest.mark.parametrize("body", [None, []])
def test_async_body_that_is_not_an_object_raises_gateway_error(
    body: object, no_op_pacer: None
) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=json.dumps(body).encode())

    async def fetch() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            await get_hansard_topic_response_async(_REPORT_ID, client)

    with pytest.raises(HansardGatewayError):
        asyncio.run(fetch())


def test_status_response_carries_a_200_answer_and_its_body(
    monkeypatch: pytest.MonkeyPatch, no_op_pacer: None
) -> None:
    def fake_post(
        requests_session: requests.Session, **kwargs: object
    ) -> _FakeResponse:
        assert kwargs["url"] == settings.hansard_topic_url
        assert kwargs["json"] == {"id": _REPORT_ID}
        assert kwargs["headers"] == get_crawl_headers()
        assert kwargs["timeout"] == REQUEST_TIMEOUT_SECONDS
        return _FakeResponse(
            {"htmlContent": "<p>text</p>"},
            _OK_STATUS,
            {"x-amzn-waf-action": "allow", "x-cache": "Hit from cloudfront"},
        )

    monkeypatch.setattr(requests.Session, "post", fake_post)

    hansard_topic_status_response = get_hansard_topic_status_response(
        _REPORT_ID, requests.Session()
    )

    assert hansard_topic_status_response.status_code == _OK_STATUS
    assert hansard_topic_status_response.waf_action == "allow"
    assert hansard_topic_status_response.cache_status == "Hit from cloudfront"
    assert hansard_topic_status_response.hansard_topic_response is not None
    assert (
        hansard_topic_status_response.hansard_topic_response.html_content
        == "<p>text</p>"
    )


def test_status_response_carries_a_challenge_without_reading_the_body(
    monkeypatch: pytest.MonkeyPatch, no_op_pacer: None
) -> None:
    def fake_post(
        requests_session: requests.Session, **kwargs: object
    ) -> _UnreadableResponse:
        return _UnreadableResponse(
            _ACCEPTED_STATUS, _WAF_HEADERS, AssertionError("the body was read")
        )

    monkeypatch.setattr(requests.Session, "post", fake_post)

    hansard_topic_status_response = get_hansard_topic_status_response(
        _REPORT_ID, requests.Session()
    )

    assert hansard_topic_status_response.status_code == _ACCEPTED_STATUS
    assert hansard_topic_status_response.waf_action == "challenge"
    assert hansard_topic_status_response.cache_status == "Error from cloudfront"
    assert hansard_topic_status_response.hansard_topic_response is None


def test_status_response_network_failure_on_every_attempt_raises_gateway_error(
    monkeypatch: pytest.MonkeyPatch, no_op_pacer: None
) -> None:
    def fake_post(
        requests_session: requests.Session, **kwargs: object
    ) -> _FakeResponse:
        raise requests.exceptions.ConnectionError("down")

    monkeypatch.setattr(requests.Session, "post", fake_post)

    with pytest.raises(HansardGatewayError, match=_REPORT_ID):
        get_hansard_topic_status_response(_REPORT_ID, requests.Session())


def test_status_response_200_body_that_is_not_json_raises_gateway_error(
    monkeypatch: pytest.MonkeyPatch, no_op_pacer: None
) -> None:
    def fake_post(
        requests_session: requests.Session, **kwargs: object
    ) -> _UnreadableResponse:
        return _UnreadableResponse(_OK_STATUS, {}, ValueError("not json"))

    monkeypatch.setattr(requests.Session, "post", fake_post)

    with pytest.raises(HansardGatewayError, match=_REPORT_ID):
        get_hansard_topic_status_response(_REPORT_ID, requests.Session())
