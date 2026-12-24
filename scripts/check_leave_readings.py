import re
from collections import defaultdict
from typing import Optional

from sqlmodel import Session

from crud.leave_period_printing import (
    CRUDLeavePeriodPrinting,
    LeavePeriodPrintingCheckRow,
)
from crud.sitting import CRUDSitting
from crud.speaker import CRUDSpeaker
from database.init import build_repeatable_read_engine
from enums import LeaveEntryFormat, LeaveNameSource
from exceptions import HansardLeaveReadingCheckError
from logs import logger
from schemas.leave_line_reading import LeaveLineReading
from services.attendance import build_inverted_name_to_canonical, build_speaker_lookups
from services.leave_period import (
    LeaveNameLookups,
    build_leave_name_lookups,
    get_leave_entry_speaker_link,
)
from settings import settings
from utils.data_files import (
    get_leave_line_readings,
    get_leave_name_misprints,
    get_person_name_spellings,
)
from utils.leave_entry import get_leave_name_form
from utils.parliament_numbers import infer_parliament

_SPACE = " "
_TABLE_CELL_SEPARATOR = "|"
_MONTH_PATTERN = r"(?:January|February|March|April|May|June|July|August|September|October|November|December)"
_MONTH_PHRASE_RE = re.compile(
    rf"\bduring\s+{_MONTH_PATTERN}\b|\bto\s+the\s+(?:end|first\s+week)\s+(?:of|in)\s+{_MONTH_PATTERN}\b",
    re.IGNORECASE,
)
_BARE_DAYS_TABLE_ROW_RE = re.compile(r"^[^|\d]*\|[\s|]*\d{1,2}[\s|]+\d{1,2}[\s|]*$")
_GLUED_NAME_RE = re.compile(
    r"\d(?:st|nd|rd|th)\s+(?P<name>(?:Mr|Mrs|Miss|Dr|Encik|Inche|Mdm|Madam)\s+[^()\d]+?)\s*\("
)
_NAME_CHARACTERS_RE = re.compile(r"^[A-Za-z .,'/()-]+$")
_OPEN_ENDED_GRANT_RE = re.compile(
    r"\ball\s+future\s+(?:[A-Za-z]+\s+)?sittings\b.*?\buntil\s+such\s+time\s+as\b",
    re.IGNORECASE,
)


def _get_spaced_text(text: str) -> str:
    return _SPACE.join(text.split())


def get_cut_copy_rows(
    check_rows: list[LeavePeriodPrintingCheckRow],
) -> list[LeavePeriodPrintingCheckRow]:
    sitting_id_to_printed_lines: defaultdict[int, set[str]] = defaultdict(set)
    for check_row in check_rows:
        if check_row.printed_line is None:
            continue
        sitting_id_to_printed_lines[check_row.sitting_id].add(
            _get_spaced_text(check_row.printed_line)
        )
    return [
        check_row
        for check_row in check_rows
        if check_row.printed_line is not None
        and _TABLE_CELL_SEPARATOR not in check_row.printed_line
        and any(
            len(printed_line) > len(_get_spaced_text(check_row.printed_line))
            and printed_line.startswith(_get_spaced_text(check_row.printed_line))
            for printed_line in sitting_id_to_printed_lines[check_row.sitting_id]
        )
    ]


def get_nameless_unread_rows(
    check_rows: list[LeavePeriodPrintingCheckRow],
) -> list[LeavePeriodPrintingCheckRow]:
    return [
        check_row
        for check_row in check_rows
        if check_row.name_source == LeaveNameSource.NONE
        and check_row.start_date is None
    ]


def get_unread_month_phrase_rows(
    check_rows: list[LeavePeriodPrintingCheckRow],
) -> list[LeavePeriodPrintingCheckRow]:
    return [
        check_row
        for check_row in check_rows
        if check_row.entry_format == LeaveEntryFormat.UNREAD
        and check_row.printed_line is not None
        and _MONTH_PHRASE_RE.search(check_row.printed_line)
    ]


def get_unread_open_ended_rows(
    check_rows: list[LeavePeriodPrintingCheckRow],
) -> list[LeavePeriodPrintingCheckRow]:
    return [
        check_row
        for check_row in check_rows
        if check_row.entry_format == LeaveEntryFormat.UNREAD
        and check_row.printed_line is not None
        and _OPEN_ENDED_GRANT_RE.search(check_row.printed_line)
    ]


def get_unread_bare_days_rows(
    check_rows: list[LeavePeriodPrintingCheckRow],
) -> list[LeavePeriodPrintingCheckRow]:
    return [
        check_row
        for check_row in check_rows
        if check_row.entry_format == LeaveEntryFormat.UNREAD
        and check_row.printed_line is not None
        and _BARE_DAYS_TABLE_ROW_RE.match(check_row.printed_line)
    ]


