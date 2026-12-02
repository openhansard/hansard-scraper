import re
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Optional

from sqlmodel import Session

from crud.attendance import AttendanceMemberRow, CRUDAttendance
from crud.attendance_office import CRUDAttendanceOffice
from crud.minutes import CRUDMinutes, MinutesTextRow
from crud.minutes_attendance_office import CRUDMinutesAttendanceOffice
from crud.sitting import CRUDSitting
from database.minutes_attendance_office import MinutesAttendanceOffice
from exceptions import HansardWriteCheckError
from logs import logger
from schemas.minutes_attendance_office_plan import (
    MinutesAttendanceOfficePlan,
    PlannedMinutesAttendanceOffice,
    SkippedMinutesAttendanceEntry,
)
from services.minutes_attendance_office import (
    get_matched_speaker_id,
    get_minutes_attendance_entries,
    get_title_words,
    is_title_readable,
)
from services.office_title_ministry import get_office_title_placements
from utils.data_files import get_ministry_names, get_office_title_ministries
from utils.sitting_dates import parse_sitting_date

_MINUTES_BATCH = 50
_UNREADABLE_TITLE_REASON = "a title word is not on the closed word list"
_SECOND_PRINTING_REASON = "the Member is printed earlier in the file"
_NO_SITTING_REASON = "no sitting row on this date"
_NO_PRESENT_HEADING_REASON = "no PRESENT heading"
_KNOWN_AGREEING_FIRST_DATE = date(2026, 8, 4)
_KNOWN_AGREEING_LAST_DATE = date(2026, 10, 7)
_TITLE_ROLE_PHRASES = (
    "Senior Minister of State",
    "Minister of State",
    "Senior Parliamentary Secretary",
    "Parliamentary Secretary",
    "Deputy Prime Minister",
    "Prime Minister",
    "Senior Minister",
    "Minister Mentor",
    "Coordinating Minister",
    "Co-ordinating Minister",
    "Second Minister",
    "Acting",
    "Minister-in-charge",
    "Minister in charge",
    "Deputy Leader of the House",
    "Leader of the House",
    "Deputy Government Whip",
    "Government Whip",
    "Deputy Speaker",
    "Leader of the Opposition",
)
_ROLE_PHRASE_SPELLINGS = {
    "co-ordinating minister": "coordinating minister",
    "minister in charge": "minister-in-charge",
}
_BRACKETED_RE = re.compile(r"\(([^()]+)\)")
_SPACE_RE = re.compile(r"\s+")
_SPACE = " "
_ROLE_PHRASE_SEPARATOR = " | "
_CURLY_APOSTROPHE = "’"
_APOSTROPHE = "'"
_FILE_ENTRY_LINE = ""


@dataclass(frozen=True)
class _KnownTitleCase:
    speaker_name: str
    first_date: date
    last_date: date


_KNOWN_DIFFERING_TITLE_CASES = (
    _KnownTitleCase("David Neo", date(2025, 9, 5), date(2026, 7, 7)),
    _KnownTitleCase("Gan Kim Yong", date(2025, 9, 5), date(2026, 7, 7)),
    _KnownTitleCase("Sim Ann", date(2025, 9, 5), date(2026, 7, 7)),
    _KnownTitleCase("Grace Fu Hai Yien", date(2025, 9, 5), date(2026, 7, 7)),
    _KnownTitleCase("Desmond Lee", date(2025, 9, 5), date(2026, 7, 7)),
    _KnownTitleCase("Lawrence Wong", date(2024, 5, 8), date(2024, 5, 8)),
    _KnownTitleCase("Mah Bow Tan", date(2006, 11, 2), date(2006, 11, 2)),
    _KnownTitleCase("Mah Bow Tan", date(2007, 2, 27), date(2007, 2, 27)),
    _KnownTitleCase("Vivian Balakrishnan", date(2005, 2, 28), date(2005, 2, 28)),
)


@dataclass(frozen=True)
class _TitleKey:
    role_phrases: frozenset[str]
    qualifiers: frozenset[str]
    ministry_names: Optional[frozenset[str]]


