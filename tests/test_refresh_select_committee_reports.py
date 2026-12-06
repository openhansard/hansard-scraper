import json
import re
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Optional

import pytest
from loguru import logger
from pydantic import ValidationError
from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlmodel import Session, SQLModel, func, select

import populate.select_committee_reports as select_committee_step
import refresh_select_committee_reports
from crud.select_committee_report import CRUDSelectCommitteeReport
from crud.select_committee_report_bill import CRUDSelectCommitteeReportBill
from database.select_committee_report import SelectCommitteeReport
from database.select_committee_report_bill import SelectCommitteeReportBill
from enums import ReportType, SelectCommitteeLinkRule
from exceptions import (
    HansardHandKeptEntryError,
    HansardSelectCommitteeListUnavailableError,
    HansardSettingError,
)
from schemas.hand_kept_select_committee_report import HandKeptSelectCommitteeReport
from schemas.select_committee_search_response import SelectCommitteeSearchRow
from settings import settings
from tests.bill_seed import seed_bill_report, seed_stored_bill
from tests.refresh_role_grants import (
    get_grant_violations,
    get_role_grants,
    get_write_role_blocks,
)

_NOW = datetime(2026, 11, 30, 1, 0, tzinfo=timezone.utc)
_REPOSITORY_ROOT = Path(__file__).parent.parent
_CONFIGURE_COMMAND_MAPPERS = "import refresh_select_committee_reports; from sqlalchemy.orm import configure_mappers; configure_mappers()"
_BOT_TOKEN = "test-bot-token"
_CHAT_ID = "test-chat"
_FIRST_SITTING = datetime(1989, 3, 1)
_LAST_SITTING = datetime(1989, 6, 1)
_PRESENTATION_DATE = "15-09-1989"
_LUXURY_TAX_TITLE = "Luxury Tax Bill"
_CUSTOMS_TITLE = "Customs (Amendment) Bill"
_LUXURY_TAX_SPRS_REPORT_ID = "luxury-first"
_CUSTOMS_SPRS_REPORT_ID = "customs-first"
_LUXURY_TAX_REPORT_ID = 296
_LUXURY_TAX_REPORT_TITLE = "REPORT OF THE SELECT COMMITTEE ON THE LUXURY TAX BILL"
_TWO_BILL_REPORT_ID = 184
_TWO_BILL_REPORT_TITLE = (
    "REPORT OF THE SELECT COMMITTEE ON THE LUXURY TAX BILL AND CUSTOMS (AMENDMENT) BILL"
)
_EVIDENCE_REPORT_ID = 199
_EVIDENCE_REPORT_TITLE = (
    "WRITTEN REPRESENTATIONS AND ORAL EVIDENCE SUBMITTED TO THE SELECT COMMITTEE "
    "ON THE EMPLOYMENT (AMENDMENT) BILL BILL NO. 22/721"
)
_NEW_UNLINKED_REPORT_ID = 400
_NEW_UNLINKED_REPORT_TITLE = "REPORT OF THE SELECT COMMITTEE ON THE HARBOUR BOARD BILL"
_SKIPPED_MESSAGE_START = "Select Committee list not read:"
_TABLE_NAMES = frozenset(table.name for table in SQLModel.metadata.sorted_tables)
_WRITE_STATEMENT_STARTS = (
    "INSERT INTO select_committee_report ",
    "INSERT INTO select_committee_report_bill ",
)
_STATEMENT_VERB_PATTERN = re.compile(
    r"^\s*(SELECT|INSERT|UPDATE|DELETE|TRUNCATE|GRANT)\b", re.IGNORECASE
)
_FORBIDDEN_VERBS = frozenset({"DELETE", "TRUNCATE", "GRANT"})


@dataclass(frozen=True)
class _AlertRecorder:
    messages: list[str] = field(default_factory=list)

    def send_telegram_message(self, bot_token: str, chat_id: str, text: str) -> None:
        self.messages.append(text)


class _StatementRecorder:
    def __init__(self):
        self.statements: list[str] = []

    def record_statement(
        self,
        connection: object,
        cursor: object,
        statement: str,
        parameters: object,
        context: object,
        is_many: bool,
    ) -> None:
        self.statements.append(statement)


