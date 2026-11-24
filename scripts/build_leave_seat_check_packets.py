import argparse
import hashlib
import random
import re
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date, datetime, timezone
from enum import StrEnum
from fractions import Fraction
from itertools import pairwise
from math import ceil
from pathlib import Path
from typing import Optional

from pydantic import TypeAdapter
from sqlmodel import Session

from crud.attendance import AttendanceSeatRow, CRUDAttendance
from crud.leave_period_printing import (
    CRUDLeavePeriodPrinting,
    LeavePeriodPrintingCheckRow,
)
from crud.seat_holding import CRUDSeatHolding, SeatHoldingCheckRow
from crud.sitting import CRUDSitting, SittingAttendanceTextRow
from crud.speaker import CRUDSpeaker
from database.init import build_repeatable_read_engine
from database.leave_period import LeavePeriodPrinting
from database.seat_holding import SeatHolding
from enums import (
    LeaveEntryFormat,
    LeaveNameSource,
    LeaveOfficeSource,
    LeaveYearSource,
)
from exceptions import HansardHandCheckError
from logs import logger
from schemas.leave_date_misprint import LeaveDateMisprint
from schemas.leave_heading_year import LeaveHeadingYear
from schemas.leave_line_reading import LeaveLineReading
from schemas.leave_seat_check import LeaveSeatCheckKeyEntry, LeaveSeatCheckPacket
from services.attendance import build_speaker_lookups, get_sitting_entry_lines
from services.leave_section import get_listed_leave_date_misprints
from services.seat_holding import get_division_key
from settings import settings
from utils.data_files import (
    get_leave_date_misprints,
    get_leave_heading_years,
    get_leave_line_readings,
)
from utils.database_label import get_database_label
from utils.leave_entry import YEAR_ORDER_BREAK_GROUP, get_leave_gap_days
from utils.sitting_dates import get_decade, parse_sitting_date


class _GapBand(StrEnum):
    ZERO = "0"
    NEAR = "1-30"
    FAR = "31-90"
    OVER = "over-90"


class _GroupFamily(StrEnum):
    FORMAT = "format"
    YEAR_GAP = "year_gap"
    HEADING_YEAR_GAP = "heading_year_gap"
    YEAR_OUTSIDE_HEADING = "year_outside_heading"
    CARRIED = "carried"
    LINK = "link"
    OFFICE = "office"
    SHARED_LINE = "shared_line"
    SEAT = "seat"


_ALLOWED_DATABASE_LABEL = "localhost:5437/hansard_positions"
_SAMPLE_SIZE = 50
_PLANT_SHARE = Fraction(1, 10)
_MINIMUM_PLANTS = 1
_YEAR_GAP_NEAR_DAYS = 30
_YEAR_GAP_FAR_DAYS = 90
_SITTING_BATCH = 20
_FEBRUARY = 2
_SECOND_LAST_INDEX_OFFSET = 2
_SWAPPED_CHARACTER_COUNT = 2
_LAST_DAY_OF_FEBRUARY = 28
_GROUP_SEPARATOR = "|"
_NONE_TEXT = "(none)"
_TRUE_TEXT = "True"
_FALSE_TEXT = "False"
_PACKET_ID_PREFIX = "packet-"
_PACKET_ID_WIDTH = 5
_PACKETS_SEED_SALT = "packets"
_NO_ATTENDANCE_ENTRY_TEXT = "no attendance entry for this member at this sitting"
_BLANK_NAME_TEXT = "(blank)"
_YEAR_RE = re.compile(r"\d{4}")
_YEAR_SOURCE_RE = re.compile(r"year source: [^;]*;")
_MISSPELT_DIVISION_PLANT_INDEXES = frozenset({1, 3})
_OFFICE_PRINTED_ON_ENTRY_GROUP_PREFIX = _GROUP_SEPARATOR.join(
    [_GroupFamily.OFFICE, str(LeaveOfficeSource.PRINTED_ON_ENTRY)]
)
_LINE_SEPARATOR = "\n"
_PACKETS_FILE_NAME = "packets.jsonl"
_KEY_FILE_NAME = "key.json"
_KEY_HASH_FILE_NAME = "key.sha256"
_DRAW_TSV_FILE_NAME = "draw.tsv"
_SUMMARY_FILE_NAME = "draw-summary.txt"
_TSV_SEPARATOR = "\t"
_CLAUSE_SEPARATOR = "; "
_SEED_SEPARATOR = ":"
_LOCATION_SEPARATOR = " / "
_COLUMN_SEPARATOR = " | "
_DRAW_TSV_HEADER = _TSV_SEPARATOR.join(("group", "table", "row_id", "is_plant"))
_JUDGE_ONLY_THIS_RULE = " Judge only this rule."
_RULE_FORMAT = "The row's entry format is the one the reader assigned from the printed line, and the name, dates and office follow from it."
_RULE_YEAR_GAP = (
    "The list prints no year. The stored dates are the printed day and month in the year nearest the sitting."
    + _JUDGE_ONLY_THIS_RULE
)
_RULE_HEADING_YEAR_GAP = (
    "The year comes from the printed column heading. The stored start date is the printed day and month in that year."
    + _JUDGE_ONLY_THIS_RULE
)
_RULE_YEAR_OUTSIDE_HEADING = (
    "The list prints no year. The stored dates are the printed day and month in the year nearest the sitting, even where the heading prints another year."
    + _JUDGE_ONLY_THIS_RULE
)
_RULE_CARRIED = (
    "A blank printed name takes the name of the nearest named row above it in the same list."
    + _JUDGE_ONLY_THIS_RULE
)
_RULE_LINK = (
    "The linked member is the one whose name equals the printed or carried name exactly once the title is dropped, or whose attendance entry prints that name."
    + _JUDGE_ONLY_THIS_RULE
)
_RULE_OFFICE_ATTENDANCE_LIST = (
    "The office is the one the member's attendance entry at this sitting prints."
    + _JUDGE_ONLY_THIS_RULE
)
_RULE_OFFICE_PRINTED_ON_ENTRY = (
    "The office is the one the entry's own printed line prints." + _JUDGE_ONLY_THIS_RULE
)
_RULE_SHARED_LINE = (
    "One printed line makes several rows. Each row takes its own name and dates from that line."
    + _JUDGE_ONLY_THIS_RULE
)
_RULE_YEAR_ORDER_BREAK = (
    "The list names a member in a row below a row with a later start date. Check each stored start date against the printed day and month."
    + _JUDGE_ONLY_THIS_RULE
)
_RULE_SEAT = (
    "The division is the folded form of the labels shown. First, last and count follow from the labels shown. Flag a label or neighbour that looks like another division or a misprint of this one."
    + _JUDGE_ONLY_THIS_RULE
)
_RULE_NONE = "Check the stored values against the source text."


