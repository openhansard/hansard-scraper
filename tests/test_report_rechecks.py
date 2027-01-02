from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

import pytest
import requests
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import Session, col, select

import populate.report_rechecks as report_rechecks
from crud.recheck_run import CRUDRecheckRun
from crud.report_recheck import CRUDReportRecheck
from database.hansard_website_response import HansardWebsiteResponse
from database.recheck_run import RecheckRun
from database.report import Report
from database.report_recheck import ReportRecheck
from enums import RefreshRunStatus, ReportRecheckOutcome, ReportType, ReportVersion
from exceptions import (
    HansardForbiddenError,
    HansardGatewayError,
    HansardRecheckRunError,
)
from schemas.hansard_search_status_response import HansardSearchStatusResponse
from schemas.hansard_topic_status_response import HansardTopicStatusResponse
from services.hansard_website import get_topic_id
from services.refresh import SINGAPORE_TIMEZONE, get_content_hash
from services.report import build_report
from settings import settings
from tests.refresh_fixtures import FakeParliament, seed_stored_sitting
from utils.sitting_dates import parse_sitting_date

_BOT_TOKEN = "test-bot-token"
_CHAT_ID = "test-chat-id"
_PING_URL = "https://hc-ping.example/recheck"
_DAYS_AFTER_STORED_SITTING = 2
_SINGAPORE_RUN_HOUR = 2
_SINGAPORE_RUN_MINUTE = 30
_SINGAPORE_QUIET_HOUR = 3
_SINGAPORE_QUIET_MINUTE = 45
_CLOCK_STEP_SECONDS = 5.1
_SLOW_CLOCK_STEP_SECONDS = 400
_HTTP_ACCEPTED = 202
_WAF_CHALLENGE = "challenge"
_CORRECTION = "<p>Corrected.</p>"
_SECOND_CORRECTION = "<p>Corrected again.</p>"
_OLDER_SITTING_DATE = date(2020, 3, 2)
_OLDER_SYSTEM_SITTING_DATE = date(2011, 5, 5)
_OLDER_CONTENT = "<p>An older report.</p>"
_FIRST_ROW_CONTENT = "<p>The first stored copy.</p>"
_FIRST_ROW_ID = 0
_STALE_RUN_HOURS = 13
_LIVE_RUN_HOURS = 1
_STALE_RUN_FAILURE_REASON = "Run ended without finishing"
_NO_TEXT_STREAK_LIMIT = 10
_CHANGED_REPORT_LIMIT = 5
_DRY_RUN_REPORTS_PER_SYSTEM = 10
_CHECKS_BEFORE_THE_STOP = 2
_RUN_COUNT = 2
_VERSION_COUNT = 2
_CHANGED_ALERT_TEXT = "changed on SPRS"
_NO_TEXT_ALERT_TEXT = "has no text on SPRS any more"
_HALT_ALERT_START = "Hansard recheck halted."
_FAILURE_ALERT_START = "Hansard recheck failed."
_RECENT_SITTING_DAYS_AGO = 40
_REVISED_CHECK_DAYS_AGO = 31
_REPORT_COUNT_READS = 3
_LISTED_ALERT_TEXT = "SPRS lists"
_HTTP_BAD_REQUEST = 400
_UNSERVED_REPORT_ATTEMPTS = 3
_UNSERVED_STREAK_LIMIT = 10
_COPY_CHECKS_AT_THE_START = 2
_REQUESTS_PER_CHANGED_REPORT = 3


@dataclass(frozen=True)
class _AlertRecorder:
    messages: list[str] = field(default_factory=list)
    pings: list[str] = field(default_factory=list)
    failure_pings: list[str] = field(default_factory=list)

    def send_telegram_message(self, bot_token: str, chat_id: str, text: str) -> None:
        self.messages.append(text)

    def send_healthchecks_ping(self, ping_url: str) -> None:
        self.pings.append(ping_url)

    def send_healthchecks_failure_ping(self, ping_url: str) -> None:
        self.failure_pings.append(ping_url)


class _FakeClock:
    def __init__(self, start: datetime, step: timedelta):
        self.current: datetime = start
        self.step: timedelta = step

    def get_utc_now(self) -> datetime:
        now = self.current
        self.current = self.current + self.step
        return now


def _get_singapore_time(
    fake_parliament: FakeParliament, hour: int, minute: int
) -> datetime:
    run_date = fake_parliament.stored_sitting_date + timedelta(
        days=_DAYS_AFTER_STORED_SITTING
    )
    return datetime(
        run_date.year,
        run_date.month,
        run_date.day,
        hour,
        minute,
        tzinfo=SINGAPORE_TIMEZONE,
    ).astimezone(timezone.utc)


def _get_now(fake_parliament: FakeParliament) -> datetime:
    return _get_singapore_time(
        fake_parliament, _SINGAPORE_RUN_HOUR, _SINGAPORE_RUN_MINUTE
    )


@pytest.fixture(autouse=True)
def fake_parliament(monkeypatch: pytest.MonkeyPatch) -> FakeParliament:
    fake_parliament = FakeParliament()
    monkeypatch.setattr(
        report_rechecks,
        "get_hansard_topic_status_response",
        fake_parliament.get_hansard_topic_status_response,
    )
    monkeypatch.setattr(
        report_rechecks,
        "get_hansard_search_status_response",
        fake_parliament.get_hansard_search_status_response,
    )
    return fake_parliament


@pytest.fixture(autouse=True)
def alerts(monkeypatch: pytest.MonkeyPatch) -> _AlertRecorder:
    alert_recorder = _AlertRecorder()
    monkeypatch.setattr(
        report_rechecks, "send_telegram_message", alert_recorder.send_telegram_message
    )
    monkeypatch.setattr(
        report_rechecks, "send_healthchecks_ping", alert_recorder.send_healthchecks_ping
    )
    monkeypatch.setattr(
        report_rechecks,
        "send_healthchecks_failure_ping",
        alert_recorder.send_healthchecks_failure_ping,
    )
    monkeypatch.setattr(settings, "telegram_bot_token", _BOT_TOKEN)
    monkeypatch.setattr(settings, "telegram_chat_id", _CHAT_ID)
    monkeypatch.setattr(settings, "healthchecks_recheck_ping_url", _PING_URL)
    return alert_recorder


@pytest.fixture(autouse=True)
def clock(
    monkeypatch: pytest.MonkeyPatch, fake_parliament: FakeParliament
) -> _FakeClock:
    fake_clock = _FakeClock(
        _get_now(fake_parliament), timedelta(seconds=_CLOCK_STEP_SECONDS)
    )
    monkeypatch.setattr("populate.report_rechecks._get_utc_now", fake_clock.get_utc_now)
    return fake_clock


def _get_window_report_ids(fake_parliament: FakeParliament) -> list[str]:
    return sorted(
        search_result["reportId"]
        for search_result in fake_parliament.stored_search_results
        if parse_sitting_date(search_result["sittingDate"]).date()
        == fake_parliament.stored_sitting_date
    )


