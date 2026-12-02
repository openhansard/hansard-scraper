import json
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy.engine import Engine
from sqlmodel import Session, func, select

import populate.minutes_attendance_offices as minutes_attendance_offices_module
import scripts.apply_minutes_attendance_offices as apply_minutes_attendance_offices_script
from database.attendance import Attendance
from database.attendance_office import AttendanceOffice
from database.minutes import Minutes
from database.minutes_attendance_office import MinutesAttendanceOffice
from database.sitting import Sitting
from database.speaker import Speaker
from enums import AttendanceOfficeSource, MinutesStatus, OfficeClass
from exceptions import HansardWriteCheckError, HansardWriteTargetError
from populate.minutes_attendance_offices import populate_minutes_attendance_offices
from schemas.minutes_attendance_office_plan import MinutesAttendanceOfficePlan
from scripts.apply_minutes_attendance_offices import apply_minutes_attendance_offices

_FIXTURE_PATH = (
    Path(__file__).parent
    / "minutes_attendance_fixtures"
    / "2005_02_28_one_entry_per_line.txt"
)
_UNTITLED_MEMBER_NAME = "WEE SIEW KIM"
_PARLIAMENT_NUMBER = 10
_SITTING_DATE_PRINTED = "1-3-2005"
_SITTING_DATE = date(2005, 3, 1)
_KNOWN_GOOD_SITTING_DATE_PRINTED = "4-8-2026"
_KNOWN_GOOD_SITTING_DATE = date(2026, 8, 4)
_KNOWN_CASE_SITTING_DATES_PRINTED = ("5-9-2025", "22-9-2025")
_KNOWN_CASE_SITTING_DATES = (date(2025, 9, 5), date(2025, 9, 22))
_THARMAN_NAME = "Tharman Shanmugaratnam"
_VIVIAN_NAME = "Vivian Balakrishnan"
_DAVID_NEO_NAME = "David Neo"
_ONG_YE_KUNG_NAME = "Ong Ye Kung"
_THARMAN_TITLE = "Minister for Education"
_VIVIAN_TITLE = (
    "Acting Minister for Community Development, Youth and Sports and Senior "
    "Minister of State, Ministry of Trade and Industry"
)
_DAVID_NEO_TITLE = "Minister of State, Ministry of Culture, Community and Youth"
_DAVID_NEO_MINUTES_TEXT = (
    "PRESENT:\n\nMr DAVID NEO (Tampines), Minister of State, Ministry of Culture, "
    "Community and Youth.\n____________\n"
)
_ONG_YE_KUNG_MINUTES_TEXT = (
    "PRESENT:\n\nMr ONG YE KUNG (Sembawang), Minister for Education.\n____________\n"
)
_ONG_YE_KUNG_HANSARD_TITLE = "Minister for Health"
_BROKEN_TITLE_ENTRY_LINE = (
    "Mr CHAN CHUN SING (Tanjong Pagar), Seni or Ministe r of State"
)
_BROKEN_TITLE_MINUTES_TEXT = f"PRESENT:\n\n{_BROKEN_TITLE_ENTRY_LINE}.\n____________\n"
_UNREADABLE_TITLE_REASON = "a title word is not on the closed word list"
_PROTECTED_DATABASE_URL = "postgresql://user:password@localhost:5432/hansard"
_STORED_ROW_COUNT = 2


@dataclass(frozen=True)
class _SeededMinutes:
    minutes_id: int
    tharman_id: int
    vivian_id: int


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


def _get_two_member_minutes_text() -> str:
    return "".join(
        line
        for line in _FIXTURE_PATH.read_text(encoding="utf-8").splitlines(keepends=True)
        if _UNTITLED_MEMBER_NAME not in line
    )


def _add_speaker(session: Session, name: str) -> int:
    speaker = Speaker(
        name=name,
        party="PAP",
        is_legislative_assembly=False,
        parliament_number=_PARLIAMENT_NUMBER,
    )
    session.add(speaker)
    session.flush()
    assert speaker.id is not None
    return speaker.id


def _add_sitting(session: Session, sitting_date_printed: str) -> int:
    sitting = Sitting(
        sitting_date=sitting_date_printed, parlement_no=_PARLIAMENT_NUMBER
    )
    session.add(sitting)
    session.flush()
    assert sitting.id is not None
    return sitting.id


def _add_attendance(
    session: Session,
    sitting_id: int,
    speaker_id: int,
    speaker_name: str,
    location_name: str,
) -> int:
    attendance = Attendance(
        sitting_id=sitting_id,
        speaker_name=speaker_name,
        is_present=True,
        location_name=location_name,
        speaker_id=speaker_id,
    )
    session.add(attendance)
    session.flush()
    assert attendance.id is not None
    return attendance.id


def _add_attendance_office(
    session: Session, attendance_id: int, office_printed: str
) -> None:
    session.add(
        AttendanceOffice(
            office_printed=office_printed,
            entry_line_printed=office_printed,
            office_class=OfficeClass.MINISTER,
            source=AttendanceOfficeSource.AFTER_CONSTITUENCY_BRACKET,
            extracted_at=datetime(2026, 12, 2, tzinfo=timezone.utc),
            attendance_id=attendance_id,
        )
    )
    session.flush()


