from collections import defaultdict
from datetime import date
from typing import Iterable

from sqlmodel import Session

from crud.attendance import CRUDAttendance
from crud.sitting import CRUDSitting
from utils.sitting_dates import parse_sitting_date


def get_sitting_date_to_attendee_speaker_ids(
    session: Session, sitting_dates: Iterable[date]
) -> dict[date, frozenset[int]]:
    wanted_dates = set(sitting_dates)
    sitting_id_to_date = {
        sitting_date_row.id: sitting_date
        for sitting_date_row in CRUDSitting(session).get_date_rows()
        if (sitting_date := parse_sitting_date(sitting_date_row.sitting_date).date())
        in wanted_dates
    }
    sitting_date_to_speaker_ids: defaultdict[date, set[int]] = defaultdict(set)
    for attendance_member_row in CRUDAttendance(
        session
    ).get_member_rows_by_sitting_ids_and_speaker_id_not_null(
        sorted(sitting_id_to_date)
    ):
        sitting_date_to_speaker_ids[
            sitting_id_to_date[attendance_member_row.sitting_id]
        ].add(attendance_member_row.speaker_id)
    return {
        sitting_date: frozenset(speaker_ids)
        for sitting_date, speaker_ids in sitting_date_to_speaker_ids.items()
    }
