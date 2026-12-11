import hashlib
import json
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy.engine import Engine
from sqlmodel import Session, select

import scripts.apply_minutes_file_replacement as apply_minutes_file_replacement_script
import utils.data_files as data_files_module
from crud.minutes import CRUDMinutes
from database.attendance import Attendance
from database.minutes import Minutes
from database.minutes_attendance_office import MinutesAttendanceOffice
from database.sitting import Sitting
from database.speaker import Speaker
from enums import MinutesIndexSource, MinutesStatus
from exceptions import HansardWriteCheckError, HansardWriteTargetError
from populate.minutes_attendance_offices import populate_minutes_attendance_offices
from schemas.minutes_fetches import MinutesFetchRecord, MinutesFetchRecords
from schemas.minutes_file_replacement_plan import MinutesFileReplacementPlan
from scripts.apply_minutes_file_replacement import apply_minutes_file_replacement
from settings import settings

_SITTING_DATE = date(2026, 2, 3)
_OLD_URL = "https://www.parliament.gov.sg/docs/default-source/votes-and-proceedings/vp-3feb26.pdf?sfvrsn=1"
_MOVED_URL = "https://www.parliament.gov.sg/api/media/old-id/vp-3feb26.pdf"
_NEW_URL = "https://www.parliament.gov.sg/api/media/new-id/V%26P-3Feb26-edited.pdf"
_NEW_FILE_NAME = "V&P-3Feb26-edited.pdf"
_STORED_SHA256 = "0" * 64
_STORED_SIZE = 190_738
_PDF_PREFIX = b"%PDF-"
_SPEAKER_NAME = "Seah Kian Peng"
_CONSTITUENCY = "Marine Parade-Braddell Heights"
_OFFICE = "Minister for Education"
_STORED_TEXT = f"PRESENT:\n\nMr SEAH KIAN PENG (Marine Parade-Braddell Heights), {_OFFICE}.\n____________\n"
_NEW_TEXT = f"PRESENT:\n\nMr SEAH KIAN PENG (Marine Parade-    Braddell Heights), {_OFFICE}.\n____________\n"
_OTHER_OFFICE_TEXT = "PRESENT:\n\nMr SEAH KIAN PENG (Marine Parade-Braddell Heights), Minister for Health.\n____________\n"
_STORED_ENTRY_LINE = f"Mr SEAH KIAN PENG (Marine Parade-Braddell Heights), {_OFFICE}"
_NEW_ENTRY_LINE = f"Mr SEAH KIAN PENG (Marine Parade- Braddell Heights), {_OFFICE}"
_PROTECTED_DATABASE_URL = "postgresql://u:p@localhost:5432/x"


class _LogRecorder:
    def __init__(self):
        self.messages: list[str] = []

    def info(self, message: str) -> None:
        self.messages.append(message)


class _VacuumRecorder:
    def __init__(self):
        self.table_names: list[list[str]] = []

    def __call__(self, session: Session, table_names: list[str]) -> None:
        self.table_names.append(table_names)


def _get_text(content: bytes) -> str:
    return content.removeprefix(_PDF_PREFIX).decode()


def _write_file(files_directory: Path, text: str) -> bytes:
    content = _PDF_PREFIX + text.encode()
    files_directory.mkdir(exist_ok=True)
    (files_directory / _NEW_FILE_NAME).write_bytes(content)
    (files_directory / "fetches.json").write_text(
        MinutesFetchRecords(
            [
                MinutesFetchRecord(
                    file_url=_NEW_URL,
                    request_url=_NEW_URL,
                    archive_timestamp=None,
                    status_code=200,
                    size_bytes=len(content),
                    sha256=hashlib.sha256(content).hexdigest(),
                    file_name=_NEW_FILE_NAME,
                    fetched_at=datetime(2026, 12, 11, tzinfo=timezone.utc),
                    is_signature_passed=True,
                )
            ]
        ).model_dump_json()
    )
    return content


def _seed(session: Session, file_url: str) -> int:
    speaker = Speaker(
        name=_SPEAKER_NAME,
        party="PAP",
        is_legislative_assembly=False,
        parliament_number=15,
    )
    sitting = Sitting(sitting_date="3-2-2026", parlement_no=15)
    session.add(speaker)
    session.add(sitting)
    session.flush()
    assert sitting.id is not None
    attendance = Attendance(
        sitting_id=sitting.id,
        speaker_name=_SPEAKER_NAME,
        location_name=_CONSTITUENCY,
        speaker_id=speaker.id,
    )
    attendance.is_present = True
    session.add(attendance)
    minutes = Minutes(
        sitting_date=_SITTING_DATE,
        status=MinutesStatus.TEXT_STORED,
        index_source=MinutesIndexSource.ARCHIVE_INDEX_CAPTURE,
        file_url=file_url,
        archive_timestamp="20260521163409",
        sha256=_STORED_SHA256,
        size_bytes=_STORED_SIZE,
        extracted_text=_STORED_TEXT,
    )
    CRUDMinutes(session).add_many([minutes])
    assert minutes.id is not None
    populate_minutes_attendance_offices(session, minutes.id)
    session.commit()
    return minutes.id


def _get_minutes(session: Session) -> Minutes:
    session.expire_all()
    return CRUDMinutes(session).get_by_sitting_dates([_SITTING_DATE])[0]


def _get_entry_lines(session: Session) -> list[str]:
    session.expire_all()
    return list(session.exec(select(MinutesAttendanceOffice.entry_line_printed)).all())


