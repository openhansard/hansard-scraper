import re
from dataclasses import dataclass
from typing import Optional

from services.minutes_recorded_dissent import ITEM_START_PATTERN

_ITEM_NUMBER_PATTERN = re.compile(r"^\s*(?:\d{1,3}\.?\s+)?")
_WHITESPACE_RUN_PATTERN = re.compile(r"\s+")
_CURLY_APOSTROPHES = str.maketrans("‘’", "''")
_JOINT_TITLE_SEPARATOR = ", and "
_SPACE = " "
_MAX_HEADING_LINES = 3


@dataclass(frozen=True)
class SittingReport:
    sprs_report_id: str
    title: str
    printed_place: Optional[int]


def _normalize_text(text: str) -> str:
    return (
        _WHITESPACE_RUN_PATTERN.sub(_SPACE, text)
        .strip()
        .translate(_CURLY_APOSTROPHES)
        .lower()
    )


def _is_heading_title(heading_text: str, title: str) -> bool:
    if not heading_text.startswith(title):
        return False
    rest = heading_text[len(title) :].lstrip()
    return rest == "" or not rest[0].isalnum()


def _get_heading_title(lines: list[str], titles: list[str]) -> Optional[str]:
    for index in range(len(lines) - 1, -1, -1):
        heading_text = _normalize_text(
            _ITEM_NUMBER_PATTERN.sub(
                "", _SPACE.join(lines[index : index + _MAX_HEADING_LINES])
            )
        )
        matching_titles = [
            title for title in titles if _is_heading_title(heading_text, title)
        ]
        if matching_titles:
            return max(matching_titles, key=len)
        if ITEM_START_PATTERN.match(lines[index]):
            return None
    return None


def _is_report_of_heading(title: str, heading_title: str) -> bool:
    return title == heading_title or heading_title in title.split(
        _JOINT_TITLE_SEPARATOR
    )


# NOTE: a debate that stops for a break or takes two motions together is printed as several reports, and the House decides at the end, so the last one printed holds the decision
def get_minutes_dissent_sprs_report_id(
    lines_before_decision: list[str], sitting_reports: list[SittingReport]
) -> Optional[str]:
    heading_title = _get_heading_title(
        lines_before_decision,
        sorted(
            {
                _normalize_text(sitting_report.title)
                for sitting_report in sitting_reports
            }
        ),
    )
    if heading_title is None:
        return None
    debate_reports = [
        sitting_report
        for sitting_report in sitting_reports
        if _is_report_of_heading(_normalize_text(sitting_report.title), heading_title)
    ]
    printed_places = {debate_report.printed_place for debate_report in debate_reports}
    is_order_known = None not in printed_places and len(printed_places) == len(
        debate_reports
    )
    if len(debate_reports) > 1 and not is_order_known:
        return None
    return max(
        debate_reports, key=lambda debate_report: debate_report.printed_place or 0
    ).sprs_report_id
