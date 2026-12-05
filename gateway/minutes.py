from functools import partial

import requests

from exceptions import HansardGatewayError
from gateway.http import get_crawl_headers, send_with_retry
from schemas.minutes_response import MinutesResponse
from settings import settings

REQUEST_TIMEOUT_SECONDS = 120
_WAF_ACTION_HEADER = "x-amzn-waf-action"
_CACHE_STATUS_HEADER = "x-cache"


def _get_minutes_response(url: str) -> MinutesResponse:
    try:
        response = send_with_retry(
            partial(
                requests.get,
                url=url,
                headers=get_crawl_headers(),
                timeout=REQUEST_TIMEOUT_SECONDS,
            )
        )
        return MinutesResponse(
            url=url,
            status_code=response.status_code,
            content=response.content,
            waf_action=response.headers.get(_WAF_ACTION_HEADER),
            cache_status=response.headers.get(_CACHE_STATUS_HEADER),
        )
    except requests.exceptions.RequestException as error:
        raise HansardGatewayError(f"Minutes request failed for {url}") from error


def get_minutes_index_response() -> MinutesResponse:
    return _get_minutes_response(settings.minutes_index_url)


def get_minutes_file_response(file_url: str) -> MinutesResponse:
    return _get_minutes_response(file_url)
