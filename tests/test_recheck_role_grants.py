from collections.abc import Iterator
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import Connection, Engine, event
from sqlmodel import Session, SQLModel

import populate.report_rechecks as report_rechecks
from crud.recheck_run import CRUDRecheckRun
from database.recheck_run import RecheckRun
from enums import RefreshRunStatus
from services.refresh import SINGAPORE_TIMEZONE
from settings import settings
from tests.refresh_fixtures import FakeParliament, seed_stored_sitting
from tests.refresh_role_grants import (
    RoleGrants,
    get_grant_violations,
    get_role_grants,
    get_write_role_blocks,
)

_TABLE_NAMES = frozenset(table.name for table in SQLModel.metadata.sorted_tables)
_DAYS_AFTER_STORED_SITTING = 2
_SINGAPORE_RUN_HOUR = 2
_SINGAPORE_RUN_MINUTE = 30
_STALE_RUN_HOURS = 13
_CORRECTION = "<p>Corrected.</p>"
_RECHECK_STATEMENT_STARTS = (
    "INSERT INTO recheck_run ",
    "UPDATE recheck_run SET",
    "INSERT INTO report_recheck ",
)
_REPORT_RECHECK_UPDATE_PRIVILEGE = "UPDATE report_recheck"


class _StatementRecorder:
    def __init__(self):
        self.statements: list[str] = []

    def record_statement(
        self,
        connection: Connection,
        cursor: object,
        statement: str,
        parameters: object,
        context: object,
        is_many: bool,
    ) -> None:
        self.statements.append(statement)


@pytest.fixture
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
    monkeypatch.setattr(settings, "telegram_bot_token", None)
    monkeypatch.setattr(settings, "telegram_chat_id", None)
    monkeypatch.setattr(settings, "healthchecks_recheck_ping_url", None)
    return fake_parliament


@pytest.fixture
def recorded_recheck_statements(
    scratch_engine: Engine,
    scratch_session: Session,
    fake_parliament: FakeParliament,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[list[str]]:
    seed_stored_sitting(scratch_session)
    report_ids = sorted(
        search_result["reportId"]
        for search_result in fake_parliament.stored_search_results
    )
    changed_topic = fake_parliament.report_id_to_topic[report_ids[0]]
    fake_parliament.report_id_to_topic[report_ids[0]] = {
        "resultHTML": {
            "content": f"{changed_topic['resultHTML']['content']}{_CORRECTION}"
        }
    }
    fake_parliament.report_id_to_topic[report_ids[-1]] = {}
    run_date = fake_parliament.stored_sitting_date + timedelta(
        days=_DAYS_AFTER_STORED_SITTING
    )
    now = datetime(
        run_date.year,
        run_date.month,
        run_date.day,
        _SINGAPORE_RUN_HOUR,
        _SINGAPORE_RUN_MINUTE,
        tzinfo=SINGAPORE_TIMEZONE,
    ).astimezone(timezone.utc)
    monkeypatch.setattr(report_rechecks, "_get_utc_now", lambda: now)
    CRUDRecheckRun(scratch_session).create(
        RecheckRun(started_at=now - timedelta(hours=_STALE_RUN_HOURS))
    )
    recorder = _StatementRecorder()
    event.listen(scratch_engine, "before_cursor_execute", recorder.record_statement)
    try:
        status = report_rechecks.populate_report_rechecks(scratch_session, now)
    finally:
        event.remove(scratch_engine, "before_cursor_execute", recorder.record_statement)
    assert status == RefreshRunStatus.SUCCEEDED
    yield recorder.statements


def _get_role_grants() -> RoleGrants:
    return get_role_grants(get_write_role_blocks()[0])


def test_the_run_sends_the_statements_the_grants_must_cover(
    recorded_recheck_statements: list[str],
) -> None:
    for statement_start in _RECHECK_STATEMENT_STARTS:
        assert any(
            statement.startswith(statement_start)
            for statement in recorded_recheck_statements
        )
    assert any(
        "FROM recheck_run" in statement and "FOR UPDATE" in statement
        for statement in recorded_recheck_statements
    )
    assert any(
        "FROM report_recheck" in statement for statement in recorded_recheck_statements
    )


def test_the_run_statements_pass_the_grants_in_the_doc(
    recorded_recheck_statements: list[str],
) -> None:
    assert (
        get_grant_violations(
            recorded_recheck_statements, _TABLE_NAMES, _get_role_grants()
        )
        == []
    )


def test_dropping_finished_at_from_the_column_grant_fails(
    recorded_recheck_statements: list[str],
) -> None:
    role_grants = _get_role_grants()
    weakened_grants = replace(
        role_grants,
        column_privileges=role_grants.column_privileges
        - {"UPDATE recheck_run.finished_at"},
    )

    violations = get_grant_violations(
        recorded_recheck_statements, _TABLE_NAMES, weakened_grants
    )

    assert "UPDATE on recheck_run.finished_at" in violations


def test_the_doc_grants_no_update_on_report_recheck() -> None:
    role_grants = _get_role_grants()

    assert _REPORT_RECHECK_UPDATE_PRIVILEGE not in role_grants.table_privileges
    assert not any(
        column_privilege.startswith(f"{_REPORT_RECHECK_UPDATE_PRIVILEGE}.")
        for column_privilege in role_grants.column_privileges
    )
