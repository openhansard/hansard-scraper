from collections import defaultdict
from datetime import date
from typing import Iterable, Optional

from sqlmodel import Session

from crud.attendance import CRUDAttendance
from crud.sitting import CRUDSitting
from utils.near_miss_name import SittingAttendees
from utils.parliament_numbers import infer_parliament
from utils.sitting_dates import parse_sitting_date


# NOTE: reads every sitting of each Parliament the given sittings belong to, because a member a list leaves out is on another list.
def get_parliament_number_to_attendee_speaker_ids(
    session: Session, sitting_ids: Iterable[int]
) -> dict[Optional[int], frozenset[int]]:
    sitting_id_to_parliament_number = {
        sitting_date_row.id: infer_parliament(
            sitting_date_row.parlement_no, sitting_date_row.volume_no
        )
        for sitting_date_row in CRUDSitting(session).get_date_rows()
    }
    wanted_parliament_numbers = {
        sitting_id_to_parliament_number[sitting_id] for sitting_id in sitting_ids
    }
    return {
        wanted_parliament_number: frozenset(
            CRUDAttendance(
                session
            ).get_distinct_speaker_ids_by_sitting_ids_and_speaker_id_not_null(
                [
                    sitting_id
                    for sitting_id, parliament_number in sitting_id_to_parliament_number.items()
                    if parliament_number == wanted_parliament_number
                ]
            )
        )
        for wanted_parliament_number in wanted_parliament_numbers
    }


def get_sitting_date_to_attendees(
    session: Session, sitting_dates: Iterable[date]
) -> dict[date, SittingAttendees]:
    wanted_dates = set(sitting_dates)
    sitting_id_to_date: dict[int, date] = {}
    sitting_date_to_parliament_number: dict[date, Optional[int]] = {}
    for sitting_date_row in CRUDSitting(session).get_date_rows():
        sitting_date = parse_sitting_date(sitting_date_row.sitting_date).date()
        if sitting_date not in wanted_dates:
            continue
        sitting_id_to_date[sitting_date_row.id] = sitting_date
        sitting_date_to_parliament_number[sitting_date] = infer_parliament(
            sitting_date_row.parlement_no, sitting_date_row.volume_no
        )
    parliament_number_to_attendee_speaker_ids = (
        get_parliament_number_to_attendee_speaker_ids(session, sitting_id_to_date)
    )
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
            parliament_number_to_attendee_speaker_ids.get(
                sitting_date_to_parliament_number.get(sitting_date), frozenset()
            ),
        )
        for sitting_date in wanted_dates
    }