def get_glued_entry_rows(
    check_rows: list[LeavePeriodPrintingCheckRow],
) -> list[LeavePeriodPrintingCheckRow]:
    sitting_id_to_printed_names: defaultdict[int, set[str]] = defaultdict(set)
    for check_row in check_rows:
        if check_row.printed_name is not None:
            sitting_id_to_printed_names[check_row.sitting_id].add(
                check_row.printed_name
            )
    return [
        check_row
        for check_row in check_rows
        if check_row.printed_line is not None
        and any(
            glued_name.group("name")
            not in sitting_id_to_printed_names[check_row.sitting_id]
            for glued_name in _GLUED_NAME_RE.finditer(check_row.printed_line)
        )
    ]


def get_unlinked_name_form_rows(
    check_rows: list[LeavePeriodPrintingCheckRow],
) -> list[LeavePeriodPrintingCheckRow]:
    return [
        check_row
        for check_row in check_rows
        if check_row.speaker_id is None
        and check_row.printed_name is not None
        and _NAME_CHARACTERS_RE.match(check_row.printed_name)
        and get_leave_name_form(check_row.printed_name)
        != check_row.printed_name.strip()
    ]


def get_unread_hand_read_rows(
    check_rows: list[LeavePeriodPrintingCheckRow],
    leave_line_readings: list[LeaveLineReading],
) -> list[LeavePeriodPrintingCheckRow]:
    hand_read_lines = {
        (leave_line_reading.sitting_date, leave_line_reading.printed_line)
        for leave_line_reading in leave_line_readings
    }
    return [
        check_row
        for check_row in check_rows
        if check_row.entry_format == LeaveEntryFormat.UNREAD
        and (check_row.sitting_date, check_row.printed_line) in hand_read_lines
    ]


def get_stale_unlinked_rows(
    check_rows: list[LeavePeriodPrintingCheckRow],
    sitting_id_to_parliament_number: dict[int, Optional[int]],
    leave_name_lookups: LeaveNameLookups,
) -> list[LeavePeriodPrintingCheckRow]:
    return [
        check_row
        for check_row in check_rows
        if check_row.speaker_id is None
        and (name := check_row.printed_name or check_row.carried_name) is not None
        and get_leave_entry_speaker_link(
            name,
            sitting_id_to_parliament_number[check_row.sitting_id],
            leave_name_lookups,
            {},
            [],
        )
        is not None
    ]


def check_leave_readings() -> None:
    read_only_engine = build_repeatable_read_engine(settings.database_url)
    with Session(read_only_engine) as session:
        check_rows = CRUDLeavePeriodPrinting(session).get_check_rows()
        sitting_id_to_parliament_number = {
            sitting_date_row.id: infer_parliament(
                sitting_date_row.parlement_no, sitting_date_row.volume_no
            )
            for sitting_date_row in CRUDSitting(session).get_date_rows()
        }
        speakers = CRUDSpeaker(session).get_all()
        leave_name_lookups = build_leave_name_lookups(
            speakers,
            build_speaker_lookups(speakers, get_person_name_spellings()),
            build_inverted_name_to_canonical(speakers, get_person_name_spellings()),
            get_leave_name_misprints(),
        )
    case_to_fault_rows = {
        "a cut copy of the next entry's opening": get_cut_copy_rows(check_rows),
        "a line with no name and no dates": get_nameless_unread_rows(check_rows),
        "an unread month phrase": get_unread_month_phrase_rows(check_rows),
        "an unread open-ended grant": get_unread_open_ended_rows(check_rows),
        "an unread table row of bare days": get_unread_bare_days_rows(check_rows),
        "a line with an entry glued after a day and not read": get_glued_entry_rows(
            check_rows
        ),
        "an unlinked name with honour letters, a leave-only title or Md": (
            get_unlinked_name_form_rows(check_rows)
        ),
        "an unread line with a hand reading": get_unread_hand_read_rows(
            check_rows, get_leave_line_readings()
        ),
        "an unlinked name the roster rules link": get_stale_unlinked_rows(
            check_rows, sitting_id_to_parliament_number, leave_name_lookups
        ),
    }
    fault_count = 0
    for case, fault_rows in case_to_fault_rows.items():
        for fault_row in fault_rows:
            logger.info(
                f"Printing {fault_row.id} (sitting {fault_row.sitting_id} of {fault_row.sitting_date}, ordinal {fault_row.ordinal}) is {case}: {fault_row.printed_line}"
            )
        fault_count += len(fault_rows)
    if fault_count > 0:
        raise HansardLeaveReadingCheckError(
            f"{fault_count} leave period printings hold a reading fault the reader fixes"
        )
    logger.info(
        f"No leave period printing holds any of the {len(case_to_fault_rows)} reading faults"
    )


if __name__ == "__main__":
    check_leave_readings()
