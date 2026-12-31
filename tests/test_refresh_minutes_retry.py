from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date
from typing import Optional

import psycopg2
import pytest
import requests
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError, ProgrammingError
from sqlmodel import Session, create_engine

import populate.minutes as minutes_step
import refresh_minutes
from database.division_vote import DivisionVote
from database.minutes import Minutes
from database.minutes_division import MinutesDivision
from database.minutes_run import MinutesRun
from enums import MinutesStatus, RefreshRunStatus
from exceptions import HansardForbiddenError, HansardGatewayError
from gateway.http import CRAWL_PACER, MAX_RETRIES
from tests.database_proxy import DatabaseProxy, build_proxied_engine
from tests.refresh_fixtures import FakeParliament
from tests.test_refresh_minutes import (
    _FIRST_DATE,
    _NOW,
    _PDF_FIXTURE,
    _SECOND_DATE,
    _THIRD_DATE,
    _add_report,
    _AlertRecorder,
    _answer_file,
    _build_file_url,
    _get_minutes,
    _get_minutes_runs,
    _get_row_count,
    _list_dates,
    _seed_division_scenario,
    alerts,
    engines,
    fake_parliament,
    no_stored_file_checks,
)

__all__ = ["alerts", "engines", "fake_parliament", "no_stored_file_checks"]

# NOTE: the message journalctl holds for the 05:30 run of 31 December 2026
_DNS_FAILURE = 'could not translate host name "db.example.test" to address: Temporary failure in name resolution'
_FIRST_WAIT_RANGE = (240, 300)
_SECOND_WAIT_RANGE = (480, 540)
_RUN_FAILED = "Hansard minutes run failed. OperationalError"
_VOTE_ROW_COUNT = 176
_FILE_COUNT = 2
_MINUTES_DIVISION_ROW_COUNT = 2


@dataclass(frozen=True)
class _Outage:
    proxy: DatabaseProxy
    waits: list[float] = field(default_factory=list)

    def wait(self, seconds: float) -> None:
        self.waits.append(seconds)
        self.proxy.restore()


