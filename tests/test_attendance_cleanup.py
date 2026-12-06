from typing import Optional

import pytest

from database.attendance import Attendance
from enums import AttendanceCleanupReason
from exceptions import HansardWriteCheckError
from schemas.attendance_cleanup import (
    AttendanceCleanup,
    AttendanceCorrection,
    AttendanceRemoval,
    AttendanceSpeakerRole,
)
from services.attendance_cleanup import (
    AttendanceUpdate,
    build_attendance_cleanup_plan,
    resolve_attendance_cleanup_rows,
)
from utils.data_files import (
    get_attendance_cleanup,
    get_colonial_members,
    get_unscraped_members,
)
from utils.sitting_dates import parse_sitting_date
from utils.speaker_terms import SPEAKER_TERMS

_REMOVAL_COUNT = 91
_CORRECTION_COUNT = 14
_SPEAKER_ROLE_COUNT = 13
_HOLDER_ID = 7
_SITTING_DATE = "23-12-1960"
_HOLDER_NAME = "George Oehlers"


def _build_attendance(
    attendance_id: int,
    speaker_name: str = "Someone",
    is_present: bool = True,
    location_name: Optional[str] = None,
    speaker_id: Optional[int] = None,
    sitting_id: int = 1,
) -> Attendance:
    return Attendance(
        id=attendance_id,
        sitting_id=sitting_id,
        speaker_name=speaker_name,
        is_present=is_present,
        location_name=location_name,
        speaker_id=speaker_id,
    )


def _build_attendance_removal(
    speaker_name: str = "Someone",
    is_present: bool = True,
    identical_rows: int = 1,
) -> AttendanceRemoval:
    return AttendanceRemoval(
        sitting_date=_SITTING_DATE,
        speaker_name=speaker_name,
        is_present=is_present,
        identical_rows=identical_rows,
        reason=AttendanceCleanupReason.NOT_A_NAME,
    )


def _build_attendance_speaker_role() -> AttendanceSpeakerRole:
    return AttendanceSpeakerRole(
        sitting_date=_SITTING_DATE,
        speaker_name="Speaker",
        is_present=True,
        location_name="Sir George Oehlers, O.B.E.",
    )


def _build_attendance_correction() -> AttendanceCorrection:
    return AttendanceCorrection(
        sitting_date=_SITTING_DATE,
        speaker_name="Wong Lm Ken",
        is_present=True,
        location_name="Alexandra",
        speaker_name_after="Wong Lin Ken",
        location_name_after="Alexandra",
        reason=AttendanceCleanupReason.OCR_ALIAS,
    )


def test_cleanup_file_holds_each_row_once_with_a_reason_of_its_own_kind() -> None:
    cleanup = get_attendance_cleanup()

    entry_keys = [
        (entry.sitting_date, entry.speaker_name, entry.is_present)
        for entry in (*cleanup.removals, *cleanup.corrections, *cleanup.speaker_roles)
    ]
    assert len(set(entry_keys)) == len(entry_keys)
    assert (
        len(cleanup.removals),
        len(cleanup.corrections),
        len(cleanup.speaker_roles),
    ) == (_REMOVAL_COUNT, _CORRECTION_COUNT, _SPEAKER_ROLE_COUNT)
    assert {removal.reason for removal in cleanup.removals} == {
        AttendanceCleanupReason.NOT_A_NAME,
        AttendanceCleanupReason.OFFICE_FRAGMENT,
        AttendanceCleanupReason.REPEATED_ATTENDEE,
    }
    assert {correction.reason for correction in cleanup.corrections} == {
        AttendanceCleanupReason.OCR_ALIAS,
        AttendanceCleanupReason.TRUNCATED_ENTRY,
        AttendanceCleanupReason.SPEAKER_LINE,
        AttendanceCleanupReason.DECLINED_SEAT,
    }


def test_the_unscraped_members_are_not_in_the_colonial_file() -> None:
    colonial_keys = {
        (member.name, member.parliament_number) for member in get_colonial_members()
    }
    unscraped_members = get_unscraped_members()

    assert "Lee Li Lian" in {member.name for member in unscraped_members}
    assert not any(
        (member.name, member.parliament_number) in colonial_keys
        for member in unscraped_members
    )


def test_every_speaker_role_falls_on_a_date_with_one_presiding_officer() -> None:
    for role in get_attendance_cleanup().speaker_roles:
        day = parse_sitting_date(role.sitting_date).date()

        assert (
            len([name for first, last, name in SPEAKER_TERMS if first <= day <= last])
            == 1
        ), role.sitting_date