def _add_minutes(session: Session, sitting_date: date, extracted_text: str) -> int:
    minutes = Minutes(
        sitting_date=sitting_date,
        status=MinutesStatus.TEXT_STORED,
        extracted_text=extracted_text,
    )
    session.add(minutes)
    session.flush()
    assert minutes.id is not None
    return minutes.id


def _seed_standard(session: Session) -> _SeededMinutes:
    sitting_id = _add_sitting(session, _SITTING_DATE_PRINTED)
    tharman_id = _add_speaker(session, _THARMAN_NAME)
    vivian_id = _add_speaker(session, _VIVIAN_NAME)
    tharman_attendance_id = _add_attendance(
        session, sitting_id, tharman_id, _THARMAN_NAME, "Jurong"
    )
    _add_attendance(
        session, sitting_id, vivian_id, _VIVIAN_NAME, "Holland-Bukit Panjang"
    )
    _add_attendance_office(session, tharman_attendance_id, _THARMAN_TITLE)
    minutes_id = _add_minutes(session, _SITTING_DATE, _get_two_member_minutes_text())
    session.commit()
    return _SeededMinutes(minutes_id, tharman_id, vivian_id)


def _seed_titled_member(
    session: Session,
    sitting_date_printed: str,
    sitting_date: date,
    speaker_id: int,
    speaker_name: str,
    location_name: str,
    hansard_office_printed: str,
    minutes_text: str,
) -> int:
    sitting_id = _add_sitting(session, sitting_date_printed)
    attendance_id = _add_attendance(
        session, sitting_id, speaker_id, speaker_name, location_name
    )
    _add_attendance_office(session, attendance_id, hansard_office_printed)
    return _add_minutes(session, sitting_date, minutes_text)


def _get_count(session: Session, table: type) -> int:
    session.expire_all()
    return session.exec(select(func.count()).select_from(table)).one()


def _get_stored_rows(session: Session) -> list[tuple]:
    session.expire_all()
    return [
        (
            minutes_attendance_office.minutes_id,
            minutes_attendance_office.speaker_id,
            minutes_attendance_office.office_printed,
            minutes_attendance_office.entry_line_printed,
        )
        for minutes_attendance_office in session.exec(
            select(MinutesAttendanceOffice).order_by(
                MinutesAttendanceOffice.minutes_id, MinutesAttendanceOffice.speaker_id
            )
        ).all()
    ]


