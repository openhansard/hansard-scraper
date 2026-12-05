import json
from pathlib import Path
from types import SimpleNamespace
from typing import Optional

import pytest
from sqlalchemy.engine import Engine
from sqlmodel import Session

import scripts.apply_attendance_presence as apply_attendance_presence_script
from crud.attendance import CRUDAttendance
from database.attendance import Attendance
from database.sitting import Sitting
from database.speaker import Speaker
from exceptions import HansardWriteCheckError, HansardWriteTargetError
from schemas.constituency_names import ConstituencyNames
from services.attendance import (
    AttendancePresenceChange,
    get_attendance_presence_changes,
)

_PROTECTED_PORT_URL = "postgresql://u:p@localhost:5432/x"
_SITTING_ID = 6927
_PRESENT_NAME = "Zulkifli Bin Baharudin"
_ABSENT_NAME = "Ahmad Mohd Magad"
_MARKDOWN = (
    "PRESENT:\nMr Zulkifli Bin Baharudin (Nominated Member).   \n"
    "ABSENT:\nMr Ahmad Mohd Magad (Pasir Ris).   \n* * *\n"
)


def _build_attendance(
    attendance_id: int,
    speaker_name: str,
    is_present: bool,
    location_name: Optional[str] = None,
    speaker_id: Optional[int] = None,
) -> Attendance:
    return Attendance(
        id=attendance_id,
        sitting_id=_SITTING_ID,
        speaker_name=speaker_name,
        is_present=is_present,
        location_name=location_name,
        speaker_id=speaker_id,
    )


def test_presence_changes_cover_the_rows_whose_presence_alone_differs() -> None:
    stored_rows = [
        _build_attendance(1, _PRESENT_NAME, True, "Nominated Member", 10),
        _build_attendance(2, _ABSENT_NAME, True, "Pasir Ris", 11),
    ]
    built_rows = [
        _build_attendance(0, _PRESENT_NAME, True, "Nominated Member"),
        _build_attendance(0, _ABSENT_NAME, False, "Pasir Ris"),
    ]

    assert get_attendance_presence_changes(_SITTING_ID, stored_rows, built_rows) == [
        AttendancePresenceChange(
            2, _SITTING_ID, _ABSENT_NAME, "Pasir Ris", 11, True, False
        )
    ]


def test_a_sitting_is_refused_when_stage_7_differs_in_more_than_presence() -> None:
    stored_rows = [_build_attendance(1, _ABSENT_NAME, True, "Pasir Ris")]
    built_rows = [_build_attendance(0, _ABSENT_NAME, False, "Pasir Ris-Punggol")]

    with pytest.raises(HansardWriteCheckError, match="stage 7 builds no row named"):
        get_attendance_presence_changes(_SITTING_ID, stored_rows, built_rows)


def test_a_sitting_is_refused_when_stage_7_builds_another_row_count() -> None:
    stored_rows = [_build_attendance(1, _ABSENT_NAME, True, "Pasir Ris")]

    with pytest.raises(HansardWriteCheckError, match="1 stored attendance rows"):
        get_attendance_presence_changes(_SITTING_ID, stored_rows, [])


def _seed_sitting(session: Session) -> None:
    for speaker_id, name in ((10, _PRESENT_NAME), (11, _ABSENT_NAME)):
        session.add(
            Speaker(
                id=speaker_id,
                name=name,
                party="PAP",
                is_legislative_assembly=False,
                parliament_number=9,
            )
        )
    session.add(
        Sitting(
            id=_SITTING_ID,
            sitting_date="26-2-1999",
            volume_no=70,
            markdown_content=_MARKDOWN,
        )
    )
    session.flush()
    session.add(_build_attendance(1, _PRESENT_NAME, True, "Nominated Member", 10))
    session.add(_build_attendance(2, _ABSENT_NAME, True, "Pasir Ris", 11))
    session.commit()


def _get_presence(session: Session) -> dict[int, Optional[bool]]:
    session.expire_all()
    return {
        attendance.id: attendance.is_present
        for attendance in CRUDAttendance(session).get_all()
        if attendance.id is not None
    }


@pytest.fixture(autouse=True)
def _use_scratch_database(
    scratch_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(apply_attendance_presence_script, "engine", scratch_engine)
    monkeypatch.setattr(
        apply_attendance_presence_script,
        "get_constituency_names",
        lambda: ConstituencyNames(names=[], rows=[]),
    )


def test_dry_run_writes_the_plan_and_changes_no_row(
    scratch_session: Session, tmp_path: Path
) -> None:
    _seed_sitting(scratch_session)
    plan_path = tmp_path / "plan.json"

    apply_attendance_presence_script.apply_attendance_presence(
        [_SITTING_ID], plan_path, False
    )

    assert json.loads(plan_path.read_text()) == [
        {
            "id": 2,
            "sitting_id": _SITTING_ID,
            "speaker_name": _ABSENT_NAME,
            "location_name": "Pasir Ris",
            "speaker_id": 11,
            "is_present_before": True,
            "is_present_after": False,
        }
    ]
    assert _get_presence(scratch_session) == {1: True, 2: True}


def test_commit_is_refused_on_the_protected_port_and_writes_nothing(
    scratch_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed_sitting(scratch_session)
    plan_path = tmp_path / "plan.json"
    apply_attendance_presence_script.apply_attendance_presence(
        [_SITTING_ID], plan_path, False
    )
    monkeypatch.setattr(
        apply_attendance_presence_script,
        "settings",
        SimpleNamespace(database_url=_PROTECTED_PORT_URL),
    )

    with pytest.raises(HansardWriteTargetError):
        apply_attendance_presence_script.apply_attendance_presence(
            [_SITTING_ID], plan_path, True
        )

    assert _get_presence(scratch_session) == {1: True, 2: True}


def test_commit_refuses_a_plan_that_differs_from_the_reviewed_file(
    scratch_session: Session, tmp_path: Path
) -> None:
    _seed_sitting(scratch_session)
    plan_path = tmp_path / "plan.json"
    plan_path.write_text("[]")

    with pytest.raises(HansardWriteCheckError, match="differs from the reviewed plan"):
        apply_attendance_presence_script.apply_attendance_presence(
            [_SITTING_ID], plan_path, True
        )

    assert _get_presence(scratch_session) == {1: True, 2: True}


def test_commit_on_an_unchanged_state_writes_exactly_the_plan(
    scratch_session: Session, tmp_path: Path
) -> None:
    _seed_sitting(scratch_session)
    plan_path = tmp_path / "plan.json"
    apply_attendance_presence_script.apply_attendance_presence(
        [_SITTING_ID], plan_path, False
    )

    apply_attendance_presence_script.apply_attendance_presence(
        [_SITTING_ID], plan_path, True
    )

    assert _get_presence(scratch_session) == {1: True, 2: False}
    attendance = scratch_session.get_one(Attendance, 2)
    assert (
        attendance.speaker_name,
        attendance.location_name,
        attendance.speaker_id,
    ) == (_ABSENT_NAME, "Pasir Ris", 11)
    apply_attendance_presence_script.apply_attendance_presence(
        [_SITTING_ID], plan_path, False
    )
    assert json.loads(plan_path.read_text()) == []