@dataclass(frozen=True)
class _TitlePlacementLookups:
    ministry_names_longest_first: list[str]
    title_to_ministry_names: dict[str, list[str]]


@dataclass(frozen=True)
class _PlannedMinutesFile:
    planned_rows: list[PlannedMinutesAttendanceOffice]
    skipped_entries: list[SkippedMinutesAttendanceEntry]


@dataclass(frozen=True)
class _ComparedTitle:
    planned_row: PlannedMinutesAttendanceOffice
    speaker_name: Optional[str]
    hansard_office_printed: str
    is_differing: bool


def _get_title_placement_lookups() -> _TitlePlacementLookups:
    return _TitlePlacementLookups(
        ministry_names_longest_first=sorted(
            get_ministry_names(), key=len, reverse=True
        ),
        title_to_ministry_names={
            office_title_ministry_entry.office_printed: office_title_ministry_entry.ministry_names
            for office_title_ministry_entry in get_office_title_ministries()
        },
    )


def _get_title_key(
    office_printed: str, title_placement_lookups: _TitlePlacementLookups
) -> _TitleKey:
    remaining_title = _SPACE_RE.sub(_SPACE, office_printed).replace(
        _CURLY_APOSTROPHE, _APOSTROPHE
    )
    role_phrases: set[str] = set()
    for title_role_phrase in _TITLE_ROLE_PHRASES:
        title_role_phrase_re = re.compile(re.escape(title_role_phrase), re.IGNORECASE)
        if title_role_phrase_re.search(remaining_title) is None:
            continue
        lowercase_role_phrase = title_role_phrase.lower()
        role_phrases.add(
            _ROLE_PHRASE_SPELLINGS.get(lowercase_role_phrase, lowercase_role_phrase)
        )
        remaining_title = title_role_phrase_re.sub(
            _ROLE_PHRASE_SEPARATOR, remaining_title
        )
    placements = get_office_title_placements(
        office_printed,
        title_placement_lookups.ministry_names_longest_first,
        title_placement_lookups.title_to_ministry_names,
    )
    return _TitleKey(
        role_phrases=frozenset(role_phrases),
        qualifiers=frozenset(
            qualifier.lower() for qualifier in _BRACKETED_RE.findall(office_printed)
        ),
        ministry_names=None
        if placements is None
        else frozenset(placement.ministry_name for placement in placements),
    )


def _get_compared_titles(
    session: Session,
    planned_rows: list[PlannedMinutesAttendanceOffice],
    minutes_id_to_sitting_id: dict[int, int],
    speaker_id_to_name: dict[int, str],
) -> list[_ComparedTitle]:
    sitting_id_and_speaker_id_to_office_printed = {
        (
            attendance_office_sitting_row.sitting_id,
            attendance_office_sitting_row.speaker_id,
        ): attendance_office_sitting_row.office_printed
        for attendance_office_sitting_row in CRUDAttendanceOffice(
            session
        ).get_sitting_rows_by_sitting_ids(
            sorted(
                {
                    minutes_id_to_sitting_id[planned_row.minutes_id]
                    for planned_row in planned_rows
                }
            )
        )
    }
    title_placement_lookups = _get_title_placement_lookups()
    compared_titles = []
    for planned_row in planned_rows:
        if planned_row.speaker_id is None:
            continue
        hansard_office_printed = sitting_id_and_speaker_id_to_office_printed.get(
            (minutes_id_to_sitting_id[planned_row.minutes_id], planned_row.speaker_id)
        )
        if hansard_office_printed is None:
            continue
        compared_titles.append(
            _ComparedTitle(
                planned_row=planned_row,
                speaker_name=speaker_id_to_name.get(planned_row.speaker_id),
                hansard_office_printed=hansard_office_printed,
                is_differing=_get_title_key(
                    planned_row.office_printed, title_placement_lookups
                )
                != _get_title_key(hansard_office_printed, title_placement_lookups),
            )
        )
    return compared_titles


