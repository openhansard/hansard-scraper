import copy
import json
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Optional, Union

import httpx
import requests
from sqlmodel import Session

from database.hansard_sitting_date_response import HansardSittingDateResponse
from database.hansard_website_response import HansardWebsiteResponse
from database.speaker import Speaker
from enums import ReportVersion
from exceptions import HansardGatewayError
from gateway.http import MAX_RETRIES
from schemas.hansard_report_response import (
    HansardReportNewResponse,
    HansardReportOldResponse,
)
from schemas.hansard_search_result import HansardSearchResult
from schemas.hansard_search_status_response import HansardSearchStatusResponse
from schemas.hansard_topic_response import (
    HansardTopicResponse,
    HansardTopicResultHtml,
)
from schemas.hansard_topic_status_response import HansardTopicStatusResponse
from schemas.minutes_response import MinutesResponse
from services.attendance import (
    build_constituency_lookups,
    build_sitting_attendances,
    build_speaker_lookups,
)
from services.hansard_website import get_topic_id
from services.report import build_report
from services.sitting import build_sitting
from services.speech import build_report_speeches
from settings import settings
from utils.data_files import (
    get_constituency_names,
    get_report_id_to_listed_turns,
    get_unlabelled_speech_ranges,
)
from utils.sitting_dates import parse_sitting_date

_FIXTURE_DIRECTORY = Path(__file__).parent / "fixtures" / "refresh"
_HTTP_OK = 200
_HTTP_BAD_REQUEST = 400
_SPRS_COPY_COUNT = 2
_CURRENT_COPY_REPORT_ID = "written-statement-2628"
_CURRENT_COPY_REPORT_TEXT = "<p>A minister's correction.</p>"
_SITTING_DETAIL_COLUMNS = ("sections", "annexures", "vernaculars", "a2b")


def load_fixture(name: str) -> dict:
    return json.loads((_FIXTURE_DIRECTORY / name).read_text(encoding="utf-8"))


def load_speaker_rows() -> list[dict]:
    return json.loads(
        (_FIXTURE_DIRECTORY / "speakers.json").read_text(encoding="utf-8")
    )


def seed_stored_sitting(
    session: Session, speaker_names_to_drop: frozenset[str] = frozenset()
) -> None:
    stored_sitting = load_fixture("stored_sitting.json")
    speakers = [
        Speaker(**speaker_row)
        for speaker_row in load_speaker_rows()
        if speaker_row["name"] not in speaker_names_to_drop
    ]
    hansard_website_responses = [
        HansardWebsiteResponse.model_validate(website_response)
        for website_response in stored_sitting["website_responses"]
    ]
    reports = [
        build_report(hansard_website_response)
        for hansard_website_response in hansard_website_responses
    ]
    hansard_sitting_date_response = HansardSittingDateResponse.model_validate(
        stored_sitting["sitting_date_response"]
    )
    sitting = build_sitting(hansard_sitting_date_response)
    for column in _SITTING_DETAIL_COLUMNS:
        setattr(sitting, column, stored_sitting["sitting_details"][column])
    session.add_all(
        [
            *speakers,
            *hansard_website_responses,
            *reports,
            hansard_sitting_date_response,
            sitting,
        ]
    )
    session.flush()

    report_id_to_unlabelled_range = {
        speech_range.report_id: speech_range
        for speech_range in get_unlabelled_speech_ranges()
    }
    report_id_to_listed_turns = get_report_id_to_listed_turns()
    for report in reports:
        session.add_all(
            build_report_speeches(
                report, report_id_to_unlabelled_range, report_id_to_listed_turns
            ).speeches
        )
    constituency_lookups = build_constituency_lookups(get_constituency_names())
    session.add_all(
        build_sitting_attendances(
            sitting, build_speaker_lookups(speakers, []), constituency_lookups
        )
    )
    session.commit()


def _build_search_result_body(website_response: dict) -> dict:
    return {
        "volumeNo": website_response["volume_number"],
        "parlNo": website_response["parliament_number"],
        "sittingNo": website_response["sitting_number"],
        "sittingDate": website_response["sitting_date"],
        "sno": website_response["speech_number"],
        "title": website_response["title"],
        "subtitle": website_response["subtitle"],
        "reportId": website_response["report_id"],
        "reportType": website_response["report_type"],
        "htmlFileName": website_response["html_file_name"],
        "reportVersion": website_response["report_version"],
        "columnStart": "",
        "columnEnd": "",
    }


def _build_topic_body(content: str, report_version: str) -> dict:
    if report_version == ReportVersion.SPRS3:
        return {"resultHTML": {"content": content}}
    return {"htmlContent": content}


