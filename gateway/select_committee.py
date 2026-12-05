from datetime import date
from functools import partial

import requests

from exceptions import HansardGatewayError, HansardSelectCommitteeListUnavailableError
from gateway.http import get_crawl_headers, send_with_retry
from schemas.select_committee_search_response import (
    SelectCommitteeSearchResponse,
    SelectCommitteeSearchRow,
)
from settings import settings

_REQUEST_TIMEOUT_SECONDS = 60
_HTTP_OK = 200
_FIRST_PAGE_NUMBER = 1
_SEARCH_DATE_FORMAT = "%m/%d/%Y"
_WAF_ACTION_HEADER = "x-amzn-waf-action"


def _get_select_committee_search_response(
    to_date: date, page_number: int
) -> SelectCommitteeSearchResponse:
    try:
        response = send_with_retry(
            partial(
                requests.post,
                url=settings.select_committee_search_url,
                json={
                    "reportTitle": "",
                    "commiteeType": "Select Committee on Bills",
                    "parlNO": [],
                    "fromDate": "01/01/1955",
                    "toDate": to_date.strftime(_SEARCH_DATE_FORMAT),
                    "reqPageNo": page_number,
                    "parlType": "",
                },
                headers=get_crawl_headers(),
                timeout=_REQUEST_TIMEOUT_SECONDS,
            )
        )
        if response.status_code != _HTTP_OK:
            raise HansardSelectCommitteeListUnavailableError(
                f"The Select Committee list answered {response.status_code} for page {page_number}"
                f" (x-amzn-waf-action: {response.headers.get(_WAF_ACTION_HEADER)})"
            )
        return SelectCommitteeSearchResponse(**response.json())
    except requests.exceptions.RequestException as error:
        raise HansardGatewayError(
            f"Select Committee list request failed for page {page_number}"
        ) from error
    except ValueError as error:
        raise HansardGatewayError(
            f"Select Committee list request failed for page {page_number}"
        ) from error
    except TypeError as error:
        raise HansardGatewayError(
            f"Select Committee list request failed for page {page_number}"
        ) from error


def get_select_committee_search_rows(to_date: date) -> list[SelectCommitteeSearchRow]:
    first_response = _get_select_committee_search_response(to_date, _FIRST_PAGE_NUMBER)
    search_rows = list(first_response.search_result)
    for page_number in range(_FIRST_PAGE_NUMBER + 1, first_response.last_page + 1):
        search_rows.extend(
            _get_select_committee_search_response(to_date, page_number).search_result
        )
    return search_rows