@dataclass(frozen=True)
class CheckItem:
    table_name: str
    row_id: int
    name: Optional[str]
    member: Optional[str]
    office: Optional[str]
    start_date: Optional[date]
    end_date: Optional[date]
    other_says: str
    division_key: Optional[str]
    entry_format: Optional[LeaveEntryFormat]


@dataclass(frozen=True)
class Plant:
    item: CheckItem
    note: str


@dataclass(frozen=True)
class GroupSample:
    group: str
    sorted_items: list[CheckItem]
    sample: list[CheckItem]
    generator: random.Random


@dataclass(frozen=True)
class GroupDraw:
    group: str
    frame_count: int
    sample: list[CheckItem]
    plants: list[Plant]
    skipped_plant_count: int


@dataclass(frozen=True)
class PacketEntry:
    packet: LeaveSeatCheckPacket
    key_entry: LeaveSeatCheckKeyEntry


_KEY_ADAPTER = TypeAdapter(list[LeaveSeatCheckKeyEntry])


def _validate_can_draw_from(database_label: str) -> None:
    if database_label != _ALLOWED_DATABASE_LABEL:
        raise HansardHandCheckError(
            f"Refusing to draw from {database_label}, only {_ALLOWED_DATABASE_LABEL}"
        )


def _get_gap_band(gap_days: int) -> _GapBand:
    if gap_days == 0:
        return _GapBand.ZERO
    if gap_days <= _YEAR_GAP_NEAR_DAYS:
        return _GapBand.NEAR
    if gap_days <= _YEAR_GAP_FAR_DAYS:
        return _GapBand.FAR
    return _GapBand.OVER


def _is_year_outside_heading(check_row: LeavePeriodPrintingCheckRow) -> bool:
    if check_row.year_source != LeaveYearSource.NEAREST_TO_SITTING:
        return False
    if check_row.start_date is None:
        return False
    start_heading_years = _YEAR_RE.findall(check_row.printed_heading_from or "")
    if not start_heading_years:
        return False
    if str(check_row.start_date.year) not in start_heading_years:
        return True
    end_heading_years = _YEAR_RE.findall(check_row.printed_heading_to or "")
    if not end_heading_years:
        return False
    if check_row.end_date is None:
        return False
    return str(check_row.end_date.year) not in end_heading_years


def get_leave_printing_groups(check_row: LeavePeriodPrintingCheckRow) -> list[str]:
    decade = get_decade(check_row.sitting_date)
    groups = [
        _GROUP_SEPARATOR.join(
            [_GroupFamily.FORMAT, str(check_row.entry_format), str(decade)]
        )
    ]
    if check_row.start_date is not None:
        gap_band = _get_gap_band(
            get_leave_gap_days(
                check_row.start_date, check_row.end_date, check_row.sitting_date
            )
        )
        if check_row.year_source == LeaveYearSource.NEAREST_TO_SITTING:
            groups.append(_GROUP_SEPARATOR.join([_GroupFamily.YEAR_GAP, gap_band]))
        if check_row.year_source == LeaveYearSource.PRINTED_COLUMN_HEADING:
            groups.append(
                _GROUP_SEPARATOR.join([_GroupFamily.HEADING_YEAR_GAP, gap_band])
            )
    if _is_year_outside_heading(check_row):
        groups.append(_GroupFamily.YEAR_OUTSIDE_HEADING.value)
    if check_row.name_source == LeaveNameSource.CARRIED_FROM_ROW_ABOVE:
        groups.append(
            _GROUP_SEPARATOR.join(
                [_GroupFamily.CARRIED, str(check_row.entry_format), str(decade)]
            )
        )
    if check_row.speaker_link_source is not None:
        groups.append(
            _GROUP_SEPARATOR.join(
                [_GroupFamily.LINK, str(check_row.speaker_link_source), str(decade)]
            )
        )
    if check_row.office_source is not None:
        groups.append(
            _GROUP_SEPARATOR.join(
                [_GroupFamily.OFFICE, str(check_row.office_source), str(decade)]
            )
        )
    return groups


def get_seat_holding_group(check_row: SeatHoldingCheckRow) -> str:
    return _GROUP_SEPARATOR.join(
        [_GroupFamily.SEAT, str(get_decade(check_row.first_sitting_date))]
    )


def get_shared_line_row_ids(
    check_rows: list[LeavePeriodPrintingCheckRow],
) -> set[int]:
    sitting_id_and_line_to_row_ids: dict[tuple[int, str], list[int]] = {}
    for check_row in check_rows:
        if check_row.entry_format == LeaveEntryFormat.TABLE_ROW:
            continue
        if check_row.printed_line is None:
            continue
        sitting_id_and_line_to_row_ids.setdefault(
            (check_row.sitting_id, check_row.printed_line), []
        ).append(check_row.id)
    return {
        row_id
        for row_ids in sitting_id_and_line_to_row_ids.values()
        if len(row_ids) > 1
        for row_id in row_ids
    }


