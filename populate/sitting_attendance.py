from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from sqlmodel import Session

from crud.attendance import CRUDAttendance
from crud.sitting import CRUDSitting
from enums import OfficeSource
from services.attendance import get_sitting_entry_offices
from utils.office import Office
from utils.sitting_dates import get_sitting_date_key
from utils.speaker_resolution import SpeakerLookups

_SITTING_BATCH = 20


@dataclass(frozen=True)
class SittingAttendance:
    offices: dict[int, Office]
    listed_speaker_ids: frozenset[int]
    present_speaker_ids: frozenset[int]
    unlinked_offices_printed: tuple[str, ...]


def get_sitting_date_to_attendance(
    session: Session, sitting_dates: list[datetime], lookups: SpeakerLookups
) -> dict[datetime, SittingAttendance]:
    sitting_date_to_attendance = {
        sitting_date: SittingAttendance({}, frozenset(), frozenset(), ())
        for sitting_date in sitting_dates
    }
    sitting_date_key_to_sitting_date = {
        get_sitting_date_key(sitting_date): sitting_date
        for sitting_date in sitting_dates
    }
    sitting_date_keys = list(sitting_date_key_to_sitting_date)
    for start in range(0, len(sitting_date_keys), _SITTING_BATCH):
        sitting_attendance_text_rows = CRUDSitting(
            session
        ).get_attendance_text_rows_by_sitting_dates(
            sitting_date_keys[start : start + _SITTING_BATCH]
        )
        sitting_id_and_speaker_name_to_speaker_id: dict[
            tuple[int, Optional[str]], int
        ] = {}
        sitting_id_to_listed_speaker_ids: defaultdict[int, set[int]] = defaultdict(set)
        sitting_id_to_present_speaker_ids: defaultdict[int, set[int]] = defaultdict(set)
        for attendance_name_row in CRUDAttendance(
            session
        ).get_name_rows_by_sitting_ids_and_speaker_id_not_null(
            [
                sitting_attendance_text_row.id
                for sitting_attendance_text_row in sitting_attendance_text_rows
            ]
        ):
            sitting_id_and_speaker_name_to_speaker_id[
                (attendance_name_row.sitting_id, attendance_name_row.speaker_name)
            ] = attendance_name_row.speaker_id
            sitting_id_to_listed_speaker_ids[attendance_name_row.sitting_id].add(
                attendance_name_row.speaker_id
            )
            if attendance_name_row.is_present is True:
                sitting_id_to_present_speaker_ids[attendance_name_row.sitting_id].add(
                    attendance_name_row.speaker_id
                )
        for sitting_attendance_text_row in sitting_attendance_text_rows:
            attendance_offices: dict[int, Office] = {}
            unlinked_offices_printed: list[str] = []
            for entry_office in get_sitting_entry_offices(
                sitting_attendance_text_row, lookups
            ):
                speaker_id = sitting_id_and_speaker_name_to_speaker_id.get(
                    (sitting_attendance_text_row.id, entry_office.speaker_name)
                )
                if speaker_id is None:
                    unlinked_offices_printed.append(entry_office.office_printed)
                    continue
                attendance_offices.setdefault(
                    speaker_id,
                    Office(entry_office.office_printed, OfficeSource.ATTENDANCE_LIST),
                )
            sitting_date_to_attendance[
                sitting_date_key_to_sitting_date[
                    sitting_attendance_text_row.sitting_date
                ]
            ] = SittingAttendance(
                attendance_offices,
                frozenset(
                    sitting_id_to_listed_speaker_ids.get(
                        sitting_attendance_text_row.id, set()
                    )
                ),
                frozenset(
                    sitting_id_to_present_speaker_ids.get(
                        sitting_attendance_text_row.id, set()
                    )
                ),
                tuple(unlinked_offices_printed),
            )
    return sitting_date_to_attendance
