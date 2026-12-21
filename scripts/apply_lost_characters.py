import argparse
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from sqlmodel import Session

import database.speaker  # noqa: F401 registers Speaker so the speech.speaker_id foreign key resolves
from crud.report import CRUDReport
from crud.sitting import CRUDSitting
from crud.speech import CRUDSpeech, SpeechParseRow
from database.init import engine
from database.report import Report
from database.sitting import Sitting
from database.speech import Speech
from exceptions import HansardWriteCheckError
from logs import logger
from populate.written_tables import vacuum_analyze_written_tables
from schemas.lost_character_plan import LostCharacterPlan
from services.speech import ParsedSpeech, get_parsed_speeches
from settings import settings
from utils.data_files import (
    get_report_id_to_listed_turns,
    get_unlabelled_speech_ranges,
)
from utils.markdown_parser import (
    get_cleaned_report_markdown,
    get_cleaned_sitting_markdown,
)
from utils.text import TextChange
from utils.write_target import validate_can_write

_LOST_CHARACTER = "\ufffd"
_LOST_CHARACTER_MOJIBAKE = "\u00ef\u00bf\u00bd"
_RAW_LOST_CHARACTERS = (_LOST_CHARACTER, _LOST_CHARACTER_MOJIBAKE)
_FORMER_CLOSING_QUOTE_PATTERN = r"(?<=[A-Za-z0-9.,;:!?')\]_*])\ufffd\?"
_CLOSING_DOUBLE_QUOTE = "\u201d"
_FORMER_LOST_WORD_TO_REPAIRED_WORD = {
    "entrep\ufffdt": "entrep\u00f4t",
    "b\ufffdte noire": "b\u00eate noire",
    "expos\ufffd earlier": "expos\u00e9 earlier",
    "Communiqu\ufffd": "Communiqu\u00e9",
    "Associat\ufffdon": "Association",
}
_FORMER_WORD_PATTERN = "|".join(_FORMER_LOST_WORD_TO_REPAIRED_WORD)
_FORMER_POUND_SIGN_PATTERN = r"(?<![\w\ufffd])\ufffd(?=\d)"
_POUND_SIGN = "\u00a3"
_LOST_OR_REPAIRED_PATTERN = "|".join(
    (
        _FORMER_CLOSING_QUOTE_PATTERN,
        _CLOSING_DOUBLE_QUOTE,
        _FORMER_WORD_PATTERN,
        *_FORMER_LOST_WORD_TO_REPAIRED_WORD.values(),
        _FORMER_POUND_SIGN_PATTERN,
        _POUND_SIGN,
    )
)
_SITTING_BATCH = 25


@dataclass(frozen=True)
class ReportChanges:
    speech_transcripts: list[TextChange]
    report_markdowns: list[TextChange]


def _repair_as_before(text: str) -> str:
    text = re.sub(_FORMER_CLOSING_QUOTE_PATTERN, _CLOSING_DOUBLE_QUOTE, text)
    for lost_word, word in _FORMER_LOST_WORD_TO_REPAIRED_WORD.items():
        text = text.replace(lost_word, word)
    return re.sub(_FORMER_POUND_SIGN_PATTERN, _POUND_SIGN, text)


def _has_formerly_repaired_character(parsed_text: str) -> bool:
    return _repair_as_before(parsed_text) != parsed_text


def _remove_whitespace(text: str) -> str:
    return "".join(text.split())


# NOTE: a stored sitting can differ from a fresh parse in its line breaks, so the lost characters go back one by one and the rest of the stored text stays.
def _build_text_change(
    row_id: int, stored_text: str, parsed_text: str
) -> Optional[TextChange]:
    if not _has_formerly_repaired_character(parsed_text):
        return None
    parsed_forms = iter(re.findall(_LOST_OR_REPAIRED_PATTERN, parsed_text))
    text = re.sub(
        _LOST_OR_REPAIRED_PATTERN, lambda match: next(parsed_forms, ""), stored_text
    )
    if _remove_whitespace(text) != _remove_whitespace(parsed_text):
        raise HansardWriteCheckError(
            f"Row {row_id} differs from the parse in more than a repaired character"
        )
    if text == stored_text:
        return None
    if _repair_as_before(text) != stored_text:
        raise HansardWriteCheckError(
            f"Row {row_id} does not hold the former repair of the text the parse gives"
        )
    return TextChange(row_id, stored_text, text)


def _build_transcript_changes(
    report_id: int,
    speech_parse_rows: list[SpeechParseRow],
    parsed_speeches: list[ParsedSpeech],
) -> list[TextChange]:
    stored_frames = [
        (
            speech_parse_row.ordinal,
            speech_parse_row.speaker,
            speech_parse_row.kind,
            speech_parse_row.language_note,
        )
        for speech_parse_row in speech_parse_rows
    ]
    parsed_frames = [
        (
            ordinal,
            parsed_speech.speaker,
            parsed_speech.kind,
            parsed_speech.language_note,
        )
        for ordinal, parsed_speech in enumerate(parsed_speeches, start=1)
    ]
    if stored_frames != parsed_frames:
        raise HansardWriteCheckError(
            f"Report {report_id}: the parse adds, removes or moves a row, or changes its speaker, kind or language note"
        )
    text_changes = [
        _build_text_change(
            speech_parse_row.id, speech_parse_row.transcript, parsed_speech.transcript
        )
        for speech_parse_row, parsed_speech in zip(
            speech_parse_rows, parsed_speeches, strict=True
        )
    ]
    return [text_change for text_change in text_changes if text_change is not None]


