import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Optional

import pytest
import requests
from sqlmodel import Session

import populate.report_rechecks as report_rechecks
from crud.hansard_website_response import TopicRow
from crud.report_recheck import ReportCheckedAtRow
from database.hansard_website_response import HansardWebsiteResponse
from database.recheck_run import RecheckRun
from database.report_recheck import ReportRecheck
from enums import RefreshRunStatus, ReportRecheckOutcome, ReportType, ReportVersion
from exceptions import HansardRecheckHaltError
from gateway.http import CRAWL_PACER
from services.refresh import SINGAPORE_TIMEZONE, get_content_hash
from settings import settings

_NOW = datetime(2027, 1, 3, 2, 30, tzinfo=SINGAPORE_TIMEZONE)
_COPY_COOKIE = "AWSALBTG"
_LATE_CORRECTION_ID = "written-statement-2628"
_REPORT_ID = "budget-2620#"
_SITTING_DATE = "7-3-2025"
_CURRENT_TEXT = "<p>A speech with its links.</p>"
_OUTDATED_TEXT = "<p>A speech with broken links.</p>"
_SECOND_CURRENT_TEXT = "<p>A speech Parliament has proofread.</p>"
_HTTP_OK = 200
_HTTP_ACCEPTED = 202
_HTTP_BAD_REQUEST = 400
_COPY_TRIES = 8
_READS_PER_COPY_CHECK = 50
_UNSERVED_BODY = {
    "errorCode": 0,
    "description": "Unable to process request please try again",
}


class _Copy(StrEnum):
    CURRENT = "CURRENT"
    OUTDATED = "OUTDATED"


def _get_topic_id(report_id: str) -> str:
    return report_id.rstrip("#")


def _build_response(
    status_code: int, body: dict, headers: dict[str, str]
) -> requests.Response:
    response = requests.Response()
    response.status_code = status_code
    response._content = json.dumps(body).encode()
    response.headers.update(headers)
    return response


@dataclass
class _TwoCopySprs:
    landing_copies: list[_Copy]
    topic_id_to_current_text: dict[str, str] = field(default_factory=dict)
    topic_id_to_outdated_text: dict[str, str] = field(default_factory=dict)
    request_number_to_moved_copy: dict[int, _Copy] = field(default_factory=dict)
    is_challenging: bool = False
    requests_seen: list[tuple[_Copy, str]] = field(default_factory=list)
    landing_count: int = 0

    def _get_copy(self, requests_session: requests.Session) -> _Copy:
        moved_copy = self.request_number_to_moved_copy.get(len(self.requests_seen) + 1)
        if moved_copy is not None:
            requests_session.cookies.set(_COPY_COOKIE, moved_copy)
            return moved_copy
        cookie = requests_session.cookies.get(_COPY_COOKIE)
        if cookie is not None:
            return _Copy(cookie)
        landing_copy = self.landing_copies[
            self.landing_count % len(self.landing_copies)
        ]
        self.landing_count += 1
        requests_session.cookies.set(_COPY_COOKIE, landing_copy)
        return landing_copy

    def answer(self, requests_session: requests.Session, topic_id: str) -> object:
        sprs_copy = self._get_copy(requests_session)
        self.requests_seen.append((sprs_copy, topic_id))
        if self.is_challenging:
            return _build_response(
                _HTTP_ACCEPTED, {}, {"x-amzn-waf-action": "challenge"}
            )
        topic_id_to_text = {
            _Copy.CURRENT: {
                _LATE_CORRECTION_ID: "<p>A minister's correction.</p>",
                **self.topic_id_to_current_text,
            },
            _Copy.OUTDATED: self.topic_id_to_outdated_text,
        }[sprs_copy]
        text = topic_id_to_text.get(topic_id)
        if text is None:
            return _build_response(_HTTP_BAD_REQUEST, _UNSERVED_BODY, {})
        return _build_response(_HTTP_OK, {"resultHTML": {"content": text}}, {})


@dataclass
class _StoredRecord:
    report_id_to_text: dict[str, str] = field(default_factory=dict)
    report_rechecks: list[ReportRecheck] = field(default_factory=list)
    recheck_runs: list[RecheckRun] = field(default_factory=list)


