from functools import partial
from typing import Union

import httpx
import requests

from exceptions import HansardGatewayError
from gateway.http import (
    MAX_RETRIES,
    async_post_with_retry,
    get_crawl_headers,
    send_with_retry,
)
from schemas.hansard_report_response import (
    HansardReportNewResponse,
    HansardReportOldResponse,
)
from schemas.hansard_report_status_response import HansardReportStatusResponse
from settings import settings
from utils.sitting_dates import get_zero_padded_sitting_date
from utils.text import strip_nul

_NEW_FORMAT_KEY = "metadata"
REQUEST_TIMEOUT_SECONDS = 60
_WAF_ACTION_HEADER = "x-amzn-waf-action"
_CACHE_STATUS_HEADER = "x-cache"


def build_hansard_report_response(
    body: object,
) -> Union[HansardReportOldResponse, HansardReportNewResponse]:
    body = strip_nul(body)
    if isinstance(body, dict) and _NEW_FORMAT_KEY in body:
        return HansardReportNewResponse(**body)
    return HansardReportOldResponse(**body)


def get_hansard_report_response(
    sitting_date: str, max_retries: int = MAX_RETRIES
) -> Union[HansardReportOldResponse, HansardReportNewResponse]:
    request_body = {"sittingDate": get_zero_padded_sitting_date(sitting_date)}
    try:
        response = send_with_retry(
            partial(
                requests.post,
                url=settings.hansard_report_url,
                json=request_body,
                headers=get_crawl_headers(),
                timeout=REQUEST_TIMEOUT_SECONDS,
            ),
            max_retries,
        )
        return build_hansard_report_response(response.json())
    except requests.exceptions.RequestException as error:
        raise HansardGatewayError(
            f"Report request failed for {sitting_date}"
        ) from error
    except ValueError as error:
        raise HansardGatewayError(
            f"Report request failed for {sitting_date}"
        ) from error
    except TypeError as error:
        raise HansardGatewayError(
            f"Report request failed for {sitting_date}"
        ) from error


async def get_hansard_report_response_async(
    sitting_date: str, client: httpx.AsyncClient
) -> Union[HansardReportOldResponse, HansardReportNewResponse]:
    request_body = {"sittingDate": get_zero_padded_sitting_date(sitting_date)}
    try:
        response = await async_post_with_retry(
            client, settings.hansard_report_url, request_body
        )
        return build_hansard_report_response(response.json())
    except httpx.RequestError as error:
        raise HansardGatewayError(
            f"Report request failed for {sitting_date}"
        ) from error
    except httpx.HTTPStatusError as error:
        raise HansardGatewayError(
            f"Report request failed for {sitting_date}"
        ) from error
    except ValueError as error:
        raise HansardGatewayError(
            f"Report request failed for {sitting_date}"
        ) from error
    except TypeError as error:
        raise HansardGatewayError(
            f"Report request failed for {sitting_date}"
        ) from error


def get_hansard_report_status_response(
    sitting_date: str, max_retries: int = MAX_RETRIES
) -> HansardReportStatusResponse:
    request_body = {"sittingDate": get_zero_padded_sitting_date(sitting_date)}
    try:
        response = send_with_retry(
            partial(
                requests.post,
                url=settings.hansard_report_url,
                json=request_body,
                headers=get_crawl_headers(),
                timeout=REQUEST_TIMEOUT_SECONDS,
            ),
            max_retries,
        )
        return HansardReportStatusResponse(
            status_code=response.status_code,
            waf_action=response.headers.get(_WAF_ACTION_HEADER),
            cache_status=response.headers.get(_CACHE_STATUS_HEADER),
            content=response.content,
        )
    except requests.exceptions.RequestException as error:
        raise HansardGatewayError(
            f"Report request failed for {sitting_date}"
        ) from error
