from typing import Optional

import pytest

from database.attendance import Attendance
from exceptions import HansardWriteCheckError
from schemas.attendance_completion_plan import (
    AttendanceCompletionPlan,
    PlannedAttendance,
    SittingAttendanceCompletion,
)
from scripts.complete_truncated_attendance import (
    get_attendances_to_insert,
    validate_can_plan_speaker_ids,
)

_SITTING_ID = 6460


def _build_attendance(
    speaker_name: str,
    is_present: bool = True,
    location_name: Optional[str] = "Aljunied",
    speaker_id: Optional[int] = None,
) -> Attendance:
    return Attendance(
        sitting_id=_SITTING_ID,
        speaker_name=speaker_name,
        is_present=is_present,
        location_name=location_name,
        speaker_id=speaker_id,
    )


def _build_planned_attendance(speaker_id: Optional[int]) -> PlannedAttendance:
    return PlannedAttendance(
        speaker_name="Someone",
        is_present=True,
        location_name="Aljunied",
        speaker_id=speaker_id,
    )


def test_rows_to_insert_are_the_built_rows_no_stored_row_matches() -> None:
    stored_attendances = [_build_attendance("A"), _build_attendance("C")]
    built_attendances = [
        _build_attendance("A"),
        _build_attendance("B"),
        _build_attendance("C"),
        _build_attendance("D", is_present=False),
    ]

    attendances_to_insert = get_attendances_to_insert(
        _SITTING_ID, stored_attendances, built_attendances
    )

    assert [
        attendance_to_insert.speaker_name
        for attendance_to_insert in attendances_to_insert
    ] == [
        "B",
        "D",
    ]


def test_a_repeated_built_row_is_matched_once_per_stored_row() -> None:
    stored_attendances = [_build_attendance("A")]
    built_attendances = [_build_attendance("A"), _build_attendance("A")]

    attendances_to_insert = get_attendances_to_insert(
        _SITTING_ID, stored_attendances, built_attendances
    )

    assert [
        attendance_to_insert.speaker_name
        for attendance_to_insert in attendances_to_insert
    ] == ["A"]


def test_a_stored_row_stage_7_does_not_build_refuses_the_sitting() -> None:
    stored_attendances = [_build_attendance("A"), _build_attendance("Old Spelling")]
    built_attendances = [
        _build_attendance("A"),
        _build_attendance("B"),
        _build_attendance("C"),
    ]

    with pytest.raises(HansardWriteCheckError, match="1 stored rows are not built"):
        get_attendances_to_insert(_SITTING_ID, stored_attendances, built_attendances)


def test_a_stored_row_with_another_presence_or_location_is_not_matched() -> None:
    stored_attendances = [_build_attendance("A", is_present=False)]
    built_attendances = [_build_attendance("A"), _build_attendance("B")]

    with pytest.raises(HansardWriteCheckError):
        get_attendances_to_insert(_SITTING_ID, stored_attendances, built_attendances)


def test_a_planned_speaker_already_in_the_sitting_is_refused() -> None:
    stored_attendances = [_build_attendance("A", speaker_id=5)]

    with pytest.raises(HansardWriteCheckError, match="repeats a speaker"):
        validate_can_plan_speaker_ids(
            _SITTING_ID, stored_attendances, [_build_planned_attendance(5)]
        )


def test_two_planned_rows_of_one_speaker_are_refused() -> None:
    with pytest.raises(HansardWriteCheckError, match="repeats a speaker"):
        validate_can_plan_speaker_ids(
            _SITTING_ID,
            [],
            [_build_planned_attendance(7), _build_planned_attendance(7)],
        )


def test_unlinked_planned_rows_do_not_count_as_repeats() -> None:
    validate_can_plan_speaker_ids(
        _SITTING_ID,
        [_build_attendance("A")],
        [_build_planned_attendance(None), _build_planned_attendance(None)],
    )


def test_the_plan_file_reads_back_to_an_equal_plan() -> None:
    plan = AttendanceCompletionPlan(
        sittings=[
            SittingAttendanceCompletion(
                sitting_id=_SITTING_ID,
                sitting_date="18-3-1986",
                markdown_md5="0" * 32,
                stored_row_count=46,
                built_row_count=79,
                rows_to_insert=[
                    _build_planned_attendance(3),
                    _build_planned_attendance(None),
                ],
            )
        ]
    )

    assert AttendanceCompletionPlan.model_validate_json(plan.model_dump_json()) == plan
