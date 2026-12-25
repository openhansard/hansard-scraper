import argparse
import difflib
import re
import traceback
from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import partial
from multiprocessing import Pool
from pathlib import Path
from typing import Optional

from sqlmodel import Session

import database.speaker  # noqa: F401 registers Speaker so the speech.speaker_id foreign key resolves
from crud.report import CRUDReport
from crud.speech import CRUDSpeech, SpeechParseRow
from database.init import engine
from database.report import Report
from logs import logger
from schemas.fresh_parse_plan import HeldReports
from schemas.fresh_vs_stored_report import (
    ComparedSpeechRow,
    DifferingBlock,
    FreshVsStoredReport,
    FreshVsStoredReports,
    FreshVsStoredStatus,
    RowDifferences,
)
from schemas.listed_turn import ListedTurn
from schemas.unlabelled_speech import UnlabelledSpeechRange
from services.speech import (
    apply_class_headings,
    apply_unlabelled_speech_range,
    get_speeches,
    get_start_of_speech_line,
)
from utils.data_files import (
    get_report_id_to_listed_turns,
    get_unlabelled_speech_ranges,
)
from utils.markdown_parser import get_cleaned_report_markdown

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_REPORT_BATCH = 100
_WORKER_COUNT = 2
_TASKS_PER_WORKER = 25
_PROGRESS_EVERY = 2_000
_TRACEBACK_LIMIT = 4
_EQUAL_OPCODE = "equal"
_LIST_SEPARATOR = ", "
_READ_ONLY_ENGINE = engine.execution_options(postgresql_readonly=True)


@dataclass(frozen=True)
class _FreshParse:
    markdown: Optional[str]
    compared_rows: Optional[list[ComparedSpeechRow]]


def tokenize(text: str) -> Counter[str]:
    return Counter(_TOKEN_RE.findall(text.lower()))


def _count_row_tokens(compared_rows: list[ComparedSpeechRow]) -> Counter[str]:
    token_to_count: Counter[str] = Counter()
    for compared_row in compared_rows:
        token_to_count.update(tokenize(compared_row.transcript))
    return token_to_count


def compare_rows(
    stored_compared_rows: list[ComparedSpeechRow],
    stored_ordinals: list[int],
    fresh_compared_rows: list[ComparedSpeechRow],
) -> FreshVsStoredStatus:
    if stored_compared_rows != fresh_compared_rows:
        return FreshVsStoredStatus.CONTENT
    if stored_ordinals != list(range(1, len(fresh_compared_rows) + 1)):
        return FreshVsStoredStatus.ORDINAL_ONLY
    return FreshVsStoredStatus.SAME


def get_row_differences(
    stored_compared_rows: list[ComparedSpeechRow],
    fresh_compared_rows: list[ComparedSpeechRow],
) -> RowDifferences:
    stored_token_to_count = _count_row_tokens(stored_compared_rows)
    fresh_token_to_count = _count_row_tokens(fresh_compared_rows)
    lost_token_to_count = stored_token_to_count - fresh_token_to_count
    gained_token_to_count = fresh_token_to_count - stored_token_to_count
    blocks = tuple(
        DifferingBlock(
            tag=tag,
            stored_start=stored_start,
            stored_end=stored_end,
            fresh_start=fresh_start,
            fresh_end=fresh_end,
            stored_rows=tuple(stored_compared_rows[stored_start:stored_end]),
            fresh_rows=tuple(fresh_compared_rows[fresh_start:fresh_end]),
        )
        for tag, stored_start, stored_end, fresh_start, fresh_end in difflib.SequenceMatcher(
            a=stored_compared_rows, b=fresh_compared_rows, autojunk=False
        ).get_opcodes()
        if tag != _EQUAL_OPCODE
    )
    is_kind_only = [
        (stored_compared_row.speaker, stored_compared_row.transcript)
        for stored_compared_row in stored_compared_rows
    ] == [
        (fresh_compared_row.speaker, fresh_compared_row.transcript)
        for fresh_compared_row in fresh_compared_rows
    ]
    return RowDifferences(
        blocks=blocks,
        tokens_lost=dict(lost_token_to_count),
        tokens_gained=dict(gained_token_to_count),
        word_lost_count=sum(lost_token_to_count.values()),
        word_gained_count=sum(gained_token_to_count.values()),
        is_kind_only=is_kind_only,
        is_kind_null_only=is_kind_only
        and all(
            stored_compared_row.kind is None
            or stored_compared_row.kind == fresh_compared_row.kind
            for stored_compared_row, fresh_compared_row in zip(
                stored_compared_rows, fresh_compared_rows, strict=True
            )
        ),
        stored_rows=tuple(stored_compared_rows),
        fresh_rows=tuple(fresh_compared_rows),
    )