def _run(tmp_path: Path, plan_name: str, is_commit: bool) -> None:
    apply_minutes_file_replacement(
        _SITTING_DATE, _NEW_URL, tmp_path / "files", tmp_path / plan_name, is_commit
    )


@pytest.fixture
def log_recorder(
    scratch_engine: Engine, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> _LogRecorder:
    addresses_file = tmp_path / "minutes_file_addresses.json"
    addresses_file.write_text(
        json.dumps(
            [
                {
                    "sitting_date": _SITTING_DATE.isoformat(),
                    "replaced_file_url": _OLD_URL,
                    "file_url": _MOVED_URL,
                    "size_bytes": _STORED_SIZE,
                }
            ]
        )
    )
    monkeypatch.setattr(
        data_files_module, "_MINUTES_FILE_ADDRESSES_FILE", addresses_file
    )
    recorder = _LogRecorder()
    monkeypatch.setattr(apply_minutes_file_replacement_script, "engine", scratch_engine)
    monkeypatch.setattr(apply_minutes_file_replacement_script, "logger", recorder)
    monkeypatch.setattr(
        apply_minutes_file_replacement_script, "get_minutes_pdf_text", _get_text
    )
    monkeypatch.setattr(
        apply_minutes_file_replacement_script,
        "vacuum_analyze_written_tables",
        _VacuumRecorder(),
    )
    return recorder


def test_dry_run_plans_the_new_file_and_writes_nothing(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    _seed(scratch_session, _MOVED_URL)
    content = _write_file(tmp_path / "files", _NEW_TEXT)

    _run(tmp_path, "plan.json", is_commit=False)

    plan = MinutesFileReplacementPlan.model_validate_json(
        (tmp_path / "plan.json").read_text()
    )
    assert plan.replacement is not None
    assert plan.replacement.replaced_file_url == _MOVED_URL
    assert plan.replacement.sha256 == hashlib.sha256(content).hexdigest()
    assert [
        (change.replaced_entry_line_printed, change.entry_line_printed)
        for change in plan.entry_line_changes
    ] == [(_STORED_ENTRY_LINE, _NEW_ENTRY_LINE)]
    assert plan.minutes_attendance_office_count == 1
    assert _get_minutes(scratch_session).file_url == _MOVED_URL


def test_commit_stores_the_new_file_and_rewrites_the_entry_lines(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    _seed(scratch_session, _MOVED_URL)
    content = _write_file(tmp_path / "files", _NEW_TEXT)
    _run(tmp_path, "plan.json", is_commit=False)
    speaker_ids_before = list(
        scratch_session.exec(select(MinutesAttendanceOffice.speaker_id)).all()
    )

    _run(tmp_path, "plan.json", is_commit=True)

    minutes = _get_minutes(scratch_session)
    assert minutes.file_url == _NEW_URL
    assert minutes.sha256 == hashlib.sha256(content).hexdigest()
    assert minutes.size_bytes == len(content)
    assert minutes.file_bytes == content
    assert minutes.extracted_text == _NEW_TEXT
    assert minutes.archive_timestamp is None
    assert minutes.status == MinutesStatus.TEXT_STORED
    assert _get_entry_lines(scratch_session) == [_NEW_ENTRY_LINE]
    assert (
        list(scratch_session.exec(select(MinutesAttendanceOffice.speaker_id)).all())
        == speaker_ids_before
    )


def test_a_second_run_plans_nothing(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    _seed(scratch_session, _MOVED_URL)
    _write_file(tmp_path / "files", _NEW_TEXT)
    _run(tmp_path, "plan.json", is_commit=False)
    _run(tmp_path, "plan.json", is_commit=True)

    _run(tmp_path, "after-plan.json", is_commit=False)

    plan = MinutesFileReplacementPlan.model_validate_json(
        (tmp_path / "after-plan.json").read_text()
    )
    assert plan.replacement is None
    assert plan.entry_line_changes == []


def test_dry_run_refuses_a_row_the_address_write_has_not_moved(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    _seed(scratch_session, _OLD_URL)
    _write_file(tmp_path / "files", _NEW_TEXT)

    with pytest.raises(HansardWriteCheckError, match="run it first"):
        _run(tmp_path, "plan.json", is_commit=False)


def test_dry_run_refuses_a_file_that_prints_another_office(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    _seed(scratch_session, _MOVED_URL)
    _write_file(tmp_path / "files", _OTHER_OFFICE_TEXT)

    with pytest.raises(HansardWriteCheckError, match="prints the office"):
        _run(tmp_path, "plan.json", is_commit=False)


def test_commit_refuses_a_plan_the_database_no_longer_gives(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    minutes_id = _seed(scratch_session, _MOVED_URL)
    _write_file(tmp_path / "files", _NEW_TEXT)
    _run(tmp_path, "plan.json", is_commit=False)
    for minutes_attendance_office in scratch_session.exec(
        select(MinutesAttendanceOffice).where(
            MinutesAttendanceOffice.minutes_id == minutes_id
        )
    ).all():
        scratch_session.delete(minutes_attendance_office)
    scratch_session.commit()

    with pytest.raises(HansardWriteCheckError, match="differs from the reviewed plan"):
        _run(tmp_path, "plan.json", is_commit=True)

    assert _get_minutes(scratch_session).file_url == _MOVED_URL


def test_commit_refuses_a_protected_database(
    log_recorder: _LogRecorder, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(settings, "database_url", _PROTECTED_DATABASE_URL)

    with pytest.raises(HansardWriteTargetError):
        _run(tmp_path, "plan.json", is_commit=True)
