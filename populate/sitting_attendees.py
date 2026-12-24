from collections import defaultdict
from datetime import date
from typing import Iterable

from sqlmodel import Session

from crud.attendance import CRUDAttendance
from crud.sitting import CRUDSitting
from utils.near_miss_name import SittingAttendees
from utils.sitting_dates import parse_sitting_date


def get_sitting_date_to_attendees(
    session: Session, sitting_dates: Iterable[date]
) -> dict[date, SittingAttendees]:
    wanted_dates = set(sitting_dates)
    sitting_id_to_date = {
        sitting_date_row.id: sitting_date
        for sitting_date_row in CRUDSitting(session).get_date_rows()
        if (sitting_date := parse_sitting_date(sitting_date_row.sitting_date).date())
        in wanted_dates
    }
    sitting_date_to_speaker_ids: defaultdict[date, set[int]] = defaultdict(set)
    sitting_date_to_unlinked_names: defaultdict[date, list[str]] = defaultdict(list)
    for attendance_id_name_row in CRUDAttendance(
        session
    ).get_id_name_rows_by_sitting_ids(sorted(sitting_id_to_date)):
        sitting_date = sitting_id_to_date[attendance_id_name_row.sitting_id]
        if attendance_id_name_row.speaker_id is not None:
            sitting_date_to_speaker_ids[sitting_date].add(
                attendance_id_name_row.speaker_id
            )
            continue
        if attendance_id_name_row.speaker_name is not None:
            sitting_date_to_unlinked_names[sitting_date].append(
                attendance_id_name_row.speaker_name
            )
    return {
        sitting_date: SittingAttendees(
            sitting_date,
            frozenset(sitting_date_to_speaker_ids[sitting_date]),
            tuple(sitting_date_to_unlinked_names[sitting_date]),
        )
        for sitting_date in wanted_dates
    }