def _get_topic_id(fake_parliament: FakeParliament, report_id: str) -> str:
    for search_result in fake_parliament.stored_search_results:
        if search_result["reportId"] == report_id:
            return get_topic_id(
                report_id,
                search_result["htmlFileName"],
                search_result["reportVersion"],
            )
    raise KeyError(report_id)


def _get_sitting_date_text(sitting_date: date) -> str:
    return f"{sitting_date.day}-{sitting_date.month}-{sitting_date.year}"


def _seed_older_report(
    session: Session,
    fake_parliament: FakeParliament,
    report_id: str,
    report_version: ReportVersion,
    sitting_date: date,
) -> None:
    html_file_name = (
        None if report_version == ReportVersion.SPRS3 else f"{report_id}.html"
    )
    sitting_date_text = _get_sitting_date_text(sitting_date)
    session.add(
        HansardWebsiteResponse(
            volumeNo="1",
            parlNo="11",
            sittingNo="1",
            sittingDate=sitting_date_text,
            sno="1",
            title="Older report",
            reportId=report_id,
            reportType=ReportType.MOTION,
            htmlFileName=html_file_name,
            content=_OLDER_CONTENT,
            reportVersion=report_version,
        )
    )
    session.commit()
    fake_parliament.stored_search_results.append(
        {
            "reportId": report_id,
            "htmlFileName": html_file_name,
            "reportVersion": report_version,
            "sittingDate": sitting_date_text,
        }
    )
    if report_version == ReportVersion.SPRS3:
        fake_parliament.report_id_to_topic[report_id] = {
            "resultHTML": {"content": _OLDER_CONTENT}
        }
        return
    fake_parliament.report_id_to_topic[report_id] = {"htmlContent": _OLDER_CONTENT}


def _seed_older_reports(
    session: Session,
    fake_parliament: FakeParliament,
    report_version: ReportVersion,
    count: int,
) -> list[str]:
    report_ids = []
    for i in range(count):
        report_id = f"older-{report_version}-{i}#"
        _seed_older_report(
            session,
            fake_parliament,
            report_id,
            report_version,
            _OLDER_SITTING_DATE - timedelta(days=i),
        )
        report_ids.append(report_id)
    return report_ids


def _get_stored_content(fake_parliament: FakeParliament, report_id: str) -> str:
    topic = fake_parliament.report_id_to_topic[report_id]
    if "resultHTML" in topic:
        return topic["resultHTML"]["content"]
    return topic["htmlContent"]


def _set_topic_content(
    fake_parliament: FakeParliament, report_id: str, content: str
) -> None:
    fake_parliament.report_id_to_topic[report_id] = {"resultHTML": {"content": content}}


def _set_topic_without_text(fake_parliament: FakeParliament, report_id: str) -> None:
    fake_parliament.report_id_to_topic[report_id] = {}


def _get_report_rechecks(scratch_engine: Engine) -> list[ReportRecheck]:
    with Session(scratch_engine) as session:
        return list(
            session.exec(select(ReportRecheck).order_by(col(ReportRecheck.id))).all()
        )


def _get_recheck_runs(scratch_engine: Engine) -> list[RecheckRun]:
    with Session(scratch_engine) as session:
        return list(session.exec(select(RecheckRun).order_by(col(RecheckRun.id))).all())


def _get_latest_recheck_run(scratch_engine: Engine) -> RecheckRun:
    return _get_recheck_runs(scratch_engine)[-1]


def _get_alert_count(alerts: _AlertRecorder, alert_text: str) -> int:
    return sum(alert_text in message for message in alerts.messages)


def _assert_counts_match_rows(
    recheck_run: RecheckRun, report_rechecks_of_run: list[ReportRecheck]
) -> None:
    assert recheck_run.reports_rechecked == len(report_rechecks_of_run)
    assert recheck_run.reports_changed == sum(
        report_recheck.outcome == ReportRecheckOutcome.CHANGED
        for report_recheck in report_rechecks_of_run
    )
    assert recheck_run.reports_without_text == sum(
        report_recheck.outcome == ReportRecheckOutcome.NO_TEXT
        for report_recheck in report_rechecks_of_run
    )


def test_a_clean_run_checks_window_reports_then_older_reports_newest_first(
    scratch_engine: Engine,
    scratch_session: Session,
    fake_parliament: FakeParliament,
    alerts: _AlertRecorder,
) -> None:
    seed_stored_sitting(scratch_session)
    _seed_older_report(
        scratch_session,
        fake_parliament,
        "older-system-1",
        ReportVersion.SPRS2,
        _OLDER_SYSTEM_SITTING_DATE,
    )
    _seed_older_report(
        scratch_session,
        fake_parliament,
        "older-newer-system-1#",
        ReportVersion.SPRS3,
        _OLDER_SITTING_DATE,
    )
    window_report_ids = _get_window_report_ids(fake_parliament)
    expected_report_ids = [
        *window_report_ids,
        "older-newer-system-1#",
        "older-system-1",
    ]

    status = report_rechecks.populate_report_rechecks(
        scratch_session, _get_now(fake_parliament)
    )

    assert status == RefreshRunStatus.SUCCEEDED
    assert fake_parliament.topic_calls == [
        _get_topic_id(fake_parliament, report_id) for report_id in expected_report_ids
    ]
    stored_report_rechecks = _get_report_rechecks(scratch_engine)
    assert [
        report_recheck.report_id for report_recheck in stored_report_rechecks
    ] == expected_report_ids
    assert all(
        report_recheck.outcome == ReportRecheckOutcome.SAME
        and report_recheck.fetched_content is None
        and report_recheck.fetched_content_hash is not None
        for report_recheck in stored_report_rechecks
    )
    recheck_run = _get_latest_recheck_run(scratch_engine)
    assert recheck_run.status == RefreshRunStatus.SUCCEEDED
    assert recheck_run.finished_at is not None
    assert recheck_run.window_reports_rechecked == len(window_report_ids)
    _assert_counts_match_rows(recheck_run, stored_report_rechecks)
    assert alerts.messages == []
    assert alerts.pings == [_PING_URL]
    assert alerts.failure_pings == []