def _validate_can_write_minutes_attendance_offices(
    session: Session,
    minutes_ids: list[int],
    planned_rows: list[PlannedMinutesAttendanceOffice],
    minutes_id_to_sitting_id: dict[int, int],
    speaker_id_to_name: dict[int, str],
) -> None:
    compared_titles = _get_compared_titles(
        session, planned_rows, minutes_id_to_sitting_id, speaker_id_to_name
    )
    for compared_title in compared_titles:
        sitting_date = compared_title.planned_row.sitting_date
        if (
            compared_title.is_differing
            and _KNOWN_AGREEING_FIRST_DATE <= sitting_date <= _KNOWN_AGREEING_LAST_DATE
        ):
            raise HansardWriteCheckError(
                f"Minutes title differs from the Hansard title on {sitting_date.isoformat()} "
                f"for {compared_title.speaker_name}: minutes {compared_title.planned_row.office_printed!r}, "
                f"Hansard {compared_title.hansard_office_printed!r}"
            )
    requested_minutes_ids = set(minutes_ids)
    minutes_date_rows = CRUDMinutes(session).get_date_rows_by_extracted_text_not_null()
    for known_title_case in _KNOWN_DIFFERING_TITLE_CASES:
        range_minutes_ids = {
            minutes_date_row.id
            for minutes_date_row in minutes_date_rows
            if known_title_case.first_date
            <= minutes_date_row.sitting_date
            <= known_title_case.last_date
        }
        if not range_minutes_ids or not range_minutes_ids <= requested_minutes_ids:
            continue
        case_compared_titles = [
            compared_title
            for compared_title in compared_titles
            if compared_title.speaker_name == known_title_case.speaker_name
            and known_title_case.first_date
            <= compared_title.planned_row.sitting_date
            <= known_title_case.last_date
        ]
        if case_compared_titles and not any(
            compared_title.is_differing for compared_title in case_compared_titles
        ):
            raise HansardWriteCheckError(
                f"Minutes titles agree with the Hansard titles for {known_title_case.speaker_name} "
                f"from {known_title_case.first_date.isoformat()} to {known_title_case.last_date.isoformat()}, "
                "a known differing case"
            )


def _get_sitting_id_to_member_rows(
    session: Session, sitting_ids: list[int]
) -> dict[int, list[AttendanceMemberRow]]:
    sitting_id_to_member_rows: dict[int, list[AttendanceMemberRow]] = {}
    for attendance_member_row in CRUDAttendance(
        session
    ).get_member_rows_by_sitting_ids_and_speaker_id_not_null(sitting_ids):
        sitting_id_to_member_rows.setdefault(
            attendance_member_row.sitting_id, []
        ).append(attendance_member_row)
    return sitting_id_to_member_rows


def _get_skipped_entry(
    minutes_text_row: MinutesTextRow, entry_line_printed: str, reason: str
) -> SkippedMinutesAttendanceEntry:
    return SkippedMinutesAttendanceEntry(
        minutes_id=minutes_text_row.id,
        sitting_date=minutes_text_row.sitting_date,
        entry_line_printed=entry_line_printed,
        reason=reason,
    )


