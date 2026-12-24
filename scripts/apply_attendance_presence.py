import argparse
import json
from collections import defaultdict
from dataclasses import asdict
from pathlib import Path
from typing import Optional

from sqlmodel import Session

from crud.attendance import CRUDAttendance
from crud.sitting import CRUDSitting
from crud.speaker import CRUDSpeaker
from database.attendance import Attendance
from database.init import engine
from exceptions import HansardWriteCheckError
from logs import logger
from populate.written_tables import vacuum_analyze_written_tables
from services.attendance import (
    AttendancePresenceChange,
    build_constituency_lookups,
    build_sitting_attendances,
    build_speaker_lookups,
    get_attendance_presence_changes,
)
from settings import settings
from utils.data_files import get_constituency_names, get_person_name_spellings
from utils.write_target import validate_can_write


def get_planned_changes(
    session: Session, sitting_ids: list[int]
) -> list[AttendancePresenceChange]:
    lookups = build_speaker_lookups(
        CRUDSpeaker(session).get_all(), get_person_name_spellings()
    )
    constituency_lookups = build_constituency_lookups(get_constituency_names())
    sittings = CRUDSitting(session).get_by_ids(sitting_ids)
    if len(sittings) != len(set(sitting_ids)):
        raise HansardWriteCheckError(
            f"{len(sittings)} of {len(set(sitting_ids))} sittings are stored"
        )
    sitting_id_to_attendances: dict[int, list[Attendance]] = defaultdict(list)
    for attendance in CRUDAttendance(session).get_by_sitting_ids(sitting_ids):
        sitting_id_to_attendances[attendance.sitting_id].append(attendance)
    presence_changes = []
    for sitting in sittings:
        presence_changes.extend(
            get_attendance_presence_changes(
                sitting.id,
                sitting_id_to_attendances[sitting.id],
                build_sitting_attendances(sitting, lookups, constituency_lookups),
            )
        )
    return sorted(presence_changes, key=lambda presence_change: presence_change.id)


def _validate_rows_hold(
    session: Session,
    presence_changes: list[AttendancePresenceChange],
    attendance_id_to_is_present: dict[int, Optional[bool]],
) -> None:
    attendances = CRUDAttendance(session).get_by_ids_for_update(
        [presence_change.id for presence_change in presence_changes]
    )
    if len(attendances) != len(presence_changes):
        raise HansardWriteCheckError(
            f"{len(attendances)} of {len(presence_changes)} planned attendance rows are stored"
        )
    id_to_attendance = {attendance.id: attendance for attendance in attendances}
    for presence_change in presence_changes:
        attendance = id_to_attendance[presence_change.id]
        planned = (
            presence_change.sitting_id,
            presence_change.speaker_name,
            presence_change.location_name,
            presence_change.speaker_id,
            attendance_id_to_is_present[presence_change.id],
        )
        stored = (
            attendance.sitting_id,
            attendance.speaker_name,
            attendance.location_name,
            attendance.speaker_id,
            attendance.is_present,
        )
        if stored != planned:
            raise HansardWriteCheckError(
                f"Attendance row {attendance.id} holds {stored}, planned {planned}"
            )


def apply_attendance_presence(
    sitting_ids: list[int], plan_path: Path, is_commit: bool
) -> None:
    if not is_commit:
        with Session(engine) as session:
            presence_changes = get_planned_changes(session, sitting_ids)
        for presence_change in presence_changes:
            logger.info(
                f"Attendance row {presence_change.id}, sitting {presence_change.sitting_id}: "
                f"{presence_change.speaker_name!r} ({presence_change.location_name}), "
                f"is_present {presence_change.is_present_before} -> {presence_change.is_present_after}"
            )
        logger.info(
            f"Plan: {len(presence_changes)} presence changes in {len(set(sitting_ids))} sittings"
        )
        plan_path.write_text(
            json.dumps(
                [asdict(presence_change) for presence_change in presence_changes],
                indent=1,
                ensure_ascii=False,
            )
        )
        logger.info("Dry run: nothing written")
        return

    validate_can_write(settings.database_url)
    reviewed_plan = json.loads(plan_path.read_text())
    with Session(engine) as session:
        presence_changes = get_planned_changes(session, sitting_ids)
        if [
            asdict(presence_change) for presence_change in presence_changes
        ] != reviewed_plan:
            raise HansardWriteCheckError("The plan differs from the reviewed plan")
        _validate_rows_hold(
            session,
            presence_changes,
            {
                presence_change.id: presence_change.is_present_before
                for presence_change in presence_changes
            },
        )
        attendance_id_to_is_present_after = {
            presence_change.id: presence_change.is_present_after
            for presence_change in presence_changes
        }
        updated_count = CRUDAttendance(session).set_is_present_bulk(
            attendance_id_to_is_present_after
        )
        if updated_count != len(presence_changes):
            raise HansardWriteCheckError(
                f"Updated {updated_count} attendance rows, planned {len(presence_changes)}"
            )
        session.expire_all()
        _validate_rows_hold(
            session, presence_changes, attendance_id_to_is_present_after
        )
        session.commit()
        logger.info(f"Committed: {len(presence_changes)} presence changes")
        vacuum_analyze_written_tables(session, [Attendance.__tablename__])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Set stored attendance presence to the presence stage 7 builds, in the sittings given, where nothing else differs"
    )
    parser.add_argument(
        "plan", type=Path, help="the plan file: written by a dry run, read by --commit"
    )
    parser.add_argument(
        "--sitting-id",
        type=int,
        nargs="+",
        required=True,
        help="the sittings to plan (sitting.id)",
    )
    parser.add_argument(
        "--commit",
        action="store_true",
        help="build the plan again, refuse unless it equals the reviewed file, and write it",
    )
    arguments = parser.parse_args()
    apply_attendance_presence(arguments.sitting_id, arguments.plan, arguments.commit)