def get_order_break_sitting_ids(
    check_rows: list[LeavePeriodPrintingCheckRow],
) -> set[int]:
    sitting_id_to_check_rows: dict[int, list[LeavePeriodPrintingCheckRow]] = {}
    for check_row in check_rows:
        if check_row.entry_format != LeaveEntryFormat.STRUCTURED_LIST:
            continue
        sitting_id_to_check_rows.setdefault(check_row.sitting_id, []).append(check_row)
    order_break_sitting_ids = set()
    for sitting_id, sitting_check_rows in sitting_id_to_check_rows.items():
        ordered_check_rows = sorted(
            sitting_check_rows, key=lambda sitting_check_row: sitting_check_row.ordinal
        )
        for check_row_above, check_row in pairwise(ordered_check_rows):
            if check_row.name_source != LeaveNameSource.CARRIED_FROM_ROW_ABOVE:
                continue
            if check_row.start_date is None:
                continue
            if check_row_above.start_date is None:
                continue
            if check_row.start_date < check_row_above.start_date:
                order_break_sitting_ids.add(sitting_id)
    return order_break_sitting_ids


def _get_shown_text(value: object) -> str:
    if value is None:
        return _NONE_TEXT
    return str(value)


def _get_printed_row_text(check_row: LeavePeriodPrintingCheckRow) -> str:
    return (
        f"{check_row.printed_name or _BLANK_NAME_TEXT}{_COLUMN_SEPARATOR}{check_row.printed_from or ''}"
        f"{_COLUMN_SEPARATOR}{check_row.printed_to or ''}"
    )


def get_carried_context_check_rows(
    check_row: LeavePeriodPrintingCheckRow,
    sitting_check_rows: list[LeavePeriodPrintingCheckRow],
) -> list[LeavePeriodPrintingCheckRow]:
    ordered_check_rows = sorted(
        (
            sitting_check_row
            for sitting_check_row in sitting_check_rows
            if sitting_check_row.ordinal <= check_row.ordinal
        ),
        key=lambda sitting_check_row: sitting_check_row.ordinal,
    )
    for index in range(len(ordered_check_rows) - _SECOND_LAST_INDEX_OFFSET, -1, -1):
        if ordered_check_rows[index].printed_name is not None:
            return ordered_check_rows[index:]
    return ordered_check_rows[-1:]


def _is_attendance_entry_shown(check_row: LeavePeriodPrintingCheckRow) -> bool:
    return (
        check_row.speaker_link_source is not None
        or check_row.office_source == LeaveOfficeSource.ATTENDANCE_LIST
    )


def _get_hand_kept_lines(
    check_row: LeavePeriodPrintingCheckRow,
    shown_text: str,
    leave_date_misprints: list[LeaveDateMisprint],
    leave_heading_years: list[LeaveHeadingYear],
    leave_line_readings: list[LeaveLineReading],
) -> list[str]:
    lines = [
        f"hand-kept heading year: {leave_heading_year.year}"
        f" (printed heading {leave_heading_year.printed_heading})"
        for leave_heading_year in leave_heading_years
        if leave_heading_year.sitting_date == check_row.sitting_date
        and leave_heading_year.printed_heading == check_row.printed_heading_from
    ]
    lines.extend(
        f"hand-kept reading: {reading}"
        for leave_line_reading in leave_line_readings
        if leave_line_reading.sitting_date == check_row.sitting_date
        and leave_line_reading.printed_line == check_row.printed_line
        for reading in leave_line_reading.readings
    )
    listed_misprints = get_listed_leave_date_misprints(shown_text, leave_date_misprints)
    if listed_misprints:
        lines.append(
            "listed misprints read: "
            + _CLAUSE_SEPARATOR.join(
                f"{leave_date_misprint.printed} as {leave_date_misprint.reading}"
                for leave_date_misprint in listed_misprints
            )
        )
    return lines


def get_leave_source_text(
    check_row: LeavePeriodPrintingCheckRow,
    sitting_check_rows: list[LeavePeriodPrintingCheckRow],
    speaker_id_to_entry_line: dict[int, str],
    leave_date_misprints: list[LeaveDateMisprint],
    leave_heading_years: list[LeaveHeadingYear],
    leave_line_readings: list[LeaveLineReading],
) -> str:
    lines = [f"sitting: {check_row.sitting_date.isoformat()}"]
    if check_row.printed_line is not None:
        lines.append(f"printed line: {check_row.printed_line}")
    else:
        lines.append(f"printed: {_get_printed_row_text(check_row)}")
    if check_row.end_text is not None:
        lines.append(f"end text: {check_row.end_text}")
    lines.append(f"heading from: {_get_shown_text(check_row.printed_heading_from)}")
    lines.append(f"heading to: {_get_shown_text(check_row.printed_heading_to)}")
    lines.extend(
        _get_hand_kept_lines(
            check_row,
            check_row.printed_line or _get_printed_row_text(check_row),
            leave_date_misprints,
            leave_heading_years,
            leave_line_readings,
        )
    )
    if check_row.name_source == LeaveNameSource.CARRIED_FROM_ROW_ABOVE:
        lines.extend(
            f"{context_check_row.ordinal}. {_get_printed_row_text(context_check_row)}"
            for context_check_row in get_carried_context_check_rows(
                check_row, sitting_check_rows
            )
        )
    if _is_attendance_entry_shown(check_row):
        entry_line = (
            None
            if check_row.speaker_id is None
            else speaker_id_to_entry_line.get(check_row.speaker_id)
        )
        if entry_line is None:
            lines.append(_NO_ATTENDANCE_ENTRY_TEXT)
        else:
            lines.append(f"attendance entry: {entry_line}")
    return _LINE_SEPARATOR.join(lines)


