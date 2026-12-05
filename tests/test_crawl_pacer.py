import asyncio
import time
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from email.utils import formatdate
from itertools import pairwise
from pathlib import Path
from typing import Optional

import httpx
import pytest
import requests
from pydantic import ValidationError

import gateway.http
from exceptions import HansardForbiddenError, HansardGatewayError, HansardSettingError
from gateway.hansard_report import get_hansard_report_response
from gateway.hansard_search import get_hansard_search_results
from gateway.hansard_topic import get_hansard_topic_response
from gateway.http import (
    CRAWL_PACER,
    MAX_RETRIES,
    NO_RESULTS_TEXT,
    async_post_with_retry,
    get_crawl_headers,
    paced_request,
    send_with_retry,
)
from gateway.speakers_by_parliament import get_parliament_member_list_response
from settings import AppSettings, settings

_REQUEST_SECONDS = 0.25
_URL = "https://pacer.test/topic"
_HTTP_OK = 200
_HTTP_TOO_MANY_REQUESTS = 429
_HTTP_BAD_REQUEST = 400
_HTTP_INTERNAL_SERVER_ERROR = 500
_HTTP_SERVICE_UNAVAILABLE = 503
_SYSTEM_ERROR_TEXT = "System error occured"
_OTHER_BAD_REQUEST_TEXT = "Invalid request"
_GATHERED_REQUEST_COUNT = 5
_SYNC_REQUEST_COUNT = 3
_FIXED_JITTER_SECONDS = 0.5
_RETRY_STATUS_CODES = (_HTTP_TOO_MANY_REQUESTS, _HTTP_TOO_MANY_REQUESTS, _HTTP_OK)
_SEARCH_START_INDEX = 0
_SEARCH_END_INDEX = 19
_REPORT_ID = "x"
_SITTING_DATE = "8-4-2025"
_SYNC_GATEWAY_REQUEST_COUNT = 3
_SPEAKER_REQUEST_COUNT = 2
_MEMBER_LIST_PAGE_FILE = (
    Path(__file__).parent / "fixtures" / "parliament_member_list_page.html"
)
_FAILED_SEND_COUNT = 2
_ASYNC_ATTEMPT_COUNT = 2


class _FakeClock:
    def __init__(self):
        self.now = 0.0

    def get_time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds

    async def async_sleep(self, seconds: float) -> None:
        self.now += seconds
        await asyncio.sleep(0)


@dataclass(frozen=True)
class _RecordedRequest:
    started_at: float
    ended_at: float
    user_agent: Optional[str]


class _FakeSyncResponse:
    status_code = _HTTP_OK

    def __init__(self, body: object):
        self.body = body
        self.text = ""

    def raise_for_status(self) -> None:
        pass

    def json(self) -> object:
        return self.body


_AsyncHandler = Callable[[httpx.Request], Coroutine[None, None, httpx.Response]]


@pytest.fixture
def fake_clock(monkeypatch: pytest.MonkeyPatch) -> _FakeClock:
    fake_clock = _FakeClock()
    monkeypatch.setattr(CRAWL_PACER, "clock", fake_clock.get_time)
    monkeypatch.setattr(CRAWL_PACER, "sleep", fake_clock.sleep)
    monkeypatch.setattr(CRAWL_PACER, "async_sleep", fake_clock.async_sleep)
    monkeypatch.setattr(CRAWL_PACER, "last_request_ended_at", None)
    return fake_clock


def _get_async_handler(
    fake_clock: _FakeClock,
    recorded_requests: list[_RecordedRequest],
    status_codes: list[int],
) -> _AsyncHandler:
    async def handle_request(request: httpx.Request) -> httpx.Response:
        started_at = fake_clock.now
        fake_clock.sleep(_REQUEST_SECONDS)
        await asyncio.sleep(0)
        recorded_requests.append(
            _RecordedRequest(
                started_at, fake_clock.now, request.headers.get("User-Agent")
            )
        )
        if len(status_codes) > 1:
            return httpx.Response(status_codes.pop(0))
        return httpx.Response(status_codes[0])

    return handle_request


def _get_fixed_jitter(low: float, high: float) -> float:
    return _FIXED_JITTER_SECONDS


