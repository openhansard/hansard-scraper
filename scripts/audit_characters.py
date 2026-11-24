import argparse
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from sqlalchemy.engine import make_url
from sqlmodel import Session

import database.speech  # noqa: F401 registers Speech so the Report relationship resolves
from crud.attendance import CRUDAttendance
from crud.report import CRUDReport
from crud.sitting import CRUDSitting
from crud.speech import CRUDSpeech
from database.init import engine
from logs import logger
from services.character_audit import (
    SIGNATURE_NAME_TO_PATTERN,
    get_character_fault_counts,
    get_derived_text_counts,
    get_signature_context,
)
from settings import settings

_LINE_SEPARATOR = "\n"
_REPORT_CONTENT_RAW_COLUMN = "report.content (raw)"
_REPORT_TITLE_COLUMN = "report.title"
_REPORT_SUBTITLE_COLUMN = "report.subtitle"
_REPORT_MARKDOWN_COLUMN = "report.markdown_content"
_SPEECH_SPEAKER_COLUMN = "speech.speaker"
_SPEECH_TRANSCRIPT_COLUMN = "speech.transcript"
_SITTING_HTML_RAW_COLUMN = "sitting.html_full_content (raw)"
_SITTING_MARKDOWN_COLUMN = "sitting.markdown_content"
_ATTENDANCE_SPEAKER_NAME_COLUMN = "attendance.speaker_name"
_ATTENDANCE_LOCATION_NAME_COLUMN = "attendance.location_name"


@dataclass
class SignatureTally:
    row_count: int = 0
    occurrence_count: int = 0
    row_count_not_in_raw: Optional[int] = None
    example: Optional[str] = None


Tallies = dict[tuple[str, str], SignatureTally]


def _add_counts(
    column_and_name_to_tally: Tallies,
    column: str,
    row_label: str,
    text: str,
    name_to_count: dict[str, int],
    raw_signatures: Optional[frozenset[str]],
) -> None:
    for name, count in name_to_count.items():
        tally = column_and_name_to_tally[(column, name)]
        tally.row_count += 1
        tally.occurrence_count += count
        # NOTE: only a character fault can be in the raw HTML; markup and pair counts have no raw side.
        if raw_signatures is not None and name in SIGNATURE_NAME_TO_PATTERN:
            row_count_not_in_raw = (
                0 if tally.row_count_not_in_raw is None else tally.row_count_not_in_raw
            )
            tally.row_count_not_in_raw = row_count_not_in_raw + (
                name not in raw_signatures
            )
        if tally.example is None:
            tally.example = f"{row_label}: {get_signature_context(text, name)!r}"


def _tally(
    column_and_name_to_tally: Tallies,
    column: str,
    row_label: str,
    text: Optional[str],
    raw_signatures: Optional[frozenset[str]],
) -> None:
    if text:
        _add_counts(
            column_and_name_to_tally,
            column,
            row_label,
            text,
            get_derived_text_counts(text),
            raw_signatures,
        )


def _tally_raw(
    column_and_name_to_tally: Tallies, column: str, row_label: str, raw_text: str
) -> None:
    _add_counts(
        column_and_name_to_tally,
        column,
        row_label,
        raw_text,
        get_character_fault_counts(raw_text),
        None,
    )


def _get_raw_signatures(raw_text: Optional[str]) -> frozenset[str]:
    return frozenset(get_character_fault_counts(raw_text)) if raw_text else frozenset()


def _get_tallies(session: Session) -> Tallies:
    column_and_name_to_tally: Tallies = defaultdict(SignatureTally)
    report_id_to_raw_signatures: dict[int, frozenset[str]] = {}
    for report in CRUDReport(session).get_text_rows():
        raw_signatures = _get_raw_signatures(report.content)
        if raw_signatures:
            report_id_to_raw_signatures[report.id] = raw_signatures
            _tally_raw(
                column_and_name_to_tally,
                _REPORT_CONTENT_RAW_COLUMN,
                f"report {report.id}",
                report.content,
            )
        _tally(
            column_and_name_to_tally,
            _REPORT_TITLE_COLUMN,
            f"report {report.id}",
            report.title,
            None,
        )
        _tally(
            column_and_name_to_tally,
            _REPORT_SUBTITLE_COLUMN,
            f"report {report.id}",
            report.subtitle,
            None,
        )
        _tally(
            column_and_name_to_tally,
            _REPORT_MARKDOWN_COLUMN,
            f"report {report.id}",
            report.markdown_content,
            raw_signatures,
        )
    logger.info("Reports read")
    for speech in CRUDSpeech(session).get_text_rows():
        raw_signatures = report_id_to_raw_signatures.get(speech.report_id, frozenset())
        _tally(
            column_and_name_to_tally,
            _SPEECH_SPEAKER_COLUMN,
            f"speech {speech.id}",
            speech.speaker,
            raw_signatures,
        )
        _tally(
            column_and_name_to_tally,
            _SPEECH_TRANSCRIPT_COLUMN,
            f"speech {speech.id}",
            speech.transcript,
            raw_signatures,
        )
    logger.info("Speech rows read")
    for sitting in CRUDSitting(session).get_text_rows():
        raw_signatures = _get_raw_signatures(sitting.html_full_content)
        if raw_signatures:
            _tally_raw(
                column_and_name_to_tally,
                _SITTING_HTML_RAW_COLUMN,
                f"sitting {sitting.id}",
                sitting.html_full_content,
            )
        _tally(
            column_and_name_to_tally,
            _SITTING_MARKDOWN_COLUMN,
            f"sitting {sitting.id}",
            sitting.markdown_content,
            raw_signatures,
        )
    logger.info("Sittings read")
    for attendance in CRUDAttendance(session).get_text_rows():
        _tally(
            column_and_name_to_tally,
            _ATTENDANCE_SPEAKER_NAME_COLUMN,
            f"attendance {attendance.id}",
            attendance.speaker_name,
            None,
        )
        _tally(
            column_and_name_to_tally,
            _ATTENDANCE_LOCATION_NAME_COLUMN,
            f"attendance {attendance.id}",
            attendance.location_name,
            None,
        )
    return column_and_name_to_tally


def _get_lines(column_and_name_to_tally: Tallies) -> list[str]:
    lines = [f"Character audit of {make_url(settings.database_url).database}"]
    for (column, name), tally in sorted(column_and_name_to_tally.items()):
        not_in_raw = (
            ""
            if tally.row_count_not_in_raw is None
            else f", {tally.row_count_not_in_raw} rows not in the raw text"
        )
        lines.append(
            f"{column} | {name} | {tally.row_count} rows, {tally.occurrence_count} occurrences{not_in_raw} | e.g. {tally.example}"
        )
    return lines


def audit_characters(output_path: Optional[Path]) -> None:
    with Session(engine) as session:
        lines = _get_lines(_get_tallies(session))
    for line in lines:
        logger.info(line)
    if output_path is not None:
        output_path.write_text(
            _LINE_SEPARATOR.join(lines) + _LINE_SEPARATOR, encoding="utf-8"
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Count character faults in every stored text column, and say which the raw text already held"
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="write the lines to this path, such as docs/figures/YYYY-MM-DD-character-audit.txt",
    )
    arguments = parser.parse_args()
    audit_characters(arguments.output)