def _plan_minutes_file(
    minutes_text_row: MinutesTextRow,
    attendance_member_rows: list[AttendanceMemberRow],
    title_words: frozenset[str],
) -> _PlannedMinutesFile:
    minutes_attendance_entries = get_minutes_attendance_entries(
        minutes_text_row.extracted_text
    )
    if minutes_attendance_entries is None:
        return _PlannedMinutesFile(
            planned_rows=[],
            skipped_entries=[
                _get_skipped_entry(
                    minutes_text_row, _FILE_ENTRY_LINE, _NO_PRESENT_HEADING_REASON
                )
            ],
        )
    planned_rows: list[PlannedMinutesAttendanceOffice] = []
    skipped_entries: list[SkippedMinutesAttendanceEntry] = []
    taken_speaker_ids: set[int] = set()
    for minutes_attendance_entry in minutes_attendance_entries:
        if not is_title_readable(minutes_attendance_entry.office_printed, title_words):
            skipped_entries.append(
                _get_skipped_entry(
                    minutes_text_row,
                    minutes_attendance_entry.entry_line_printed,
                    _UNREADABLE_TITLE_REASON,
                )
            )
            continue
        speaker_id = get_matched_speaker_id(
            minutes_attendance_entry, attendance_member_rows
        )
        if speaker_id in taken_speaker_ids:
            skipped_entries.append(
                _get_skipped_entry(
                    minutes_text_row,
                    minutes_attendance_entry.entry_line_printed,
                    _SECOND_PRINTING_REASON,
                )
            )
            continue
        if speaker_id is not None:
            taken_speaker_ids.add(speaker_id)
        planned_rows.append(
            PlannedMinutesAttendanceOffice(
                minutes_id=minutes_text_row.id,
                sitting_date=minutes_text_row.sitting_date,
                office_printed=minutes_attendance_entry.office_printed,
                entry_line_printed=minutes_attendance_entry.entry_line_printed,
                speaker_id=speaker_id,
            )
        )
    return _PlannedMinutesFile(planned_rows, skipped_entries)


def get_minutes_attendance_office_plan(
    session: Session, minutes_ids: list[int]
) -> MinutesAttendanceOfficePlan:
    sitting_date_to_sitting_id = {
        parse_sitting_date(sitting_date_row.sitting_date).date(): sitting_date_row.id
        for sitting_date_row in CRUDSitting(session).get_date_rows()
    }
    title_words = get_title_words(get_ministry_names())
    planned_minutes_ids: list[int] = []
    planned_rows: list[PlannedMinutesAttendanceOffice] = []
    skipped_entries: list[SkippedMinutesAttendanceEntry] = []
    minutes_id_to_sitting_id: dict[int, int] = {}
    speaker_id_to_name: dict[int, str] = {}
    sorted_minutes_ids = sorted(minutes_ids)
    for start in range(0, len(sorted_minutes_ids), _MINUTES_BATCH):
        minutes_text_rows = CRUDMinutes(
            session
        ).get_text_rows_by_ids_and_extracted_text_not_null(
            sorted_minutes_ids[start : start + _MINUTES_BATCH]
        )
        sitting_id_to_member_rows = _get_sitting_id_to_member_rows(
            session,
            sorted(
                {
                    sitting_date_to_sitting_id[minutes_text_row.sitting_date]
                    for minutes_text_row in minutes_text_rows
                    if minutes_text_row.sitting_date in sitting_date_to_sitting_id
                }
            ),
        )
        speaker_id_to_name.update(
            {
                attendance_member_row.speaker_id: attendance_member_row.speaker_name
                for attendance_member_rows in sitting_id_to_member_rows.values()
                for attendance_member_row in attendance_member_rows
                if attendance_member_row.speaker_name is not None
            }
        )
        for minutes_text_row in minutes_text_rows:
            sitting_id = sitting_date_to_sitting_id.get(minutes_text_row.sitting_date)
            if sitting_id is None:
                skipped_entries.append(
                    _get_skipped_entry(
                        minutes_text_row, _FILE_ENTRY_LINE, _NO_SITTING_REASON
                    )
                )
                continue
            planned_minutes_ids.append(minutes_text_row.id)
            minutes_id_to_sitting_id[minutes_text_row.id] = sitting_id
            planned_minutes_file = _plan_minutes_file(
                minutes_text_row,
                sitting_id_to_member_rows.get(sitting_id, []),
                title_words,
            )
            planned_rows.extend(planned_minutes_file.planned_rows)
            skipped_entries.extend(planned_minutes_file.skipped_entries)
    _validate_can_write_minutes_attendance_offices(
        session,
        minutes_ids,
        planned_rows,
        minutes_id_to_sitting_id,
        speaker_id_to_name,
    )
    return MinutesAttendanceOfficePlan(
        minutes_ids=planned_minutes_ids,
        minutes_attendance_offices=planned_rows,
        skipped_entries=skipped_entries,
    )