def test_each_entry_is_resolved_to_the_one_stored_row_it_names() -> None:
    removal = _build_attendance_removal("2.30 p.m", False)
    correction = _build_attendance_correction()
    role = _build_attendance_speaker_role()
    cleanup = AttendanceCleanup(
        removals=[removal], corrections=[correction], speaker_roles=[role]
    )
    removal_row = _build_attendance(1, "2.30 p.m", False)
    correction_row = _build_attendance(2, "Wong Lm Ken", True, "Alexandra")
    role_row = _build_attendance(3, "Speaker", True, "Sir George Oehlers, O.B.E.")
    other_rows = [
        _build_attendance(4, "2.30 p.m", True),
        _build_attendance(5, "Wong Lm Ken", True, "Elsewhere"),
        _build_attendance(6, "Speaker", True, None),
    ]

    resolution = resolve_attendance_cleanup_rows(
        cleanup,
        {_SITTING_DATE: 1},
        {1: [removal_row, correction_row, role_row, *other_rows]},
    )

    assert resolution.already_clean == []
    assert resolution.entry_to_attendance == {
        removal: removal_row,
        correction: correction_row,
        role: role_row,
    }


def test_a_removal_that_names_identical_rows_resolves_to_the_last_of_them() -> None:
    removal = _build_attendance_removal(identical_rows=2)
    cleanup = AttendanceCleanup(removals=[removal], corrections=[], speaker_roles=[])
    first_row = _build_attendance(1)
    last_row = _build_attendance(2)

    resolution = resolve_attendance_cleanup_rows(
        cleanup, {_SITTING_DATE: 1}, {1: [last_row, first_row]}
    )

    assert resolution.entry_to_attendance == {removal: last_row}


def test_entries_whose_rows_are_already_clean_are_set_aside() -> None:
    removal = _build_attendance_removal("Gone")
    twin_removal = _build_attendance_removal("Twin", identical_rows=2)
    correction = _build_attendance_correction()
    role = _build_attendance_speaker_role()
    cleanup = AttendanceCleanup(
        removals=[removal, twin_removal], corrections=[correction], speaker_roles=[role]
    )
    stored_rows = [
        _build_attendance(1, "Twin"),
        _build_attendance(2, "Wong Lin Ken", True, "Alexandra"),
    ]

    resolution = resolve_attendance_cleanup_rows(
        cleanup, {_SITTING_DATE: 1}, {1: stored_rows}
    )

    assert resolution.entry_to_attendance == {}
    assert resolution.already_clean == [removal, twin_removal, correction, role]


@pytest.mark.parametrize(
    "stored_rows",
    [
        [],
        [_build_attendance(1, "Wong Lin Ken", True, "Alexandra")] * 2,
        [_build_attendance(1, "Wong Lin Ken", False, "Alexandra")],
        [_build_attendance(1, "Wong Lin Ken", True, "Elsewhere")],
    ],
)
def test_a_correction_with_no_before_row_and_no_single_after_row_is_refused(
    stored_rows: list[Attendance],
) -> None:
    cleanup = AttendanceCleanup(
        removals=[], corrections=[_build_attendance_correction()], speaker_roles=[]
    )

    with pytest.raises(HansardWriteCheckError, match="0 stored rows"):
        resolve_attendance_cleanup_rows(cleanup, {_SITTING_DATE: 1}, {1: stored_rows})


def test_a_removal_of_twin_rows_with_none_left_is_refused() -> None:
    cleanup = AttendanceCleanup(
        removals=[_build_attendance_removal(identical_rows=2)],
        corrections=[],
        speaker_roles=[],
    )

    with pytest.raises(HansardWriteCheckError, match="0 stored rows, expected 2"):
        resolve_attendance_cleanup_rows(cleanup, {_SITTING_DATE: 1}, {1: []})


def test_unresolved_entries_are_refused_in_one_error_that_names_each() -> None:
    cleanup = AttendanceCleanup(
        removals=[
            _build_attendance_removal("Stored twice"),
            _build_attendance_removal("Twin", identical_rows=2),
        ],
        corrections=[_build_attendance_correction()],
        speaker_roles=[],
    )
    sitting_id_to_attendances = {
        1: [_build_attendance(1, "Stored twice"), _build_attendance(2, "Stored twice")]
    }

    with pytest.raises(HansardWriteCheckError) as error_info:
        resolve_attendance_cleanup_rows(
            cleanup, {_SITTING_DATE: 1}, sitting_id_to_attendances
        )

    message = str(error_info.value)
    assert "'Twin' present=True: 0 stored rows, expected 2" in message
    assert "'Stored twice' present=True: 2 stored rows, expected 1" in message
    assert "'Wong Lm Ken' present=True location='Alexandra': 0 stored rows" in message


