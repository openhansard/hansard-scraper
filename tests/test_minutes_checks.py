import hashlib
import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Optional

import pytest
from loguru import logger
from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlmodel import Session, SQLModel, select

import populate.minutes as minutes_step
import refresh_minutes
from database.minutes import Minutes
from database.minutes_run import MinutesRun
from enums import MinutesFileFormat, MinutesStatus, RefreshRunStatus
from exceptions import HansardForbiddenError, HansardGatewayError
from gateway.http import MAX_RETRIES
from schemas.minutes_response import MinutesResponse
from services.refresh import SINGAPORE_TIMEZONE
from settings import settings
from tests.refresh_fixtures import build_live_index_page
from tests.refresh_role_grants import (
    get_grant_violations,
    get_role_grants,
    get_write_role_blocks,
)

_NOW = datetime(2027, 1, 5, 5, 30, tzinfo=SINGAPORE_TIMEZONE).astimezone(timezone.utc)
_FIRST_DATE = date(2018, 1, 10)
_SECOND_DATE = date(2018, 1, 11)
_FETCHED_AT = datetime(2026, 11, 20, tzinfo=timezone.utc)
_PDF_CONTENT = b"%PDF-1.7 minutes"
_ACTION_ID = "6069bddf2d7f53b333a522add9bf4d72658134571a"
_ACTION_SCRIPT = f'let i=(0,l.createServerReference)("{_ACTION_ID}",l.callServer,void 0,l.findSourceMapURL,"searchVoting");'
_SCRIPT_TAGS = (
    '<script src="/_next/static/chunks/886-a.js" async=""></script>'
    '<script src="https://assets.example/wogaa.js"></script>'
    '<script src="/_next/static/chunks/webpack-b.js" async=""></script>'
)
_TABLE_NAMES = frozenset(table.name for table in SQLModel.metadata.sorted_tables)


def _build_file_id(sitting_date: date) -> str:
    return f"file-{sitting_date.isoformat()}"


def _build_file_url(sitting_date: date) -> str:
    return f"{settings.minutes_media_url}/{_build_file_id(sitting_date)}/VP.pdf"


def _build_listed_row(
    sitting_date: date, file_id: str, uploaded_on: str = "2025-12-10T08:00:00.000Z"
) -> dict:
    return {
        "date": f"{sitting_date.isoformat()}T12:00:00",
        "report": {"id": file_id, "uploaded_on": uploaded_on},
    }


def _build_response(url: str, status_code: int, content: bytes) -> MinutesResponse:
    return MinutesResponse(
        url=url,
        status_code=status_code,
        content=content,
        waf_action=None,
        cache_status=None,
    )


@dataclass
class _FakeMinutesSite:
    listed_rows: list[dict] = field(default_factory=list)
    filter_count: int = -1
    script_status_code: int = 200
    file_status_code: int = 200
    file_content: bytes = _PDF_CONTENT
    file_error: Optional[Exception] = None
    calls: list[str] = field(default_factory=list)

    def get_minutes_index_response(
        self, max_retries: int = MAX_RETRIES
    ) -> MinutesResponse:
        self.calls.append("page")
        page = build_live_index_page([]) + _SCRIPT_TAGS
        return _build_response(settings.minutes_index_url, 200, page.encode("utf-8"))

    def get_minutes_script_response(self, script_url: str) -> MinutesResponse:
        self.calls.append(script_url.rsplit("/", 1)[-1])
        script = _ACTION_SCRIPT if script_url.endswith("886-a.js") else "var a;"
        return _build_response(
            script_url, self.script_status_code, script.encode("utf-8")
        )

    def get_minutes_full_index_response(self, action_id: str) -> MinutesResponse:
        assert action_id == _ACTION_ID
        self.calls.append("full index")
        filter_count = (
            len(self.listed_rows) if self.filter_count < 0 else self.filter_count
        )
        rows_text = json.dumps(
            {"meta": {"filter_count": filter_count}, "data": self.listed_rows}
        )
        answer = f'0:{{"a":"$@1"}}\n1:{rows_text}\n'
        return _build_response(settings.minutes_index_url, 200, answer.encode("utf-8"))

    def get_minutes_file_response(
        self, file_url: str, max_retries: int = MAX_RETRIES
    ) -> MinutesResponse:
        self.calls.append(file_url)
        if self.file_error is not None:
            raise self.file_error
        return _build_response(file_url, self.file_status_code, self.file_content)