def _get_seat_neighbour_text(
    member_seat_rows: list[AttendanceSeatRow], neighbour_date: Optional[date]
) -> str:
    if neighbour_date is None:
        return _NONE_TEXT
    location_names = sorted(
        {
            member_seat_row.location_name
            for member_seat_row in member_seat_rows
            if parse_sitting_date(member_seat_row.sitting_date).date() == neighbour_date
        }
    )
    return f"{_LOCATION_SEPARATOR.join(location_names)} on {neighbour_date.isoformat()}"


def get_seat_source_text(
    check_row: SeatHoldingCheckRow, member_seat_rows: list[AttendanceSeatRow]
) -> str:
    label_to_dates: dict[str, set[date]] = defaultdict(set)
    for member_seat_row in member_seat_rows:
        if get_division_key(member_seat_row.location_name) == check_row.division_key:
            label_to_dates[member_seat_row.location_name].add(
                parse_sitting_date(member_seat_row.sitting_date).date()
            )
    lines = ["labels of this member naming this division:"]
    lines.extend(
        f"{location_name}{_COLUMN_SEPARATOR}{len(label_dates)} sittings"
        f"{_COLUMN_SEPARATOR}first {min(label_dates).isoformat()}{_COLUMN_SEPARATOR}last {max(label_dates).isoformat()}"
        for location_name, label_dates in sorted(label_to_dates.items())
    )
    division_dates = {
        sitting_date
        for label_dates in label_to_dates.values()
        for sitting_date in label_dates
    }
    member_dates = {
        parse_sitting_date(member_seat_row.sitting_date).date()
        for member_seat_row in member_seat_rows
    }
    dates_before = [
        member_date
        for member_date in member_dates
        if member_date < min(division_dates, default=date.min)
    ]
    dates_after = [
        member_date
        for member_date in member_dates
        if member_date > max(division_dates, default=date.max)
    ]
    lines.append(
        "label before the first: "
        + _get_seat_neighbour_text(member_seat_rows, max(dates_before, default=None))
    )
    lines.append(
        "label after the last: "
        + _get_seat_neighbour_text(member_seat_rows, min(dates_after, default=None))
    )
    return _LINE_SEPARATOR.join(lines)


def _build_leave_item(check_row: LeavePeriodPrintingCheckRow) -> CheckItem:
    return CheckItem(
        table_name=LeavePeriodPrinting.__tablename__,
        row_id=check_row.id,
        name=check_row.printed_name or check_row.carried_name,
        member=check_row.speaker_name,
        office=check_row.office_printed,
        start_date=check_row.start_date,
        end_date=check_row.end_date,
        division_key=None,
        entry_format=check_row.entry_format,
        other_says=(
            f"end text: {_get_shown_text(check_row.end_text)};"
            f" name source: {check_row.name_source}; year source: {_get_shown_text(check_row.year_source)};"
            f" link source: {_get_shown_text(check_row.speaker_link_source)};"
            f" office source: {_get_shown_text(check_row.office_source)}"
        ),
    )


def _build_seat_item(check_row: SeatHoldingCheckRow) -> CheckItem:
    return CheckItem(
        table_name=SeatHolding.__tablename__,
        row_id=check_row.id,
        name=None,
        member=check_row.speaker_name,
        office=None,
        start_date=check_row.first_sitting_date,
        end_date=check_row.last_sitting_date,
        other_says=f"division: {check_row.division_key}; sittings: {check_row.sitting_count}",
        division_key=check_row.division_key,
        entry_format=None,
    )


def _get_data_says(item: CheckItem) -> str:
    if item.table_name == SeatHolding.__tablename__:
        return (
            f"member: {_get_shown_text(item.member)}; first sitting: {_get_shown_text(item.start_date)};"
            f" last sitting: {_get_shown_text(item.end_date)}; {item.other_says}"
        )
    return (
        f"name: {_get_shown_text(item.name)}; member: {_get_shown_text(item.member)};"
        f" office: {_get_shown_text(item.office)}; start: {_get_shown_text(item.start_date)};"
        f" end: {_get_shown_text(item.end_date)}; {item.other_says}"
    )


def get_group_to_items(
    leave_check_rows: list[LeavePeriodPrintingCheckRow],
    seat_check_rows: list[SeatHoldingCheckRow],
) -> dict[str, list[CheckItem]]:
    group_to_items: dict[str, list[CheckItem]] = {}
    shared_line_row_ids = get_shared_line_row_ids(leave_check_rows)
    order_break_sitting_ids = get_order_break_sitting_ids(leave_check_rows)
    for check_row in leave_check_rows:
        item = _build_leave_item(check_row)
        groups = get_leave_printing_groups(check_row)
        if check_row.id in shared_line_row_ids:
            groups.append(
                _GROUP_SEPARATOR.join(
                    [_GroupFamily.SHARED_LINE, str(get_decade(check_row.sitting_date))]
                )
            )
        if check_row.sitting_id in order_break_sitting_ids:
            groups.append(YEAR_ORDER_BREAK_GROUP)
        for group in groups:
            group_to_items.setdefault(group, []).append(item)
    for seat_check_row in seat_check_rows:
        group_to_items.setdefault(get_seat_holding_group(seat_check_row), []).append(
            _build_seat_item(seat_check_row)
        )
    return group_to_items


def _get_family(group: str) -> str:
    family, _, _ = group.partition(_GROUP_SEPARATOR)
    return family


def _get_rule_text(group: str) -> str:
    family = _get_family(group)
    if family == _GroupFamily.FORMAT:
        return _RULE_FORMAT
    if family == _GroupFamily.YEAR_GAP:
        return _RULE_YEAR_GAP
    if family == _GroupFamily.HEADING_YEAR_GAP:
        return _RULE_HEADING_YEAR_GAP
    if family == _GroupFamily.YEAR_OUTSIDE_HEADING:
        return _RULE_YEAR_OUTSIDE_HEADING
    if family == _GroupFamily.CARRIED:
        return _RULE_CARRIED
    if family == _GroupFamily.LINK:
        return _RULE_LINK
    if group.startswith(_OFFICE_PRINTED_ON_ENTRY_GROUP_PREFIX):
        return _RULE_OFFICE_PRINTED_ON_ENTRY
    if family == _GroupFamily.OFFICE:
        return _RULE_OFFICE_ATTENDANCE_LIST
    if family == _GroupFamily.SHARED_LINE:
        return _RULE_SHARED_LINE
    if family == YEAR_ORDER_BREAK_GROUP:
        return _RULE_YEAR_ORDER_BREAK
    if family == _GroupFamily.SEAT:
        return _RULE_SEAT
    return _RULE_NONE