class _FakeCRUDHansardWebsiteResponse:
    def __init__(self, stored_record: _StoredRecord):
        self.stored_record = stored_record

    def get_topic_rows_by_content_not_empty(self) -> list[TopicRow]:
        return [
            TopicRow(report_id, None, ReportVersion.SPRS3, _SITTING_DATE)
            for report_id in self.stored_record.report_id_to_text
        ]

    def get_by_report_ids(self, report_ids: set[str]) -> list[HansardWebsiteResponse]:
        return [
            HansardWebsiteResponse(
                volumeNo="95",
                parlNo="14",
                sittingNo="1",
                sittingDate=_SITTING_DATE,
                sno="1",
                title="A report",
                reportId=report_id,
                reportType=ReportType.BUDGET,
                htmlFileName=None,
                reportVersion=ReportVersion.SPRS3,
                content=self.stored_record.report_id_to_text[report_id],
            )
            for report_id in report_ids
        ]


class _FakeCRUDReportRecheck:
    def __init__(self, stored_record: _StoredRecord):
        self.stored_record = stored_record

    def create_many(self, report_rechecks_to_store: list[ReportRecheck]) -> None:
        self.stored_record.report_rechecks.extend(report_rechecks_to_store)

    def get_latest_by_report_id(self, report_id: str) -> Optional[ReportRecheck]:
        return next(
            (
                report_recheck
                for report_recheck in reversed(self.stored_record.report_rechecks)
                if report_recheck.report_id == report_id
            ),
            None,
        )

    def get_max_checked_at_rows(self) -> list[ReportCheckedAtRow]:
        return [
            ReportCheckedAtRow(report_recheck.report_id, report_recheck.checked_at)
            for report_recheck in self.stored_record.report_rechecks
        ]


class _FakeCRUDRecheckRun:
    def __init__(self, stored_record: _StoredRecord):
        self.stored_record = stored_record

    def create(self, recheck_run: RecheckRun) -> None:
        recheck_run.id = len(self.stored_record.recheck_runs) + 1
        self.stored_record.recheck_runs.append(recheck_run)

    def update(self, recheck_run: RecheckRun) -> None:
        pass

    def get_by_id_for_update(self, recheck_run_id: int) -> Optional[RecheckRun]:
        return self.stored_record.recheck_runs[recheck_run_id - 1]

    def get_by_status_and_started_at_before(
        self, status: RefreshRunStatus, started_before: datetime
    ) -> list[RecheckRun]:
        return []

    def get_by_status_and_started_at_from(
        self, status: RefreshRunStatus, started_from: datetime
    ) -> list[RecheckRun]:
        return []


class _FakeCRUDReport:
    def get_max_parliament_number(self) -> Optional[int]:
        return None


@pytest.fixture
def stored_record(monkeypatch: pytest.MonkeyPatch) -> _StoredRecord:
    stored_record = _StoredRecord()
    monkeypatch.setattr(
        report_rechecks,
        "CRUDHansardWebsiteResponse",
        lambda session: _FakeCRUDHansardWebsiteResponse(stored_record),
    )
    monkeypatch.setattr(
        report_rechecks,
        "CRUDReportRecheck",
        lambda session: _FakeCRUDReportRecheck(stored_record),
    )
    monkeypatch.setattr(
        report_rechecks,
        "CRUDRecheckRun",
        lambda session: _FakeCRUDRecheckRun(stored_record),
    )
    monkeypatch.setattr(
        report_rechecks, "CRUDReport", lambda session: _FakeCRUDReport()
    )
    monkeypatch.setattr(report_rechecks, "_get_utc_now", lambda: _NOW)
    return stored_record