def _get_report_changes(session: Session) -> ReportChanges:
    report_id_to_unlabelled_range = {
        speech_range.report_id: speech_range
        for speech_range in get_unlabelled_speech_ranges()
    }
    report_id_to_listed_turns = get_report_id_to_listed_turns()
    report_ids = CRUDReport(session).get_ids_by_content_substrings(_RAW_LOST_CHARACTERS)
    report_id_to_speech_parse_rows = defaultdict(list)
    for speech_parse_row in CRUDSpeech(session).get_parse_rows_by_report_ids(
        report_ids
    ):
        report_id_to_speech_parse_rows[speech_parse_row.report_id].append(
            speech_parse_row
        )
    transcript_changes = []
    markdown_changes = []
    for report in CRUDReport(session).get_by_ids(report_ids):
        markdown = get_cleaned_report_markdown(report.content, report.report_version)
        if not _has_formerly_repaired_character(markdown):
            continue
        markdown_change = _build_text_change(
            report.id, report.markdown_content, markdown
        )
        if markdown_change is not None:
            markdown_changes.append(markdown_change)
        transcript_changes.extend(
            _build_transcript_changes(
                report.id,
                report_id_to_speech_parse_rows[report.id],
                get_parsed_speeches(
                    report,
                    markdown,
                    report_id_to_unlabelled_range.get(report.report_id),
                    report_id_to_listed_turns.get(report.report_id, []),
                )
                or [],
            )
        )
    session.expunge_all()
    return ReportChanges(transcript_changes, markdown_changes)


def _get_sitting_changes(session: Session) -> list[TextChange]:
    sitting_ids = CRUDSitting(session).get_ids_by_html_full_content_substrings(
        _RAW_LOST_CHARACTERS
    )
    markdown_changes = []
    for start in range(0, len(sitting_ids), _SITTING_BATCH):
        for sitting in CRUDSitting(session).get_by_ids(
            sitting_ids[start : start + _SITTING_BATCH]
        ):
            markdown_change = _build_text_change(
                sitting.id,
                sitting.markdown_content,
                get_cleaned_sitting_markdown(sitting.html_full_content),
            )
            if markdown_change is not None:
                markdown_changes.append(markdown_change)
        session.expunge_all()
    return markdown_changes


def _get_plan(session: Session) -> LostCharacterPlan:
    report_changes = _get_report_changes(session)
    return LostCharacterPlan(
        speech_transcripts=tuple(report_changes.speech_transcripts),
        report_markdowns=tuple(report_changes.report_markdowns),
        sitting_markdowns=tuple(_get_sitting_changes(session)),
    )


def _count_added_forms(text_changes: tuple[TextChange, ...], pattern: str) -> int:
    return sum(
        len(re.findall(pattern, text_change.after))
        - len(re.findall(pattern, text_change.before))
        for text_change in text_changes
    )


def _log_plan(plan: LostCharacterPlan) -> None:
    for label, text_changes in (
        (Speech.__tablename__, plan.speech_transcripts),
        (Report.__tablename__, plan.report_markdowns),
        (Sitting.__tablename__, plan.sitting_markdowns),
    ):
        logger.info(
            f"Plan: {len(text_changes):,} {label} rows read as Parliament's copy does again:"
            f" {_count_added_forms(text_changes, _FORMER_CLOSING_QUOTE_PATTERN):,} closing quotes,"
            f" {_count_added_forms(text_changes, _FORMER_WORD_PATTERN):,} words"
            f" and {_count_added_forms(text_changes, _FORMER_POUND_SIGN_PATTERN):,} pound signs"
        )


def _write_lost_characters(session: Session, plan: LostCharacterPlan) -> None:
    written_counts = (
        CRUDSpeech(session).set_transcripts_bulk_by_transcript(
            list(plan.speech_transcripts)
        ),
        CRUDReport(session).set_markdown_contents_bulk_by_markdown_content(
            list(plan.report_markdowns)
        ),
        CRUDSitting(session).set_markdown_contents_bulk_by_markdown_content(
            list(plan.sitting_markdowns)
        ),
    )
    planned_counts = (
        len(plan.speech_transcripts),
        len(plan.report_markdowns),
        len(plan.sitting_markdowns),
    )
    if written_counts != planned_counts:
        raise HansardWriteCheckError(
            f"Rows changed since the plan was made: planned {planned_counts}, written {written_counts}"
        )


def _validate_can_commit_lost_characters(session: Session) -> None:
    plan = _get_plan(session)
    if plan.speech_transcripts or plan.report_markdowns or plan.sitting_markdowns:
        raise HansardWriteCheckError("A repaired character remains after the write")


def apply_lost_characters(plan_path: Path, is_commit: bool) -> None:
    if not is_commit:
        with Session(engine) as session:
            plan = _get_plan(session)
        plan_path.write_text(plan.model_dump_json(indent=1))
        _log_plan(plan)
        logger.info("Dry run: nothing written")
        return

    validate_can_write(settings.database_url)
    reviewed_plan = LostCharacterPlan.model_validate_json(plan_path.read_text())
    with Session(engine) as session:
        plan = _get_plan(session)
        if plan != reviewed_plan:
            raise HansardWriteCheckError("The plan differs from the reviewed plan")
        _log_plan(plan)
        _write_lost_characters(session, plan)
        _validate_can_commit_lost_characters(session)
        session.commit()
        logger.info("Committed")
        vacuum_analyze_written_tables(
            session,
            [
                str(Speech.__tablename__),
                str(Report.__tablename__),
                str(Sitting.__tablename__),
            ],
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Put back each lost character the former repair replaced in stored speech, report and sitting text, checked against a reviewed plan"
    )
    parser.add_argument(
        "plan", type=Path, help="the plan file: written by a dry run, read by --commit"
    )
    parser.add_argument(
        "--commit",
        action="store_true",
        help="check the plan is unchanged and write it",
    )
    arguments = parser.parse_args()
    apply_lost_characters(arguments.plan, arguments.commit)