def _build_minutes_attendance_office(
    planned_row: PlannedMinutesAttendanceOffice, extracted_at: datetime
) -> MinutesAttendanceOffice:
    return MinutesAttendanceOffice(
        office_printed=planned_row.office_printed,
        entry_line_printed=planned_row.entry_line_printed,
        extracted_at=extracted_at,
        minutes_id=planned_row.minutes_id,
        speaker_id=planned_row.speaker_id,
    )


def _validate_can_commit_minutes_attendance_offices(
    session: Session,
    minutes_ids: list[int],
    planned_rows: list[PlannedMinutesAttendanceOffice],
) -> None:
    stored_row_counts = Counter(
        (
            minutes_attendance_office_row.minutes_id,
            minutes_attendance_office_row.speaker_id,
            minutes_attendance_office_row.office_printed,
        )
        for minutes_attendance_office_row in CRUDMinutesAttendanceOffice(
            session
        ).get_rows_by_minutes_ids(minutes_ids)
    )
    planned_row_counts = Counter(
        (planned_row.minutes_id, planned_row.speaker_id, planned_row.office_printed)
        for planned_row in planned_rows
    )
    if stored_row_counts != planned_row_counts:
        raise HansardWriteCheckError(
            f"Stored {stored_row_counts.total()} minutes attendance offices that differ from the {planned_row_counts.total()} planned"
        )


def write_minutes_attendance_office_plan(
    session: Session, plan: MinutesAttendanceOfficePlan
) -> None:
    extracted_at = datetime.now(timezone.utc)
    minutes_id_to_planned_rows: dict[int, list[PlannedMinutesAttendanceOffice]] = {}
    for planned_row in plan.minutes_attendance_offices:
        minutes_id_to_planned_rows.setdefault(planned_row.minutes_id, []).append(
            planned_row
        )
    for start in range(0, len(plan.minutes_ids), _MINUTES_BATCH):
        batch_minutes_ids = plan.minutes_ids[start : start + _MINUTES_BATCH]
        batch_planned_rows = [
            planned_row
            for minutes_id in batch_minutes_ids
            for planned_row in minutes_id_to_planned_rows.get(minutes_id, [])
        ]
        stored_count = len(
            CRUDMinutesAttendanceOffice(session).get_rows_by_minutes_ids(
                batch_minutes_ids
            )
        )
        deleted_count = CRUDMinutesAttendanceOffice(session).delete_by_minutes_ids(
            batch_minutes_ids
        )
        if deleted_count != stored_count:
            raise HansardWriteCheckError(
                f"Deleted {deleted_count} minutes attendance offices, read {stored_count}"
            )
        CRUDMinutesAttendanceOffice(session).add_many(
            [
                _build_minutes_attendance_office(planned_row, extracted_at)
                for planned_row in batch_planned_rows
            ]
        )
        _validate_can_commit_minutes_attendance_offices(
            session, batch_minutes_ids, batch_planned_rows
        )
        session.commit()
        logger.info(
            f"Committed minutes files {start + 1:,} to {start + len(batch_minutes_ids):,} of {len(plan.minutes_ids):,}"
        )


# NOTE: inserts only, because the refresh role has no DELETE grant and Postgres checks it per statement
def populate_minutes_attendance_offices(session: Session, minutes_id: int) -> None:
    plan = get_minutes_attendance_office_plan(session, [minutes_id])
    extracted_at = datetime.now(timezone.utc)
    CRUDMinutesAttendanceOffice(session).add_many(
        [
            _build_minutes_attendance_office(planned_row, extracted_at)
            for planned_row in plan.minutes_attendance_offices
        ]
    )
    _validate_can_commit_minutes_attendance_offices(
        session, plan.minutes_ids, plan.minutes_attendance_offices
    )
    logger.info(
        f"Minutes attendance offices: added {len(plan.minutes_attendance_offices)} rows for minutes {minutes_id}, skipped {len(plan.skipped_entries)}"
    )
    for skipped_entry in plan.skipped_entries:
        logger.info(
            f"Minutes attendance offices: skipped {skipped_entry.sitting_date.isoformat()} {skipped_entry.entry_line_printed!r}: {skipped_entry.reason}"
        )