def test_a_revised_recent_report_comes_back_after_the_window_without_a_new_alert(
    scratch_engine: Engine,
    scratch_session: Session,
    fake_parliament: FakeParliament,
    alerts: _AlertRecorder,
) -> None:
    seed_stored_sitting(scratch_session)
    now = _get_now(fake_parliament)
    _seed_older_report(
        scratch_session,
        fake_parliament,
        "older-newer-system-1#",
        ReportVersion.SPRS3,
        _OLDER_SITTING_DATE,
    )
    _seed_older_report(
        scratch_session,
        fake_parliament,
        "recent-revised#",
        ReportVersion.SPRS3,
        now.date() - timedelta(days=_RECENT_SITTING_DAYS_AGO),
    )
    revised_content = f"{_OLDER_CONTENT}{_CORRECTION}"
    _set_topic_content(fake_parliament, "recent-revised#", revised_content)
    revised_checked_at = now - timedelta(days=_REVISED_CHECK_DAYS_AGO)
    earlier_run = RecheckRun(
        started_at=revised_checked_at,
        finished_at=revised_checked_at,
        status=RefreshRunStatus.SUCCEEDED,
    )
    CRUDRecheckRun(scratch_session).create(earlier_run)
    assert earlier_run.id is not None
    scratch_session.add(
        ReportRecheck(
            report_id="recent-revised#",
            fetched_content_hash=get_content_hash(revised_content),
            fetched_content=revised_content,
            checked_at=revised_checked_at,
            outcome=ReportRecheckOutcome.CHANGED,
            recheck_run_id=earlier_run.id,
        )
    )
    scratch_session.commit()
    expected_report_ids = [
        *_get_window_report_ids(fake_parliament),
        "recent-revised#",
        "older-newer-system-1#",
    ]

    status = report_rechecks.populate_report_rechecks(scratch_session, now)

    assert status == RefreshRunStatus.SUCCEEDED
    assert fake_parliament.topic_calls == [
        _get_topic_id(fake_parliament, report_id) for report_id in expected_report_ids
    ]
    revised_report_rechecks = [
        report_recheck
        for report_recheck in _get_report_rechecks(scratch_engine)
        if report_recheck.report_id == "recent-revised#"
    ]
    assert [report_recheck.outcome for report_recheck in revised_report_rechecks] == [
        ReportRecheckOutcome.CHANGED,
        ReportRecheckOutcome.CHANGED,
    ]
    assert alerts.messages == []


def test_a_changed_window_report_is_stored_in_its_check_and_alerts(
    scratch_engine: Engine,
    scratch_session: Session,
    fake_parliament: FakeParliament,
    alerts: _AlertRecorder,
) -> None:
    seed_stored_sitting(scratch_session)
    changed_report_id = _get_window_report_ids(fake_parliament)[0]
    stored_content = _get_stored_content(fake_parliament, changed_report_id)
    changed_content = f"{stored_content}{_CORRECTION}"
    _set_topic_content(fake_parliament, changed_report_id, changed_content)

    status = report_rechecks.populate_report_rechecks(
        scratch_session, _get_now(fake_parliament)
    )

    assert status == RefreshRunStatus.SUCCEEDED
    changed_report_rechecks = [
        report_recheck
        for report_recheck in _get_report_rechecks(scratch_engine)
        if report_recheck.outcome == ReportRecheckOutcome.CHANGED
    ]
    assert len(changed_report_rechecks) == 1
    assert changed_report_rechecks[0].report_id == changed_report_id
    assert changed_report_rechecks[0].fetched_content == changed_content
    assert changed_report_rechecks[0].outdated_copy_content == changed_content
    assert changed_report_rechecks[0].fetched_content_hash == get_content_hash(
        changed_content
    )
    assert _get_alert_count(alerts, _CHANGED_ALERT_TEXT) == 1
    assert any(
        message.startswith(f"Report {changed_report_id} of")
        for message in alerts.messages
    )
    with Session(scratch_engine) as session:
        assert (
            session.exec(
                select(HansardWebsiteResponse.content).where(
                    HansardWebsiteResponse.report_id == changed_report_id
                )
            ).one()
            == stored_content
        )
    assert _get_latest_recheck_run(scratch_engine).reports_changed == 1


def test_the_same_changed_text_alerts_once_and_a_new_version_alerts_again(
    scratch_engine: Engine,
    scratch_session: Session,
    fake_parliament: FakeParliament,
    alerts: _AlertRecorder,
) -> None:
    seed_stored_sitting(scratch_session)
    changed_report_id = _get_window_report_ids(fake_parliament)[0]
    stored_content = _get_stored_content(fake_parliament, changed_report_id)
    _set_topic_content(
        fake_parliament, changed_report_id, f"{stored_content}{_CORRECTION}"
    )
    now = _get_now(fake_parliament)

    report_rechecks.populate_report_rechecks(scratch_session, now)
    report_rechecks.populate_report_rechecks(scratch_session, now)

    changed_report_rechecks = [
        report_recheck
        for report_recheck in _get_report_rechecks(scratch_engine)
        if report_recheck.outcome == ReportRecheckOutcome.CHANGED
    ]
    assert len(changed_report_rechecks) == _RUN_COUNT
    assert _get_alert_count(alerts, _CHANGED_ALERT_TEXT) == 1

    _set_topic_content(
        fake_parliament, changed_report_id, f"{stored_content}{_SECOND_CORRECTION}"
    )
    report_rechecks.populate_report_rechecks(scratch_session, now)

    assert _get_alert_count(alerts, _CHANGED_ALERT_TEXT) == _VERSION_COUNT


def test_a_changed_report_back_to_its_stored_text_is_same_and_does_not_alert(
    scratch_engine: Engine,
    scratch_session: Session,
    fake_parliament: FakeParliament,
    alerts: _AlertRecorder,
) -> None:
    seed_stored_sitting(scratch_session)
    changed_report_id = _get_window_report_ids(fake_parliament)[0]
    stored_content = _get_stored_content(fake_parliament, changed_report_id)
    _set_topic_content(
        fake_parliament, changed_report_id, f"{stored_content}{_CORRECTION}"
    )
    now = _get_now(fake_parliament)
    report_rechecks.populate_report_rechecks(scratch_session, now)
    _set_topic_content(fake_parliament, changed_report_id, stored_content)

    report_rechecks.populate_report_rechecks(scratch_session, now)

    report_rechecks_of_report = [
        report_recheck
        for report_recheck in _get_report_rechecks(scratch_engine)
        if report_recheck.report_id == changed_report_id
    ]
    assert [report_recheck.outcome for report_recheck in report_rechecks_of_report] == [
        ReportRecheckOutcome.CHANGED,
        ReportRecheckOutcome.SAME,
    ]
    assert len(alerts.messages) == 1


def test_a_report_with_no_text_alerts_once(
    scratch_engine: Engine,
    scratch_session: Session,
    fake_parliament: FakeParliament,
    alerts: _AlertRecorder,
) -> None:
    seed_stored_sitting(scratch_session)
    no_text_report_id = _get_window_report_ids(fake_parliament)[-1]
    _set_topic_without_text(fake_parliament, no_text_report_id)
    now = _get_now(fake_parliament)

    report_rechecks.populate_report_rechecks(scratch_session, now)

    no_text_report_rechecks = [
        report_recheck
        for report_recheck in _get_report_rechecks(scratch_engine)
        if report_recheck.outcome == ReportRecheckOutcome.NO_TEXT
    ]
    assert len(no_text_report_rechecks) == 1
    assert no_text_report_rechecks[0].report_id == no_text_report_id
    assert no_text_report_rechecks[0].fetched_content_hash is None
    assert no_text_report_rechecks[0].fetched_content is None
    assert _get_alert_count(alerts, _NO_TEXT_ALERT_TEXT) == 1
    assert _get_latest_recheck_run(scratch_engine).reports_without_text == 1

    report_rechecks.populate_report_rechecks(scratch_session, now)

    assert (
        sum(
            report_recheck.outcome == ReportRecheckOutcome.NO_TEXT
            for report_recheck in _get_report_rechecks(scratch_engine)
        )
        == _RUN_COUNT
    )
    assert _get_alert_count(alerts, _NO_TEXT_ALERT_TEXT) == 1