async def _post_gathered_requests(handler: _AsyncHandler) -> None:
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        await asyncio.gather(
            *(
                async_post_with_retry(client, _URL, {})
                for _ in range(_GATHERED_REQUEST_COUNT)
            )
        )


async def _post_one_request(handler: _AsyncHandler) -> httpx.Response:
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        return await async_post_with_retry(client, _URL, {})


def _assert_paced(recorded_requests: list[_RecordedRequest]) -> None:
    for previous_request, next_request in pairwise(recorded_requests):
        assert next_request.started_at >= previous_request.ended_at
        assert (
            next_request.started_at - previous_request.ended_at
            >= settings.crawl_gap_seconds
        )


def test_gathered_requests_go_one_at_a_time_two_seconds_apart(
    fake_clock: _FakeClock,
) -> None:
    recorded_requests: list[_RecordedRequest] = []

    asyncio.run(
        _post_gathered_requests(
            _get_async_handler(fake_clock, recorded_requests, [_HTTP_OK])
        )
    )

    assert len(recorded_requests) == _GATHERED_REQUEST_COUNT
    assert all(
        recorded_request.user_agent == get_crawl_headers()["User-Agent"]
        for recorded_request in recorded_requests
    )
    _assert_paced(recorded_requests)


def test_retries_are_paced(
    fake_clock: _FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(gateway.http, "_BASE_DELAY", 0.0)
    monkeypatch.setattr(gateway.http.random, "uniform", _get_fixed_jitter)
    recorded_requests: list[_RecordedRequest] = []

    http_response = asyncio.run(
        _post_one_request(
            _get_async_handler(fake_clock, recorded_requests, list(_RETRY_STATUS_CODES))
        )
    )

    assert len(recorded_requests) == len(_RETRY_STATUS_CODES)
    _assert_paced(recorded_requests)
    assert http_response.status_code == _HTTP_OK


def test_sync_requests_are_paced(fake_clock: _FakeClock) -> None:
    recorded_requests: list[_RecordedRequest] = []

    for _ in range(_SYNC_REQUEST_COUNT):
        with paced_request():
            started_at = fake_clock.now
            fake_clock.sleep(_REQUEST_SECONDS)
            recorded_requests.append(_RecordedRequest(started_at, fake_clock.now, None))

    assert len(recorded_requests) == _SYNC_REQUEST_COUNT
    _assert_paced(recorded_requests)


def test_a_failed_request_still_counts_toward_the_gap(fake_clock: _FakeClock) -> None:
    with pytest.raises(ValueError):
        with paced_request():
            fake_clock.sleep(_REQUEST_SECONDS)
            raise ValueError("request failed")

    assert CRAWL_PACER.last_request_ended_at == _REQUEST_SECONDS
    with paced_request():
        started_at = fake_clock.now
    assert started_at - _REQUEST_SECONDS >= settings.crawl_gap_seconds


def test_sync_gateways_send_the_user_agent_and_are_paced(
    fake_clock: _FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorded_requests: list[_RecordedRequest] = []

    def fake_post(
        url: str, json: object, headers: dict, **kwargs: object
    ) -> _FakeSyncResponse:
        started_at = fake_clock.now
        fake_clock.sleep(_REQUEST_SECONDS)
        recorded_requests.append(
            _RecordedRequest(started_at, fake_clock.now, headers["User-Agent"])
        )
        if url == settings.hansard_search_url:
            return _FakeSyncResponse([])
        return _FakeSyncResponse({})

    monkeypatch.setattr(requests, "post", fake_post)

    get_hansard_search_results(_SEARCH_START_INDEX, _SEARCH_END_INDEX)
    get_hansard_topic_response(_REPORT_ID)
    get_hansard_report_response(_SITTING_DATE)

    assert len(recorded_requests) == _SYNC_GATEWAY_REQUEST_COUNT
    assert all(
        recorded_request.user_agent == get_crawl_headers()["User-Agent"]
        for recorded_request in recorded_requests
    )
    _assert_paced(recorded_requests)


def test_speaker_requests_send_the_user_agent_and_are_paced(
    fake_clock: _FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorded_requests: list[_RecordedRequest] = []

    member_list_page = _MEMBER_LIST_PAGE_FILE.read_text()

    def fake_get(url: str, headers: dict, **kwargs: object) -> _FakeSyncResponse:
        started_at = fake_clock.now
        fake_clock.sleep(_REQUEST_SECONDS)
        recorded_requests.append(
            _RecordedRequest(started_at, fake_clock.now, headers["User-Agent"])
        )
        member_list_response = _FakeSyncResponse(None)
        member_list_response.text = member_list_page
        return member_list_response

    monkeypatch.setattr(requests, "get", fake_get)

    for _ in range(_SPEAKER_REQUEST_COUNT):
        get_parliament_member_list_response()

    assert len(recorded_requests) == _SPEAKER_REQUEST_COUNT
    assert all(
        recorded_request.user_agent == get_crawl_headers()["User-Agent"]
        for recorded_request in recorded_requests
    )
    _assert_paced(recorded_requests)


def _remove_backoff_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gateway.http, "_BASE_DELAY", 0.0)
    monkeypatch.setattr(gateway.http.random, "uniform", _get_fixed_jitter)


def _build_sync_response(status_code: int, response_text: str) -> requests.Response:
    sync_response = requests.Response()
    sync_response.status_code = status_code
    sync_response.encoding = "utf-8"
    sync_response._content = response_text.encode()
    return sync_response


def _get_sync_sender(
    fake_clock: _FakeClock,
    recorded_requests: list[_RecordedRequest],
    sync_responses: list[requests.Response],
) -> Callable[..., requests.Response]:
    def send_request(**kwargs: object) -> requests.Response:
        started_at = fake_clock.now
        fake_clock.sleep(_REQUEST_SECONDS)
        recorded_requests.append(_RecordedRequest(started_at, fake_clock.now, None))
        if len(sync_responses) > 1:
            return sync_responses.pop(0)
        return sync_responses[0]

    return send_request


def test_sync_transport_error_is_retried_through_the_pacer(
    fake_clock: _FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    _remove_backoff_delay(monkeypatch)
    recorded_requests: list[_RecordedRequest] = []
    sync_response = _build_sync_response(_HTTP_OK, "")

    def fake_send() -> requests.Response:
        started_at = fake_clock.now
        fake_clock.sleep(_REQUEST_SECONDS)
        recorded_requests.append(_RecordedRequest(started_at, fake_clock.now, None))
        if len(recorded_requests) <= _FAILED_SEND_COUNT:
            raise requests.exceptions.ConnectionError("connection refused")
        return sync_response

    assert send_with_retry(fake_send) is sync_response
    assert len(recorded_requests) == _FAILED_SEND_COUNT + 1
    _assert_paced(recorded_requests)


def test_sync_transport_error_gives_up_after_the_last_attempt(
    fake_clock: _FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    _remove_backoff_delay(monkeypatch)
    recorded_requests: list[_RecordedRequest] = []

    def fake_send() -> requests.Response:
        started_at = fake_clock.now
        fake_clock.sleep(_REQUEST_SECONDS)
        recorded_requests.append(_RecordedRequest(started_at, fake_clock.now, None))
        raise requests.exceptions.Timeout("timed out")

    def fake_post(**kwargs: object) -> requests.Response:
        raise requests.exceptions.ConnectionError("connection refused")

    with pytest.raises(requests.exceptions.Timeout):
        send_with_retry(fake_send)
    assert len(recorded_requests) == MAX_RETRIES + 1
    _assert_paced(recorded_requests)

    monkeypatch.setattr(requests, "post", fake_post)
    with pytest.raises(HansardGatewayError):
        get_hansard_topic_response(_REPORT_ID)


@pytest.mark.parametrize(
    ("status_code", "response_text"),
    [
        (_HTTP_SERVICE_UNAVAILABLE, ""),
        (_HTTP_TOO_MANY_REQUESTS, ""),
        (_HTTP_BAD_REQUEST, _SYSTEM_ERROR_TEXT),
    ],
)
def test_sync_transient_response_is_retried_through_the_pacer(
    status_code: int,
    response_text: str,
    fake_clock: _FakeClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _remove_backoff_delay(monkeypatch)
    recorded_requests: list[_RecordedRequest] = []
    transient_response = _build_sync_response(status_code, response_text)
    ok_response = _build_sync_response(_HTTP_OK, "")
    send_request = _get_sync_sender(
        fake_clock,
        recorded_requests,
        [transient_response] * _FAILED_SEND_COUNT + [ok_response],
    )

    assert send_with_retry(send_request) is ok_response
    assert len(recorded_requests) == _FAILED_SEND_COUNT + 1
    _assert_paced(recorded_requests)


def test_sync_bad_request_without_the_system_error_text_is_returned_at_once(
    fake_clock: _FakeClock,
) -> None:
    recorded_requests: list[_RecordedRequest] = []
    bad_request_response = _build_sync_response(
        _HTTP_BAD_REQUEST, _OTHER_BAD_REQUEST_TEXT
    )

    assert (
        send_with_retry(
            _get_sync_sender(fake_clock, recorded_requests, [bad_request_response])
        )
        is bad_request_response
    )
    assert len(recorded_requests) == 1


def test_sync_transient_response_gives_up_after_the_last_attempt(
    fake_clock: _FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    _remove_backoff_delay(monkeypatch)
    recorded_requests: list[_RecordedRequest] = []
    unavailable_response = _build_sync_response(_HTTP_SERVICE_UNAVAILABLE, "")

    with pytest.raises(requests.HTTPError):
        send_with_retry(
            _get_sync_sender(fake_clock, recorded_requests, [unavailable_response])
        )
    assert len(recorded_requests) == MAX_RETRIES + 1
    _assert_paced(recorded_requests)

    monkeypatch.setattr(
        requests,
        "post",
        _get_sync_sender(fake_clock, recorded_requests, [unavailable_response]),
    )
    with pytest.raises(HansardGatewayError):
        get_hansard_topic_response(_REPORT_ID)


def test_sync_no_results_response_is_sent_once_and_is_an_empty_page(
    fake_clock: _FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorded_requests: list[_RecordedRequest] = []
    no_results_response = _build_sync_response(
        _HTTP_INTERNAL_SERVER_ERROR, NO_RESULTS_TEXT
    )
    monkeypatch.setattr(
        requests,
        "post",
        _get_sync_sender(fake_clock, recorded_requests, [no_results_response]),
    )

    assert get_hansard_search_results(_SEARCH_START_INDEX, _SEARCH_END_INDEX) == []
    assert len(recorded_requests) == 1


def test_async_transport_error_is_retried_through_the_pacer(
    fake_clock: _FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    _remove_backoff_delay(monkeypatch)
    recorded_requests: list[_RecordedRequest] = []

    async def handle_request(request: httpx.Request) -> httpx.Response:
        started_at = fake_clock.now
        fake_clock.sleep(_REQUEST_SECONDS)
        await asyncio.sleep(0)
        recorded_requests.append(
            _RecordedRequest(
                started_at, fake_clock.now, request.headers.get("User-Agent")
            )
        )
        if len(recorded_requests) == 1:
            raise httpx.ConnectError("connection refused", request=request)
        return httpx.Response(_HTTP_OK)

    http_response = asyncio.run(_post_one_request(handle_request))

    assert http_response.status_code == _HTTP_OK
    assert len(recorded_requests) == _ASYNC_ATTEMPT_COUNT
    _assert_paced(recorded_requests)


_LETTER_CRAWL_GAP_SECONDS = 2.0


def test_crawl_gap_defaults_to_the_gap_the_letter_promises() -> None:
    assert (
        AppSettings.model_fields["crawl_gap_seconds"].default
        == _LETTER_CRAWL_GAP_SECONDS
    )


def test_crawl_gap_below_the_letter_gap_is_refused() -> None:
    with pytest.raises(ValidationError, match="crawl_gap_seconds"):
        AppSettings.model_validate({"crawl_gap_seconds": 0})


_BUILDER_CONTACT = "researcher@example.invalid"


def test_user_agent_names_the_builder(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "crawl_contact", _BUILDER_CONTACT)

    assert get_crawl_headers() == {
        "User-Agent": f"hansard-scraper (+{_BUILDER_CONTACT})"
    }


def test_crawl_without_a_contact_sends_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "crawl_contact", None)
    sent_urls: list[str] = []

    def record_sent_request(url: str, **request_options: object) -> None:
        sent_urls.append(url)

    monkeypatch.setattr(requests, "get", record_sent_request)

    with pytest.raises(HansardSettingError, match="CRAWL_CONTACT"):
        get_parliament_member_list_response()

    assert sent_urls == []


_HTTP_FORBIDDEN = 403
_RETRIED_REQUEST_COUNT = 2
_RETRY_AFTER_SECONDS = 30
_RETRY_AFTER_TOO_LONG_SECONDS = 121
_RETRY_AFTER_BELOW_GAP_SECONDS = 1
_RETRY_AFTER_DATE_TOLERANCE_SECONDS = 2
_RETRY_AFTER_HEADER = "Retry-After"
_FORBIDDEN_URL = "https://sprs.test/blocked"
_BACKOFF_SECONDS_AFTER_FIRST_FAILURE = 2.0 * 1 + _FIXED_JITTER_SECONDS


def _build_retry_after_response(
    status_code: int, retry_after: str
) -> requests.Response:
    retry_after_response = _build_sync_response(status_code, "")
    retry_after_response.headers[_RETRY_AFTER_HEADER] = retry_after
    return retry_after_response


def _get_wait_before_second_request(
    fake_clock: _FakeClock,
    monkeypatch: pytest.MonkeyPatch,
    first_response: requests.Response,
) -> float:
    monkeypatch.setattr(gateway.http.random, "uniform", _get_fixed_jitter)
    recorded_requests: list[_RecordedRequest] = []
    send_request = _get_sync_sender(
        fake_clock,
        recorded_requests,
        [first_response, _build_sync_response(_HTTP_OK, "")],
    )

    send_with_retry(send_request)

    assert len(recorded_requests) == _RETRIED_REQUEST_COUNT
    return recorded_requests[1].started_at - recorded_requests[0].ended_at


@pytest.mark.parametrize(
    "status_code", [_HTTP_TOO_MANY_REQUESTS, _HTTP_SERVICE_UNAVAILABLE]
)
def test_sync_retry_after_seconds_replaces_the_backoff(
    status_code: int, fake_clock: _FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    wait_seconds = _get_wait_before_second_request(
        fake_clock,
        monkeypatch,
        _build_retry_after_response(status_code, str(_RETRY_AFTER_SECONDS)),
    )

    assert wait_seconds == _RETRY_AFTER_SECONDS


def test_sync_retry_after_date_replaces_the_backoff(
    fake_clock: _FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    retry_at = formatdate(time.time() + _RETRY_AFTER_SECONDS, usegmt=True)

    wait_seconds = _get_wait_before_second_request(
        fake_clock,
        monkeypatch,
        _build_retry_after_response(_HTTP_TOO_MANY_REQUESTS, retry_at),
    )

    assert wait_seconds == pytest.approx(
        _RETRY_AFTER_SECONDS, abs=_RETRY_AFTER_DATE_TOLERANCE_SECONDS
    )


def test_sync_retry_after_below_the_gap_waits_the_gap(
    fake_clock: _FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    wait_seconds = _get_wait_before_second_request(
        fake_clock,
        monkeypatch,
        _build_retry_after_response(
            _HTTP_TOO_MANY_REQUESTS, str(_RETRY_AFTER_BELOW_GAP_SECONDS)
        ),
    )

    assert wait_seconds == settings.crawl_gap_seconds


@pytest.mark.parametrize("malformed", ["soon", "", "nan", "inf"])
def test_sync_malformed_retry_after_keeps_the_backoff(
    malformed: str, fake_clock: _FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    wait_seconds = _get_wait_before_second_request(
        fake_clock,
        monkeypatch,
        _build_retry_after_response(_HTTP_TOO_MANY_REQUESTS, malformed),
    )

    assert wait_seconds == _BACKOFF_SECONDS_AFTER_FIRST_FAILURE


def test_sync_retry_after_over_the_cap_fails_without_a_retry(
    fake_clock: _FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorded_requests: list[_RecordedRequest] = []
    too_long_response = _build_retry_after_response(
        _HTTP_TOO_MANY_REQUESTS, str(_RETRY_AFTER_TOO_LONG_SECONDS)
    )

    with pytest.raises(requests.HTTPError):
        send_with_retry(
            _get_sync_sender(fake_clock, recorded_requests, [too_long_response])
        )

    assert len(recorded_requests) == 1


def test_async_retry_after_replaces_the_backoff(
    fake_clock: _FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(gateway.http.random, "uniform", _get_fixed_jitter)
    recorded_requests: list[_RecordedRequest] = []
    retry_after_headers = {_RETRY_AFTER_HEADER: str(_RETRY_AFTER_SECONDS)}

    async def handle_request(request: httpx.Request) -> httpx.Response:
        started_at = fake_clock.now
        fake_clock.sleep(_REQUEST_SECONDS)
        recorded_requests.append(_RecordedRequest(started_at, fake_clock.now, None))
        if len(recorded_requests) == 1:
            return httpx.Response(_HTTP_TOO_MANY_REQUESTS, headers=retry_after_headers)
        return httpx.Response(_HTTP_OK)

    asyncio.run(_post_one_request(handle_request))

    assert recorded_requests[1].started_at - recorded_requests[0].ended_at == (
        _RETRY_AFTER_SECONDS
    )


def test_async_retry_after_over_the_cap_fails_without_a_retry(
    fake_clock: _FakeClock,
) -> None:
    recorded_requests: list[_RecordedRequest] = []
    too_long_headers = {_RETRY_AFTER_HEADER: str(_RETRY_AFTER_TOO_LONG_SECONDS)}

    async def handle_request(request: httpx.Request) -> httpx.Response:
        recorded_requests.append(_RecordedRequest(0.0, 0.0, None))
        return httpx.Response(
            _HTTP_TOO_MANY_REQUESTS, headers=too_long_headers, request=request
        )

    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(_post_one_request(handle_request))

    assert len(recorded_requests) == 1


def test_sync_forbidden_is_raised_at_once_without_a_retry(
    fake_clock: _FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorded_requests: list[_RecordedRequest] = []
    forbidden_response = _build_sync_response(_HTTP_FORBIDDEN, "")
    forbidden_response.url = _FORBIDDEN_URL

    with pytest.raises(HansardForbiddenError, match=f"403 for {_FORBIDDEN_URL}"):
        send_with_retry(
            _get_sync_sender(fake_clock, recorded_requests, [forbidden_response])
        )

    assert len(recorded_requests) == 1


def test_forbidden_is_not_swallowed_as_a_gateway_error(
    fake_clock: _FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorded_requests: list[_RecordedRequest] = []
    monkeypatch.setattr(
        requests,
        "post",
        _get_sync_sender(
            fake_clock,
            recorded_requests,
            [_build_sync_response(_HTTP_FORBIDDEN, "")],
        ),
    )

    with pytest.raises(HansardForbiddenError):
        get_hansard_topic_response(_REPORT_ID)

    assert not issubclass(HansardForbiddenError, HansardGatewayError)


def test_sync_forbidden_is_returned_when_the_caller_reads_it_as_an_answer(
    fake_clock: _FakeClock,
) -> None:
    recorded_requests: list[_RecordedRequest] = []
    forbidden_response = _build_sync_response(_HTTP_FORBIDDEN, "")

    assert (
        send_with_retry(
            _get_sync_sender(fake_clock, recorded_requests, [forbidden_response]),
            allow_forbidden=True,
        )
        is forbidden_response
    )
    assert len(recorded_requests) == 1


def test_async_forbidden_is_raised_at_once_without_a_retry(
    fake_clock: _FakeClock,
) -> None:
    recorded_requests: list[_RecordedRequest] = []

    with pytest.raises(HansardForbiddenError, match=f"403 for {_URL}"):
        asyncio.run(
            _post_one_request(
                _get_async_handler(fake_clock, recorded_requests, [_HTTP_FORBIDDEN])
            )
        )

    assert len(recorded_requests) == 1
