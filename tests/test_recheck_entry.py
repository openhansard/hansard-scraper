from datetime import datetime, timezone

import pytest
from sqlmodel import Session, func, select

import populate.report_rechecks as report_rechecks
import recheck
from database.recheck_run import RecheckRun
from exceptions import HansardSettingError
from settings import settings
from tests.refresh_fixtures import FakeParliament, seed_stored_sitting

_NOW = datetime(2024, 9, 10, 18, 30, tzinfo=timezone.utc)
_SLOW_CRAWL_GAP_SECONDS = 2.0
_RECHECK_CRAWL_GAP_SECONDS = 5.0
_BOT_TOKEN = "test-bot-token"
_CHAT_ID = "test-chat-id"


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
    monkeypatch.setattr(settings, "telegram_bot_token", _BOT_TOKEN)
    monkeypatch.setattr(settings, "telegram_chat_id", _CHAT_ID)
    monkeypatch.setattr(settings, "healthchecks_recheck_ping_url", None)
    return fake_parliament


def _get_recheck_run_count(session: Session) -> int:
    return session.exec(select(func.count()).select_from(RecheckRun)).one()


@pytest.mark.parametrize("is_dry_run", [True, False])
def test_a_gap_under_5_seconds_refuses_either_run(
    is_dry_run: bool,
    scratch_session: Session,
    fake_parliament: FakeParliament,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seed_stored_sitting(scratch_session)
    monkeypatch.setattr(settings, "crawl_gap_seconds", _SLOW_CRAWL_GAP_SECONDS)

    with pytest.raises(HansardSettingError, match="CRAWL_GAP_SECONDS=5"):
        recheck.recheck(_NOW, is_dry_run)

    assert fake_parliament.topic_calls == []
    assert _get_recheck_run_count(scratch_session) == 0


@pytest.mark.parametrize("unset_setting", ["telegram_bot_token", "telegram_chat_id"])
def test_a_writing_run_at_5_seconds_refuses_while_a_telegram_setting_is_unset(
    unset_setting: str,
    scratch_session: Session,
    fake_parliament: FakeParliament,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seed_stored_sitting(scratch_session)
    monkeypatch.setattr(settings, "crawl_gap_seconds", _RECHECK_CRAWL_GAP_SECONDS)
    monkeypatch.setattr(settings, unset_setting, None)

    with pytest.raises(HansardSettingError, match=unset_setting.upper()):
        recheck.recheck(_NOW, False)

    assert fake_parliament.topic_calls == []
    assert _get_recheck_run_count(scratch_session) == 0