def test_an_entry_on_a_date_with_no_sitting_is_refused() -> None:
    cleanup = AttendanceCleanup(
        removals=[_build_attendance_removal()], corrections=[], speaker_roles=[]
    )

    with pytest.raises(HansardWriteCheckError, match="no sitting"):
        resolve_attendance_cleanup_rows(cleanup, {}, {})


def test_an_entry_listed_twice_is_refused() -> None:
    cleanup = AttendanceCleanup(
        removals=[_build_attendance_removal(), _build_attendance_removal()],
        corrections=[],
        speaker_roles=[],
    )

    with pytest.raises(HansardWriteCheckError, match="appears twice"):
        resolve_attendance_cleanup_rows(
            cleanup, {_SITTING_DATE: 1}, {1: [_build_attendance(1)]}
        )


def test_two_entries_that_name_one_row_are_refused() -> None:
    cleanup = AttendanceCleanup(
        removals=[_build_attendance_removal("Wong Lm Ken")],
        corrections=[_build_attendance_correction()],
        speaker_roles=[],
    )
    stored_row = _build_attendance(1, "Wong Lm Ken", True, "Alexandra")

    with pytest.raises(HansardWriteCheckError, match="appears twice"):
        resolve_attendance_cleanup_rows(cleanup, {_SITTING_DATE: 1}, {1: [stored_row]})


def test_a_removal_is_planned_for_the_row_its_entry_resolved_to() -> None:
    removal = _build_attendance_removal("2.30 p.m", False)
    cleanup = AttendanceCleanup(removals=[removal], corrections=[], speaker_roles=[])

    plan = build_attendance_cleanup_plan(
        cleanup, {removal: _build_attendance(1, "2.30 p.m", False)}, {}, {}, {}
    )

    assert plan.removal_id_to_reason == {1: AttendanceCleanupReason.NOT_A_NAME}
    assert plan.updates == []


def test_a_correction_renames_the_row_and_links_it() -> None:
    correction = _build_attendance_correction()
    cleanup = AttendanceCleanup(removals=[], corrections=[correction], speaker_roles=[])
    stored_row = _build_attendance(1, "Wong Lm Ken", True, "Alexandra")

    plan = build_attendance_cleanup_plan(
        cleanup, {correction: stored_row}, {}, {1: 5}, {}
    )

    assert plan.updates == [
        AttendanceUpdate(
            1, "Wong Lin Ken", "Alexandra", 5, AttendanceCleanupReason.OCR_ALIAS
        )
    ]


@pytest.mark.parametrize(
    ("stored_row", "id_to_speaker_id"),
    [
        (_build_attendance(1, "Wong Lm Ken", True, "Alexandra", speaker_id=9), {1: 5}),
        (_build_attendance(1, "Wong Lm Ken", True, "Alexandra"), {}),
    ],
)
def test_a_correction_is_refused_when_the_row_is_linked_or_the_name_has_no_speaker(
    stored_row: Attendance, id_to_speaker_id: dict[int, int]
) -> None:
    correction = _build_attendance_correction()
    cleanup = AttendanceCleanup(removals=[], corrections=[correction], speaker_roles=[])

    with pytest.raises(HansardWriteCheckError):
        build_attendance_cleanup_plan(
            cleanup, {correction: stored_row}, {}, id_to_speaker_id, {}
        )


def test_a_speaker_role_row_is_linked_to_the_presiding_officer_when_he_has_no_other_row() -> (
    None
):
    role = _build_attendance_speaker_role()
    cleanup = AttendanceCleanup(removals=[], corrections=[], speaker_roles=[role])
    role_row = _build_attendance(1, "Speaker", True, "Sir George Oehlers, O.B.E.")
    other_row = _build_attendance(2, "Someone Else", True, speaker_id=8)

    plan = build_attendance_cleanup_plan(
        cleanup,
        {role: role_row},
        {1: [role_row, other_row]},
        {1: _HOLDER_ID},
        {_HOLDER_ID: _HOLDER_NAME},
    )

    assert plan.removal_id_to_reason == {}
    assert plan.updates == [
        AttendanceUpdate(
            1, _HOLDER_NAME, None, _HOLDER_ID, AttendanceCleanupReason.PRESIDING_OFFICER
        )
    ]