@pytest.fixture
def alerts(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    alerts: list[str] = []
    monkeypatch.setattr(
        report_rechecks,
        "send_telegram_message",
        lambda bot_token, chat_id, text: alerts.append(text),
    )
    monkeypatch.setattr(settings, "telegram_bot_token", "test-bot-token")
    monkeypatch.setattr(settings, "telegram_chat_id", "test-chat-id")
    monkeypatch.setattr(settings, "healthchecks_recheck_ping_url", None)
    return alerts


_OpenSprs = Callable[[list[_Copy]], _TwoCopySprs]


@pytest.fixture
def open_sprs(monkeypatch: pytest.MonkeyPatch) -> _OpenSprs:
    monkeypatch.setattr(CRAWL_PACER, "clock", lambda: 0.0)
    monkeypatch.setattr(CRAWL_PACER, "sleep", lambda seconds: None)
    monkeypatch.setattr(CRAWL_PACER, "last_request_ended_at", None)

    def open_two_copy_sprs(landing_copies: list[_Copy]) -> _TwoCopySprs:
        two_copy_sprs = _TwoCopySprs(landing_copies)
        monkeypatch.setattr(
            requests.Session,
            "request",
            lambda requests_session, method, url, **kwargs: two_copy_sprs.answer(
                requests_session, kwargs["json"]["id"]
            ),
        )
        return two_copy_sprs

    return open_two_copy_sprs


def _add_report(
    stored_record: _StoredRecord,
    two_copy_sprs: _TwoCopySprs,
    report_id: str,
    stored_text: str,
    current_text: str,
    outdated_text: Optional[str],
) -> None:
    stored_record.report_id_to_text[report_id] = stored_text
    topic_id = _get_topic_id(report_id)
    two_copy_sprs.topic_id_to_current_text[topic_id] = current_text
    if outdated_text is not None:
        two_copy_sprs.topic_id_to_outdated_text[topic_id] = outdated_text


@pytest.mark.parametrize(
    "landing_copies",
    [[_Copy.OUTDATED, _Copy.CURRENT], [_Copy.CURRENT, _Copy.OUTDATED]],
)
def test_the_outdated_text_of_a_report_stored_right_is_never_a_change(
    landing_copies: list[_Copy],
    stored_record: _StoredRecord,
    alerts: list[str],
    open_sprs: _OpenSprs,
) -> None:
    two_copy_sprs = open_sprs(landing_copies)
    _add_report(
        stored_record,
        two_copy_sprs,
        _REPORT_ID,
        _CURRENT_TEXT,
        _CURRENT_TEXT,
        _OUTDATED_TEXT,
    )

    status = report_rechecks.populate_report_rechecks(Session(), _NOW)

    assert [
        (report_recheck.outcome, report_recheck.fetched_content)
        for report_recheck in stored_record.report_rechecks
    ] == [(ReportRecheckOutcome.SAME, None)]
    assert status == RefreshRunStatus.SUCCEEDED
    assert alerts == []


@pytest.mark.parametrize(
    "landing_copies",
    [[_Copy.OUTDATED, _Copy.CURRENT], [_Copy.CURRENT, _Copy.OUTDATED]],
)
def test_a_report_stored_from_the_outdated_copy_changes_to_the_current_text(
    landing_copies: list[_Copy],
    stored_record: _StoredRecord,
    alerts: list[str],
    open_sprs: _OpenSprs,
) -> None:
    two_copy_sprs = open_sprs(landing_copies)
    _add_report(
        stored_record,
        two_copy_sprs,
        _REPORT_ID,
        _OUTDATED_TEXT,
        _CURRENT_TEXT,
        _OUTDATED_TEXT,
    )

    status = report_rechecks.populate_report_rechecks(Session(), _NOW)

    assert [
        (report_recheck.outcome, report_recheck.fetched_content)
        for report_recheck in stored_record.report_rechecks
    ] == [(ReportRecheckOutcome.CHANGED, _CURRENT_TEXT)]
    assert stored_record.report_rechecks[0].outdated_copy_content == _OUTDATED_TEXT
    assert status == RefreshRunStatus.SUCCEEDED
    assert len(alerts) == 1


def test_the_dry_run_reads_the_current_copy(
    stored_record: _StoredRecord, open_sprs: _OpenSprs
) -> None:
    two_copy_sprs = open_sprs([_Copy.OUTDATED, _Copy.CURRENT])
    _add_report(
        stored_record,
        two_copy_sprs,
        _REPORT_ID,
        _CURRENT_TEXT,
        _CURRENT_TEXT,
        _OUTDATED_TEXT,
    )

    recheck_previews = report_rechecks.get_recheck_previews(Session(), _NOW)

    assert [recheck_preview.outcome for recheck_preview in recheck_previews] == [
        ReportRecheckOutcome.SAME
    ]


def test_an_edit_on_both_copies_keeps_the_text_of_each(
    stored_record: _StoredRecord, alerts: list[str], open_sprs: _OpenSprs
) -> None:
    two_copy_sprs = open_sprs([_Copy.CURRENT, _Copy.OUTDATED])
    _add_report(
        stored_record,
        two_copy_sprs,
        _REPORT_ID,
        _CURRENT_TEXT,
        _SECOND_CURRENT_TEXT,
        _SECOND_CURRENT_TEXT,
    )

    report_rechecks.populate_report_rechecks(Session(), _NOW)

    report_recheck = stored_record.report_rechecks[0]
    assert report_recheck.fetched_content == _SECOND_CURRENT_TEXT
    assert report_recheck.outdated_copy_content == _SECOND_CURRENT_TEXT


def test_a_changed_report_the_outdated_copy_lacks_keeps_an_empty_text_for_it(
    stored_record: _StoredRecord, alerts: list[str], open_sprs: _OpenSprs
) -> None:
    two_copy_sprs = open_sprs([_Copy.CURRENT, _Copy.OUTDATED])
    _add_report(
        stored_record,
        two_copy_sprs,
        _REPORT_ID,
        _CURRENT_TEXT,
        _SECOND_CURRENT_TEXT,
        None,
    )

    report_rechecks.populate_report_rechecks(Session(), _NOW)

    assert stored_record.report_rechecks[0].outdated_copy_content == ""


def test_a_run_that_never_lands_on_the_current_copy_halts_with_one_alert(
    stored_record: _StoredRecord, alerts: list[str], open_sprs: _OpenSprs
) -> None:
    two_copy_sprs = open_sprs([_Copy.OUTDATED])
    _add_report(
        stored_record,
        two_copy_sprs,
        _REPORT_ID,
        _CURRENT_TEXT,
        _CURRENT_TEXT,
        _OUTDATED_TEXT,
    )

    status = report_rechecks.populate_report_rechecks(Session(), _NOW)

    assert status == RefreshRunStatus.HALTED
    assert stored_record.report_rechecks == []
    assert (
        two_copy_sprs.requests_seen
        == [(_Copy.OUTDATED, _LATE_CORRECTION_ID)] * _COPY_TRIES
    )
    assert len(alerts) == 1
    assert "current copy" in alerts[0]


def test_a_dry_run_that_never_lands_on_the_current_copy_stops(
    stored_record: _StoredRecord, open_sprs: _OpenSprs
) -> None:
    open_sprs([_Copy.OUTDATED])

    with pytest.raises(HansardRecheckHaltError, match="current copy"):
        report_rechecks.get_recheck_previews(Session(), _NOW)


def test_a_run_with_no_outdated_copy_carries_on_and_leaves_its_text_unset(
    stored_record: _StoredRecord, alerts: list[str], open_sprs: _OpenSprs
) -> None:
    two_copy_sprs = open_sprs([_Copy.CURRENT])
    _add_report(
        stored_record,
        two_copy_sprs,
        _REPORT_ID,
        _CURRENT_TEXT,
        _SECOND_CURRENT_TEXT,
        None,
    )

    status = report_rechecks.populate_report_rechecks(Session(), _NOW)

    assert status == RefreshRunStatus.SUCCEEDED
    report_recheck = stored_record.report_rechecks[0]
    assert report_recheck.outcome == ReportRecheckOutcome.CHANGED
    assert report_recheck.fetched_content == _SECOND_CURRENT_TEXT
    assert report_recheck.outdated_copy_content is None


def test_a_bot_filter_answer_to_the_copy_check_halts_at_once(
    stored_record: _StoredRecord, alerts: list[str], open_sprs: _OpenSprs
) -> None:
    two_copy_sprs = open_sprs([_Copy.CURRENT])
    two_copy_sprs.is_challenging = True

    status = report_rechecks.populate_report_rechecks(Session(), _NOW)

    assert status == RefreshRunStatus.HALTED
    assert len(two_copy_sprs.requests_seen) == 1
    assert "challenge" in alerts[0]


def test_a_run_inside_the_quiet_window_opens_no_session(
    monkeypatch: pytest.MonkeyPatch,
    stored_record: _StoredRecord,
    alerts: list[str],
    open_sprs: _OpenSprs,
) -> None:
    two_copy_sprs = open_sprs([_Copy.CURRENT, _Copy.OUTDATED])
    quiet_time = _NOW.replace(hour=4, minute=0)
    monkeypatch.setattr(report_rechecks, "_get_utc_now", lambda: quiet_time)

    status = report_rechecks.populate_report_rechecks(Session(), quiet_time)

    assert status == RefreshRunStatus.SUCCEEDED
    assert two_copy_sprs.requests_seen == []


def test_a_change_read_after_the_session_moved_is_read_again_on_the_current_copy(
    stored_record: _StoredRecord, alerts: list[str], open_sprs: _OpenSprs
) -> None:
    two_copy_sprs = open_sprs([_Copy.CURRENT, _Copy.OUTDATED])
    _add_report(
        stored_record,
        two_copy_sprs,
        _REPORT_ID,
        _CURRENT_TEXT,
        _CURRENT_TEXT,
        _OUTDATED_TEXT,
    )
    two_copy_sprs.request_number_to_moved_copy[3] = _Copy.OUTDATED

    status = report_rechecks.populate_report_rechecks(Session(), _NOW)

    assert status == RefreshRunStatus.SUCCEEDED
    assert two_copy_sprs.requests_seen[2] == (
        _Copy.OUTDATED,
        _get_topic_id(_REPORT_ID),
    )
    assert [
        report_recheck.outcome for report_recheck in stored_record.report_rechecks
    ] == [ReportRecheckOutcome.SAME]
    assert alerts == []


@pytest.mark.parametrize(
    "current_text", [_CURRENT_TEXT, _OUTDATED_TEXT], ids=["changed", "same"]
)
def test_a_same_after_a_change_is_stored_only_from_the_current_copy(
    current_text: str,
    stored_record: _StoredRecord,
    alerts: list[str],
    open_sprs: _OpenSprs,
) -> None:
    two_copy_sprs = open_sprs([_Copy.CURRENT, _Copy.OUTDATED])
    _add_report(
        stored_record,
        two_copy_sprs,
        _REPORT_ID,
        _OUTDATED_TEXT,
        current_text,
        _OUTDATED_TEXT,
    )
    stored_record.report_rechecks.append(
        ReportRecheck(
            report_id=_REPORT_ID,
            fetched_content_hash=get_content_hash(_CURRENT_TEXT),
            fetched_content=_CURRENT_TEXT,
            checked_at=_NOW,
            outcome=ReportRecheckOutcome.CHANGED,
            recheck_run_id=1,
        )
    )
    two_copy_sprs.request_number_to_moved_copy[3] = _Copy.OUTDATED

    status = report_rechecks.populate_report_rechecks(Session(), _NOW)

    topic_id = _get_topic_id(_REPORT_ID)
    assert status == RefreshRunStatus.SUCCEEDED
    assert [
        report_recheck.outcome for report_recheck in stored_record.report_rechecks[1:]
    ] == [
        ReportRecheckOutcome.CHANGED
        if current_text == _CURRENT_TEXT
        else ReportRecheckOutcome.SAME
    ]
    assert two_copy_sprs.requests_seen[2:4] == [
        (_Copy.OUTDATED, topic_id),
        (_Copy.OUTDATED, _LATE_CORRECTION_ID),
    ]
    assert (_Copy.CURRENT, topic_id) in two_copy_sprs.requests_seen
    assert alerts == []


def test_an_outdated_session_that_moved_records_no_outdated_text(
    stored_record: _StoredRecord, alerts: list[str], open_sprs: _OpenSprs
) -> None:
    two_copy_sprs = open_sprs([_Copy.CURRENT, _Copy.OUTDATED])
    _add_report(
        stored_record,
        two_copy_sprs,
        _REPORT_ID,
        _OUTDATED_TEXT,
        _CURRENT_TEXT,
        _OUTDATED_TEXT,
    )
    two_copy_sprs.request_number_to_moved_copy[5] = _Copy.CURRENT

    report_rechecks.populate_report_rechecks(Session(), _NOW)

    report_recheck = stored_record.report_rechecks[0]
    assert report_recheck.fetched_content == _CURRENT_TEXT
    assert report_recheck.outdated_copy_content is None


def test_the_current_copy_is_checked_again_every_50_reports(
    stored_record: _StoredRecord, alerts: list[str], open_sprs: _OpenSprs
) -> None:
    two_copy_sprs = open_sprs([_Copy.CURRENT, _Copy.OUTDATED])
    for i in range(_READS_PER_COPY_CHECK + 1):
        _add_report(
            stored_record,
            two_copy_sprs,
            f"budget-{i}#",
            _CURRENT_TEXT,
            _CURRENT_TEXT,
            _CURRENT_TEXT,
        )

    report_rechecks.populate_report_rechecks(Session(), _NOW)

    assert [
        i
        for i, (_, topic_id) in enumerate(two_copy_sprs.requests_seen)
        if topic_id == _LATE_CORRECTION_ID
    ] == [0, 1, _READS_PER_COPY_CHECK + 2]
    assert len(stored_record.report_rechecks) == _READS_PER_COPY_CHECK + 1
