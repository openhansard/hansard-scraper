import argparse
from dataclasses import dataclass
from typing import Optional

from sqlmodel import Session

import database.speech  # noqa: F401 registers Speech so the Report relationship resolves
from crud.report import CRUDReport
from database.init import engine
from database.report import Report
from exceptions import HansardWriteCheckError
from logs import logger
from populate.written_tables import vacuum_analyze_written_tables
from schemas.report_title_correction import ReportTitleCorrection
from services.report import build_report_header
from settings import settings
from utils.data_files import get_report_title_corrections
from utils.text import fix_mojibake
from utils.write_target import validate_can_write

_LIST_SEPARATOR = ", "


@dataclass(frozen=True)
class ReportTitles:
    original_title: str
    title: str
    subtitle: Optional[str]


@dataclass(frozen=True)
class TitleCorrection:
    report_id: str
    before: ReportTitles
    after: ReportTitles


def _build_report_titles(raw_title: str) -> ReportTitles:
    original_title = fix_mojibake(raw_title)
    report_header = build_report_header(original_title)
    return ReportTitles(original_title, report_header.title, report_header.subtitle)


def _get_stored_titles(report: Report) -> ReportTitles:
    return ReportTitles(report.original_title, report.title, report.subtitle)


def _get_title_corrections(
    session: Session, report_title_corrections: list[ReportTitleCorrection]
) -> list[TitleCorrection]:
    report_id_to_report = {
        report.report_id: report
        for report in CRUDReport(session).get_by_report_ids(
            [correction.report_id for correction in report_title_corrections]
        )
    }
    title_corrections: list[TitleCorrection] = []
    refused_report_ids: list[str] = []
    for correction in report_title_corrections:
        report = report_id_to_report.get(correction.report_id)
        if report is None:
            refused_report_ids.append(correction.report_id)
            continue
        stored_titles = _get_stored_titles(report)
        before = _build_report_titles(correction.stored_title)
        after = _build_report_titles(correction.parliament_title)
        if stored_titles == after:
            continue
        if stored_titles != before:
            logger.info(
                f"Report {correction.report_id}: stored {stored_titles}, the file has {before}"
            )
            refused_report_ids.append(correction.report_id)
            continue
        title_corrections.append(TitleCorrection(correction.report_id, before, after))
    session.expunge_all()
    if refused_report_ids:
        raise HansardWriteCheckError(
            f"report_title_corrections.json: {len(refused_report_ids)} reports are not stored or hold neither title: {_LIST_SEPARATOR.join(refused_report_ids)}"
        )
    return title_corrections


def _write_title_corrections(
    session: Session, title_corrections: list[TitleCorrection]
) -> None:
    report_id_to_title_correction = {
        title_correction.report_id: title_correction
        for title_correction in title_corrections
    }
    for report in CRUDReport(session).get_by_report_ids_for_update(
        list(report_id_to_title_correction)
    ):
        title_correction = report_id_to_title_correction[report.report_id]
        if _get_stored_titles(report) != title_correction.before:
            raise HansardWriteCheckError(
                f"Report {report.report_id}: title changed since the plan was made"
            )
        report.original_title = title_correction.after.original_title
        report.title = title_correction.after.title
        report.subtitle = title_correction.after.subtitle
        CRUDReport(session).update(report)


def apply_report_title_corrections(is_commit: bool) -> None:
    if is_commit:
        validate_can_write(settings.database_url)
    report_title_corrections = get_report_title_corrections()
    with Session(engine) as session:
        title_corrections = _get_title_corrections(session, report_title_corrections)
        for title_correction in title_corrections:
            logger.info(
                f"Report {title_correction.report_id}: {title_correction.before.original_title!r} -> {title_correction.after.original_title!r}"
            )
        logger.info(
            f"Plan: {len(title_corrections)} report titles to correct, {len(report_title_corrections) - len(title_corrections)} already corrected"
        )
        if not is_commit:
            logger.info("Dry run: nothing written")
            return

        _write_title_corrections(session, title_corrections)
        if _get_title_corrections(session, report_title_corrections):
            raise HansardWriteCheckError("Titles to correct remain after the update")
        session.commit()
        logger.info(f"Committed: {len(title_corrections)} report titles")
        vacuum_analyze_written_tables(session, ["report"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Give each report in data/report_title_corrections.json the title Parliament lists now; the raw row keeps the title as first fetched"
    )
    parser.add_argument(
        "--commit",
        action="store_true",
        help="write; without it the script only reports the plan",
    )
    arguments = parser.parse_args()
    apply_report_title_corrections(arguments.commit)
