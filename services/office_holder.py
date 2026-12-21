import re
from dataclasses import dataclass
from datetime import datetime

from crud.office_printed_range import OfficePrintedRangeRow
from utils.office_lane import get_office_lanes

_LEADING_THE_PATTERN = re.compile(
    r"^(?:the\s+)?(?:hon\.?\s+)?(?:the\s+)?", re.IGNORECASE
)
_MINISTER_OF_PATTERN = re.compile(r"\bMinister of (?!State)")
_MINISTER_FOR = "Minister for "
_WHITESPACE_PATTERN = re.compile(r"\s+")
_PHRASE_PUNCTUATION = " ,.;:()"
_APOSTROPHE = "'"
_CURLY_APOSTROPHE = "’"
_EX_OFFICIO_OFFICES = ("Chief Secretary", "Attorney-General", "Financial Secretary")


@dataclass(frozen=True)
class _HeldOffice:
    speaker_id: int
    first_sitting_date: datetime
    last_sitting_date: datetime
    lanes: frozenset[tuple[str, str]]
    is_ministerial: bool


@dataclass(frozen=True)
class OfficeHolderIndex:
    held_offices: tuple[_HeldOffice, ...]
    office_printed_to_ministry_names: dict[str, list[str]]
    ministry_names: tuple[str, ...]


def _is_ministerial(lanes: frozenset[tuple[str, str]]) -> bool:
    return any(
        lane_role != "" or lane_name in _EX_OFFICIO_OFFICES
        for lane_name, lane_role in lanes
    )


def build_office_holder_index(
    office_printed_range_rows: list[OfficePrintedRangeRow],
    office_printed_to_ministry_names: dict[str, list[str]],
    ministry_names: list[str],
) -> OfficeHolderIndex:
    office_printed_to_lanes = {
        office_printed: frozenset(
            (office_lane.name, office_lane.role)
            for office_lane in get_office_lanes(
                office_printed, office_printed_to_ministry_names.get(office_printed, [])
            )
        )
        for office_printed in {row.office_printed for row in office_printed_range_rows}
    }
    return OfficeHolderIndex(
        tuple(
            _HeldOffice(
                row.speaker_id,
                row.first_sitting_date,
                row.last_sitting_date,
                office_printed_to_lanes[row.office_printed],
                _is_ministerial(office_printed_to_lanes[row.office_printed]),
            )
            for row in office_printed_range_rows
        ),
        office_printed_to_ministry_names,
        tuple(ministry_names),
    )


def _normalise_phrase(phrase: str) -> str:
    return _LEADING_THE_PATTERN.sub(
        "",
        _WHITESPACE_PATTERN.sub(" ", phrase.replace(_CURLY_APOSTROPHE, _APOSTROPHE))
        .strip(_PHRASE_PUNCTUATION)
        .strip(),
    )


def _get_ministry_names(
    phrase: str, office_holder_index: OfficeHolderIndex
) -> list[str]:
    printed_ministry_names = office_holder_index.office_printed_to_ministry_names.get(
        phrase
    )
    if printed_ministry_names is not None:
        return printed_ministry_names
    ministry_names = [
        ministry_name
        for ministry_name in office_holder_index.ministry_names
        if ministry_name in phrase
    ]
    return [
        ministry_name
        for ministry_name in ministry_names
        if not any(
            ministry_name != other_name and ministry_name in other_name
            for other_name in ministry_names
        )
    ]


def get_office_holder_speaker_ids(
    office_phrase: str, sitting_date: datetime, office_holder_index: OfficeHolderIndex
) -> frozenset[int]:
    phrase = _MINISTER_OF_PATTERN.sub(_MINISTER_FOR, _normalise_phrase(office_phrase))
    wanted_lanes = frozenset(
        (office_lane.name, office_lane.role)
        for office_lane in get_office_lanes(
            phrase, _get_ministry_names(phrase, office_holder_index)
        )
    )
    held_offices = [
        held_office
        for held_office in office_holder_index.held_offices
        if held_office.first_sitting_date
        <= sitting_date
        <= held_office.last_sitting_date
    ]
    whole_holders = frozenset(
        held_office.speaker_id
        for held_office in held_offices
        if wanted_lanes <= held_office.lanes
    )
    if whole_holders:
        return whole_holders
    return frozenset(
        held_office.speaker_id
        for held_office in held_offices
        if wanted_lanes & held_office.lanes
    )


def get_attendance_title_key(office_title: str) -> str:
    return _normalise_phrase(office_title).casefold()


def get_attendance_title_speaker_ids(
    office_phrase: str,
    sitting_date: datetime,
    date_title_to_speaker_ids: dict[tuple[datetime, str], frozenset[int]],
) -> frozenset[int]:
    return date_title_to_speaker_ids.get(
        (sitting_date, get_attendance_title_key(office_phrase)), frozenset()
    )


def get_ministerial_speaker_ids(
    sitting_date: datetime, office_holder_index: OfficeHolderIndex
) -> frozenset[int]:
    return frozenset(
        held_office.speaker_id
        for held_office in office_holder_index.held_offices
        if held_office.is_ministerial
        and held_office.first_sitting_date
        <= sitting_date
        <= held_office.last_sitting_date
    )