def _build_sitting_body(sitting_date_response: dict, sitting_details: dict) -> dict:
    return {
        "metadata": {
            "parlimentNO": sitting_date_response["parlement_no"],
            "sessionNO": sitting_date_response["session_no"],
            "volumeNO": sitting_date_response["volume_no"],
            "sittingNO": sitting_date_response["sitting_no"],
            "dateToDisplay": sitting_date_response["date_to_display"],
        },
        "attendanceList": json.loads(sitting_date_response["attendance_list"]),
        "takesSectionVOList": json.loads(sitting_details["sections"]),
    }


def build_live_index_row(
    sitting_date: date,
    number: int,
    file_id: str,
    filename: str,
    parliament_title: str = "14th Parliament",
) -> dict:
    return {
        "description": f"Votes and Proceedings No. {number}",
        "date": f"{sitting_date.isoformat()}T12:00:00",
        "report": {
            "id": file_id,
            "filename_download": filename,
            "type": "application/pdf",
        },
        "parliaments": {"title": parliament_title},
    }


def build_live_index_page(index_rows: list[dict]) -> str:
    index_rows_text = json.dumps(
        {
            "initialMPs": {
                "meta": {"filter_count": len(index_rows)},
                "data": index_rows,
            }
        },
        separators=(",", ":"),
    )
    return f"<html><body><script>self.__next_f.push([1,{json.dumps(index_rows_text)}])</script></body></html>"


def _get_date(sitting_date: str) -> date:
    return parse_sitting_date(sitting_date).date()


