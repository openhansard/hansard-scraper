from collections.abc import Callable
from functools import partial

import requests

from exceptions import HansardGatewayError
from gateway.http import MAX_RETRIES, get_crawl_headers, send_with_retry
from schemas.minutes_response import MinutesResponse
from settings import settings

REQUEST_TIMEOUT_SECONDS = 120
_WAF_ACTION_HEADER = "x-amzn-waf-action"
_CACHE_STATUS_HEADER = "x-cache"
# NOTE: above the number of sitting dates the index lists, so one answer holds every row
_FULL_INDEX_ROW_LIMIT = "2000"


def _get_minutes_response(
    url: str, send_request: Callable[[], requests.Response], max_retries: int
) -> MinutesResponse:
    try:
        response = send_with_retry(send_request, max_retries)
        return MinutesResponse(
            url=url,
            status_code=response.status_code,
            content=response.content,
            waf_action=response.headers.get(_WAF_ACTION_HEADER),
            cache_status=response.headers.get(_CACHE_STATUS_HEADER),
        )
    except requests.exceptions.RequestException as error:
        raise HansardGatewayError(f"Minutes request failed for {url}") from error


def _get_minutes_url_response(
    url: str, max_retries: int = MAX_RETRIES
) -> MinutesResponse:
    return _get_minutes_response(
        url,
        partial(
            requests.get,
            url=url,
            headers=get_crawl_headers(),
            timeout=REQUEST_TIMEOUT_SECONDS,
        ),
        max_retries,
    )


def get_minutes_index_response(max_retries: int = MAX_RETRIES) -> MinutesResponse:
    return _get_minutes_url_response(settings.minutes_index_url, max_retries)


def get_minutes_file_response(
    file_url: str, max_retries: int = MAX_RETRIES
) -> MinutesResponse:
    return _get_minutes_url_response(file_url, max_retries)


def get_minutes_script_response(script_url: str) -> MinutesResponse:
    return _get_minutes_url_response(script_url)


def get_minutes_full_index_response(action_id: str) -> MinutesResponse:
    # NOTE: Next.js reads a server action's form from these names, leading underscores included
    form_parts = {
        "_1_parliOptions": (None, ""),
        "_1_from": (None, ""),
        "_1_to": (None, ""),
        "_1_offset": (None, "0"),
        "_1_limit": (None, _FULL_INDEX_ROW_LIMIT),
        "0": (None, '[null,"$K1"]'),
    }
    return _get_minutes_response(
        settings.minutes_index_url,
        partial(
            requests.post,
            url=settings.minutes_index_url,
            files=form_parts,
            headers={
                **get_crawl_headers(),
                "Next-Action": action_id,
                "Accept": "text/x-component",
            },
            timeout=REQUEST_TIMEOUT_SECONDS,
        ),
        MAX_RETRIES,
    )