def get_plant_count(sample_size: int) -> int:
    return max(_MINIMUM_PLANTS, ceil(sample_size * _PLANT_SHARE))


def _get_next_year(day: date) -> date:
    try:
        return day.replace(year=day.year + 1)
    except ValueError:
        return date(day.year + 1, _FEBRUARY, _LAST_DAY_OF_FEBRUARY)


def _build_moved_year_plant(item: CheckItem) -> Optional[Plant]:
    if item.start_date is None:
        return None
    moved_start_date = _get_next_year(item.start_date)
    if item.end_date is None:
        return Plant(
            replace(item, start_date=moved_start_date),
            f"moved the start date from {item.start_date} to {moved_start_date}",
        )
    moved_end_date = _get_next_year(item.end_date)
    return Plant(
        replace(item, start_date=moved_start_date, end_date=moved_end_date),
        f"moved the start date from {item.start_date} to {moved_start_date}"
        f" and the end date from {item.end_date} to {moved_end_date}",
    )


def _get_misspelt_division_keys(
    division_key: str, stored_division_keys: frozenset[str]
) -> list[str]:
    misspelt_division_keys = []
    for character_index in range(len(division_key) - 1):
        first_character = division_key[character_index]
        second_character = division_key[character_index + 1]
        if not first_character.isalpha() or not second_character.isalpha():
            continue
        if first_character == second_character:
            continue
        misspelt_division_key = (
            division_key[:character_index]
            + second_character
            + first_character
            + division_key[character_index + _SWAPPED_CHARACTER_COUNT :]
        )
        if misspelt_division_key not in stored_division_keys:
            misspelt_division_keys.append(misspelt_division_key)
    return misspelt_division_keys


def _build_misspelt_division_plant(
    item: CheckItem,
    stored_division_keys: frozenset[str],
    generator: random.Random,
) -> Optional[Plant]:
    if item.division_key is None:
        return None
    misspelt_division_keys = _get_misspelt_division_keys(
        item.division_key, stored_division_keys
    )
    if not misspelt_division_keys:
        return None
    misspelt_division_key = generator.choice(misspelt_division_keys)
    return Plant(
        replace(
            item,
            other_says=item.other_says.replace(
                f"division: {item.division_key};",
                f"division: {misspelt_division_key};",
                1,
            ),
        ),
        f"replaced the division {item.division_key} with {misspelt_division_key},"
        " which matches no label shown",
    )


def _build_plant(
    item: CheckItem,
    group: str,
    group_items: list[CheckItem],
    generator: random.Random,
) -> Optional[Plant]:
    family = _get_family(group)
    if family == _GroupFamily.CARRIED:
        donors = [
            other_item
            for other_item in group_items
            if other_item.name is not None and other_item.name != item.name
        ]
        if not donors:
            return None
        donor = generator.choice(donors)
        return Plant(
            replace(item, name=donor.name, member=donor.member, office=donor.office),
            f"replaced the name {_get_shown_text(item.name)} with {donor.name}, the member"
            f" {_get_shown_text(item.member)} with {_get_shown_text(donor.member)} and the office"
            f" {_get_shown_text(item.office)} with {_get_shown_text(donor.office)}",
        )
    if family == _GroupFamily.LINK:
        members = sorted(
            {
                other_item.member
                for other_item in group_items
                if other_item.member is not None and other_item.member != item.member
            }
        )
        if not members:
            return None
        member = generator.choice(members)
        return Plant(
            replace(item, member=member),
            f"replaced the linked member {_get_shown_text(item.member)} with {member}",
        )
    if family == _GroupFamily.OFFICE:
        offices = sorted(
            {
                other_item.office
                for other_item in group_items
                if other_item.office is not None and other_item.office != item.office
            }
        )
        if not offices:
            return None
        office = generator.choice(offices)
        return Plant(
            replace(item, office=office),
            f"replaced the office {_get_shown_text(item.office)} with {office}",
        )
    return _build_moved_year_plant(item)


def _get_item_key(item: CheckItem) -> tuple[str, int]:
    return (item.table_name, item.row_id)


def draw_group_sample(
    seed: int, group: str, group_items: list[CheckItem]
) -> GroupSample:
    generator = random.Random(f"{seed}{_SEED_SEPARATOR}{group}")
    sorted_items = sorted(group_items, key=lambda item: item.row_id)
    if group == YEAR_ORDER_BREAK_GROUP or len(sorted_items) <= _SAMPLE_SIZE:
        return GroupSample(group, sorted_items, sorted_items, generator)
    sample = sorted(
        generator.sample(sorted_items, _SAMPLE_SIZE), key=lambda item: item.row_id
    )
    return GroupSample(group, sorted_items, sample, generator)


def _build_blanked_dated_plant(item: CheckItem) -> Plant:
    return Plant(
        replace(
            item,
            start_date=None,
            end_date=None,
            entry_format=LeaveEntryFormat.UNREAD,
            other_says=_YEAR_SOURCE_RE.sub(
                f"year source: {_NONE_TEXT};", item.other_says, count=1
            ),
        ),
        f"blanked the dates {_get_shown_text(item.start_date)} to {_get_shown_text(item.end_date)}"
        " and the year source of a dated row, which reads as an UNREAD row whose line prints a date",
    )