def _build_fresh_compared_rows(
    report: Report,
    markdown: str,
    unlabelled_range: Optional[UnlabelledSpeechRange],
    listed_turns: list[ListedTurn],
) -> Optional[list[ComparedSpeechRow]]:
    start_of_speech_line = get_start_of_speech_line(
        markdown,
        report.title,
        report.subtitle,
        report.original_title,
        report.report_type,
        report.report_version,
    )
    if start_of_speech_line is None:
        return None
    speeches = get_speeches(
        markdown,
        start_of_speech_line,
        report.report_type,
        report.report_version,
        listed_turns,
    )
    if unlabelled_range is not None:
        speeches = apply_unlabelled_speech_range(speeches, unlabelled_range)
    speeches = apply_class_headings(speeches, report.report_type, report.content)
    return [
        ComparedSpeechRow(
            speaker=speech.speaker, transcript=speech.transcript, kind=speech.kind
        )
        for speech in speeches
    ]


def _build_fresh_parse(
    report: Report,
    unlabelled_range: Optional[UnlabelledSpeechRange],
    listed_turns: list[ListedTurn],
) -> _FreshParse:
    if report.content is None:
        return _FreshParse(markdown=None, compared_rows=None)
    markdown = get_cleaned_report_markdown(report.content, report.report_version)
    return _FreshParse(
        markdown=markdown,
        compared_rows=_build_fresh_compared_rows(
            report, markdown, unlabelled_range, listed_turns
        ),
    )


def _get_status(
    report: Report,
    fresh_parse: _FreshParse,
    stored_compared_rows: list[ComparedSpeechRow],
    stored_ordinals: list[int],
) -> FreshVsStoredStatus:
    if report.content is None:
        return FreshVsStoredStatus.NO_CONTENT
    if fresh_parse.compared_rows is None:
        return FreshVsStoredStatus.NO_START_LINE
    return compare_rows(
        stored_compared_rows, stored_ordinals, fresh_parse.compared_rows
    )


def _compare_report(
    report: Report,
    speech_parse_rows: list[SpeechParseRow],
    held_reason: Optional[str],
    unlabelled_range: Optional[UnlabelledSpeechRange],
    listed_turns: list[ListedTurn],
) -> FreshVsStoredReport:
    stored_compared_rows = [
        ComparedSpeechRow(
            speaker=speech_parse_row.speaker,
            transcript=speech_parse_row.transcript,
            kind=speech_parse_row.kind,
        )
        for speech_parse_row in speech_parse_rows
    ]
    try:
        fresh_parse = _build_fresh_parse(report, unlabelled_range, listed_turns)
    except Exception:  # noqa: BLE001 a corpus survey must record every failing report, not stop at the first
        return FreshVsStoredReport(
            id=report.id,
            report_id=report.report_id,
            report_type=report.report_type,
            report_version=report.report_version,
            parliament_number=report.parliament_number,
            title=report.title,
            held_reason=held_reason,
            status=FreshVsStoredStatus.ERROR,
            stored_row_count=len(stored_compared_rows),
            fresh_row_count=None,
            is_markdown_different=None,
            error=traceback.format_exc(limit=_TRACEBACK_LIMIT),
            differences=None,
        )
    status = _get_status(
        report,
        fresh_parse,
        stored_compared_rows,
        [speech_parse_row.ordinal for speech_parse_row in speech_parse_rows],
    )
    return FreshVsStoredReport(
        id=report.id,
        report_id=report.report_id,
        report_type=report.report_type,
        report_version=report.report_version,
        parliament_number=report.parliament_number,
        title=report.title,
        held_reason=held_reason,
        status=status,
        stored_row_count=len(stored_compared_rows),
        fresh_row_count=0
        if fresh_parse.compared_rows is None
        else len(fresh_parse.compared_rows),
        is_markdown_different=report.markdown_content != fresh_parse.markdown,
        error=None,
        differences=get_row_differences(stored_compared_rows, fresh_parse.compared_rows)
        if status == FreshVsStoredStatus.CONTENT
        and fresh_parse.compared_rows is not None
        else None,
    )


