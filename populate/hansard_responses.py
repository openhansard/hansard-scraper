import asyncio
import itertools
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Optional

import httpx
from sqlmodel import Session

from crud.hansard_website_response import CRUDHansardWebsiteResponse
from database.hansard_website_response import HansardWebsiteResponse
from exceptions import HansardGatewayError, HansardSearchRangeError
from gateway.hansard_search import get_window_hansard_search_results
from gateway.hansard_topic import get_hansard_topic_response_async
from logs import logger
from schemas.hansard_search_result import HansardSearchResult
from services.hansard_website import (
    build_hansard_website_response,
    get_topic_html_content,
    get_topic_id,
)
from settings import settings
from utils.data_files import EXCLUDED_REPORT_IDS_FILE, get_excluded_report_ids
from utils.sitting_dates import get_month_windows

_HTTP_TIMEOUT_SECONDS = 60


@dataclass(frozen=True)
class FetchedHtmlContent:
    html_content: Optional[str]
    is_fetch_failed: bool


@dataclass(frozen=True)
class FetchedWebsiteResponse:
    hansard_website_response: HansardWebsiteResponse
    is_fetch_failed: bool


async def _fetch_html_content(
    search_result: HansardSearchResult,
    client: httpx.AsyncClient,
) -> FetchedHtmlContent:
    try:
        hansard_topic_response = await get_hansard_topic_response_async(
            get_topic_id(
                search_result.report_id,
                search_result.html_file_name,
                search_result.report_version,
            ),
            client,
        )
    except HansardGatewayError as error:
        logger.warning(f"No content for {search_result.report_id}: {error}")
        return FetchedHtmlContent(None, True)
    html_content = get_topic_html_content(
        hansard_topic_response, search_result.report_version
    )
    if html_content is None:
        logger.warning(
            f"No content for {search_result.report_id}: the response holds no text"
        )
    return FetchedHtmlContent(html_content, False)


async def _fetch_website_response(
    search_result: HansardSearchResult,
    client: httpx.AsyncClient,
    progress: Iterator[int],
    total: int,
) -> FetchedWebsiteResponse:
    fetched_html_content = await _fetch_html_content(search_result, client)
    hansard_website_response = build_hansard_website_response(
        search_result, fetched_html_content.html_content
    )
    completed = next(progress)
    logger.info(f"{completed}/{total}")
    return FetchedWebsiteResponse(
        hansard_website_response, fetched_html_content.is_fetch_failed
    )


async def _fetch_all(
    search_results: list[HansardSearchResult],
) -> list[FetchedWebsiteResponse]:
    progress = itertools.count(1)
    total = len(search_results)

    async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT_SECONDS) as client:
        return await asyncio.gather(
            *[
                _fetch_website_response(search_result, client, progress, total)
                for search_result in search_results
            ]
        )


def _store_window(
    session: Session,
    window_search_results: list[HansardSearchResult],
    existing_report_ids: set[str],
    excluded_report_ids: set[str],
) -> list[FetchedWebsiteResponse]:
    new_search_results = [
        search_result
        for search_result in window_search_results
        if search_result.report_id not in existing_report_ids
    ]
    search_results_to_fetch = [
        search_result
        for search_result in new_search_results
        if search_result.report_id not in excluded_report_ids
    ]
    logger.info(
        f"Excluded {len(new_search_results) - len(search_results_to_fetch)} hits listed in {EXCLUDED_REPORT_IDS_FILE.name}"
    )
    logger.info(
        f"Fetching {len(search_results_to_fetch)}/{len(window_search_results)} ({len(existing_report_ids)} already in DB)"
    )

    fetched_website_responses = asyncio.run(_fetch_all(search_results_to_fetch))
    CRUDHansardWebsiteResponse(session).create_many(
        [
            fetched_website_response.hansard_website_response
            for fetched_website_response in fetched_website_responses
        ]
    )
    return fetched_website_responses


def populate_hansard_responses(session: Session) -> None:
    if settings.search_from_date > settings.search_to_date:
        raise HansardSearchRangeError(
            f"Search range {settings.search_from_date} to {settings.search_to_date} starts after it ends"
        )
    # NOTE: a report the search returns in two months is stored once, because each stored month adds its ids here.
    existing_report_ids = CRUDHansardWebsiteResponse(session).get_all_report_ids()
    excluded_report_ids = {
        excluded_report_id.report_id for excluded_report_id in get_excluded_report_ids()
    }
    stored_count = 0
    failed_fetches = 0
    for month_window in get_month_windows(
        settings.search_from_date, settings.search_to_date
    ):
        window_search_results = get_window_hansard_search_results(
            month_window.first_date, month_window.last_date
        )
        logger.info(
            f"Fetched {month_window.first_date:%Y-%m}: {len(window_search_results)} distinct hits"
        )
        fetched_website_responses = _store_window(
            session, window_search_results, existing_report_ids, excluded_report_ids
        )
        existing_report_ids.update(
            fetched_website_response.hansard_website_response.report_id
            for fetched_website_response in fetched_website_responses
        )
        stored_count += len(fetched_website_responses)
        failed_fetches += sum(
            1
            for fetched_website_response in fetched_website_responses
            if fetched_website_response.is_fetch_failed
        )
    logger.info(
        f"Hansard responses: {stored_count} stored, {failed_fetches} fetches failed"
    )
