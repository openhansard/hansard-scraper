import json
from datetime import date
from pathlib import Path
from typing import Optional

import pytest
from sqlalchemy.engine import Engine
from sqlmodel import Session

import scripts.apply_minutes_addresses as apply_minutes_addresses_script
import utils.data_files as data_files_module
from crud.minutes import CRUDMinutes
from database.minutes import Minutes
from enums import MinutesIndexSource, MinutesStatus
from exceptions import HansardWriteCheckError, HansardWriteTargetError
from schemas.minutes_address_plan import MinutesAddressPlan
from scripts.apply_minutes_addresses import apply_minutes_addresses
from settings import settings

_PROTECTED_DATABASE_URL = "postgresql://u:p@localhost:5432/x"
_OLD_URL = "https://www.parliament.gov.sg/docs/default-source/Votes-and-Proceedings/{}.pdf?sfvrsn=1"
_NEW_URL = "https://www.parliament.gov.sg/api/media/{}/{}.pdf"
_OTHER_URL = "https://www.parliament.gov.sg/api/media/other/other.pdf"
_SIZE = 100
_ALREADY_MOVED_COUNT = 2
_TO_MOVE = date(2005, 1, 12)
_NOT_FETCHED = date(2005, 1, 17)
_OTHER_ADDRESS = date(2005, 1, 18)
_OTHER_SIZE = date(2005, 1, 19)
_NOT_STORED = date(2005, 1, 20)
_LISTED_DATES = (_TO_MOVE, _NOT_FETCHED, _OTHER_ADDRESS, _OTHER_SIZE, _NOT_STORED)
_DRY_RUN_LOG_LINES = [
    "Minutes addresses: 2 to move, 0 already moved, 1 with no stored row, 2 differing",
    "Differing, left as stored: 2005-01-18, 2005-01-19",
    "Dry run: nothing written",
]


class _LogRecorder:
    def __init__(self):
        self.messages: list[str] = []

    def info(self, message: str) -> None:
        self.messages.append(message)


def _get_old_url(sitting_date: date) -> str:
    return _OLD_URL.format(sitting_date.isoformat())


def _get_new_url(sitting_date: date) -> str:
    return _NEW_URL.format(sitting_date.day, sitting_date.isoformat())


def _add_minutes(
    session: Session, sitting_date: date, file_url: str, size_bytes: Optional[int]
) -> None:
    CRUDMinutes(session).add_many(
        [
            Minutes(
                sitting_date=sitting_date,
                status=MinutesStatus.TEXT_STORED,
                index_source=MinutesIndexSource.ARCHIVE_INDEX_CAPTURE,
                file_url=file_url,
                size_bytes=size_bytes,
                archive_timestamp="20240101000000",
            )
        ]
    )


def _seed_minutes(session: Session) -> None:
    _add_minutes(session, _TO_MOVE, _get_old_url(_TO_MOVE), _SIZE)
    _add_minutes(session, _NOT_FETCHED, _get_old_url(_NOT_FETCHED), None)
    _add_minutes(session, _OTHER_ADDRESS, _OTHER_URL, _SIZE)
    _add_minutes(session, _OTHER_SIZE, _get_old_url(_OTHER_SIZE), _SIZE + 1)
    session.commit()


def _get_file_url(session: Session, sitting_date: date) -> Optional[str]:
    session.expire_all()
    return CRUDMinutes(session).get_by_sitting_dates([sitting_date])[0].file_url


@pytest.fixture
def log_recorder(
    scratch_engine: Engine, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> _LogRecorder:
    addresses_file = tmp_path / "minutes_file_addresses.json"
    addresses_file.write_text(
        json.dumps(
            [
                {
                    "sitting_date": sitting_date.isoformat(),
                    "replaced_file_url": _get_old_url(sitting_date),
                    "file_url": _get_new_url(sitting_date),
                    "size_bytes": _SIZE,
                }
                for sitting_date in _LISTED_DATES
            ]
        )
    )
    monkeypatch.setattr(
        data_files_module, "_MINUTES_FILE_ADDRESSES_FILE", addresses_file
    )
    recorder = _LogRecorder()
    monkeypatch.setattr(apply_minutes_addresses_script, "engine", scratch_engine)
    monkeypatch.setattr(apply_minutes_addresses_script, "logger", recorder)
    return recorder


def test_dry_run_writes_the_plan_file_only(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    _seed_minutes(scratch_session)
    plan_path = tmp_path / "plan.json"

    apply_minutes_addresses(plan_path, is_commit=False)

    assert log_recorder.messages == _DRY_RUN_LOG_LINES
    plan = MinutesAddressPlan.model_validate_json(plan_path.read_text())
    assert [move.sitting_date for move in plan.moves] == [_TO_MOVE, _NOT_FETCHED]
    assert _get_file_url(scratch_session, _TO_MOVE) == _get_old_url(_TO_MOVE)


def test_commit_moves_the_planned_rows_and_nothing_else(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    _seed_minutes(scratch_session)
    plan_path = tmp_path / "plan.json"
    apply_minutes_addresses(plan_path, is_commit=False)

    apply_minutes_addresses(plan_path, is_commit=True)

    assert _get_file_url(scratch_session, _TO_MOVE) == _get_new_url(_TO_MOVE)
    assert _get_file_url(scratch_session, _NOT_FETCHED) == _get_new_url(_NOT_FETCHED)
    assert _get_file_url(scratch_session, _OTHER_ADDRESS) == _OTHER_URL
    assert _get_file_url(scratch_session, _OTHER_SIZE) == _get_old_url(_OTHER_SIZE)
    moved = CRUDMinutes(scratch_session).get_by_sitting_dates([_TO_MOVE])[0]
    assert moved.status == MinutesStatus.TEXT_STORED
    assert moved.archive_timestamp == "20240101000000"


def test_a_second_run_plans_nothing(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    _seed_minutes(scratch_session)
    plan_path = tmp_path / "plan.json"
    apply_minutes_addresses(plan_path, is_commit=False)
    apply_minutes_addresses(plan_path, is_commit=True)

    apply_minutes_addresses(plan_path, is_commit=False)

    plan = MinutesAddressPlan.model_validate_json(plan_path.read_text())
    assert plan.moves == []
    assert plan.already_moved_count == _ALREADY_MOVED_COUNT


def test_commit_refuses_a_plan_the_database_no_longer_gives(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    _seed_minutes(scratch_session)
    plan_path = tmp_path / "plan.json"
    apply_minutes_addresses(plan_path, is_commit=False)
    _add_minutes(scratch_session, _NOT_STORED, _get_old_url(_NOT_STORED), _SIZE)
    scratch_session.commit()

    with pytest.raises(HansardWriteCheckError, match="differs from the reviewed plan"):
        apply_minutes_addresses(plan_path, is_commit=True)

    assert _get_file_url(scratch_session, _TO_MOVE) == _get_old_url(_TO_MOVE)


def test_commit_refuses_a_protected_database(
    log_recorder: _LogRecorder, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(settings, "database_url", _PROTECTED_DATABASE_URL)

    with pytest.raises(HansardWriteTargetError):
        apply_minutes_addresses(tmp_path / "plan.json", is_commit=True)