@dataclass(frozen=True)
class _AlertRecorder:
    messages: list[str] = field(default_factory=list)

    def send_telegram_message(self, bot_token: str, chat_id: str, text: str) -> None:
        self.messages.append(text)


@pytest.fixture(autouse=True)
def minutes_site(monkeypatch: pytest.MonkeyPatch) -> _FakeMinutesSite:
    fake_minutes_site = _FakeMinutesSite()
    for name in (
        "get_minutes_index_response",
        "get_minutes_script_response",
        "get_minutes_full_index_response",
        "get_minutes_file_response",
    ):
        monkeypatch.setattr(minutes_step, name, getattr(fake_minutes_site, name))
    return fake_minutes_site


@pytest.fixture(autouse=True)
def alerts(monkeypatch: pytest.MonkeyPatch) -> _AlertRecorder:
    alert_recorder = _AlertRecorder()
    monkeypatch.setattr(
        refresh_minutes, "send_telegram_message", alert_recorder.send_telegram_message
    )
    monkeypatch.setattr(settings, "telegram_bot_token", "test-bot-token")
    monkeypatch.setattr(settings, "telegram_chat_id", "test-chat")
    return alert_recorder


@pytest.fixture(autouse=True)
def engines(scratch_engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(refresh_minutes, "engine", scratch_engine)
    monkeypatch.setattr(
        refresh_minutes,
        "build_read_only_engine",
        lambda database_url: scratch_engine.execution_options(postgresql_readonly=True),
    )


@pytest.fixture
def logged_messages() -> Iterator[list[str]]:
    messages: list[str] = []
    sink_id = logger.add(lambda message: messages.append(message.record["message"]))
    yield messages
    logger.remove(sink_id)


def _add_minutes(
    session: Session, sitting_date: date, file_url: Optional[str] = None
) -> None:
    session.add(
        Minutes(
            sitting_date=sitting_date,
            status=MinutesStatus.TEXT_STORED,
            file_url=_build_file_url(sitting_date) if file_url is None else file_url,
            file_format=MinutesFileFormat.PDF,
            size_bytes=len(_PDF_CONTENT),
            sha256=hashlib.sha256(_PDF_CONTENT).hexdigest(),
            fetched_at=_FETCHED_AT,
        )
    )
    session.commit()


def _add_earlier_run(
    session: Session, status: RefreshRunStatus = RefreshRunStatus.SUCCEEDED
) -> None:
    session.add(MinutesRun(started_at=_NOW - timedelta(days=1), status=status))
    session.commit()


def test_a_stored_file_that_opens_as_stored_sends_nothing(
    scratch_session: Session,
    minutes_site: _FakeMinutesSite,
    alerts: _AlertRecorder,
) -> None:
    _add_minutes(scratch_session, _FIRST_DATE)
    _add_earlier_run(scratch_session)

    refresh_minutes.refresh_minutes(_NOW, True)

    assert minutes_site.calls == ["page", _build_file_url(_FIRST_DATE)]
    assert alerts.messages == []


@pytest.mark.parametrize(
    "file_status_code, file_content, reason",
    [
        (404, b"", "the file answered 404 (x-amzn-waf-action: None, x-cache: None)"),
        (200, b"<html>gone</html>", "the answer is neither a PDF nor a Word file"),
        (
            200,
            b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1",
            "the file is WORD, stored as PDF",
        ),
        (200, _PDF_CONTENT + b"x", "the file is 17 bytes, stored as 16"),
        (
            200,
            _PDF_CONTENT[:-1] + b"x",
            "the file's SHA-256 differs from the stored one",
        ),
    ],
)
def test_a_stored_file_that_does_not_open_as_stored_alerts(
    file_status_code: int,
    file_content: bytes,
    reason: str,
    scratch_session: Session,
    minutes_site: _FakeMinutesSite,
    alerts: _AlertRecorder,
) -> None:
    _add_minutes(scratch_session, _FIRST_DATE)
    _add_earlier_run(scratch_session)
    minutes_site.file_status_code = file_status_code
    minutes_site.file_content = file_content

    refresh_minutes.refresh_minutes(_NOW, True)

    assert alerts.messages == [
        f"The stored minutes file of 10 January 2018 did not open as stored: {reason}. {_build_file_url(_FIRST_DATE)}"
    ]


@pytest.mark.parametrize(
    "file_error, reason",
    [
        (HansardGatewayError("down"), "the request failed"),
        (HansardForbiddenError("403"), "Parliament answered 403"),
    ],
)
def test_a_stored_file_request_that_raises_alerts(
    file_error: Exception,
    reason: str,
    scratch_session: Session,
    minutes_site: _FakeMinutesSite,
    alerts: _AlertRecorder,
) -> None:
    _add_minutes(scratch_session, _FIRST_DATE)
    _add_earlier_run(scratch_session)
    minutes_site.file_error = file_error

    refresh_minutes.refresh_minutes(_NOW, True)

    [message] = alerts.messages
    assert f"did not open as stored: {reason}." in message


def test_each_night_opens_the_next_stored_file_and_skips_a_row_never_read(
    scratch_session: Session, minutes_site: _FakeMinutesSite
) -> None:
    _add_minutes(scratch_session, _FIRST_DATE)
    scratch_session.add(
        Minutes(
            sitting_date=date(2018, 1, 9),
            status=MinutesStatus.LISTED,
            file_url=_build_file_url(date(2018, 1, 9)),
            file_format=MinutesFileFormat.PDF,
        )
    )
    scratch_session.commit()
    _add_minutes(scratch_session, _SECOND_DATE)
    _add_earlier_run(scratch_session)

    for night in range(3):
        refresh_minutes.refresh_minutes(_NOW + timedelta(days=night), True)

    opened = [call for call in minutes_site.calls if call != "page"]
    assert set(opened[:2]) == {
        _build_file_url(_FIRST_DATE),
        _build_file_url(_SECOND_DATE),
    }
    assert opened[2] == opened[0]


def test_the_first_succeeded_run_of_the_month_compares_the_index_once(
    scratch_session: Session,
    minutes_site: _FakeMinutesSite,
    alerts: _AlertRecorder,
) -> None:
    _add_minutes(scratch_session, _FIRST_DATE)
    _add_earlier_run(scratch_session, RefreshRunStatus.HALTED)
    minutes_site.listed_rows = [
        _build_listed_row(_FIRST_DATE, _build_file_id(_FIRST_DATE))
    ]

    refresh_minutes.refresh_minutes(_NOW, True)
    refresh_minutes.refresh_minutes(_NOW + timedelta(days=1), True)

    assert minutes_site.calls == [
        "page",
        "page",
        "webpack-b.js",
        "886-a.js",
        "full index",
        _build_file_url(_FIRST_DATE),
        "page",
        _build_file_url(_FIRST_DATE),
    ]
    assert alerts.messages == []


def test_a_changed_file_id_alerts(
    scratch_session: Session,
    minutes_site: _FakeMinutesSite,
    alerts: _AlertRecorder,
) -> None:
    _add_minutes(scratch_session, _FIRST_DATE)
    minutes_site.listed_rows = [_build_listed_row(_FIRST_DATE, "file-edited")]

    refresh_minutes.refresh_minutes(_NOW, True)

    assert alerts.messages == [
        "Parliament's minutes index differs from the stored files on 1 sitting dates: "
        "10 January 2018 (another file listed, id file-edited). Nothing was changed."
    ]


def test_every_kind_of_index_difference_is_listed(
    scratch_session: Session,
    minutes_site: _FakeMinutesSite,
    logged_messages: list[str],
    alerts: _AlertRecorder,
) -> None:
    uploaded_again_date = date(2018, 1, 12)
    unstored_date = date(2018, 1, 15)
    twice_listed_date = date(2018, 1, 16)
    _add_minutes(scratch_session, _FIRST_DATE)
    _add_minutes(scratch_session, _SECOND_DATE)
    _add_minutes(scratch_session, uploaded_again_date)
    _add_minutes(scratch_session, twice_listed_date)
    minutes_site.listed_rows = [
        _build_listed_row(_FIRST_DATE, _build_file_id(_FIRST_DATE)),
        _build_listed_row(
            uploaded_again_date,
            _build_file_id(uploaded_again_date),
            "2026-12-01T09:00:00.000Z",
        ),
        _build_listed_row(unstored_date, _build_file_id(unstored_date)),
        _build_listed_row(twice_listed_date, _build_file_id(twice_listed_date)),
        _build_listed_row(twice_listed_date, "file-second"),
    ]

    refresh_minutes.log_minutes_index_differences()

    assert logged_messages == [
        "2018-01-11: no longer listed",
        "2018-01-12: uploaded again on 2026-12-01, after the stored copy was read",
        "2018-01-15: listed, with no file stored",
        "2018-01-16: 2 files listed",
        "Minutes index: 4 sitting dates differ",
    ]
    assert alerts.messages == []
    assert scratch_session.exec(select(MinutesRun)).all() == []


@pytest.mark.parametrize(
    "script_status_code, filter_count, reason",
    [
        (
            202,
            -1,
            "A minutes index script answered 202 (x-amzn-waf-action: None, x-cache: None)",
        ),
        (200, 626, "The whole minutes index holds 1 of 626 rows"),
    ],
)
def test_an_index_that_cannot_be_compared_alerts_and_opens_no_file(
    script_status_code: int,
    filter_count: int,
    reason: str,
    scratch_session: Session,
    minutes_site: _FakeMinutesSite,
    alerts: _AlertRecorder,
) -> None:
    _add_minutes(scratch_session, _FIRST_DATE)
    minutes_site.script_status_code = script_status_code
    minutes_site.filter_count = filter_count
    minutes_site.listed_rows = [
        _build_listed_row(_FIRST_DATE, _build_file_id(_FIRST_DATE))
    ]

    refresh_minutes.refresh_minutes(_NOW, True)

    assert alerts.messages == [
        f"Minutes index not compared: {reason}. Run python refresh_minutes.py --check-index to try again."
    ]
    assert _build_file_url(_FIRST_DATE) not in minutes_site.calls


def test_a_check_that_breaks_alerts_and_leaves_the_run_succeeded(
    scratch_session: Session,
    alerts: _AlertRecorder,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_with_a_host_name(
        file_url: str, max_retries: int = MAX_RETRIES
    ) -> MinutesResponse:
        raise RuntimeError("connection to db.example.test failed")

    _add_minutes(scratch_session, _FIRST_DATE)
    _add_earlier_run(scratch_session)
    monkeypatch.setattr(
        minutes_step, "get_minutes_file_response", fail_with_a_host_name
    )

    with pytest.raises(RuntimeError):
        refresh_minutes.refresh_minutes(_NOW, True)

    assert alerts.messages == ["Hansard minutes run failed. RuntimeError"]
    scratch_session.expire_all()
    assert [
        minutes_run.status
        for minutes_run in scratch_session.exec(select(MinutesRun)).all()
    ] == [RefreshRunStatus.SUCCEEDED, RefreshRunStatus.SUCCEEDED]


def test_the_checks_only_read_and_pass_the_write_role_grants(
    scratch_engine: Engine,
    scratch_session: Session,
    minutes_site: _FakeMinutesSite,
) -> None:
    _add_minutes(scratch_session, _FIRST_DATE)
    minutes_site.listed_rows = [
        _build_listed_row(_FIRST_DATE, _build_file_id(_FIRST_DATE))
    ]
    statements: list[str] = []

    def record_statement(
        connection: object,
        cursor: object,
        statement: str,
        parameters: object,
        context: object,
        is_many: bool,
    ) -> None:
        statements.append(statement)

    event.listen(scratch_engine, "before_cursor_execute", record_statement)
    try:
        refresh_minutes.refresh_minutes(_NOW, True)
    finally:
        event.remove(scratch_engine, "before_cursor_execute", record_statement)

    assert "full index" in minutes_site.calls
    assert (
        get_grant_violations(
            statements, _TABLE_NAMES, get_role_grants(get_write_role_blocks()[0])
        )
        == []
    )
