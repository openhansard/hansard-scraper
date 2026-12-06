from functools import partial
from urllib.parse import quote

import requests

from exceptions import HansardGatewayError
from gateway.http import get_crawl_headers, send_with_retry
from schemas.egazette_listing_response import EgazetteListingResponse
from schemas.egazette_supplement_response import EgazetteSupplementResponse
from settings import settings

_REQUEST_TIMEOUT_SECONDS = 120


def get_egazette_listing_response() -> EgazetteListingResponse:
    try:
        response = send_with_retry(
            partial(
                requests.get,
                url=settings.egazette_listing_url,
                headers=get_crawl_headers(),
                timeout=_REQUEST_TIMEOUT_SECONDS,
            )
        )
        return EgazetteListingResponse(
            url=settings.egazette_listing_url,
            status_code=response.status_code,
            content=response.text,
        )
    except requests.exceptions.RequestException as error:
        raise HansardGatewayError(
            f"eGazette request failed for {settings.egazette_listing_url}"
        ) from error


def get_egazette_supplement_url(path: str) -> str:
    return f"{settings.egazette_assets_url}{quote(path)}"


def get_egazette_supplement_response(path: str) -> EgazetteSupplementResponse:
    url = get_egazette_supplement_url(path)
    try:
        response = send_with_retry(
            partial(
                requests.get,
                url=url,
                headers=get_crawl_headers(),
                timeout=_REQUEST_TIMEOUT_SECONDS,
            ),
            allow_forbidden=True,
        )
        return EgazetteSupplementResponse(
            url=url, status_code=response.status_code, content=response.content
        )
    except requests.exceptions.RequestException as error:
        raise HansardGatewayError(f"eGazette request failed for {url}") from error