class FakeParliament:
    def __init__(self):
        stored_sitting = load_fixture("stored_sitting.json")
        new_sitting = load_fixture("new_sitting.json")
        stored_website_responses = stored_sitting["website_responses"]
        self.stored_search_results: list[dict] = [
            _build_search_result_body(website_response)
            for website_response in stored_website_responses
        ]
        self.new_search_results: list[dict] = copy.deepcopy(
            new_sitting["search_results"]
        )
        self.report_id_to_topic: dict[str, dict] = {
            website_response["report_id"]: _build_topic_body(
                website_response["content"], website_response["report_version"]
            )
            for website_response in stored_website_responses
        }
        self.report_id_to_topic.update(copy.deepcopy(new_sitting["topics"]))
        self.stored_sitting_date = _get_date(
            stored_sitting["sitting_date_response"]["sitting_date"]
        )
        self.stored_sitting: dict = _build_sitting_body(
            stored_sitting["sitting_date_response"], stored_sitting["sitting_details"]
        )
        self.new_sitting_date = _get_date(self.new_search_results[0]["sittingDate"])
        self.new_sitting: dict = copy.deepcopy(new_sitting["sitting"])
        self.search_calls: list[tuple[date, date]] = []
        self.first_page_search_calls: list[tuple[date, date]] = []
        self.report_count_calls: list[tuple[date, date]] = []
        self.listed_report_counts: list[int] = []
        self.report_count_status_code = _HTTP_OK
        self.sitting_calls: list[str] = []
        self.sitting_date_to_max_retries: dict[str, int] = {}
        self.topic_calls: list[str] = []
        self.outdated_topic_calls: list[str] = []
        self.copy_check_calls: list[requests.Session] = []
        self.requests_sessions: list[requests.Session] = []
        self.topic_id_to_status_code: dict[str, int] = {}
        self.on_search: Optional[Callable[[], None]] = None
        self.minutes_index_page = build_live_index_page([])
        self.minutes_index_error: Optional[Exception] = None
        self.minutes_index_status = _HTTP_OK
        self.file_url_to_response: dict[str, MinutesResponse] = {}
        self.minutes_file_calls: list[str] = []
        self.minutes_max_retries: list[int] = []

    def get_all_hansard_search_results(
        self, from_date: date, to_date: date
    ) -> list[HansardSearchResult]:
        self.search_calls.append((from_date, to_date))
        if self.on_search is not None:
            self.on_search()
        return self._get_search_results(from_date, to_date)

    def get_first_page_hansard_search_results(
        self, from_date: date, to_date: date
    ) -> list[HansardSearchResult]:
        self.first_page_search_calls.append((from_date, to_date))
        return self._get_search_results(from_date, to_date)[: settings.search_page_size]

    def _get_search_results(
        self, from_date: date, to_date: date
    ) -> list[HansardSearchResult]:
        return [
            HansardSearchResult.model_validate(search_result)
            for search_result in [*self.stored_search_results, *self.new_search_results]
            if from_date <= _get_date(search_result["sittingDate"])
            and _get_date(search_result["sittingDate"]) <= to_date
        ]

    def get_hansard_search_status_response(
        self, from_date: date, to_date: date
    ) -> HansardSearchStatusResponse:
        self.report_count_calls.append((from_date, to_date))
        if self.report_count_status_code != _HTTP_OK:
            return HansardSearchStatusResponse(
                status_code=self.report_count_status_code,
                waf_action="challenge",
                cache_status=None,
                hansard_search_results=None,
            )
        listed_report_count = (
            self.listed_report_counts.pop(0) if self.listed_report_counts else 0
        )
        return HansardSearchStatusResponse(
            status_code=_HTTP_OK,
            waf_action=None,
            cache_status=None,
            hansard_search_results=[
                HansardSearchResult.model_validate(
                    {
                        **self.stored_search_results[0],
                        "maxResult": str(listed_report_count),
                    }
                )
            ],
        )

    def get_hansard_report_response(
        self, sitting_date: str, max_retries: int = MAX_RETRIES
    ) -> Union[HansardReportOldResponse, HansardReportNewResponse]:
        self.sitting_calls.append(sitting_date)
        self.sitting_date_to_max_retries[sitting_date] = max_retries
        if _get_date(sitting_date) == self.new_sitting_date:
            return HansardReportNewResponse.model_validate(self.new_sitting)
        if _get_date(sitting_date) == self.stored_sitting_date:
            return HansardReportNewResponse.model_validate(self.stored_sitting)
        raise HansardGatewayError("no sitting")

    async def get_hansard_topic_response_async(
        self, topic_id: str, client: httpx.AsyncClient
    ) -> HansardTopicResponse:
        self.topic_calls.append(topic_id)
        for search_result in [*self.stored_search_results, *self.new_search_results]:
            report_id = search_result["reportId"]
            if (
                get_topic_id(
                    report_id,
                    search_result["htmlFileName"],
                    search_result["reportVersion"],
                )
                == topic_id
            ):
                return HansardTopicResponse(**self.report_id_to_topic[report_id])
        raise HansardGatewayError(f"no topic {topic_id}")

    # NOTE: sessions land on the two copies of SPRS in turn, the current one first
    def _is_outdated_copy_session(self, requests_session: requests.Session) -> bool:
        if requests_session not in self.requests_sessions:
            self.requests_sessions.append(requests_session)
        return self.requests_sessions.index(requests_session) % _SPRS_COPY_COUNT == 1

    def _get_copy_check_response(
        self, requests_session: requests.Session
    ) -> HansardTopicStatusResponse:
        self.copy_check_calls.append(requests_session)
        if self._is_outdated_copy_session(requests_session):
            return HansardTopicStatusResponse(
                status_code=_HTTP_BAD_REQUEST,
                waf_action=None,
                cache_status=None,
                hansard_topic_response=None,
            )
        return HansardTopicStatusResponse(
            status_code=_HTTP_OK,
            waf_action=None,
            cache_status=None,
            hansard_topic_response=HansardTopicResponse(
                resultHTML=HansardTopicResultHtml(content=_CURRENT_COPY_REPORT_TEXT)
            ),
        )

    def get_hansard_topic_status_response(
        self, topic_id: str, requests_session: requests.Session
    ) -> HansardTopicStatusResponse:
        if topic_id == _CURRENT_COPY_REPORT_ID:
            return self._get_copy_check_response(requests_session)
        if self._is_outdated_copy_session(requests_session):
            self.outdated_topic_calls.append(topic_id)
        else:
            self.topic_calls.append(topic_id)
        for search_result in [*self.stored_search_results, *self.new_search_results]:
            report_id = search_result["reportId"]
            if (
                get_topic_id(
                    report_id,
                    search_result["htmlFileName"],
                    search_result["reportVersion"],
                )
                != topic_id
            ):
                continue
            status_code = self.topic_id_to_status_code.get(topic_id, _HTTP_OK)
            if status_code != _HTTP_OK:
                return HansardTopicStatusResponse(
                    status_code=status_code,
                    waf_action=None,
                    cache_status=None,
                    hansard_topic_response=None,
                )
            return HansardTopicStatusResponse(
                status_code=status_code,
                waf_action=None,
                cache_status=None,
                hansard_topic_response=HansardTopicResponse(
                    **self.report_id_to_topic[report_id]
                ),
            )
        raise HansardGatewayError(f"no topic {topic_id}")

    def get_minutes_index_response(
        self, max_retries: int = MAX_RETRIES
    ) -> MinutesResponse:
        self.minutes_max_retries.append(max_retries)
        if self.minutes_index_error is not None:
            raise self.minutes_index_error
        return MinutesResponse(
            url=settings.minutes_index_url,
            status_code=self.minutes_index_status,
            content=self.minutes_index_page.encode("utf-8"),
            waf_action=None,
            cache_status=None,
        )

    def get_minutes_file_response(
        self, file_url: str, max_retries: int = MAX_RETRIES
    ) -> MinutesResponse:
        self.minutes_file_calls.append(file_url)
        self.minutes_max_retries.append(max_retries)
        try:
            return self.file_url_to_response[file_url]
        except KeyError as error:
            raise HansardGatewayError(f"no minutes file {file_url}") from error
