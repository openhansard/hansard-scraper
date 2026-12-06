from dataclasses import dataclass
from typing import Optional

from database.attendance import Attendance
from enums import AttendanceCleanupReason
from exceptions import HansardWriteCheckError
from schemas.attendance_cleanup import (
    AttendanceCleanup,
    AttendanceCorrection,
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
    already_clean_entries: list[AttendanceRowKey]


@dataclass(frozen=True)
class AttendanceCleanupResolution:
    entry_to_attendance: dict[AttendanceRowKey, Attendance]
    already_clean: list[AttendanceRowKey]


def get_stored_attendance_id(attendance: Attendance) -> int:
    if attendance.id is None:
        raise HansardWriteCheckError("A stored attendance row holds no id")
    return attendance.id


def describe_cleanup_entry(entry: AttendanceRowKey) -> str:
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


def _is_row_the_after_of_correction(
    attendance: Attendance, correction: AttendanceCorrection
) -> bool:
    return (
        attendance.speaker_name == correction.speaker_name_after
        and attendance.location_name == correction.location_name_after
        and attendance.is_present == correction.is_present
    )


def _is_entry_already_clean(
    entry: AttendanceRowKey,
    named_count: int,
    sitting_attendances: list[Attendance],
) -> Optional[bool]:
    """True when the entry is already clean, False when it has a row to act on,
    None when the stored rows fit neither."""
    if isinstance(entry, AttendanceRemoval):
        if named_count == entry.identical_rows:
            return False
        if named_count == 0 and entry.identical_rows == 1:
            return True
        if named_count == 1 and entry.identical_rows > 1:
            return True
        return None
    if named_count > 1:
        return None
    if named_count == 1:
        return False
    if isinstance(entry, AttendanceCorrection):
        after_count = sum(
            _is_row_the_after_of_correction(attendance, entry)
            for attendance in sitting_attendances
        )
        return True if after_count == 1 else None
    return True


def resolve_attendance_cleanup_rows(
    cleanup: AttendanceCleanup,
    sitting_date_to_id: dict[str, int],
    sitting_id_to_attendances: dict[int, list[Attendance]],
) -> AttendanceCleanupResolution:
    entries = (*cleanup.removals, *cleanup.corrections, *cleanup.speaker_roles)
    entry_to_attendance: dict[AttendanceRowKey, Attendance] = {}
    already_clean: list[AttendanceRowKey] = []
    unresolved_descriptions = []
    for entry in entries:
        sitting_id = sitting_date_to_id.get(entry.sitting_date)
        if sitting_id is None:
            unresolved_descriptions.append(
                f"{describe_cleanup_entry(entry)}: no sitting"
            )
            continue
        sitting_attendances = sitting_id_to_attendances.get(sitting_id, [])
        named_attendances = sorted(
            (
                attendance
                for attendance in sitting_attendances
                if _is_row_named_by_entry(attendance, entry)
            ),
            key=lambda attendance: attendance.id or 0,
        )
        is_already_clean = _is_entry_already_clean(
            entry, len(named_attendances), sitting_attendances
        )
        if is_already_clean is None:
            expected_count = (
                entry.identical_rows if isinstance(entry, AttendanceRemoval) else 1
            )
            unresolved_descriptions.append(
                f"{describe_cleanup_entry(entry)}: {len(named_attendances)} stored rows, expected {expected_count}"
            )
        elif is_already_clean:
            already_clean.append(entry)
        else:
            entry_to_attendance[entry] = named_attendances[-1]
    if unresolved_descriptions:
        raise HansardWriteCheckError(
            "The cleanup file names attendance rows that are not stored exactly as named: "
            + "; ".join(unresolved_descriptions)
        )
    attendance_ids = [attendance.id for attendance in entry_to_attendance.values()]
    if len(entry_to_attendance) + len(already_clean) != len(entries) or len(
        set(attendance_ids)
    ) != len(attendance_ids):
        raise HansardWriteCheckError(
            "An attendance row appears twice in the cleanup file"
        )
    return AttendanceCleanupResolution(entry_to_attendance, already_clean)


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
        if removal not in entry_to_attendance:
            continue
        attendance_id = get_stored_attendance_id(entry_to_attendance[removal])
        removal_id_to_reason[attendance_id] = removal.reason

    already_clean_entries: list[AttendanceRowKey] = []
    updates = []
    for correction in cleanup.corrections:
        if correction not in entry_to_attendance:
            continue
        attendance = entry_to_attendance[correction]
        attendance_id = get_stored_attendance_id(attendance)
        try:
            speaker_id = attendance_id_to_speaker_id[attendance_id]
        except KeyError as error:
            raise HansardWriteCheckError(
                f"Attendance row {attendance.id}: no speaker row for {correction.speaker_name_after!r}"
            ) from error
        # A row that already holds the after-values and the link (stage 8 links it now) needs nothing.
        if (
            _is_row_the_after_of_correction(attendance, correction)
            and attendance.speaker_id == speaker_id
        ):
            already_clean_entries.append(correction)
            continue
        _validate_can_link_row(attendance)
        updates.append(
            AttendanceUpdate(
                attendance_id,
                correction.speaker_name_after,
                correction.location_name_after,
                speaker_id,
                correction.reason,
            )
        )

    refused_descriptions = []
    for role in cleanup.speaker_roles:
        if role not in entry_to_attendance:
            continue
        attendance = entry_to_attendance[role]
        attendance_id = get_stored_attendance_id(attendance)
        try:
            holder_id = attendance_id_to_speaker_id[attendance_id]
        except KeyError as error:
            raise HansardWriteCheckError(
                f"Attendance row {attendance.id}: no presiding officer for {role.sitting_date}"
            ) from error
        if attendance.speaker_id is not None:
            if attendance.speaker_id == holder_id:
                already_clean_entries.append(role)
            else:
                refused_descriptions.append(
                    f"{describe_cleanup_entry(role)}: row {attendance.id} is linked to speaker {attendance.speaker_id}, not the presiding officer {holder_id}"
                )
            continue
        is_holder_repeated = any(
            other_attendance.id != attendance.id
            and other_attendance.id not in removal_id_to_reason
            and other_attendance.speaker_id == holder_id
            for other_attendance in sitting_id_to_attendances[attendance.sitting_id]
        )
        if is_holder_repeated:
            removal_id_to_reason[attendance_id] = (
                AttendanceCleanupReason.REPEATED_ATTENDEE
            )
            continue
        updates.append(
            AttendanceUpdate(
                attendance_id,
                speaker_id_to_name[holder_id],
                None,
                holder_id,
                AttendanceCleanupReason.PRESIDING_OFFICER,
            )
        )

    if refused_descriptions:
        raise HansardWriteCheckError(
            "The cleanup file names speaker rows linked to someone else: "
            + "; ".join(refused_descriptions)
        )
    return AttendanceCleanupPlan(removal_id_to_reason, updates, already_clean_entries)