def _build_group_plant(
    plant_base: CheckItem,
    plant_index: int,
    group: str,
    donor_items: list[CheckItem],
    stored_division_keys: frozenset[str],
    generator: random.Random,
) -> Optional[Plant]:
    if (
        _get_family(group) == _GroupFamily.SEAT
        and plant_index in _MISSPELT_DIVISION_PLANT_INDEXES
    ):
        return _build_misspelt_division_plant(
            plant_base, stored_division_keys, generator
        )
    return _build_plant(plant_base, group, donor_items, generator)


def draw_group_plants(
    group_sample: GroupSample,
    taken_item_keys: set[tuple[str, int]],
    stored_division_keys: frozenset[str],
    family_items: list[CheckItem],
) -> GroupDraw:
    group = group_sample.group
    sample = group_sample.sample
    if group == YEAR_ORDER_BREAK_GROUP:
        return GroupDraw(group, len(group_sample.sorted_items), sample, [], 0)
    candidates = [
        item
        for item in group_sample.sorted_items
        if _get_item_key(item) not in taken_item_keys
    ]
    plant_count = get_plant_count(len(sample))
    plant_bases = sorted(
        group_sample.generator.sample(candidates, min(plant_count, len(candidates))),
        key=lambda item: item.row_id,
    )
    plants = []
    skipped_plant_count = 0
    for plant_index, plant_base in enumerate(plant_bases):
        plant = _build_group_plant(
            plant_base,
            plant_index,
            group,
            group_sample.sorted_items,
            stored_division_keys,
            group_sample.generator,
        )
        if plant is None:
            skipped_plant_count += 1
            continue
        plants.append(plant)
    shortfall = plant_count - len(plant_bases)
    own_base_keys = {_get_item_key(plant_base) for plant_base in plant_bases}
    outside_candidates = [
        item
        for item in family_items
        if item.start_date is not None
        and _get_item_key(item) not in taken_item_keys
        and _get_item_key(item) not in own_base_keys
    ]
    outside_bases = sorted(
        group_sample.generator.sample(
            outside_candidates, min(shortfall, len(outside_candidates))
        ),
        key=_get_item_key,
    )
    skipped_plant_count += shortfall - len(outside_bases)
    for outside_index, outside_base in enumerate(outside_bases, start=len(plant_bases)):
        plant = (
            _build_blanked_dated_plant(outside_base)
            if _get_family(group) == _GroupFamily.FORMAT
            else _build_group_plant(
                outside_base,
                outside_index,
                group,
                family_items,
                stored_division_keys,
                group_sample.generator,
            )
        )
        if plant is None:
            skipped_plant_count += 1
            continue
        plants.append(plant)
    return GroupDraw(
        group, len(group_sample.sorted_items), sample, plants, skipped_plant_count
    )


def _has_older_format_item(items: list[CheckItem]) -> bool:
    return any(
        item.entry_format is not None
        and item.entry_format != LeaveEntryFormat.STRUCTURED_LIST
        for item in items
    )


def get_left_out_groups(
    group_to_items: dict[str, list[CheckItem]],
    is_older_formats_only: bool,
    group_names: tuple[str, ...],
) -> list[str]:
    for group_name in group_names:
        try:
            group_to_items[group_name]
        except KeyError as error:
            raise HansardHandCheckError(f"No group is named {group_name}") from error
    return sorted(
        group
        for group, items in group_to_items.items()
        if (is_older_formats_only and not _has_older_format_item(items))
        or (len(group_names) > 0 and group not in group_names)
    )


def draw_groups(
    seed: int,
    group_to_items: dict[str, list[CheckItem]],
    is_older_formats_only: bool,
    group_names: tuple[str, ...],
) -> list[GroupDraw]:
    left_out_groups = frozenset(
        get_left_out_groups(
            group_to_items,
            is_older_formats_only=is_older_formats_only,
            group_names=group_names,
        )
    )
    group_samples = [
        draw_group_sample(seed, group, group_to_items[group])
        for group in sorted(group_to_items)
        if group not in left_out_groups
    ]
    taken_item_keys = {
        _get_item_key(item)
        for group_sample in group_samples
        for item in group_sample.sample
    }
    stored_division_keys = frozenset(
        item.division_key
        for items in group_to_items.values()
        for item in items
        if item.division_key is not None
    )
    family_to_item_key_to_item: dict[str, dict[tuple[str, int], CheckItem]] = {}
    for group, items in group_to_items.items():
        item_key_to_item = family_to_item_key_to_item.setdefault(_get_family(group), {})
        for item in items:
            item_key_to_item[_get_item_key(item)] = item
    group_draws = []
    for group_sample in group_samples:
        family_item_key_to_item = family_to_item_key_to_item[
            _get_family(group_sample.group)
        ]
        group_draw = draw_group_plants(
            group_sample,
            taken_item_keys,
            stored_division_keys,
            [family_item_key_to_item[key] for key in sorted(family_item_key_to_item)],
        )
        taken_item_keys.update(_get_item_key(plant.item) for plant in group_draw.plants)
        group_draws.append(group_draw)
    return group_draws


def get_packet_entries(
    seed: int,
    group_draws: list[GroupDraw],
    item_key_to_source_text: dict[tuple[str, int], str],
) -> list[PacketEntry]:
    drawn_items: list[tuple[str, CheckItem, Optional[str]]] = [
        (group_draw.group, item, None)
        for group_draw in group_draws
        for item in group_draw.sample
    ]
    drawn_items.extend(
        (group_draw.group, plant.item, plant.note)
        for group_draw in group_draws
        for plant in group_draw.plants
    )
    random.Random(f"{seed}{_SEED_SEPARATOR}{_PACKETS_SEED_SALT}").shuffle(drawn_items)
    packet_entries = []
    for index, (group, item, plant_note) in enumerate(drawn_items, start=1):
        packet_id = f"{_PACKET_ID_PREFIX}{index:0{_PACKET_ID_WIDTH}d}"
        packet_entries.append(
            PacketEntry(
                LeaveSeatCheckPacket(
                    packet_id=packet_id,
                    source_text=item_key_to_source_text[_get_item_key(item)],
                    data_says=_get_data_says(item),
                    rule=_get_rule_text(group),
                ),
                LeaveSeatCheckKeyEntry(
                    packet_id=packet_id,
                    group=group,
                    table_name=item.table_name,
                    row_id=item.row_id,
                    is_plant=plant_note is not None,
                    plant_note=plant_note,
                ),
            )
        )
    return packet_entries


