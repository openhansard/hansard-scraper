import argparse

from sqlmodel import Session

from crud.hansard_website_response import CRUDHansardWebsiteResponse
from database.hansard_website_response import HansardWebsiteResponse
from database.init import engine
from database.report import Report
from enums import ReportType
from logs import logger
from services.report import build_report
from services.speech import get_start_of_speech_line

_MAX_LINES_SHOWN = 60
_MAX_FAILING_SHOWN = 3
_MAX_PASSING_SHOWN = 2
_SEPARATOR_WIDTH = 60
_DEFAULT_REPORT_TYPES = (
    ReportType.BILL_INTRODUCTION.value,
    ReportType.BUDGET.value,
    ReportType.PRESIDENT_ADDRESS.value,
    ReportType.ATBP.value,
)


def log_report_markdown(
    hansard_website_response: HansardWebsiteResponse,
    report: Report,
) -> None:
    start_line = get_start_of_speech_line(
        report.markdown_content,
        report.title,
        report.subtitle,
        report.original_title,
        hansard_website_response.report_type,
        hansard_website_response.report_version,
    )
    logger.info(
        f"  id={hansard_website_response.id} report_type={hansard_website_response.report_type!r}"
    )
    logger.info(f"  title={report.title!r}")
    logger.info(f"  subtitle={report.subtitle!r}")
    logger.info(f"  original_title={report.original_title!r}")
    logger.info(f"  has_start_line={start_line is not None} (line {start_line})")
    logger.info(f"  markdown ({len(report.markdown_content)} chars):")
    for line_number, line in enumerate(
        report.markdown_content.splitlines()[:_MAX_LINES_SHOWN]
    ):
        logger.info(f"    {line_number:3d}: {line}")
    logger.info("")


def log_report_type_samples(
    session: Session,
    report_type: str,
) -> None:
    hansard_website_responses = CRUDHansardWebsiteResponse(session).get_by_report_type(
        report_type
    )

    failing, passing = [], []
    for hansard_website_response in hansard_website_responses:
        report = build_report(hansard_website_response)
        if report.markdown_content is None:
            continue
        start_line = get_start_of_speech_line(
            report.markdown_content,
            report.title,
            report.subtitle,
            report.original_title,
            hansard_website_response.report_type,
            hansard_website_response.report_version,
        )
        if start_line is None:
            failing.append((hansard_website_response, report))
        else:
            passing.append((hansard_website_response, report))

    logger.info(f"\n{'=' * _SEPARATOR_WIDTH}")
    logger.info(
        f"report_type={report_type!r}: {len(failing)} failing, {len(passing)} passing (of those with markdown)"
    )

    logger.info(f"\n--- FAILING (showing {min(_MAX_FAILING_SHOWN, len(failing))}) ---")
    for hansard_website_response, report in failing[:_MAX_FAILING_SHOWN]:
        log_report_markdown(hansard_website_response, report)

    logger.info(f"\n--- PASSING (showing {min(_MAX_PASSING_SHOWN, len(passing))}) ---")
    for hansard_website_response, report in passing[:_MAX_PASSING_SHOWN]:
        log_report_markdown(hansard_website_response, report)


def inspect_failures(report_types: list[str]) -> None:
    with Session(engine) as session:
        for report_type in report_types:
            log_report_type_samples(session, report_type)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Show failing and passing speech-start samples per report type"
    )
    parser.add_argument(
        "report_types",
        nargs="*",
        default=list(_DEFAULT_REPORT_TYPES),
        help="report types to sample; four types by default",
    )
    arguments = parser.parse_args()
    inspect_failures(arguments.report_types)