def test_ten_no_text_answers_in_a_row_halt_and_store_none_of_them(
    scratch_engine: Engine,
    scratch_session: Session,
    fake_parliament: FakeParliament,
    alerts: _AlertRecorder,
) -> None:
    seed_stored_sitting(scratch_session)
    older_report_ids = _seed_older_reports(
        scratch_session, fake_parliament, ReportVersion.SPRS3, 6
    )
    for report_id in [*_get_window_report_ids(fake_parliament), *older_report_ids]:
        _set_topic_without_text(fake_parliament, report_id)

    status = report_rechecks.populate_report_rechecks(
        scratch_session, _get_now(fake_parliament)
    )

    assert status == RefreshRunStatus.HALTED
    assert len(fake_parliament.topic_calls) == _NO_TEXT_STREAK_LIMIT
    assert _get_report_rechecks(scratch_engine) == []
    recheck_run = _get_latest_recheck_run(scratch_engine)
    assert recheck_run.status == RefreshRunStatus.HALTED
    assert recheck_run.halt_reason is not None
    assert f"{_NO_TEXT_STREAK_LIMIT} reports in a row" in recheck_run.halt_reason
    assert recheck_run.reports_rechecked == 0
    assert alerts.messages == [
        f"{_HALT_ALERT_START} {recheck_run.halt_reason}",
    ]
    assert alerts.failure_pings == [_PING_URL]
    assert alerts.pings == []


def test_nine_no_text_answers_then_a_text_answer_store_all_ten(
    scratch_engine: Engine,
    scratch_session: Session,
    fake_parliament: FakeParliament,
    alerts: _AlertRecorder,
) -> None:
    seed_stored_sitting(scratch_session)
    older_report_ids = _seed_older_reports(
        scratch_session, fake_parliament, ReportVersion.SPRS3, 5
    )
    for report_id in [*_get_window_report_ids(fake_parliament), *older_report_ids[:4]]:
        _set_topic_without_text(fake_parliament, report_id)

    status = report_rechecks.populate_report_rechecks(
        scratch_session, _get_now(fake_parliament)
    )

    assert status == RefreshRunStatus.SUCCEEDED
    stored_report_rechecks = _get_report_rechecks(scratch_engine)
    assert [report_recheck.outcome for report_recheck in stored_report_rechecks] == [
        ReportRecheckOutcome.NO_TEXT
    ] * (_NO_TEXT_STREAK_LIMIT - 1) + [ReportRecheckOutcome.SAME]
    assert _get_alert_count(alerts, _NO_TEXT_ALERT_TEXT) == _NO_TEXT_STREAK_LIMIT - 1
    _assert_counts_match_rows(
        _get_latest_recheck_run(scratch_engine), stored_report_rechecks
    )


def test_an_answer_other_than_200_halts_at_that_report(
    monkeypatch: pytest.MonkeyPatch,
    scratch_engine: Engine,
    scratch_session: Session,
    fake_parliament: FakeParliament,
    alerts: _AlertRecorder,
) -> None:
    seed_stored_sitting(scratch_session)
    window_report_ids = _get_window_report_ids(fake_parliament)
    stored_content = _get_stored_content(fake_parliament, window_report_ids[0])
    _set_topic_content(
        fake_parliament, window_report_ids[0], f"{stored_content}{_CORRECTION}"
    )
    challenged_topic_id = _get_topic_id(fake_parliament, window_report_ids[2])
    fake_parliament.topic_id_to_status_code[challenged_topic_id] = _HTTP_ACCEPTED

    def get_challenged_topic_status_response(
        topic_id: str, requests_session: requests.Session
    ) -> HansardTopicStatusResponse:
        hansard_topic_status_response = (
            fake_parliament.get_hansard_topic_status_response(
                topic_id, requests_session
            )
        )
        if hansard_topic_status_response.status_code == _HTTP_ACCEPTED:
            return hansard_topic_status_response.model_copy(
                update={"waf_action": _WAF_CHALLENGE}
            )
        return hansard_topic_status_response

    monkeypatch.setattr(
        report_rechecks,
        "get_hansard_topic_status_response",
        get_challenged_topic_status_response,
    )

    status = report_rechecks.populate_report_rechecks(
        scratch_session, _get_now(fake_parliament)
    )

    assert status == RefreshRunStatus.HALTED
    assert fake_parliament.topic_calls[-1] == challenged_topic_id
    assert len(fake_parliament.topic_calls) == _CHECKS_BEFORE_THE_STOP + 1
    assert [
        report_recheck.report_id
        for report_recheck in _get_report_rechecks(scratch_engine)
    ] == window_report_ids[:_CHECKS_BEFORE_THE_STOP]
    recheck_run = _get_latest_recheck_run(scratch_engine)
    assert recheck_run.halt_reason is not None
    assert f"SPRS answered {_HTTP_ACCEPTED}" in recheck_run.halt_reason
    assert _WAF_CHALLENGE in recheck_run.halt_reason
    assert recheck_run.reports_rechecked == _CHECKS_BEFORE_THE_STOP
    assert _get_alert_count(alerts, _CHANGED_ALERT_TEXT) == 1
    assert alerts.messages[-1].startswith(_HALT_ALERT_START)
    assert alerts.failure_pings == [_PING_URL]


@pytest.mark.parametrize(
    "gateway_error",
    [
        HansardForbiddenError("Parliament answered 403"),
        HansardGatewayError("Topic request failed"),
    ],
)
def test_a_forbidden_or_failed_request_halts(
    monkeypatch: pytest.MonkeyPatch,
    scratch_engine: Engine,
    scratch_session: Session,
    fake_parliament: FakeParliament,
    alerts: _AlertRecorder,
    gateway_error: Exception,
) -> None:
    seed_stored_sitting(scratch_session)
    failing_topic_id = _get_topic_id(
        fake_parliament, _get_window_report_ids(fake_parliament)[1]
    )

    def get_failing_topic_status_response(
        topic_id: str, requests_session: requests.Session
    ) -> HansardTopicStatusResponse:
        if topic_id == failing_topic_id:
            raise gateway_error
        return fake_parliament.get_hansard_topic_status_response(
            topic_id, requests_session
        )

    monkeypatch.setattr(
        report_rechecks,
        "get_hansard_topic_status_response",
        get_failing_topic_status_response,
    )

    status = report_rechecks.populate_report_rechecks(
        scratch_session, _get_now(fake_parliament)
    )

    assert status == RefreshRunStatus.HALTED
    assert len(_get_report_rechecks(scratch_engine)) == 1
    recheck_run = _get_latest_recheck_run(scratch_engine)
    assert recheck_run.status == RefreshRunStatus.HALTED
    assert recheck_run.halt_reason == str(gateway_error)
    assert alerts.messages == [f"{_HALT_ALERT_START} {gateway_error}"]
    assert alerts.failure_pings == [_PING_URL]