@dataclass
class _FakeList:
    search_rows: list[SelectCommitteeSearchRow] = field(default_factory=list)
    error: Optional[Exception] = None
    to_dates: list[date] = field(default_factory=list)

    def get_select_committee_search_rows(
        self, to_date: date
    ) -> list[SelectCommitteeSearchRow]:
        self.to_dates.append(to_date)
        if self.error is not None:
            raise self.error
        return self.search_rows


@pytest.fixture(autouse=True)
def alerts(monkeypatch: pytest.MonkeyPatch) -> _AlertRecorder:
    alert_recorder = _AlertRecorder()
    monkeypatch.setattr(
        refresh_select_committee_reports,
        "send_telegram_message",
        alert_recorder.send_telegram_message,
    )
    monkeypatch.setattr(settings, "telegram_bot_token", _BOT_TOKEN)
    monkeypatch.setattr(settings, "telegram_chat_id", _CHAT_ID)
    return alert_recorder


@pytest.fixture(autouse=True)
def engines(scratch_engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(refresh_select_committee_reports, "engine", scratch_engine)
    monkeypatch.setattr(
        refresh_select_committee_reports,
        "build_read_only_engine",
        lambda database_url: scratch_engine.execution_options(postgresql_readonly=True),
    )


@pytest.fixture(autouse=True)
def no_hand_kept_entries(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_hand_kept_entries(monkeypatch, [])


@pytest.fixture
def fake_list(monkeypatch: pytest.MonkeyPatch) -> _FakeList:
    fake_list = _FakeList()
    monkeypatch.setattr(
        refresh_select_committee_reports,
        "get_select_committee_search_rows",
        fake_list.get_select_committee_search_rows,
    )
    return fake_list


@pytest.fixture
def logged_messages() -> Iterator[list[str]]:
    messages: list[str] = []
    sink_id = logger.add(lambda message: messages.append(message.record["message"]))
    yield messages
    logger.remove(sink_id)


def _set_hand_kept_entries(
    monkeypatch: pytest.MonkeyPatch,
    hand_kept_entries: list[HandKeptSelectCommitteeReport],
) -> None:
    monkeypatch.setattr(
        select_committee_step,
        "get_hand_kept_select_committee_reports",
        lambda: hand_kept_entries,
    )


def _build_search_row(report_id: int, report_title: str) -> SelectCommitteeSearchRow:
    return SelectCommitteeSearchRow.model_validate(
        {
            "reportId": report_id,
            "reportTitle": report_title,
            "presentationDate": _PRESENTATION_DATE,
            "parlText": "Seventh Parliament",
            "sessionText": "1",
        }
    )


def _build_hand_kept_entry(
    bill_title: str, bill_first_report_id: str
) -> HandKeptSelectCommitteeReport:
    return HandKeptSelectCommitteeReport(
        parliament_report_id=_TWO_BILL_REPORT_ID,
        bill_title=bill_title,
        bill_first_report_id=bill_first_report_id,
        reason="The title names two Bills.",
    )


def _seed_bill(session: Session, title: str, sprs_report_id: str) -> int:
    report_id = seed_bill_report(
        session,
        sprs_report_id,
        ReportType.BILL_INTRODUCTION,
        _FIRST_SITTING,
        title,
        ["Bill read a First time."],
    )
    return seed_stored_bill(
        session, title, [report_id], _FIRST_SITTING, _LAST_SITTING, False, None
    )


def _store_report(session: Session, report_id: int, report_title: str) -> int:
    select_committee_report = SelectCommitteeReport(
        parliament_report_id=report_id,
        printed_title=report_title,
        presentation_date=date(1989, 9, 15),
        printed_parliament="Seventh Parliament",
        printed_session="1",
    )
    CRUDSelectCommitteeReport(session).add_many([select_committee_report])
    session.commit()
    assert select_committee_report.id is not None
    return select_committee_report.id


def _get_row_count(session: Session, table: type[SQLModel]) -> int:
    session.expire_all()
    return session.exec(select(func.count()).select_from(table)).one()


def test_a_dry_run_reads_logs_and_writes_nothing(
    scratch_session: Session,
    fake_list: _FakeList,
    alerts: _AlertRecorder,
    logged_messages: list[str],
) -> None:
    _seed_bill(scratch_session, _LUXURY_TAX_TITLE, _LUXURY_TAX_SPRS_REPORT_ID)
    fake_list.search_rows = [
        _build_search_row(_LUXURY_TAX_REPORT_ID, _LUXURY_TAX_REPORT_TITLE)
    ]

    refresh_select_committee_reports.refresh_select_committee_reports(_NOW, False)

    assert fake_list.to_dates == [date(2026, 11, 30)]
    assert _get_row_count(scratch_session, SelectCommitteeReport) == 0
    assert _get_row_count(scratch_session, SelectCommitteeReportBill) == 0
    assert alerts.messages == []
    assert logged_messages[-1] == "Dry run: nothing written"


def test_a_commit_run_stores_the_report_links_it_and_alerts_the_link(
    scratch_session: Session, fake_list: _FakeList, alerts: _AlertRecorder
) -> None:
    bill_id = _seed_bill(scratch_session, _LUXURY_TAX_TITLE, _LUXURY_TAX_SPRS_REPORT_ID)
    fake_list.search_rows = [
        _build_search_row(_LUXURY_TAX_REPORT_ID, _LUXURY_TAX_REPORT_TITLE)
    ]

    refresh_select_committee_reports.refresh_select_committee_reports(_NOW, True)

    report_rows = CRUDSelectCommitteeReport(scratch_session).get_rows()
    assert [report_row.parliament_report_id for report_row in report_rows] == [
        _LUXURY_TAX_REPORT_ID
    ]
    assert [
        (link_row.select_committee_report_id, link_row.bill_id, link_row.rule)
        for link_row in CRUDSelectCommitteeReportBill(scratch_session).get_rows()
    ] == [(report_rows[0].id, bill_id, SelectCommitteeLinkRule.TITLE_DATE)]
    assert len(alerts.messages) == 1
    assert f"report {_LUXURY_TAX_REPORT_ID} " in alerts.messages[0]
    assert f"to {_LUXURY_TAX_TITLE} by TITLE_DATE" in alerts.messages[0]


def test_a_second_commit_run_changes_nothing_and_sends_no_alert(
    scratch_session: Session, fake_list: _FakeList, alerts: _AlertRecorder
) -> None:
    _seed_bill(scratch_session, _LUXURY_TAX_TITLE, _LUXURY_TAX_SPRS_REPORT_ID)
    fake_list.search_rows = [
        _build_search_row(_LUXURY_TAX_REPORT_ID, _LUXURY_TAX_REPORT_TITLE)
    ]

    refresh_select_committee_reports.refresh_select_committee_reports(_NOW, True)
    refresh_select_committee_reports.refresh_select_committee_reports(_NOW, True)

    assert _get_row_count(scratch_session, SelectCommitteeReport) == 1
    assert _get_row_count(scratch_session, SelectCommitteeReportBill) == 1
    assert len(alerts.messages) == 1


def test_a_new_report_with_no_bill_alerts_and_an_older_unlinked_report_does_not(
    scratch_session: Session, fake_list: _FakeList, alerts: _AlertRecorder
) -> None:
    _store_report(scratch_session, _EVIDENCE_REPORT_ID, _EVIDENCE_REPORT_TITLE)
    fake_list.search_rows = [
        _build_search_row(_EVIDENCE_REPORT_ID, _EVIDENCE_REPORT_TITLE),
        _build_search_row(_NEW_UNLINKED_REPORT_ID, _NEW_UNLINKED_REPORT_TITLE),
    ]

    refresh_select_committee_reports.refresh_select_committee_reports(_NOW, True)

    assert [
        report_row.parliament_report_id
        for report_row in CRUDSelectCommitteeReport(scratch_session).get_rows()
    ] == [_EVIDENCE_REPORT_ID, _NEW_UNLINKED_REPORT_ID]
    assert _get_row_count(scratch_session, SelectCommitteeReportBill) == 0
    assert alerts.messages == [
        f"Select Committee reports stored with no Bill: report {_NEW_UNLINKED_REPORT_ID} "
        f"({_NEW_UNLINKED_REPORT_TITLE}). Add each to "
        "data/hand_kept_select_committee_reports.json if it belongs to a Bill."
    ]


def test_a_list_answer_of_202_alerts_the_skip_text_and_writes_nothing(
    scratch_session: Session, fake_list: _FakeList, alerts: _AlertRecorder
) -> None:
    fake_list.error = HansardSelectCommitteeListUnavailableError(
        "The Select Committee list answered 202 for page 1"
    )

    refresh_select_committee_reports.refresh_select_committee_reports(_NOW, True)

    assert _get_row_count(scratch_session, SelectCommitteeReport) == 0
    assert _get_row_count(scratch_session, SelectCommitteeReportBill) == 0
    assert len(alerts.messages) == 1
    assert alerts.messages[0].startswith(_SKIPPED_MESSAGE_START)


def test_an_unexpected_failure_alerts_its_type_and_propagates(
    scratch_session: Session, fake_list: _FakeList, alerts: _AlertRecorder
) -> None:
    fake_list.error = RuntimeError("db.example.test")

    with pytest.raises(RuntimeError):
        refresh_select_committee_reports.refresh_select_committee_reports(_NOW, True)

    assert alerts.messages == ["Select Committee report run failed. RuntimeError"]


def _write_listing_file(listing_file: Path) -> None:
    listing_file.write_text(
        json.dumps(
            [
                {
                    "reportId": _LUXURY_TAX_REPORT_ID,
                    "reportTitle": _LUXURY_TAX_REPORT_TITLE,
                    "presentationDate": _PRESENTATION_DATE,
                    "parlText": "Seventh Parliament",
                    "sessionText": "1",
                    "reportPath": "unread-extra-field",
                }
            ]
        )
    )


def test_a_listing_file_commit_run_links_without_fetching_or_telegram(
    scratch_session: Session,
    fake_list: _FakeList,
    alerts: _AlertRecorder,
    logged_messages: list[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(settings, "telegram_bot_token", None)
    monkeypatch.setattr(settings, "telegram_chat_id", None)
    listing_file = tmp_path / "list.json"
    _write_listing_file(listing_file)
    _seed_bill(scratch_session, _LUXURY_TAX_TITLE, _LUXURY_TAX_SPRS_REPORT_ID)

    refresh_select_committee_reports.refresh_select_committee_reports(
        _NOW, True, listing_file
    )

    assert fake_list.to_dates == []
    assert _get_row_count(scratch_session, SelectCommitteeReport) == 1
    assert _get_row_count(scratch_session, SelectCommitteeReportBill) == 1
    assert alerts.messages == []
    assert any(str(listing_file) in message for message in logged_messages)


def test_a_listing_file_dry_run_writes_nothing(
    scratch_session: Session, fake_list: _FakeList, tmp_path: Path
) -> None:
    listing_file = tmp_path / "list.json"
    _write_listing_file(listing_file)

    refresh_select_committee_reports.refresh_select_committee_reports(
        _NOW, False, listing_file
    )

    assert fake_list.to_dates == []
    assert _get_row_count(scratch_session, SelectCommitteeReport) == 0


def test_a_bad_listing_file_raises_with_no_alert(
    scratch_session: Session, alerts: _AlertRecorder, tmp_path: Path
) -> None:
    listing_file = tmp_path / "list.json"
    listing_file.write_text("[{}]")

    with pytest.raises(ValidationError):
        refresh_select_committee_reports.refresh_select_committee_reports(
            _NOW, True, listing_file
        )

    assert alerts.messages == []
    assert _get_row_count(scratch_session, SelectCommitteeReport) == 0


@pytest.mark.parametrize("unset_setting", ["telegram_bot_token", "telegram_chat_id"])
def test_a_commit_run_refuses_while_a_telegram_setting_is_unset(
    unset_setting: str,
    scratch_session: Session,
    fake_list: _FakeList,
    alerts: _AlertRecorder,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, unset_setting, None)
    fake_list.search_rows = [
        _build_search_row(_LUXURY_TAX_REPORT_ID, _LUXURY_TAX_REPORT_TITLE)
    ]

    with pytest.raises(HansardSettingError, match=unset_setting.upper()):
        refresh_select_committee_reports.refresh_select_committee_reports(_NOW, True)

    assert fake_list.to_dates == []
    assert _get_row_count(scratch_session, SelectCommitteeReport) == 0
    assert alerts.messages == []


def test_a_stale_hand_kept_entry_raises_and_writes_nothing(
    scratch_session: Session,
    fake_list: _FakeList,
    alerts: _AlertRecorder,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_hand_kept_entries(
        monkeypatch,
        [_build_hand_kept_entry(_LUXURY_TAX_TITLE, _LUXURY_TAX_SPRS_REPORT_ID)],
    )
    fake_list.search_rows = [
        _build_search_row(_LUXURY_TAX_REPORT_ID, _LUXURY_TAX_REPORT_TITLE)
    ]

    with pytest.raises(HansardHandKeptEntryError):
        refresh_select_committee_reports.refresh_select_committee_reports(_NOW, True)

    assert len(alerts.messages) == 1
    assert alerts.messages[0].startswith(
        "Select Committee report run failed. HansardHandKeptEntryError: "
    )
    assert _get_row_count(scratch_session, SelectCommitteeReport) == 0
    assert _get_row_count(scratch_session, SelectCommitteeReportBill) == 0


def test_a_report_that_lost_one_of_two_links_gets_only_the_missing_link_back(
    scratch_session: Session,
    fake_list: _FakeList,
    alerts: _AlertRecorder,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    luxury_tax_bill_id = _seed_bill(
        scratch_session, _LUXURY_TAX_TITLE, _LUXURY_TAX_SPRS_REPORT_ID
    )
    customs_bill_id = _seed_bill(
        scratch_session, _CUSTOMS_TITLE, _CUSTOMS_SPRS_REPORT_ID
    )
    _set_hand_kept_entries(
        monkeypatch,
        [
            _build_hand_kept_entry(_LUXURY_TAX_TITLE, _LUXURY_TAX_SPRS_REPORT_ID),
            _build_hand_kept_entry(_CUSTOMS_TITLE, _CUSTOMS_SPRS_REPORT_ID),
        ],
    )
    fake_list.search_rows = [
        _build_search_row(_TWO_BILL_REPORT_ID, _TWO_BILL_REPORT_TITLE)
    ]
    stored_report_id = _store_report(
        scratch_session, _TWO_BILL_REPORT_ID, _TWO_BILL_REPORT_TITLE
    )
    CRUDSelectCommitteeReportBill(scratch_session).add_many(
        [
            SelectCommitteeReportBill(
                rule=SelectCommitteeLinkRule.HAND_KEPT,
                select_committee_report_id=stored_report_id,
                bill_id=luxury_tax_bill_id,
            )
        ]
    )
    scratch_session.commit()
    kept_link_id = CRUDSelectCommitteeReportBill(scratch_session).get_rows()[0].id

    refresh_select_committee_reports.refresh_select_committee_reports(_NOW, True)

    scratch_session.expire_all()
    link_rows = CRUDSelectCommitteeReportBill(scratch_session).get_rows()
    assert [(link_row.bill_id, link_row.rule) for link_row in link_rows] == [
        (luxury_tax_bill_id, SelectCommitteeLinkRule.HAND_KEPT),
        (customs_bill_id, SelectCommitteeLinkRule.HAND_KEPT),
    ]
    assert link_rows[0].id == kept_link_id
    assert len(alerts.messages) == 1
    assert alerts.messages[0].startswith(
        f"Select Committee reports linked: report {_TWO_BILL_REPORT_ID} "
    )
    assert f"to {_CUSTOMS_TITLE} by HAND_KEPT" in alerts.messages[0]
    assert f"to {_LUXURY_TAX_TITLE} by" not in alerts.messages[0]


def test_the_commit_run_statements_pass_the_grants(
    scratch_engine: Engine, scratch_session: Session, fake_list: _FakeList
) -> None:
    _seed_bill(scratch_session, _LUXURY_TAX_TITLE, _LUXURY_TAX_SPRS_REPORT_ID)
    fake_list.search_rows = [
        _build_search_row(_LUXURY_TAX_REPORT_ID, _LUXURY_TAX_REPORT_TITLE)
    ]
    recorder = _StatementRecorder()
    event.listen(scratch_engine, "before_cursor_execute", recorder.record_statement)
    try:
        refresh_select_committee_reports.refresh_select_committee_reports(_NOW, True)
    finally:
        event.remove(scratch_engine, "before_cursor_execute", recorder.record_statement)

    for statement_start in _WRITE_STATEMENT_STARTS:
        assert any(
            statement.startswith(statement_start) for statement in recorder.statements
        ), statement_start
    assert (
        get_grant_violations(
            recorder.statements,
            _TABLE_NAMES,
            get_role_grants(get_write_role_blocks()[0]),
        )
        == []
    )
    statement_verbs = {
        verb_match.group(1).upper()
        for statement in recorder.statements
        if (verb_match := _STATEMENT_VERB_PATTERN.match(statement)) is not None
    }
    assert not statement_verbs & _FORBIDDEN_VERBS


def test_the_command_sets_up_its_table_mappers_when_run_alone() -> None:
    completed_process = subprocess.run(
        [sys.executable, "-c", _CONFIGURE_COMMAND_MAPPERS],
        cwd=_REPOSITORY_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed_process.returncode == 0, completed_process.stderr