def test_a_speaker_role_row_is_removed_when_the_presiding_officer_has_another_row() -> (
    None
):
    role = _build_attendance_speaker_role()
    cleanup = AttendanceCleanup(removals=[], corrections=[], speaker_roles=[role])
    role_row = _build_attendance(1, "Speaker", True, "Sir George Oehlers, O.B.E.")
    holder_row = _build_attendance(2, _HOLDER_NAME, True, speaker_id=_HOLDER_ID)

    plan = build_attendance_cleanup_plan(
        cleanup,
        {role: role_row},
        {1: [role_row, holder_row]},
        {1: _HOLDER_ID},
        {_HOLDER_ID: _HOLDER_NAME},
    )

    assert plan.removal_id_to_reason == {1: AttendanceCleanupReason.REPEATED_ATTENDEE}
    assert plan.updates == []


def test_a_row_of_the_presiding_officer_that_is_itself_removed_does_not_count() -> None:
    removal = _build_attendance_removal(_HOLDER_NAME)
    role = _build_attendance_speaker_role()
    cleanup = AttendanceCleanup(
        removals=[removal], corrections=[], speaker_roles=[role]
    )
    role_row = _build_attendance(1, "Speaker", True, "Sir George Oehlers, O.B.E.")
    holder_row = _build_attendance(2, _HOLDER_NAME, True, speaker_id=_HOLDER_ID)

    plan = build_attendance_cleanup_plan(
        cleanup,
        {removal: holder_row, role: role_row},
        {1: [role_row, holder_row]},
        {1: _HOLDER_ID},
        {_HOLDER_ID: _HOLDER_NAME},
    )

    assert plan.removal_id_to_reason == {2: AttendanceCleanupReason.NOT_A_NAME}
    assert [update.id for update in plan.updates] == [1]


def test_a_correction_whose_row_holds_the_after_values_and_the_link_is_already_clean() -> (
    None
):
    correction = _build_attendance_correction()
    cleanup = AttendanceCleanup(removals=[], corrections=[correction], speaker_roles=[])
    stored_row = _build_attendance(1, "Wong Lin Ken", True, "Alexandra", speaker_id=5)

    plan = build_attendance_cleanup_plan(
        cleanup, {correction: stored_row}, {}, {1: 5}, {}
    )

    assert plan.already_clean_entries == [correction]
    assert plan.updates == []


def test_a_speaker_role_row_linked_to_the_presiding_officer_is_already_clean() -> None:
    role = _build_attendance_speaker_role()
    cleanup = AttendanceCleanup(removals=[], corrections=[], speaker_roles=[role])
    role_row = _build_attendance(
        1, "Speaker", True, "Sir George Oehlers, O.B.E.", speaker_id=_HOLDER_ID
    )

    plan = build_attendance_cleanup_plan(
        cleanup,
        {role: role_row},
        {1: [role_row]},
        {1: _HOLDER_ID},
        {_HOLDER_ID: _HOLDER_NAME},
    )

    assert plan.already_clean_entries == [role]
    assert plan.removal_id_to_reason == {}
    assert plan.updates == []


def test_a_speaker_role_row_linked_to_someone_else_is_refused() -> None:
    role = _build_attendance_speaker_role()
    cleanup = AttendanceCleanup(removals=[], corrections=[], speaker_roles=[role])
    role_row = _build_attendance(
        1, "Speaker", True, "Sir George Oehlers, O.B.E.", speaker_id=99
    )

    with pytest.raises(HansardWriteCheckError, match="linked to speaker 99"):
        build_attendance_cleanup_plan(
            cleanup,
            {role: role_row},
            {1: [role_row]},
            {1: _HOLDER_ID},
            {_HOLDER_ID: _HOLDER_NAME},
        )


def test_a_speaker_role_row_with_no_presiding_officer_is_refused() -> None:
    role = _build_attendance_speaker_role()
    cleanup = AttendanceCleanup(removals=[], corrections=[], speaker_roles=[role])
    role_row = _build_attendance(1, "Speaker", True, "Sir George Oehlers, O.B.E.")

    with pytest.raises(HansardWriteCheckError):
        build_attendance_cleanup_plan(
            cleanup, {role: role_row}, {1: [role_row]}, {}, {}
        )