def _set_unserved_answers(
    monkeypatch: pytest.MonkeyPatch,
    fake_parliament: FakeParliament,
    topic_id: str,
    unserved_answer_count: int,
) -> None:
    unserved_answers_left = [unserved_answer_count]

    def get_flaky_topic_status_response(
        requested_topic_id: str, requests_session: requests.Session
    ) -> HansardTopicStatusResponse:
        hansard_topic_status_response = (
            fake_parliament.get_hansard_topic_status_response(
                requested_topic_id, requests_session
            )
        )
        if requested_topic_id != topic_id or unserved_answers_left[0] == 0:
            return hansard_topic_status_response
        unserved_answers_left[0] -= 1
        return HansardTopicStatusResponse(
            status_code=_HTTP_BAD_REQUEST,
            waf_action=None,
            cache_status=None,
            hansard_topic_response=None,
        )

    monkeypatch.setattr(
        report_rechecks,
        "get_hansard_topic_status_response",
        get_flaky_topic_status_response,
    )


def test_a_400_answer_is_retried_at_once(
    monkeypatch: pytest.MonkeyPatch,
    scratch_engine: Engine,
    scratch_session: Session,
    fake_parliament: FakeParliament,
    alerts: _AlertRecorder,
) -> None:
    seed_stored_sitting(scratch_session)
    window_report_ids = _get_window_report_ids(fake_parliament)
    unserved_topic_id = _get_topic_id(fake_parliament, window_report_ids[1])
    _set_unserved_answers(
        monkeypatch, fake_parliament, unserved_topic_id, _UNSERVED_REPORT_ATTEMPTS - 1
    )

    status = report_rechecks.populate_report_rechecks(
        scratch_session, _get_now(fake_parliament)
    )

    assert status == RefreshRunStatus.SUCCEEDED
    assert (
        fake_parliament.topic_calls[1 : _UNSERVED_REPORT_ATTEMPTS + 1]
        == [unserved_topic_id] * _UNSERVED_REPORT_ATTEMPTS
    )
    assert [
        report_recheck.report_id
        for report_recheck in _get_report_rechecks(scratch_engine)
    ] == window_report_ids
    assert alerts.messages == []
    assert alerts.pings == [_PING_URL]


def test_a_report_still_answering_400_gets_a_last_try_after_the_others(
    monkeypatch: pytest.MonkeyPatch,
    scratch_engine: Engine,
    scratch_session: Session,
    fake_parliament: FakeParliament,
    alerts: _AlertRecorder,
) -> None:
    seed_stored_sitting(scratch_session)
    window_report_ids = _get_window_report_ids(fake_parliament)
    unserved_topic_id = _get_topic_id(fake_parliament, window_report_ids[1])
    _set_unserved_answers(
        monkeypatch, fake_parliament, unserved_topic_id, _UNSERVED_REPORT_ATTEMPTS
    )

    status = report_rechecks.populate_report_rechecks(
        scratch_session, _get_now(fake_parliament)
    )

    assert status == RefreshRunStatus.SUCCEEDED
    assert fake_parliament.topic_calls[-1] == unserved_topic_id
    assert (
        fake_parliament.topic_calls.count(unserved_topic_id)
        == _UNSERVED_REPORT_ATTEMPTS + 1
    )
    stored_report_rechecks = _get_report_rechecks(scratch_engine)
    assert [report_recheck.report_id for report_recheck in stored_report_rechecks] == [
        *window_report_ids[:1],
        *window_report_ids[2:],
        window_report_ids[1],
    ]
    _assert_counts_match_rows(
        _get_latest_recheck_run(scratch_engine), stored_report_rechecks
    )
    assert alerts.messages == []
    assert alerts.pings == [_PING_URL]


def test_a_report_sprs_never_serves_is_left_unchecked_and_the_run_succeeds(
    monkeypatch: pytest.MonkeyPatch,
    scratch_engine: Engine,
    scratch_session: Session,
    fake_parliament: FakeParliament,
    alerts: _AlertRecorder,
) -> None:
    seed_stored_sitting(scratch_session)
    window_report_ids = _get_window_report_ids(fake_parliament)
    unserved_topic_id = _get_topic_id(fake_parliament, window_report_ids[1])
    fake_parliament.topic_id_to_status_code[unserved_topic_id] = _HTTP_BAD_REQUEST

    status = report_rechecks.populate_report_rechecks(
        scratch_session, _get_now(fake_parliament)
    )

    assert status == RefreshRunStatus.SUCCEEDED
    assert (
        fake_parliament.topic_calls.count(unserved_topic_id)
        == _UNSERVED_REPORT_ATTEMPTS + 1
    )
    stored_report_rechecks = _get_report_rechecks(scratch_engine)
    assert [report_recheck.report_id for report_recheck in stored_report_rechecks] == [
        *window_report_ids[:1],
        *window_report_ids[2:],
    ]
    recheck_run = _get_latest_recheck_run(scratch_engine)
    assert recheck_run.status == RefreshRunStatus.SUCCEEDED
    _assert_counts_match_rows(recheck_run, stored_report_rechecks)
    assert alerts.messages == []
    assert alerts.pings == [_PING_URL]
    assert alerts.failure_pings == []


def test_ten_reports_answering_400_in_a_row_halt(
    scratch_engine: Engine,
    scratch_session: Session,
    fake_parliament: FakeParliament,
    alerts: _AlertRecorder,
) -> None:
    seed_stored_sitting(scratch_session)
    older_report_ids = _seed_older_reports(
        scratch_session, fake_parliament, ReportVersion.SPRS3, 6
    )
    for report_id in [*_get_window_report_ids(fake_parliament), *older_report_ids]:
        fake_parliament.topic_id_to_status_code[
            _get_topic_id(fake_parliament, report_id)
        ] = _HTTP_BAD_REQUEST

    status = report_rechecks.populate_report_rechecks(
        scratch_session, _get_now(fake_parliament)
    )

    assert status == RefreshRunStatus.HALTED
    assert (
        len(fake_parliament.topic_calls)
        == _UNSERVED_STREAK_LIMIT * _UNSERVED_REPORT_ATTEMPTS
    )
    assert _get_report_rechecks(scratch_engine) == []
    recheck_run = _get_latest_recheck_run(scratch_engine)
    assert recheck_run.halt_reason is not None
    assert (
        f"SPRS answered {_HTTP_BAD_REQUEST} for {_UNSERVED_STREAK_LIMIT} reports in a row"
        in recheck_run.halt_reason
    )
    assert alerts.messages == [f"{_HALT_ALERT_START} {recheck_run.halt_reason}"]
    assert alerts.failure_pings == [_PING_URL]


def test_a_field_the_mapping_loses_halts(
    scratch_engine: Engine,
    scratch_session: Session,
    fake_parliament: FakeParliament,
    alerts: _AlertRecorder,
) -> None:
    seed_stored_sitting(scratch_session)
    lossy_report_id = _get_window_report_ids(fake_parliament)[0]
    fake_parliament.report_id_to_topic[lossy_report_id] = {
        "htmlContent": _get_stored_content(fake_parliament, lossy_report_id)
    }

    status = report_rechecks.populate_report_rechecks(
        scratch_session, _get_now(fake_parliament)
    )

    assert status == RefreshRunStatus.HALTED
    assert _get_report_rechecks(scratch_engine) == []
    recheck_run = _get_latest_recheck_run(scratch_engine)
    assert recheck_run.halt_reason is not None
    assert recheck_run.halt_reason.startswith(f"Report {lossy_report_id}: ")
    assert "failed the field mapping check" in recheck_run.halt_reason
    assert alerts.messages[-1].startswith(_HALT_ALERT_START)