@pytest.fixture
def log_recorder(
    scratch_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> _LogRecorder:
    recorder = _LogRecorder()
    monkeypatch.setattr(
        apply_minutes_attendance_offices_script, "engine", scratch_engine
    )
    monkeypatch.setattr(apply_minutes_attendance_offices_script, "logger", recorder)
    monkeypatch.setattr(
        apply_minutes_attendance_offices_script,
        "vacuum_analyze_written_tables",
        _VacuumRecorder(),
    )
    return recorder


def _commit(plan_path: Path, minutes_ids: list[int]) -> None:
    apply_minutes_attendance_offices(minutes_ids, plan_path, is_commit=False)
    apply_minutes_attendance_offices(minutes_ids, plan_path, is_commit=True)


def test_dry_run_writes_the_plan_and_no_rows(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    seeded_minutes = _seed_standard(scratch_session)
    plan_path = tmp_path / "plan.json"

    apply_minutes_attendance_offices(
        [seeded_minutes.minutes_id], plan_path, is_commit=False
    )

    plan = MinutesAttendanceOfficePlan.model_validate_json(plan_path.read_text())
    assert plan.minutes_ids == [seeded_minutes.minutes_id]
    assert len(plan.minutes_attendance_offices) == _STORED_ROW_COUNT
    assert plan.skipped_entries == []
    assert log_recorder.messages[0] == "Plan: 2 titled entries in 1 minutes files"
    assert log_recorder.messages[-1] == "Dry run: nothing written"
    assert _get_count(scratch_session, MinutesAttendanceOffice) == 0


def test_commit_refuses_a_changed_plan(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    seeded_minutes = _seed_standard(scratch_session)
    plan_path = tmp_path / "plan.json"
    apply_minutes_attendance_offices(
        [seeded_minutes.minutes_id], plan_path, is_commit=False
    )
    reviewed_plan = json.loads(plan_path.read_text())
    reviewed_plan["minutes_attendance_offices"][0]["office_printed"] = "Prime Minister"
    plan_path.write_text(json.dumps(reviewed_plan))

    with pytest.raises(HansardWriteCheckError, match="differs from the reviewed plan"):
        apply_minutes_attendance_offices(
            [seeded_minutes.minutes_id], plan_path, is_commit=True
        )

    assert _get_count(scratch_session, MinutesAttendanceOffice) == 0


def test_commit_to_a_protected_database_raises_write_target_error(
    scratch_session: Session,
    log_recorder: _LogRecorder,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    seeded_minutes = _seed_standard(scratch_session)
    plan_path = tmp_path / "plan.json"
    apply_minutes_attendance_offices(
        [seeded_minutes.minutes_id], plan_path, is_commit=False
    )
    monkeypatch.setattr(
        apply_minutes_attendance_offices_script,
        "settings",
        SimpleNamespace(database_url=_PROTECTED_DATABASE_URL),
    )
    monkeypatch.setattr(apply_minutes_attendance_offices_script, "engine", None)

    with pytest.raises(HansardWriteTargetError, match="local port 5432"):
        apply_minutes_attendance_offices(
            [seeded_minutes.minutes_id], plan_path, is_commit=True
        )

    assert _get_count(scratch_session, MinutesAttendanceOffice) == 0


def test_commit_stores_the_titled_entries_with_their_members(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    seeded_minutes = _seed_standard(scratch_session)

    _commit(tmp_path / "plan.json", [seeded_minutes.minutes_id])

    assert _get_stored_rows(scratch_session) == sorted(
        [
            (
                seeded_minutes.minutes_id,
                seeded_minutes.tharman_id,
                _THARMAN_TITLE,
                f"Mr THARMAN SHANMUGARATNAM (Jurong), {_THARMAN_TITLE}",
            ),
            (
                seeded_minutes.minutes_id,
                seeded_minutes.vivian_id,
                _VIVIAN_TITLE,
                f"Dr VIVIAN BALAKRISHNAN (Holland-Bukit Panjang), {_VIVIAN_TITLE}",
            ),
        ]
    )
    assert log_recorder.messages[-1] == "Committed"


def test_a_second_commit_with_the_same_plan_writes_the_same_rows(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    seeded_minutes = _seed_standard(scratch_session)
    plan_path = tmp_path / "plan.json"
    _commit(plan_path, [seeded_minutes.minutes_id])
    first_rows = _get_stored_rows(scratch_session)

    apply_minutes_attendance_offices(
        [seeded_minutes.minutes_id], plan_path, is_commit=True
    )

    assert _get_stored_rows(scratch_session) == first_rows
    assert _get_count(scratch_session, MinutesAttendanceOffice) == _STORED_ROW_COUNT


def test_a_differing_title_in_the_known_good_window_refuses_the_plan(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    speaker_id = _add_speaker(scratch_session, _ONG_YE_KUNG_NAME)
    minutes_id = _seed_titled_member(
        scratch_session,
        _KNOWN_GOOD_SITTING_DATE_PRINTED,
        _KNOWN_GOOD_SITTING_DATE,
        speaker_id,
        _ONG_YE_KUNG_NAME,
        "Sembawang",
        _ONG_YE_KUNG_HANSARD_TITLE,
        _ONG_YE_KUNG_MINUTES_TEXT,
    )
    scratch_session.commit()

    with pytest.raises(HansardWriteCheckError, match="2026-08-04 for Ong Ye Kung"):
        apply_minutes_attendance_offices(
            [minutes_id], tmp_path / "plan.json", is_commit=False
        )


def test_a_plan_for_part_of_a_known_range_skips_the_differing_check(
    scratch_session: Session, log_recorder: _LogRecorder, tmp_path: Path
) -> None:
    speaker_id = _add_speaker(scratch_session, _DAVID_NEO_NAME)
    minutes_ids = [
        _seed_titled_member(
            scratch_session,
            sitting_date_printed,
            sitting_date,
            speaker_id,
            _DAVID_NEO_NAME,
            "Tampines",
            _DAVID_NEO_TITLE,
            _DAVID_NEO_MINUTES_TEXT,
        )
        for sitting_date_printed, sitting_date in zip(
            _KNOWN_CASE_SITTING_DATES_PRINTED, _KNOWN_CASE_SITTING_DATES
        )
    ]
    scratch_session.commit()
    plan_path = tmp_path / "plan.json"

    apply_minutes_attendance_offices(minutes_ids[:1], plan_path, is_commit=False)

    plan = MinutesAttendanceOfficePlan.model_validate_json(plan_path.read_text())
    assert plan.minutes_ids == minutes_ids[:1]
    with pytest.raises(HansardWriteCheckError, match="for David Neo from 2025-09-05"):
        apply_minutes_attendance_offices(minutes_ids, plan_path, is_commit=False)


def test_the_refresh_hook_logs_each_skipped_entry(
    scratch_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorder = _LogRecorder()
    monkeypatch.setattr(minutes_attendance_offices_module, "logger", recorder)
    _add_sitting(scratch_session, _SITTING_DATE_PRINTED)
    minutes_id = _add_minutes(
        scratch_session, _SITTING_DATE, _BROKEN_TITLE_MINUTES_TEXT
    )
    scratch_session.commit()

    populate_minutes_attendance_offices(scratch_session, minutes_id)

    assert recorder.messages == [
        f"Minutes attendance offices: added 0 rows for minutes {minutes_id}, skipped 1",
        f"Minutes attendance offices: skipped {_SITTING_DATE.isoformat()} "
        f"{_BROKEN_TITLE_ENTRY_LINE!r}: {_UNREADABLE_TITLE_REASON}",
    ]
