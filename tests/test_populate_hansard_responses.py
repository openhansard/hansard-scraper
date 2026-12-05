from datetime import date
from typing import Optional

import httpx
import pytest
from sqlmodel import Session

import populate.hansard_responses as hansard_responses
from database.hansard_website_response import HansardWebsiteResponse
from exceptions import HansardGatewayError, HansardSearchRangeError
from populate.hansard_responses import populate_hansard_responses
from schemas.hansard_search_result import HansardSearchResult
from schemas.hansard_topic_response import HansardTopicResponse
from settings import settings
from tests.refresh_fixtures import load_fixture

_FIRST_MONTH_FIRST_DATE = date(2024, 1, 1)
_SECOND_MONTH_FIRST_DATE = date(2024, 2, 1)
_THIRD_MONTH_LAST_DATE = date(2024, 3, 31)


class _FakeCRUDHansardWebsiteResponse:
    stored: list[HansardWebsiteResponse] = []

    def __init__(self, session: Session) -> None:
        pass

    def get_all_report_ids(self) -> set[str]:
        return {
            hansard_website_response.report_id
            for hansard_website_response in self.stored
        }

    def create_many(
        self, hansard_website_responses: list[HansardWebsiteResponse]
    ) -> None:
        self.stored.extend(hansard_website_responses)


def _build_search_result(report_id: str) -> HansardSearchResult:
    search_result = load_fixture("new_sitting.json")["search_results"][0]
    return HansardSearchResult.model_validate({**search_result, "reportId": report_id})


async def _fetch_topic(
    topic_id: str, client: httpx.AsyncClient
) -> HansardTopicResponse:
    return HansardTopicResponse.model_validate({"resultHTML": {"content": "<p>x</p>"}})


@pytest.fixture(autouse=True)
def _offline_populate(monkeypatch: pytest.MonkeyPatch) -> None:
    _FakeCRUDHansardWebsiteResponse.stored = []
    monkeypatch.setattr(
        hansard_responses, "CRUDHansardWebsiteResponse", _FakeCRUDHansardWebsiteResponse
    )
    monkeypatch.setattr(
        hansard_responses, "get_hansard_topic_response_async", _fetch_topic
    )
    monkeypatch.setattr(settings, "search_from_date", _FIRST_MONTH_FIRST_DATE)
    monkeypatch.setattr(settings, "search_to_date", _THIRD_MONTH_LAST_DATE)


def _serve_windows(
    monkeypatch: pytest.MonkeyPatch,
    first_date_to_report_ids: dict[date, list[str]],
    failing_first_date: Optional[date] = None,
) -> None:
    def fake_get_window(from_date: date, to_date: date) -> list[HansardSearchResult]:
        if from_date == failing_first_date:
            raise HansardGatewayError(f"Search request failed for {from_date}")
        return [
            _build_search_result(report_id)
            for report_id in first_date_to_report_ids[from_date]
        ]

    monkeypatch.setattr(
        hansard_responses, "get_window_hansard_search_results", fake_get_window
    )


def _get_stored_report_ids() -> list[str]:
    return [
        hansard_website_response.report_id
        for hansard_website_response in _FakeCRUDHansardWebsiteResponse.stored
    ]


def test_failed_search_in_a_later_month_leaves_the_earlier_months_stored(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _serve_windows(
        monkeypatch,
        {_FIRST_MONTH_FIRST_DATE: ["january-1", "january-2"]},
        failing_first_date=_SECOND_MONTH_FIRST_DATE,
    )

    with pytest.raises(HansardGatewayError):
        populate_hansard_responses(object())  # pyright: ignore[reportArgumentType]

    assert _get_stored_report_ids() == ["january-1", "january-2"]


def test_month_is_stored_before_the_next_month_is_searched(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stored_before_each_search: list[int] = []

    def fake_get_window(from_date: date, to_date: date) -> list[HansardSearchResult]:
        stored_before_each_search.append(len(_get_stored_report_ids()))
        return [_build_search_result(f"report-{from_date.month}")]

    monkeypatch.setattr(
        hansard_responses, "get_window_hansard_search_results", fake_get_window
    )

    populate_hansard_responses(object())  # pyright: ignore[reportArgumentType]

    assert stored_before_each_search == [0, 1, 2]


def test_report_found_in_two_months_is_stored_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _serve_windows(
        monkeypatch,
        {
            _FIRST_MONTH_FIRST_DATE: ["shared", "january-only"],
            _SECOND_MONTH_FIRST_DATE: ["shared"],
            date(2024, 3, 1): [],
        },
    )

    populate_hansard_responses(object())  # pyright: ignore[reportArgumentType]

    assert _get_stored_report_ids() == ["shared", "january-only"]


def test_range_that_starts_after_it_ends_raises_search_range_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "search_from_date", _THIRD_MONTH_LAST_DATE)
    monkeypatch.setattr(settings, "search_to_date", _FIRST_MONTH_FIRST_DATE)

    with pytest.raises(HansardSearchRangeError):
        populate_hansard_responses(object())  # pyright: ignore[reportArgumentType]