def test_six_changed_reports_halt_before_the_sixth_is_stored(
    scratch_engine: Engine,
    scratch_session: Session,
    fake_parliament: FakeParliament,
    alerts: _AlertRecorder,
) -> None:
    seed_stored_sitting(scratch_session)
    older_report_ids = _seed_older_reports(
        scratch_session, fake_parliament, ReportVersion.SPRS3, 1
    )
    for report_id in [*_get_window_report_ids(fake_parliament), *older_report_ids]:
        _set_topic_content(
            fake_parliament,
            report_id,
            f"{_get_stored_content(fake_parliament, report_id)}{_CORRECTION}",
        )

    status = report_rechecks.populate_report_rechecks(
        scratch_session, _get_now(fake_parliament)
    )

    assert status == RefreshRunStatus.HALTED
    stored_report_rechecks = _get_report_rechecks(scratch_engine)
    assert [report_recheck.outcome for report_recheck in stored_report_rechecks] == [
        ReportRecheckOutcome.CHANGED
    ] * _CHANGED_REPORT_LIMIT
    assert _get_alert_count(alerts, _CHANGED_ALERT_TEXT) == _CHANGED_REPORT_LIMIT
    assert alerts.messages[-1].startswith(_HALT_ALERT_START)
    assert f"More than {_CHANGED_REPORT_LIMIT} reports changed" in alerts.messages[-1]
    recheck_run = _get_latest_recheck_run(scratch_engine)
    assert recheck_run.reports_changed == _CHANGED_REPORT_LIMIT
    _assert_counts_match_rows(recheck_run, stored_report_rechecks)


def test_versions_already_alerted_do_not_count_toward_the_changed_halt(
    scratch_engine: Engine,
    scratch_session: Session,
    fake_parliament: FakeParliament,
    alerts: _AlertRecorder,
) -> None:
    seed_stored_sitting(scratch_session)
    older_report_ids = _seed_older_reports(
        scratch_session, fake_parliament, ReportVersion.SPRS3, 1
    )
    for report_id in [*_get_window_report_ids(fake_parliament), *older_report_ids]:
        _set_topic_content(
            fake_parliament,
            report_id,
            f"{_get_stored_content(fake_parliament, report_id)}{_CORRECTION}",
        )
    first_status = report_rechecks.populate_report_rechecks(
        scratch_session, _get_now(fake_parliament)
    )
    alerts.messages.clear()

    second_status = report_rechecks.populate_report_rechecks(
        scratch_session, _get_now(fake_parliament)
    )

    assert first_status == RefreshRunStatus.HALTED
    assert second_status == RefreshRunStatus.SUCCEEDED
    assert len(alerts.messages) == 1
    assert _CHANGED_ALERT_TEXT in alerts.messages[0]
    assert older_report_ids[0] in alerts.messages[0]
    recheck_run = _get_latest_recheck_run(scratch_engine)
    assert recheck_run.reports_changed == _CHANGED_REPORT_LIMIT + 1


def test_the_crawl_stops_at_its_budget(
    scratch_engine: Engine,
    scratch_session: Session,
    fake_parliament: FakeParliament,
    clock: _FakeClock,
) -> None:
    seed_stored_sitting(scratch_session)
    clock.step = timedelta(seconds=_SLOW_CLOCK_STEP_SECONDS)

    status = report_rechecks.populate_report_rechecks(
        scratch_session, _get_now(fake_parliament)
    )

    assert status == RefreshRunStatus.SUCCEEDED
    assert len(fake_parliament.topic_calls) == _CHECKS_BEFORE_THE_STOP
    assert len(_get_report_rechecks(scratch_engine)) == _CHECKS_BEFORE_THE_STOP
    assert (
        _get_latest_recheck_run(scratch_engine).reports_rechecked
        == _CHECKS_BEFORE_THE_STOP
    )


def test_a_run_inside_the_quiet_window_checks_nothing(
    scratch_engine: Engine,
    scratch_session: Session,
    fake_parliament: FakeParliament,
    clock: _FakeClock,
) -> None:
    seed_stored_sitting(scratch_session)
    quiet_time = _get_singapore_time(
        fake_parliament, _SINGAPORE_QUIET_HOUR, _SINGAPORE_QUIET_MINUTE
    )
    clock.current = quiet_time

    status = report_rechecks.populate_report_rechecks(scratch_session, quiet_time)

    assert status == RefreshRunStatus.SUCCEEDED
    assert fake_parliament.topic_calls == []
    assert fake_parliament.copy_check_calls == []
    assert fake_parliament.report_count_calls == []
    assert _get_report_rechecks(scratch_engine) == []
    assert _get_latest_recheck_run(scratch_engine).status == RefreshRunStatus.SUCCEEDED


def test_a_database_error_fails_the_run_and_keeps_the_stored_checks(
    monkeypatch: pytest.MonkeyPatch,
    scratch_engine: Engine,
    scratch_session: Session,
    fake_parliament: FakeParliament,
    alerts: _AlertRecorder,
) -> None:
    seed_stored_sitting(scratch_session)
    window_report_ids = _get_window_report_ids(fake_parliament)
    for report_id in window_report_ids[:_CHECKS_BEFORE_THE_STOP]:
        _set_topic_content(
            fake_parliament,
            report_id,
            f"{_get_stored_content(fake_parliament, report_id)}{_CORRECTION}",
        )
    create_many = CRUDReportRecheck.create_many
    stored_batches: list[int] = []

    def create_many_failing_on_the_third_check(
        self: CRUDReportRecheck, report_rechecks_to_store: list[ReportRecheck]
    ) -> None:
        if report_rechecks_to_store and len(stored_batches) == _CHECKS_BEFORE_THE_STOP:
            raise SQLAlchemyError("the database went away")
        if report_rechecks_to_store:
            stored_batches.append(len(report_rechecks_to_store))
        create_many(self, report_rechecks_to_store)

    monkeypatch.setattr(
        CRUDReportRecheck, "create_many", create_many_failing_on_the_third_check
    )

    with pytest.raises(SQLAlchemyError):
        report_rechecks.populate_report_rechecks(
            scratch_session, _get_now(fake_parliament)
        )

    assert [
        report_recheck.report_id
        for report_recheck in _get_report_rechecks(scratch_engine)
    ] == window_report_ids[:_CHECKS_BEFORE_THE_STOP]
    recheck_run = _get_latest_recheck_run(scratch_engine)
    assert recheck_run.status == RefreshRunStatus.FAILED
    assert recheck_run.failure_reason is not None
    assert "the database went away" in recheck_run.failure_reason
    assert _get_alert_count(alerts, _CHANGED_ALERT_TEXT) == _CHECKS_BEFORE_THE_STOP
    assert alerts.messages[-1].startswith(_FAILURE_ALERT_START)
    assert alerts.failure_pings == [_PING_URL]
    assert alerts.pings == []