def _get_draw_tsv_lines(group_draws: list[GroupDraw]) -> list[str]:
    draw_tsv_lines = [_DRAW_TSV_HEADER]
    for group_draw in group_draws:
        for item in group_draw.sample:
            draw_tsv_lines.append(
                f"{group_draw.group}{_TSV_SEPARATOR}{item.table_name}{_TSV_SEPARATOR}{item.row_id}{_TSV_SEPARATOR}{_FALSE_TEXT}"
            )
        for plant in group_draw.plants:
            draw_tsv_lines.append(
                f"{group_draw.group}{_TSV_SEPARATOR}{plant.item.table_name}{_TSV_SEPARATOR}{plant.item.row_id}{_TSV_SEPARATOR}{_TRUE_TEXT}"
            )
    return draw_tsv_lines


def get_summary_lines(
    group_draws: list[GroupDraw],
    database_label: str,
    seed: int,
    read_at: datetime,
    left_out_group_to_frame_count: dict[str, int],
    is_older_formats_only: bool,
) -> list[str]:
    older_formats_lines = [
        *(["older_formats_only: True"] if is_older_formats_only else []),
        *(
            f"left_out_group{_TSV_SEPARATOR}{group}{_TSV_SEPARATOR}{frame_count}"
            for group, frame_count in left_out_group_to_frame_count.items()
        ),
    ]
    return [
        f"database_label: {database_label}",
        f"seed: {seed}",
        f"read_at: {read_at.isoformat()}",
        *older_formats_lines,
        _TSV_SEPARATOR.join(("group", "frame", "sample", "plants", "skipped_plants")),
        *(
            f"{group_draw.group}{_TSV_SEPARATOR}{group_draw.frame_count}{_TSV_SEPARATOR}{len(group_draw.sample)}"
            f"{_TSV_SEPARATOR}{len(group_draw.plants)}{_TSV_SEPARATOR}{group_draw.skipped_plant_count}"
            for group_draw in group_draws
        ),
        "",
    ]


def _write_draw_files(
    output_directory: Path,
    packet_entries: list[PacketEntry],
    draw_tsv_text: str,
    summary_text: str,
) -> str:
    with (output_directory / _PACKETS_FILE_NAME).open(
        "x", encoding="utf-8"
    ) as packets_file:
        for packet_entry in packet_entries:
            packets_file.write(packet_entry.packet.model_dump_json() + _LINE_SEPARATOR)
    key_bytes = _KEY_ADAPTER.dump_json(
        [packet_entry.key_entry for packet_entry in packet_entries], indent=2
    )
    digest = hashlib.sha256(key_bytes).hexdigest()
    with (output_directory / _KEY_FILE_NAME).open("xb") as key_file:
        key_file.write(key_bytes)
    with (output_directory / _KEY_HASH_FILE_NAME).open(
        "x", encoding="utf-8"
    ) as key_hash_file:
        key_hash_file.write(f"{digest}{_LINE_SEPARATOR}")
    with (output_directory / _DRAW_TSV_FILE_NAME).open(
        "x", encoding="utf-8"
    ) as draw_tsv_file:
        draw_tsv_file.write(draw_tsv_text)
    with (output_directory / _SUMMARY_FILE_NAME).open(
        "x", encoding="utf-8"
    ) as summary_file:
        summary_file.write(summary_text)
    return digest


def _get_sitting_id_to_speaker_id_to_entry_line(
    session: Session, sitting_ids: list[int]
) -> dict[int, dict[int, str]]:
    lookups = build_speaker_lookups(CRUDSpeaker(session).get_all())
    sitting_id_to_speaker_id_to_entry_line: dict[int, dict[int, str]] = defaultdict(
        dict
    )
    for start in range(0, len(sitting_ids), _SITTING_BATCH):
        batch_sitting_ids = sitting_ids[start : start + _SITTING_BATCH]
        sitting_id_to_speaker_name_to_speaker_id: defaultdict[
            int, dict[Optional[str], int]
        ] = defaultdict(dict)
        for attendance_name_row in CRUDAttendance(
            session
        ).get_name_rows_by_sitting_ids_and_speaker_id_not_null(batch_sitting_ids):
            sitting_id_to_speaker_name_to_speaker_id[attendance_name_row.sitting_id][
                attendance_name_row.speaker_name
            ] = attendance_name_row.speaker_id
        for sitting_leave_text_row in CRUDSitting(session).get_leave_text_rows_by_ids(
            batch_sitting_ids
        ):
            speaker_name_to_speaker_id = sitting_id_to_speaker_name_to_speaker_id[
                sitting_leave_text_row.id
            ]
            for entry_line in get_sitting_entry_lines(
                SittingAttendanceTextRow(
                    sitting_leave_text_row.id,
                    sitting_leave_text_row.sitting_date,
                    sitting_leave_text_row.parlement_no,
                    sitting_leave_text_row.volume_no,
                    sitting_leave_text_row.markdown_content,
                    sitting_leave_text_row.attendance_list,
                ),
                lookups,
            ):
                speaker_id = speaker_name_to_speaker_id.get(entry_line.speaker_name)
                if speaker_id is None:
                    continue
                sitting_id_to_speaker_id_to_entry_line[
                    sitting_leave_text_row.id
                ].setdefault(speaker_id, entry_line.entry_line)
    return sitting_id_to_speaker_id_to_entry_line


