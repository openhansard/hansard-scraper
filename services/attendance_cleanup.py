from dataclasses import dataclass
from typing import Optional

from database.attendance import Attendance
from enums import AttendanceCleanupReason
from exceptions import HansardWriteCheckError
from schemas.attendance_cleanup import (
    AttendanceCleanup,
    AttendanceLocatedRowKey,
    AttendanceRemoval,
    AttendanceRowKey,
)


@dataclass(frozen=True)
class AttendanceUpdate:
    id: int
    speaker_name: str
    location_name: Optional[str]
    speaker_id: int
    reason: AttendanceCleanupReason


@dataclass(frozen=True)
class AttendanceCleanupPlan:
    removal_id_to_reason: dict[int, AttendanceCleanupReason]
    updates: list[AttendanceUpdate]


def _describe_entry(entry: AttendanceRowKey) -> str:
    description = (
        f"{entry.sitting_date} {entry.speaker_name!r} present={entry.is_present}"
    )
    if isinstance(entry, AttendanceLocatedRowKey):
        return f"{description} location={entry.location_name!r}"
    return description


def _is_row_named_by_entry(attendance: Attendance, entry: AttendanceRowKey) -> bool:
    if attendance.speaker_name != entry.speaker_name:
        return False
    if attendance.is_present != entry.is_present:
        return False
    if isinstance(entry, AttendanceLocatedRowKey):
        return attendance.location_name == entry.location_name
    return True


def resolve_attendance_cleanup_rows(
    cleanup: AttendanceCleanup,
    sitting_date_to_id: dict[str, int],
    sitting_id_to_attendances: dict[int, list[Attendance]],
) -> dict[AttendanceRowKey, Attendance]:
    entries = (*cleanup.removals, *cleanup.corrections, *cleanup.speaker_roles)
    entry_to_attendance: dict[AttendanceRowKey, Attendance] = {}
    unresolved_descriptions = []
    for entry in entries:
        expected_count = (
            entry.identical_rows if isinstance(entry, AttendanceRemoval) else 1
        )
        sitting_id = sitting_date_to_id.get(entry.sitting_date)
        if sitting_id is None:
            unresolved_descriptions.append(f"{_describe_entry(entry)}: no sitting")
            continue
        named_attendances = sorted(
            (
                attendance
                for attendance in sitting_id_to_attendances.get(sitting_id, [])
                if _is_row_named_by_entry(attendance, entry)
            ),
            key=lambda attendance: attendance.id or 0,
        )
        if len(named_attendances) != expected_count:
            unresolved_descriptions.append(
                f"{_describe_entry(entry)}: {len(named_attendances)} stored rows, expected {expected_count}"
            )
            continue
        entry_to_attendance[entry] = named_attendances[-1]
    if unresolved_descriptions:
        raise HansardWriteCheckError(
            "The cleanup file names attendance rows that are not stored exactly as named: "
            + "; ".join(unresolved_descriptions)
        )
    attendance_ids = [attendance.id for attendance in entry_to_attendance.values()]
    if len(entry_to_attendance) != len(entries) or len(set(attendance_ids)) != len(
        attendance_ids
    ):
        raise HansardWriteCheckError(
            "An attendance row appears twice in the cleanup file"
        )
    return entry_to_attendance


def _validate_can_link_row(attendance: Attendance) -> None:
    if attendance.speaker_id is not None:
        raise HansardWriteCheckError(
            f"Attendance row {attendance.id}: already linked to speaker {attendance.speaker_id}"
        )


def build_attendance_cleanup_plan(
    cleanup: AttendanceCleanup,
    entry_to_attendance: dict[AttendanceRowKey, Attendance],
    sitting_id_to_attendances: dict[int, list[Attendance]],
    attendance_id_to_speaker_id: dict[int, int],
    speaker_id_to_name: dict[int, str],
) -> AttendanceCleanupPlan:
    removal_id_to_reason: dict[int, AttendanceCleanupReason] = {}
    for removal in cleanup.removals:
        removal_id_to_reason[entry_to_attendance[removal].id] = removal.reason

    updates = []
    for correction in cleanup.corrections:
        attendance = entry_to_attendance[correction]
        _validate_can_link_row(attendance)
        try:
            speaker_id = attendance_id_to_speaker_id[attendance.id]
        except KeyError as error:
            raise HansardWriteCheckError(
                f"Attendance row {attendance.id}: no speaker row for {correction.speaker_name_after!r}"
            ) from error
        updates.append(
            AttendanceUpdate(
                attendance.id,
                correction.speaker_name_after,
                correction.location_name_after,
                speaker_id,
                correction.reason,
            )
        )

    for role in cleanup.speaker_roles:
        attendance = entry_to_attendance[role]
        _validate_can_link_row(attendance)
        try:
            holder_id = attendance_id_to_speaker_id[attendance.id]
        except KeyError as error:
            raise HansardWriteCheckError(
                f"Attendance row {attendance.id}: no presiding officer for {role.sitting_date}"
            ) from error
        is_holder_repeated = any(
            other_attendance.id != attendance.id
            and other_attendance.id not in removal_id_to_reason
            and other_attendance.speaker_id == holder_id
            for other_attendance in sitting_id_to_attendances[attendance.sitting_id]
        )
        if is_holder_repeated:
            removal_id_to_reason[attendance.id] = (
                AttendanceCleanupReason.REPEATED_ATTENDEE
            )
            continue
        updates.append(
            AttendanceUpdate(
                attendance.id,
                speaker_id_to_name[holder_id],
                None,
                holder_id,
                AttendanceCleanupReason.PRESIDING_OFFICER,
            )
        )

    return AttendanceCleanupPlan(removal_id_to_reason, updates)