@pytest.fixture
def outage(
    engines: None, scratch_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> Iterator[_Outage]:
    proxy = DatabaseProxy()
    proxy.restore()
    proxied_engine = build_proxied_engine(scratch_engine, proxy.port)
    monkeypatch.setattr(refresh_minutes, "engine", proxied_engine)
    outage = _Outage(proxy)
    monkeypatch.setattr(refresh_minutes, "sleep", outage.wait, raising=False)
    yield outage
    proxy.cut()
    proxied_engine.dispose()


def _is_between(seconds: float, bounds: tuple[int, int]) -> bool:
    lowest, highest = bounds
    return lowest <= seconds <= highest


def test_no_network_at_the_start_is_waited_out(
    scratch_session: Session,
    fake_parliament: FakeParliament,
    alerts: _AlertRecorder,
    outage: _Outage,
) -> None:
    _add_report(scratch_session, _FIRST_DATE, "R1")
    _list_dates(fake_parliament, [_FIRST_DATE])
    _answer_file(fake_parliament, _FIRST_DATE, _PDF_FIXTURE.read_bytes())
    outage.proxy.cut()

    refresh_minutes.refresh_minutes(_NOW, True)

    [waited] = outage.waits
    assert _is_between(waited, _FIRST_WAIT_RANGE)
    [minutes_run] = _get_minutes_runs(scratch_session)
    assert minutes_run.status == RefreshRunStatus.SUCCEEDED
    assert (
        _get_minutes(scratch_session, _FIRST_DATE).status == MinutesStatus.TEXT_STORED
    )
    # NOTE: two requests at full retries, because none was sent before the retry
    assert fake_parliament.minutes_max_retries == [MAX_RETRIES, MAX_RETRIES]
    assert alerts.messages == []


def test_the_name_lookup_failure_of_31_december_is_waited_out(
    scratch_session: Session,
    scratch_engine: Engine,
    fake_parliament: FakeParliament,
    alerts: _AlertRecorder,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_the_lookup() -> None:
        raise psycopg2.OperationalError(_DNS_FAILURE)

    def restore_the_resolver(seconds: float) -> None:
        monkeypatch.setattr(refresh_minutes, "engine", scratch_engine)

    monkeypatch.setattr(
        refresh_minutes,
        "engine",
        create_engine("postgresql://", creator=fail_the_lookup),
    )
    monkeypatch.setattr(refresh_minutes, "sleep", restore_the_resolver, raising=False)

    refresh_minutes.refresh_minutes(_NOW, True)

    [minutes_run] = _get_minutes_runs(scratch_session)
    assert minutes_run.status == RefreshRunStatus.SUCCEEDED
    assert alerts.messages == []


def test_a_drop_part_way_through_reruns_with_nothing_twice_and_no_lost_alert(
    scratch_session: Session,
    fake_parliament: FakeParliament,
    alerts: _AlertRecorder,
    outage: _Outage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def drop_at_the_first_fetch_of_the_second_file(
        file_url: str, max_retries: int = MAX_RETRIES
    ) -> object:
        is_first_fetch = file_url not in fake_parliament.minutes_file_calls
        response = fake_parliament.get_minutes_file_response(file_url, max_retries)
        if file_url == _build_file_url(_THIRD_DATE) and is_first_fetch:
            outage.proxy.cut()
            raise HansardGatewayError("the link dropped")
        return response

    for sitting_date in (_SECOND_DATE, _THIRD_DATE):
        _add_report(scratch_session, sitting_date, f"R{sitting_date.day}")
        _answer_file(fake_parliament, sitting_date, _PDF_FIXTURE.read_bytes())
    _list_dates(fake_parliament, [_SECOND_DATE, _THIRD_DATE])
    monkeypatch.setattr(
        minutes_step,
        "get_minutes_file_response",
        drop_at_the_first_fetch_of_the_second_file,
    )

    refresh_minutes.refresh_minutes(_NOW, True)

    assert fake_parliament.minutes_file_calls == [
        _build_file_url(_SECOND_DATE),
        _build_file_url(_THIRD_DATE),
        _build_file_url(_THIRD_DATE),
    ]
    assert _get_row_count(scratch_session, Minutes) == _FILE_COUNT
    [minutes_run] = _get_minutes_runs(scratch_session)
    assert minutes_run.status == RefreshRunStatus.SUCCEEDED
    assert [message.split(" need review")[0] for message in alerts.messages] == [
        "Minutes of 11 January 2018",
        "Minutes of 12 January 2018",
    ]


def test_a_lost_answer_to_the_run_rows_commit_leaves_one_row(
    scratch_session: Session,
    fake_parliament: FakeParliament,
    alerts: _AlertRecorder,
    outage: _Outage,
) -> None:
    _list_dates(fake_parliament, [])
    outage.proxy.commit_answers_to_lose.append(True)

    refresh_minutes.refresh_minutes(_NOW, True)

    assert len(outage.waits) == 1
    [minutes_run] = _get_minutes_runs(scratch_session)
    assert minutes_run.status == RefreshRunStatus.SUCCEEDED
    # NOTE: the first attempt asked Parliament nothing, so full retries stay
    assert fake_parliament.minutes_max_retries == [MAX_RETRIES]
    assert alerts.messages == []


def test_a_lost_answer_to_a_files_commit_keeps_its_review_alert(
    scratch_session: Session,
    fake_parliament: FakeParliament,
    alerts: _AlertRecorder,
    outage: _Outage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    build_file_fields = minutes_step._build_file_fields

    def lose_the_next_commit_answer(content: bytes, sitting_date: date) -> object:
        file_fields = build_file_fields(content, sitting_date)
        outage.proxy.commit_answers_to_lose.append(True)
        return file_fields

    _add_report(scratch_session, _SECOND_DATE, "R2")
    _list_dates(fake_parliament, [_SECOND_DATE])
    _answer_file(fake_parliament, _SECOND_DATE, _PDF_FIXTURE.read_bytes())
    monkeypatch.setattr(minutes_step, "_build_file_fields", lose_the_next_commit_answer)

    refresh_minutes.refresh_minutes(_NOW, True)

    assert len(outage.waits) == 1
    assert fake_parliament.minutes_file_calls == [_build_file_url(_SECOND_DATE)]
    assert _get_minutes(scratch_session, _SECOND_DATE).status == (
        MinutesStatus.NEEDS_REVIEW
    )
    [message] = alerts.messages
    assert message.startswith("Minutes of 11 January 2018 need review")


@pytest.mark.parametrize("is_dropped", [False, True])
def test_a_drop_before_a_files_commit_leaves_nothing_half_written(
    is_dropped: bool,
    scratch_session: Session,
    fake_parliament: FakeParliament,
    alerts: _AlertRecorder,
    outage: _Outage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store_divisions = minutes_step.populate_minutes_divisions
    drops: list[bool] = []
    rows_during_the_outage: list[tuple[MinutesStatus, int, int]] = []

    def store_divisions_then_drop(session: Session, minutes_id: int) -> object:
        review_note = store_divisions(session, minutes_id)
        if is_dropped and not drops:
            drops.append(True)
            outage.proxy.cut()
        return review_note

    def look_then_restore(seconds: float) -> None:
        rows_during_the_outage.append(
            (
                _get_minutes(scratch_session, _FIRST_DATE).status,
                _get_row_count(scratch_session, MinutesDivision),
                _get_row_count(scratch_session, DivisionVote),
            )
        )
        scratch_session.rollback()
        outage.proxy.restore()

    _seed_division_scenario(scratch_session, fake_parliament, monkeypatch)
    monkeypatch.setattr(
        minutes_step, "populate_minutes_divisions", store_divisions_then_drop
    )
    monkeypatch.setattr(refresh_minutes, "sleep", look_then_restore, raising=False)

    refresh_minutes.refresh_minutes(_NOW, True)

    assert rows_during_the_outage == (
        [(MinutesStatus.LISTED, 0, 0)] if is_dropped else []
    )
    assert (
        _get_minutes(scratch_session, _FIRST_DATE).status == MinutesStatus.TEXT_STORED
    )
    assert (
        _get_row_count(scratch_session, MinutesDivision) == _MINUTES_DIVISION_ROW_COUNT
    )
    assert _get_row_count(scratch_session, DivisionVote) == _VOTE_ROW_COUNT
    assert _get_row_count(scratch_session, MinutesRun) == 1
    assert alerts.messages == []


def test_a_drop_longer_than_the_limit_alerts_once_after_two_retries(
    scratch_session: Session,
    fake_parliament: FakeParliament,
    alerts: _AlertRecorder,
    outage: _Outage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(refresh_minutes, "sleep", outage.waits.append, raising=False)
    outage.proxy.cut()

    with pytest.raises(OperationalError):
        refresh_minutes.refresh_minutes(_NOW, True)

    first_wait, second_wait = outage.waits
    assert _is_between(first_wait, _FIRST_WAIT_RANGE)
    assert _is_between(second_wait, _SECOND_WAIT_RANGE)
    assert alerts.messages == [_RUN_FAILED]
    assert _get_row_count(scratch_session, MinutesRun) == 0
    assert fake_parliament.minutes_max_retries == []


def test_no_retry_starts_past_the_total_limit(
    alerts: _AlertRecorder, outage: _Outage, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        refresh_minutes, "_LAST_ATTEMPT_START_SECONDS", 400, raising=False
    )
    monkeypatch.setattr(refresh_minutes, "sleep", outage.waits.append, raising=False)
    outage.proxy.cut()

    with pytest.raises(OperationalError):
        refresh_minutes.refresh_minutes(_NOW, True)

    assert len(outage.waits) == 1
    assert alerts.messages == [_RUN_FAILED]


def test_a_network_that_keeps_dropping_sends_the_index_seven_times_at_most(
    scratch_session: Session,
    alerts: _AlertRecorder,
    outage: _Outage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sent_urls: list[str] = []

    def drop_the_link(url: str, **kwargs: object) -> None:
        sent_urls.append(url)
        outage.proxy.cut()
        raise requests.exceptions.ConnectionError("the link dropped")

    monkeypatch.setattr(requests, "get", drop_the_link)
    monkeypatch.setattr(CRAWL_PACER, "sleep", lambda seconds: None)

    with pytest.raises(OperationalError):
        refresh_minutes.refresh_minutes(_NOW, True)

    # NOTE: the 1s are the single sends of the two retries
    assert len(sent_urls) == (MAX_RETRIES + 1) + 1 + 1
    assert alerts.messages == [_RUN_FAILED]
    [minutes_run] = _get_minutes_runs(scratch_session)
    # NOTE: still RUNNING, because the database never came back to close it
    assert minutes_run.status == RefreshRunStatus.RUNNING


def _fail_with_a_bug(max_retries: int = MAX_RETRIES) -> None:
    raise RuntimeError("a bug")


@pytest.mark.parametrize(
    ("failure", "expected_error"),
    [
        ("bug", RuntimeError),
        ("bad password", OperationalError),
        ("403", HansardForbiddenError),
        ("bot challenge", None),
        ("Parliament down", None),
    ],
)
def test_a_failure_that_is_not_the_network_is_not_retried(
    failure: str,
    expected_error: Optional[type[Exception]],
    scratch_session: Session,
    scratch_engine: Engine,
    fake_parliament: FakeParliament,
    alerts: _AlertRecorder,
    outage: _Outage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if failure == "bug":
        monkeypatch.setattr(
            minutes_step, "get_minutes_index_response", _fail_with_a_bug
        )
    if failure == "bad password":
        monkeypatch.setattr(
            refresh_minutes,
            "engine",
            build_proxied_engine(scratch_engine, outage.proxy.port, "wrong password"),
        )
    if failure == "403":
        fake_parliament.minutes_index_error = HansardForbiddenError("403")
    if failure == "bot challenge":
        fake_parliament.minutes_index_status = 202
    if failure == "Parliament down":
        fake_parliament.minutes_index_error = HansardGatewayError("index down")

    if expected_error is None:
        refresh_minutes.refresh_minutes(_NOW, True)
        [minutes_run] = _get_minutes_runs(scratch_session)
        assert minutes_run.status == RefreshRunStatus.HALTED
    else:
        with pytest.raises(expected_error):
            refresh_minutes.refresh_minutes(_NOW, True)

    assert outage.waits == []
    assert len(alerts.messages) == 1


@pytest.mark.parametrize(
    ("message", "is_retried"),
    [
        (_DNS_FAILURE, True),
        ("could not connect to server: Connection refused", True),
        ("could not connect to server: Connection timed out", True),
        ("timeout expired", True),
        ('FATAL:  password authentication failed for user "x"', False),
        (
            'could not translate host name "typo" to address: Name or service not known',
            False,
        ),
        ("canceling statement due to statement timeout", False),
        ("SSL error: certificate verify failed", False),
    ],
)
def test_only_an_unreachable_database_counts_as_a_network_failure(
    message: str, is_retried: bool
) -> None:
    error = OperationalError("SELECT 1", {}, psycopg2.OperationalError(message))

    assert refresh_minutes._is_network_failure(error) is is_retried


@pytest.mark.parametrize(
    ("message", "is_retried"),
    [("connection already closed", True), ("cursor already closed", False)],
)
def test_a_disconnect_sqlalchemy_names_is_retried_unless_it_is_the_cursor(
    message: str, is_retried: bool
) -> None:
    error = OperationalError(
        "SELECT 1", {}, psycopg2.InterfaceError(message), connection_invalidated=True
    )

    assert refresh_minutes._is_network_failure(error) is is_retried


def test_a_missing_grant_is_not_a_network_failure() -> None:
    error = ProgrammingError("INSERT", {}, Exception("permission denied"))

    assert refresh_minutes._is_network_failure(error) is False
