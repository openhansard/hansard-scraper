from functools import partial
from typing import Optional

import httpx
import requests

from exceptions import HansardGatewayError
from gateway.http import async_post_with_retry, get_crawl_headers, send_with_retry
from schemas.hansard_topic_response import HansardTopicResponse
from schemas.hansard_topic_status_response import HansardTopicStatusResponse
from settings import settings

REQUEST_TIMEOUT_SECONDS = 60


def get_hansard_topic_response(report_id: str) -> HansardTopicResponse:
    try:
        response = send_with_retry(
            partial(
                requests.post,
                url=settings.hansard_topic_url,
                json={"id": report_id},
                headers=get_crawl_headers(),
                timeout=REQUEST_TIMEOUT_SECONDS,
            )
        )
        return HansardTopicResponse(**response.json())
    except requests.exceptions.RequestException as error:
        raise HansardGatewayError(f"Topic request failed for {report_id}") from error
    except ValueError as error:
        raise HansardGatewayError(f"Topic request failed for {report_id}") from error
    except TypeError as error:
        raise HansardGatewayError(f"Topic request failed for {report_id}") from error


async def get_hansard_topic_response_async(
    report_id: str, client: httpx.AsyncClient
) -> HansardTopicResponse:
    try:
        response = await async_post_with_retry(
            client, settings.hansard_topic_url, {"id": report_id}
        )
        return HansardTopicResponse(**response.json())
    except httpx.RequestError as error:
        raise HansardGatewayError(f"Topic request failed for {report_id}") from error
    except httpx.HTTPStatusError as error:
        raise HansardGatewayError(f"Topic request failed for {report_id}") from error
    except ValueError as error:
        raise HansardGatewayError(f"Topic request failed for {report_id}") from error
    except TypeError as error:
        raise HansardGatewayError(f"Topic request failed for {report_id}") from error


_HTTP_OK = 200
_WAF_ACTION_HEADER = "x-amzn-waf-action"
_CACHE_STATUS_HEADER = "x-cache"


def _build_hansard_topic_response(
    response: requests.Response,
) -> Optional[HansardTopicResponse]:
    if response.status_code != _HTTP_OK:
        return None
    return HansardTopicResponse(**response.json())


def get_hansard_topic_status_response(
    report_id: str, requests_session: requests.Session
) -> HansardTopicStatusResponse:
    try:
        response = send_with_retry(
            partial(
                requests_session.post,
                url=settings.hansard_topic_url,
                json={"id": report_id},
                headers=get_crawl_headers(),
                timeout=REQUEST_TIMEOUT_SECONDS,
            )
        )
        return HansardTopicStatusResponse(
            status_code=response.status_code,
            waf_action=response.headers.get(_WAF_ACTION_HEADER),
            cache_status=response.headers.get(_CACHE_STATUS_HEADER),
            hansard_topic_response=_build_hansard_topic_response(response),
        )
    except requests.exceptions.RequestException as error:
        raise HansardGatewayError(f"Topic request failed for {report_id}") from error
    except ValueError as error:
        raise HansardGatewayError(f"Topic request failed for {report_id}") from error
    except TypeError as error:
        raise HansardGatewayError(f"Topic request failed for {report_id}") from error
