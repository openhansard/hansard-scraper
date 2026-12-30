from collections import defaultdict
from datetime import datetime

from sqlmodel import Session

from crud.attendance_office import CRUDAttendanceOffice
from crud.ministry import CRUDMinistry
from crud.office_printed_range import CRUDOfficePrintedRange
from crud.office_title_ministry import CRUDOfficeTitleMinistry
from crud.speaker import CRUDSpeaker
from services.attendance import build_speaker_lookups
from services.office_holder import build_office_holder_index, get_attendance_title_key
from services.printed_member import SpeakerResolution
from utils.data_files import get_person_name_spellings
from utils.division_vote_name import get_name_words
from utils.sitting_dates import parse_sitting_date


def build_speaker_resolution(session: Session) -> SpeakerResolution:
    speakers = CRUDSpeaker(session).get_all()
    office_title_ministry_rows = CRUDOfficeTitleMinistry(session).get_rows()
    office_printed_to_ministry_names: dict[str, list[str]] = defaultdict(list)
    ministry_id_to_name = {
        ministry.id: ministry.name for ministry in CRUDMinistry(session).get_all()
    }
    for office_title_ministry_row in office_title_ministry_rows:
        office_printed_to_ministry_names[
            office_title_ministry_row.office_printed
        ].append(ministry_id_to_name[office_title_ministry_row.ministry_id])
    date_title_to_speaker_ids: defaultdict[tuple[datetime, str], set[int]] = (
        defaultdict(set)
    )
    for attendance_office_row in CRUDAttendanceOffice(session).get_sitting_rows():
        if attendance_office_row.speaker_id is not None:
            date_title_to_speaker_ids[
                (
                    parse_sitting_date(attendance_office_row.sitting_date),
                    get_attendance_title_key(attendance_office_row.office_printed),
                )
            ].add(attendance_office_row.speaker_id)
    return SpeakerResolution(
        build_speaker_lookups(speakers, get_person_name_spellings()),
        {
            (speaker.name, speaker.parliament_number): speaker.id
            for speaker in speakers
            if speaker.id is not None
        },
        build_office_holder_index(
            CRUDOfficePrintedRange(session).get_rows(),
            dict(office_printed_to_ministry_names),
            list(ministry_id_to_name.values()),
        ),
        {
            date_title: frozenset(speaker_ids)
            for date_title, speaker_ids in date_title_to_speaker_ids.items()
        },
        {
            speaker.id: get_name_words(speaker.name)
            for speaker in speakers
            if speaker.id is not None
        },
    )