def test_a_stale_running_row_is_marked_failed(
    scratch_engine: Engine,
    scratch_session: Session,
    fake_parliament: FakeParliament,
) -> None:
    seed_stored_sitting(scratch_session)
    now = _get_now(fake_parliament)
    stale_run = RecheckRun(started_at=now - timedelta(hours=_STALE_RUN_HOURS))
    CRUDRecheckRun(scratch_session).create(stale_run)

    status = report_rechecks.populate_report_rechecks(scratch_session, now)

    assert status == RefreshRunStatus.SUCCEEDED
    stale_recheck_run, recheck_run = _get_recheck_runs(scratch_engine)
    assert stale_recheck_run.status == RefreshRunStatus.FAILED
    assert stale_recheck_run.failure_reason == _STALE_RUN_FAILURE_REASON
    assert recheck_run.status == RefreshRunStatus.SUCCEEDED


def test_a_live_running_row_fails_the_run(
    scratch_engine: Engine,
    scratch_session: Session,
    fake_parliament: FakeParliament,
    alerts: _AlertRecorder,
) -> None:
    seed_stored_sitting(scratch_session)
    now = _get_now(fake_parliament)
    live_run = RecheckRun(started_at=now - timedelta(hours=_LIVE_RUN_HOURS))
    CRUDRecheckRun(scratch_session).create(live_run)

    with pytest.raises(HansardRecheckRunError):
        report_rechecks.populate_report_rechecks(scratch_session, now)

    live_recheck_run, recheck_run = _get_recheck_runs(scratch_engine)
    assert live_recheck_run.status == RefreshRunStatus.RUNNING
    assert recheck_run.status == RefreshRunStatus.FAILED
    assert fake_parliament.topic_calls == []
    assert alerts.messages[-1].startswith(_FAILURE_ALERT_START)
    assert alerts.failure_pings == [_PING_URL]


def test_a_failing_succeeded_write_fails_the_run_after_the_success_ping(
    monkeypatch: pytest.MonkeyPatch,
    scratch_engine: Engine,
    scratch_session: Session,
    fake_parliament: FakeParliament,
    alerts: _AlertRecorder,
) -> None:
    seed_stored_sitting(scratch_session)
    changed_report_id = _get_window_report_ids(fake_parliament)[0]
    _set_topic_content(
        fake_parliament,
        changed_report_id,
        f"{_get_stored_content(fake_parliament, changed_report_id)}{_CORRECTION}",
    )
    update = CRUDRecheckRun.update

    def update_failing_on_succeeded(
        self: CRUDRecheckRun, recheck_run: RecheckRun
    ) -> None:
        if recheck_run.status == RefreshRunStatus.SUCCEEDED:
            raise SQLAlchemyError("the succeeded write failed")
        update(self, recheck_run)

    monkeypatch.setattr(CRUDRecheckRun, "update", update_failing_on_succeeded)

    with pytest.raises(SQLAlchemyError):
        report_rechecks.populate_report_rechecks(
            scratch_session, _get_now(fake_parliament)
        )

    assert alerts.pings == [_PING_URL]
    assert alerts.failure_pings == [_PING_URL]
    assert _get_alert_count(alerts, _CHANGED_ALERT_TEXT) == 1
    assert alerts.messages[-1].startswith(_FAILURE_ALERT_START)
    assert _get_latest_recheck_run(scratch_engine).status == RefreshRunStatus.FAILED


def test_the_dry_run_previews_ten_reports_of_each_system_and_writes_nothing(
    scratch_engine: Engine,
    scratch_session: Session,
    fake_parliament: FakeParliament,
) -> None:
    seed_stored_sitting(scratch_session)
    older_newer_system_report_ids = _seed_older_reports(
        scratch_session, fake_parliament, ReportVersion.SPRS3, 6
    )
    older_system_report_ids = _seed_older_reports(
        scratch_session, fake_parliament, ReportVersion.SPRS2, 11
    )

    recheck_previews = report_rechecks.get_recheck_previews(
        scratch_session, _get_now(fake_parliament)
    )

    assert [recheck_preview.report_id for recheck_preview in recheck_previews] == [
        *_get_window_report_ids(fake_parliament),
        *older_newer_system_report_ids[
            : _DRY_RUN_REPORTS_PER_SYSTEM - len(_get_window_report_ids(fake_parliament))
        ],
        *older_system_report_ids[:_DRY_RUN_REPORTS_PER_SYSTEM],
    ]
    assert [recheck_preview.report_version for recheck_preview in recheck_previews] == [
        ReportVersion.SPRS3
    ] * _DRY_RUN_REPORTS_PER_SYSTEM + [
        ReportVersion.SPRS2
    ] * _DRY_RUN_REPORTS_PER_SYSTEM
    assert all(
        recheck_preview.outcome == ReportRecheckOutcome.SAME
        for recheck_preview in recheck_previews
    )
    assert _get_recheck_runs(scratch_engine) == []
    assert _get_report_rechecks(scratch_engine) == []


def test_a_changed_report_alerts_before_the_next_request(
    monkeypatch: pytest.MonkeyPatch,
    scratch_session: Session,
    fake_parliament: FakeParliament,
    alerts: _AlertRecorder,
) -> None:
    seed_stored_sitting(scratch_session)
    changed_report_id, next_report_id = _get_window_report_ids(fake_parliament)[:2]
    _set_topic_content(
        fake_parliament,
        changed_report_id,
        f"{_get_stored_content(fake_parliament, changed_report_id)}{_CORRECTION}",
    )
    topic_id_to_alert_count: dict[str, int] = {}

    def get_counted_topic_status_response(
        topic_id: str, requests_session: requests.Session
    ) -> HansardTopicStatusResponse:
        topic_id_to_alert_count.setdefault(topic_id, len(alerts.messages))
        return fake_parliament.get_hansard_topic_status_response(
            topic_id, requests_session
        )

    monkeypatch.setattr(
        report_rechecks,
        "get_hansard_topic_status_response",
        get_counted_topic_status_response,
    )

    report_rechecks.populate_report_rechecks(scratch_session, _get_now(fake_parliament))

    assert (
        topic_id_to_alert_count[_get_topic_id(fake_parliament, changed_report_id)] == 0
    )
    assert topic_id_to_alert_count[_get_topic_id(fake_parliament, next_report_id)] == 1


def test_no_transaction_is_open_while_a_request_is_in_flight(
    monkeypatch: pytest.MonkeyPatch,
    scratch_session: Session,
    fake_parliament: FakeParliament,
) -> None:
    seed_stored_sitting(scratch_session)
    changed_report_id = _get_window_report_ids(fake_parliament)[0]
    _set_topic_content(
        fake_parliament,
        changed_report_id,
        f"{_get_stored_content(fake_parliament, changed_report_id)}{_CORRECTION}",
    )
    transaction_states_at_topic_calls: list[bool] = []

    def get_transaction_checked_topic_status_response(
        topic_id: str, requests_session: requests.Session
    ) -> HansardTopicStatusResponse:
        transaction_states_at_topic_calls.append(scratch_session.in_transaction())
        return fake_parliament.get_hansard_topic_status_response(
            topic_id, requests_session
        )

    monkeypatch.setattr(
        report_rechecks,
        "get_hansard_topic_status_response",
        get_transaction_checked_topic_status_response,
    )
    transaction_states_at_count_calls: list[bool] = []

    def get_transaction_checked_search_status_response(
        from_date: date, to_date: date
    ) -> HansardSearchStatusResponse:
        transaction_states_at_count_calls.append(scratch_session.in_transaction())
        return fake_parliament.get_hansard_search_status_response(from_date, to_date)

    monkeypatch.setattr(
        report_rechecks,
        "get_hansard_search_status_response",
        get_transaction_checked_search_status_response,
    )

    report_rechecks.populate_report_rechecks(scratch_session, _get_now(fake_parliament))

    assert len(transaction_states_at_topic_calls) == (
        len(_get_window_report_ids(fake_parliament))
        + _COPY_CHECKS_AT_THE_START
        + _REQUESTS_PER_CHANGED_REPORT
    )
    assert not any(transaction_states_at_topic_calls)
    assert transaction_states_at_count_calls == [False] * _REPORT_COUNT_READS