def _compare_report_batch(
    report_ids: list[int],
    held_report_id_to_reason: dict[int, str],
    report_id_to_unlabelled_range: dict[str, UnlabelledSpeechRange],
    report_id_to_listed_turns: dict[str, list[ListedTurn]],
) -> list[FreshVsStoredReport]:
    with Session(_READ_ONLY_ENGINE) as session:
        report_id_to_speech_parse_rows = defaultdict(list)
        for speech_parse_row in CRUDSpeech(session).get_parse_rows_by_report_ids(
            report_ids
        ):
            report_id_to_speech_parse_rows[speech_parse_row.report_id].append(
                speech_parse_row
            )
        return [
            _compare_report(
                report,
                report_id_to_speech_parse_rows[report.id],
                held_report_id_to_reason.get(report.id),
                report_id_to_unlabelled_range.get(report.report_id),
                report_id_to_listed_turns.get(report.report_id, []),
            )
            for report in CRUDReport(session).get_by_ids(report_ids)
        ]


def _get_report_ids_to_compare(report_ids: list[int]) -> list[int]:
    if report_ids:
        return report_ids
    with Session(_READ_ONLY_ENGINE) as session:
        return CRUDReport(session).get_ids()


def fresh_vs_stored(output_path: Path, held_path: Path, report_ids: list[int]) -> None:
    held_report_id_to_reason = {
        held_report.report_id: held_report.reason
        for held_report in HeldReports.model_validate_json(held_path.read_text()).root
    }
    report_id_to_unlabelled_range = {
        speech_range.report_id: speech_range
        for speech_range in get_unlabelled_speech_ranges()
    }
    report_id_to_listed_turns = get_report_id_to_listed_turns()
    report_ids_to_compare = _get_report_ids_to_compare(report_ids)
    report_batches = [
        report_ids_to_compare[start : start + _REPORT_BATCH]
        for start in range(0, len(report_ids_to_compare), _REPORT_BATCH)
    ]
    logger.info(
        f"{len(report_ids_to_compare):,} reports in {len(report_batches):,} batches, {_WORKER_COUNT} workers"
    )

    fresh_vs_stored_reports = []
    next_progress = _PROGRESS_EVERY
    compare_report_batch = partial(
        _compare_report_batch,
        held_report_id_to_reason=held_report_id_to_reason,
        report_id_to_unlabelled_range=report_id_to_unlabelled_range,
        report_id_to_listed_turns=report_id_to_listed_turns,
    )
    with Pool(_WORKER_COUNT, maxtasksperchild=_TASKS_PER_WORKER) as pool:
        for batch_reports in pool.imap_unordered(compare_report_batch, report_batches):
            fresh_vs_stored_reports.extend(batch_reports)
            if len(fresh_vs_stored_reports) >= next_progress:
                logger.info(
                    f"Compared {len(fresh_vs_stored_reports):,}/{len(report_ids_to_compare):,} reports"
                )
                next_progress += _PROGRESS_EVERY
    fresh_vs_stored_reports.sort(
        key=lambda fresh_vs_stored_report: fresh_vs_stored_report.id
    )
    output_path.write_text(
        FreshVsStoredReports(fresh_vs_stored_reports).model_dump_json()
    )

    status_to_count = Counter(
        fresh_vs_stored_report.status
        for fresh_vs_stored_report in fresh_vs_stored_reports
    )
    held_status_to_count = Counter(
        fresh_vs_stored_report.status
        for fresh_vs_stored_report in fresh_vs_stored_reports
        if fresh_vs_stored_report.held_reason is not None
    )
    kind_only_count = sum(
        fresh_vs_stored_report.differences is not None
        and fresh_vs_stored_report.differences.is_kind_only
        for fresh_vs_stored_report in fresh_vs_stored_reports
    )
    logger.info(
        f"Done: {len(fresh_vs_stored_reports):,} reports. "
        + _LIST_SEPARATOR.join(
            f"{status.value} {status_to_count[status]:,}"
            for status in FreshVsStoredStatus
        )
        + f". {kind_only_count:,} of the CONTENT reports differ in kind only. Held: "
        + _LIST_SEPARATOR.join(
            f"{status.value} {held_status_to_count[status]:,}"
            for status in FreshVsStoredStatus
        )
        + f". Written to {output_path}"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Compare every report's stored speech rows with a fresh parse by the current parser, in read-only transactions"
    )
    parser.add_argument(
        "output", type=Path, help="the JSON file of compared reports to write"
    )
    parser.add_argument(
        "--held",
        type=Path,
        required=True,
        help="a JSON list of {report_id, reason}: reports marked held in the output",
    )
    parser.add_argument(
        "--report-id",
        type=int,
        nargs="+",
        action="extend",
        default=[],
        help="only these reports; without it every report",
    )
    arguments = parser.parse_args()
    fresh_vs_stored(arguments.output, arguments.held, arguments.report_id)
