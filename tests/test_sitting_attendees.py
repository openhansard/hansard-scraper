from datetime import date

from sqlmodel import Session

from database.attendance import Attendance
from database.sitting import Sitting
from database.speaker import Speaker
from populate.sitting_attendees import (
    get_parliament_number_to_attendee_speaker_ids,
    get_sitting_date_to_attendees,
)
from utils.near_miss_name import SittingAttendees

_NAME_TO_PARLIAMENT_NUMBER = {
    "P. Govindaswamy": 1,
    "S. Rajaratnam": 1,
    "N. Govindasamy": 2,
}
_SITTING_ID_TO_LISTED_NAMES = {
    1: ("P. Govindaswamy",),
    2: ("S. Rajaratnam",),
    3: ("P. Govindaswamy", "N. Govindasamy"),
}


def _seed_sittings(scratch_session: Session) -> dict[str, int]:
    speakers = [
        Speaker(
            name=name,
            party="PAP",
            is_legislative_assembly=False,
            parliament_number=parliament_number,
        )
        for name, parliament_number in _NAME_TO_PARLIAMENT_NUMBER.items()
    ]
    scratch_session.add_all(speakers)
    scratch_session.add_all(
        [
            Sitting(id=1, sitting_date="18-12-1963", volume_no=22),
            Sitting(id=2, sitting_date="19-12-1963", volume_no=22),
            Sitting(id=3, sitting_date="6-5-1968", parlement_no=2),
        ]
    )
    scratch_session.flush()
    name_to_speaker_id = {
        speaker.name: speaker.id for speaker in speakers if speaker.id is not None
    }
    scratch_session.add_all(
        [
            Attendance(
                sitting_id=sitting_id,
                speaker_name=name,
                speaker_id=name_to_speaker_id[name],
            )
            for sitting_id, listed_names in _SITTING_ID_TO_LISTED_NAMES.items()
            for name in listed_names
        ]
    )
    scratch_session.add(Attendance(sitting_id=1, speaker_name="Misprint"))
    scratch_session.commit()
    return name_to_speaker_id


def test_a_sitting_holds_its_own_list_and_every_list_of_its_parliament(
    scratch_session: Session,
) -> None:
    name_to_speaker_id = _seed_sittings(scratch_session)
    sitting_date = date(1963, 12, 18)

    assert get_sitting_date_to_attendees(scratch_session, [sitting_date]) == {
        sitting_date: SittingAttendees(
            sitting_date,
            frozenset({name_to_speaker_id["P. Govindaswamy"]}),
            ("Misprint",),
            frozenset(
                {
                    name_to_speaker_id["P. Govindaswamy"],
                    name_to_speaker_id["S. Rajaratnam"],
                }
            ),
        )
    }


def test_a_date_with_no_sitting_has_no_attendees(scratch_session: Session) -> None:
    _seed_sittings(scratch_session)
    sitting_date = date(1963, 12, 20)

    assert get_sitting_date_to_attendees(scratch_session, [sitting_date]) == {
        sitting_date: SittingAttendees(sitting_date, frozenset(), (), frozenset())
    }


def test_only_the_parliaments_of_the_sittings_asked_for_are_read(
    scratch_session: Session,
) -> None:
    name_to_speaker_id = _seed_sittings(scratch_session)

    assert get_parliament_number_to_attendee_speaker_ids(scratch_session, [3]) == {
        2: frozenset(
            {
                name_to_speaker_id["P. Govindaswamy"],
                name_to_speaker_id["N. Govindasamy"],
            }
        )
    }