def test_a_report_stored_twice_is_compared_with_its_first_row(
    scratch_engine: Engine,
    scratch_session: Session,
    fake_parliament: FakeParliament,
) -> None:
    seed_stored_sitting(scratch_session)
    report_id = "older-duplicated#"
    _seed_older_report(
        scratch_session,
        fake_parliament,
        report_id,
        ReportVersion.SPRS3,
        _OLDER_SITTING_DATE,
    )
    scratch_session.add(
        HansardWebsiteResponse(
            id=_FIRST_ROW_ID,
            volumeNo="1",
            parlNo="11",
            sittingNo="1",
            sittingDate=_get_sitting_date_text(_OLDER_SITTING_DATE),
            sno="1",
            title="Older report",
            reportId=report_id,
            reportType=ReportType.MOTION,
            htmlFileName=None,
            content=_FIRST_ROW_CONTENT,
            reportVersion=ReportVersion.SPRS3,
        )
    )
    scratch_session.commit()
    _set_topic_content(fake_parliament, report_id, _FIRST_ROW_CONTENT)

    report_rechecks.populate_report_rechecks(scratch_session, _get_now(fake_parliament))

    assert [
        report_recheck.outcome
        for report_recheck in _get_report_rechecks(scratch_engine)
        if report_recheck.report_id == report_id
    ] == [ReportRecheckOutcome.SAME]


def _get_stored_report_count(scratch_engine: Engine) -> int:
    with Session(scratch_engine) as session:
        return len(session.exec(select(Report.id)).all())


def _add_earlier_parliament_report(session: Session) -> None:
    session.add(
        build_report(
            HansardWebsiteResponse(
                volumeNo="1",
                parlNo="11",
                sittingNo="1",
                sittingDate=_get_sitting_date_text(_OLDER_SITTING_DATE),
                sno="1",
                title="Earlier Parliament report",
                reportId="earlier-parliament#",
                htmlFileName=None,
                reportType=ReportType.MOTION,
                content=_OLDER_CONTENT,
                reportVersion=ReportVersion.SPRS3,
            )
        )
    )
    session.commit()


def test_one_report_more_on_sprs_than_stored_alerts_once(
    scratch_engine: Engine,
    scratch_session: Session,
    fake_parliament: FakeParliament,
    alerts: _AlertRecorder,
) -> None:
    seed_stored_sitting(scratch_session)
    stored_report_count = _get_stored_report_count(scratch_engine)
    _add_earlier_parliament_report(scratch_session)
    fake_parliament.listed_report_counts = [
        stored_report_count + 1
    ] * _REPORT_COUNT_READS

    status = report_rechecks.populate_report_rechecks(
        scratch_session, _get_now(fake_parliament)
    )

    assert status == RefreshRunStatus.SUCCEEDED
    sitting_date = fake_parliament.stored_sitting_date
    assert (
        fake_parliament.report_count_calls
        == [(sitting_date, sitting_date)] * _REPORT_COUNT_READS
    )
    assert alerts.messages == [
        f"SPRS lists {stored_report_count + 1} reports from {sitting_date:%d %B %Y} "
        f"to {sitting_date:%d %B %Y} and {stored_report_count} are stored: 1 more on SPRS."
    ]


def test_the_highest_of_the_three_reads_is_compared(
    scratch_engine: Engine,
    scratch_session: Session,
    fake_parliament: FakeParliament,
    alerts: _AlertRecorder,
) -> None:
    seed_stored_sitting(scratch_session)
    stored_report_count = _get_stored_report_count(scratch_engine)
    fake_parliament.listed_report_counts = [
        stored_report_count - 1,
        stored_report_count + 3,
        stored_report_count,
    ]

    report_rechecks.populate_report_rechecks(scratch_session, _get_now(fake_parliament))

    assert _get_alert_count(alerts, _LISTED_ALERT_TEXT) == 1
    assert alerts.messages[0].endswith(": 3 more on SPRS.")


@pytest.mark.parametrize("offset", [0, -1])
def test_a_total_no_higher_than_stored_does_not_alert(
    offset: int,
    scratch_engine: Engine,
    scratch_session: Session,
    fake_parliament: FakeParliament,
    alerts: _AlertRecorder,
) -> None:
    seed_stored_sitting(scratch_session)
    fake_parliament.listed_report_counts = [
        _get_stored_report_count(scratch_engine) + offset
    ] * _REPORT_COUNT_READS

    report_rechecks.populate_report_rechecks(scratch_session, _get_now(fake_parliament))

    assert alerts.messages == []


def test_a_refused_report_count_halts_before_any_report_is_checked(
    scratch_engine: Engine,
    scratch_session: Session,
    fake_parliament: FakeParliament,
    alerts: _AlertRecorder,
) -> None:
    seed_stored_sitting(scratch_session)
    fake_parliament.report_count_status_code = _HTTP_ACCEPTED

    status = report_rechecks.populate_report_rechecks(
        scratch_session, _get_now(fake_parliament)
    )

    assert status == RefreshRunStatus.HALTED
    assert len(fake_parliament.report_count_calls) == 1
    assert fake_parliament.topic_calls == []
    assert alerts.messages == [
        f"{_HALT_ALERT_START} SPRS answered {_HTTP_ACCEPTED} for the report count "
        f"(x-amzn-waf-action: {_WAF_CHALLENGE}, x-cache: None). The next run asks again."
    ]
    assert alerts.failure_pings == [_PING_URL]


def test_a_report_count_answer_with_no_total_halts(
    monkeypatch: pytest.MonkeyPatch,
    scratch_session: Session,
    fake_parliament: FakeParliament,
    alerts: _AlertRecorder,
) -> None:
    seed_stored_sitting(scratch_session)
    monkeypatch.setattr(
        report_rechecks,
        "get_hansard_search_status_response",
        lambda from_date, to_date: HansardSearchStatusResponse(
            status_code=200,
            waf_action=None,
            cache_status=None,
            hansard_search_results=[],
        ),
    )

    status = report_rechecks.populate_report_rechecks(
        scratch_session, _get_now(fake_parliament)
    )

    assert status == RefreshRunStatus.HALTED
    assert fake_parliament.topic_calls == []
    assert alerts.messages[-1].startswith(_HALT_ALERT_START)
    assert "no total" in alerts.messages[-1]
