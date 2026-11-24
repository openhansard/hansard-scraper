from urllib.parse import quote

import requests

from exceptions import HansardGatewayError
from gateway.http import CRAWL_HEADERS, paced_request
from schemas.sprs_file_response import SprsFileResponse
from settings import settings

_FIRST_KILOBYTE_RANGE = "bytes=0-1023"
_FIRST_CHUNK_BYTES = 1_024
_PATH_SAFE_CHARACTERS = "/"
_REQUEST_TIMEOUT_SECONDS = 120


def get_sprs_file_response(download_value: str) -> SprsFileResponse:
    url = f"{settings.hansard_download_url}{quote(download_value, safe=_PATH_SAFE_CHARACTERS)}"
    try:
        with (
            paced_request(),
            requests.get(
                url=url,
                headers={**CRAWL_HEADERS, "Range": _FIRST_KILOBYTE_RANGE},
                timeout=_REQUEST_TIMEOUT_SECONDS,
                stream=True,
            ) as response,
        ):
            first_chunk = next(
                response.iter_content(chunk_size=_FIRST_CHUNK_BYTES), b""
            )
            return SprsFileResponse(
                url=url,
                status_code=response.status_code,
                content_type=response.headers.get("content-type"),
                content_disposition=response.headers.get("content-disposition"),
                is_body_empty=first_chunk == b"",
            )
    except requests.exceptions.RequestException as error:
        raise HansardGatewayError(f"SPRS file request failed for {url}") from error
