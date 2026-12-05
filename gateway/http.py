import asyncio
import math
import random
import threading
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import NoReturn, Optional, Union

import httpx
import requests

from exceptions import HansardForbiddenError, HansardSettingError
from settings import settings

MAX_RETRIES = 4
_BASE_DELAY = 2.0
_BACKOFF_BASE = 2
_HTTP_FORBIDDEN = 403
_HTTP_TOO_MANY_REQUESTS = 429
_HTTP_BAD_REQUEST = 400
_HTTP_SERVER_ERROR_FLOOR = 500
_TRANSIENT_BAD_REQUEST_TEXT = "System error occured"
NO_RESULTS_TEXT = "No Results Found"
_MAX_RETRY_AFTER_SECONDS = 120.0


# NOTE: a crawl names whoever runs it, so a researcher's copy never reaches Parliament under the project's address
def get_crawl_headers() -> dict[str, str]:
    if not settings.crawl_contact:
        raise HansardSettingError(
            "Set CRAWL_CONTACT to an email address or web page where Parliament can reach you before crawling"
        )
    return {"User-Agent": f"hansard-scraper (+{settings.crawl_contact})"}


# NOTE: the sync and async locks are separate because no code path sends sync and async Parliament requests at once
class CrawlPacer:
    def __init__(
        self,
        clock: Callable[[], float],
        sleep: Callable[[float], None],
        async_sleep: Callable[[float], Awaitable[None]],
    ):
        self.clock = clock
        self.sleep = sleep
        self.async_sleep = async_sleep
        self.sync_lock = threading.Lock()
        self.async_lock = asyncio.Lock()
        self.async_lock_loop: Optional[asyncio.AbstractEventLoop] = None
        self.last_request_ended_at: Optional[float] = None

    def get_wait_seconds(self) -> float:
        if self.last_request_ended_at is None:
            return 0.0
        return max(
            0.0,
            settings.crawl_gap_seconds - (self.clock() - self.last_request_ended_at),
        )

    # NOTE: each asyncio.run starts a new loop, and an asyncio.Lock cannot be shared across loops
    def get_async_lock(self) -> asyncio.Lock:
        running_loop = asyncio.get_running_loop()
        if self.async_lock_loop is not running_loop:
            self.async_lock = asyncio.Lock()
            self.async_lock_loop = running_loop
        return self.async_lock

    def record_request_end(self) -> None:
        self.last_request_ended_at = self.clock()


CRAWL_PACER = CrawlPacer(time.monotonic, time.sleep, asyncio.sleep)


@contextmanager
def paced_request() -> Iterator[None]:
    with CRAWL_PACER.sync_lock:
        CRAWL_PACER.sleep(CRAWL_PACER.get_wait_seconds())
        try:
            yield
        finally:
            CRAWL_PACER.record_request_end()


@asynccontextmanager
async def paced_request_async() -> AsyncIterator[None]:
    async with CRAWL_PACER.get_async_lock():
        await CRAWL_PACER.async_sleep(CRAWL_PACER.get_wait_seconds())
        try:
            yield
        finally:
            CRAWL_PACER.record_request_end()


def _is_transient_failure(response: Union[httpx.Response, requests.Response]) -> bool:
    if response.status_code == _HTTP_TOO_MANY_REQUESTS:
        return True
    if response.status_code >= _HTTP_SERVER_ERROR_FLOOR:
        return NO_RESULTS_TEXT not in response.text
    return (
        response.status_code == _HTTP_BAD_REQUEST
        and _TRANSIENT_BAD_REQUEST_TEXT in response.text
    )


def _get_backoff_seconds(attempt: int) -> float:
    return _BASE_DELAY * (_BACKOFF_BASE**attempt) + random.uniform(0, 1)


def _parse_retry_after_seconds(
    response: Union[httpx.Response, requests.Response],
) -> Optional[float]:
    header_text = response.headers.get("Retry-After")
    if header_text is None:
        return None
    try:
        seconds = float(header_text)
    except ValueError:
        seconds = None
    if seconds is not None:
        return max(0.0, seconds) if math.isfinite(seconds) else None
    try:
        retry_at = parsedate_to_datetime(header_text)
    except (TypeError, ValueError):
        return None
    if retry_at.tzinfo is None:
        retry_at = retry_at.replace(tzinfo=timezone.utc)
    return max(0.0, (retry_at - datetime.now(timezone.utc)).total_seconds())


# NOTE: a Retry-After longer than the cap is not waited for or retried early, so the request fails as it does after its last attempt
def _get_retry_wait_seconds(
    response: Union[httpx.Response, requests.Response], attempt: int
) -> float:
    retry_after_seconds = _parse_retry_after_seconds(response)
    if retry_after_seconds is None:
        return _get_backoff_seconds(attempt)
    if retry_after_seconds > _MAX_RETRY_AFTER_SECONDS:
        response.raise_for_status()
    return max(retry_after_seconds, settings.crawl_gap_seconds)


def _raise_forbidden(url: object) -> NoReturn:
    raise HansardForbiddenError(f"Parliament answered 403 for {url}")


async def async_post_with_retry(
    client: httpx.AsyncClient, url: str, json: Optional[dict] = None
) -> httpx.Response:
    for attempt in range(MAX_RETRIES + 1):
        try:
            async with paced_request_async():
                response = await client.post(
                    url, json=json, headers=get_crawl_headers()
                )
        except httpx.TransportError:
            if attempt == MAX_RETRIES:
                raise
            await CRAWL_PACER.async_sleep(_get_backoff_seconds(attempt))
            continue
        if response.status_code == _HTTP_FORBIDDEN:
            _raise_forbidden(url)
        if not _is_transient_failure(response):
            return response
        if attempt == MAX_RETRIES:
            response.raise_for_status()
        await CRAWL_PACER.async_sleep(_get_retry_wait_seconds(response, attempt))


def send_with_retry(
    send_request: Callable[[], requests.Response],
    max_retries: int = MAX_RETRIES,
    allow_forbidden: bool = False,
) -> requests.Response:
    for attempt in range(max_retries + 1):
        try:
            with paced_request():
                response = send_request()
        except requests.exceptions.ConnectionError:
            if attempt == max_retries:
                raise
            CRAWL_PACER.sleep(_get_backoff_seconds(attempt))
            continue
        except requests.exceptions.Timeout:
            if attempt == max_retries:
                raise
            CRAWL_PACER.sleep(_get_backoff_seconds(attempt))
            continue
        if response.status_code == _HTTP_FORBIDDEN and not allow_forbidden:
            _raise_forbidden(response.url)
        if not _is_transient_failure(response):
            return response
        if attempt == max_retries:
            response.raise_for_status()
        CRAWL_PACER.sleep(_get_retry_wait_seconds(response, attempt))