def _get_drawn_item_keys(group_draws: list[GroupDraw]) -> set[tuple[str, int]]:
    return {
        _get_item_key(item)
        for group_draw in group_draws
        for item in [*group_draw.sample, *(plant.item for plant in group_draw.plants)]
    }


def _get_leave_item_key_to_source_text(
    session: Session,
    leave_check_rows: list[LeavePeriodPrintingCheckRow],
    drawn_item_keys: set[tuple[str, int]],
) -> dict[tuple[str, int], str]:
    drawn_leave_check_rows = [
        check_row
        for check_row in leave_check_rows
        if (LeavePeriodPrinting.__tablename__, check_row.id) in drawn_item_keys
    ]
    sitting_id_to_check_rows: dict[int, list[LeavePeriodPrintingCheckRow]] = (
        defaultdict(list)
    )
    for check_row in leave_check_rows:
        sitting_id_to_check_rows[check_row.sitting_id].append(check_row)
    sitting_id_to_speaker_id_to_entry_line = (
        _get_sitting_id_to_speaker_id_to_entry_line(
            session,
            sorted(
                {
                    check_row.sitting_id
                    for check_row in drawn_leave_check_rows
                    if _is_attendance_entry_shown(check_row)
                }
            ),
        )
    )
    leave_date_misprints = get_leave_date_misprints()
    leave_heading_years = get_leave_heading_years()
    leave_line_readings = get_leave_line_readings()
    return {
        (LeavePeriodPrinting.__tablename__, check_row.id): get_leave_source_text(
            check_row,
            sitting_id_to_check_rows[check_row.sitting_id],
            sitting_id_to_speaker_id_to_entry_line.get(check_row.sitting_id, {}),
            leave_date_misprints,
            leave_heading_years,
            leave_line_readings,
        )
        for check_row in drawn_leave_check_rows
    }


def _get_seat_item_key_to_source_text(
    session: Session,
    seat_check_rows: list[SeatHoldingCheckRow],
    drawn_item_keys: set[tuple[str, int]],
) -> dict[tuple[str, int], str]:
    drawn_seat_check_rows = [
        check_row
        for check_row in seat_check_rows
        if (SeatHolding.__tablename__, check_row.id) in drawn_item_keys
    ]
    speaker_id_to_seat_rows: dict[int, list[AttendanceSeatRow]] = defaultdict(list)
    for attendance_seat_row in CRUDAttendance(
        session
    ).get_seat_rows_by_speaker_ids_and_location_name_not_null(
        sorted({check_row.speaker_id for check_row in drawn_seat_check_rows})
    ):
        speaker_id_to_seat_rows[attendance_seat_row.speaker_id].append(
            attendance_seat_row
        )
    return {
        (SeatHolding.__tablename__, check_row.id): get_seat_source_text(
            check_row, speaker_id_to_seat_rows[check_row.speaker_id]
        )
        for check_row in drawn_seat_check_rows
    }


def build_leave_seat_check_packets(
    seed: int,
    output_directory: Path,
    is_older_formats_only: bool,
    group_names: tuple[str, ...],
) -> None:
    database_label = get_database_label(settings.database_url)
    _validate_can_draw_from(database_label)
    if output_directory.exists():
        raise HansardHandCheckError(
            f"Refusing to write: {output_directory} already exists"
        )
    logger.info(f"Drawing the leave and seat samples, read only, from {database_label}")
    read_only_engine = build_repeatable_read_engine(settings.database_url)
    with Session(read_only_engine) as session:
        read_at = datetime.now(timezone.utc)
        leave_check_rows = CRUDLeavePeriodPrinting(session).get_check_rows()
        seat_check_rows = CRUDSeatHolding(session).get_check_rows()
        group_to_items = get_group_to_items(leave_check_rows, seat_check_rows)
        group_draws = draw_groups(
            seed,
            group_to_items,
            is_older_formats_only=is_older_formats_only,
            group_names=group_names,
        )
        left_out_group_to_frame_count = {
            group: len(group_to_items[group])
            for group in get_left_out_groups(
                group_to_items,
                is_older_formats_only=is_older_formats_only,
                group_names=group_names,
            )
        }
        drawn_item_keys = _get_drawn_item_keys(group_draws)
        item_key_to_source_text = {
            **_get_leave_item_key_to_source_text(
                session, leave_check_rows, drawn_item_keys
            ),
            **_get_seat_item_key_to_source_text(
                session, seat_check_rows, drawn_item_keys
            ),
        }
    summary_lines = get_summary_lines(
        group_draws,
        database_label,
        seed,
        read_at,
        left_out_group_to_frame_count,
        is_older_formats_only=is_older_formats_only,
    )
    output_directory.mkdir(parents=True)
    digest = _write_draw_files(
        output_directory,
        get_packet_entries(seed, group_draws, item_key_to_source_text),
        _LINE_SEPARATOR.join(_get_draw_tsv_lines(group_draws)) + _LINE_SEPARATOR,
        _LINE_SEPARATOR.join(summary_lines),
    )
    for line in summary_lines:
        logger.info(line)
    logger.info(f"Key SHA-256 {digest}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Draw the leave and seat accuracy samples with sealed planted errors, read only"
    )
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument(
        "--output-directory",
        type=Path,
        required=True,
        help="may not exist yet",
    )
    parser.add_argument(
        "--older-formats-only",
        action="store_true",
        help="draw only the leave groups whose frame holds an older-format row, and no seat groups",
    )
    parser.add_argument(
        "--group",
        action="append",
        default=[],
        help="draw only the named group; repeat for several, alone or with --older-formats-only",
    )
    arguments = parser.parse_args()
    build_leave_seat_check_packets(
        arguments.seed,
        arguments.output_directory,
        is_older_formats_only=arguments.older_formats_only,
        group_names=tuple(arguments.group),
    )
