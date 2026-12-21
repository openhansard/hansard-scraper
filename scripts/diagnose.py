from collections import defaultdict
from dataclasses import dataclass, field
from typing import Optional

from sqlmodel import Session

from crud.hansard_website_response import CRUDHansardWebsiteResponse
from database.hansard_website_response import HansardWebsiteResponse
from database.init import engine
from database.report import Report
from logs import logger
from services.report import build_report
from services.speech import get_speeches, get_start_of_speech_line
from utils.data_files import get_report_id_to_listed_turns

_PERCENT = 100


@dataclass
class ReportTypeSpeechStatistics:
    total: int = 0
    markdown_count: int = 0
    start_line_count: int = 0
    speech_count: int = 0


@dataclass(frozen=True)
class BaselineResults:
    passed: list[int] = field(default_factory=list)
    failed_start_line: list[int] = field(default_factory=list)
    failed_speeches: list[int] = field(default_factory=list)


def _get_speech_start(report: Report) -> Optional[int]:
    return (
        get_start_of_speech_line(
            report.markdown_content,
            report.title,
            report.subtitle,
            report.original_title,
            report.report_type,
            report.report_version,
        )
        if report.markdown_content is not None
        else None
    )


def _get_markdown_count(item: tuple[str, ReportTypeSpeechStatistics]) -> int:
    report_type, speech_statistics = item
    return speech_statistics.markdown_count


def get_report_type_speech_statistics(
    session: Session,
) -> dict[str, ReportTypeSpeechStatistics]:
    hansard_website_responses = CRUDHansardWebsiteResponse(session).get_all()
    report_type_to_counts = defaultdict(ReportTypeSpeechStatistics)
    report_id_to_listed_turns = get_report_id_to_listed_turns()

    for hansard_website_response in hansard_website_responses:
        report_type = hansard_website_response.report_type
        report_type_to_counts[report_type].total += 1
        report = build_report(hansard_website_response)
        start = _get_speech_start(report)
        if report.markdown_content is None:
            continue
        report_type_to_counts[report_type].markdown_count += 1
        if start is None:
            continue
        report_type_to_counts[report_type].start_line_count += 1
        get_speeches(
            report.markdown_content,
            start,
            report.report_type,
            report.report_version,
            report_id_to_listed_turns.get(report.report_id, []),
        )
        report_type_to_counts[report_type].speech_count += 1

    return dict(report_type_to_counts)


def get_baseline_results(
    hansard_website_responses: list[HansardWebsiteResponse],
) -> BaselineResults:
    baseline_results = BaselineResults()
    report_id_to_listed_turns = get_report_id_to_listed_turns()
    for hansard_website_response in hansard_website_responses:
        report = build_report(hansard_website_response)
        start = _get_speech_start(report)
        if report.markdown_content is None:
            continue
        if start is None:
            baseline_results.failed_start_line.append(hansard_website_response.id)
            continue
        get_speeches(
            report.markdown_content,
            start,
            report.report_type,
            report.report_version,
            report_id_to_listed_turns.get(report.report_id, []),
        )
        baseline_results.passed.append(hansard_website_response.id)
    return baseline_results


def diagnose() -> None:
    with Session(engine) as session:
        logger.info("=== Setup: report_type speech stats ===")
        report_type_to_counts = get_report_type_speech_statistics(session)
        no_speech_types = set()
        for report_type, speech_statistics in sorted(
            report_type_to_counts.items(),
            key=_get_markdown_count,
            reverse=True,
        ):
            markdown_count = speech_statistics.markdown_count
            start_line_count = speech_statistics.start_line_count
            speech_count = speech_statistics.speech_count
            if markdown_count > 0 and speech_count == 0:
                no_speech_types.add(report_type)
                marker = " <-- ZERO SPEECHES"
            else:
                marker = ""
            logger.info(
                f"  {report_type:30s} total={speech_statistics.total:4d} has_md={markdown_count:4d} has_start={start_line_count:4d} speeches={speech_count:4d}{marker}"
            )

        logger.info(
            f"\nNo-speech report types (excluded from target): {no_speech_types}"
        )

        logger.info("\n=== Baseline (excluding no-speech types) ===")
        all_hansard_website_responses = CRUDHansardWebsiteResponse(session).get_all()
        target_with_markdown = [
            hansard_website_response
            for hansard_website_response in all_hansard_website_responses
            if hansard_website_response.report_type not in no_speech_types
            and build_report(hansard_website_response).markdown_content is not None
        ]
        baseline_results = get_baseline_results(target_with_markdown)
        total = (
            len(baseline_results.passed)
            + len(baseline_results.failed_start_line)
            + len(baseline_results.failed_speeches)
        )
        percentage = _PERCENT * len(baseline_results.passed) / total if total else 0
        logger.info(
            f"  Pass: {len(baseline_results.passed)}/{total} ({percentage:.1f}%)"
        )
        logger.info(f"  Fail has_start_line: {len(baseline_results.failed_start_line)}")
        logger.info(f"  Fail can_get_speeches: {len(baseline_results.failed_speeches)}")


if __name__ == "__main__":
    diagnose()
