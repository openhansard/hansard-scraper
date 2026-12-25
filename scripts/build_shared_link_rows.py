import argparse
from collections import defaultdict
from datetime import date
from pathlib import Path

from sqlmodel import Session

import database.speaker  # noqa: F401 registers Speaker so the speech.speaker_id foreign key resolves
from crud.report import CRUDReport
from crud.speech import CRUDSpeech, SpeechParseRow
from database.init import build_read_only_engine
from exceptions import HansardWriteCheckError
from logs import logger
from populate.fresh_parse import get_stored_digest
from schemas.fresh_parse_plan import ReportFreshParsePlan
from schemas.report_revision_plan import ReportRevisionPlan
from schemas.shared_link_rows import (
    PlannedLinkRow,
    ReportLinkRows,
    SharedLinkRows,
    StoredLinkRow,
)
from settings import settings


def get_report_link_rows(
    report_id: int,
    sprs_report_id: str,
    report_type: str,
    sitting_date: date,
    fresh_parse_plan: ReportFreshParsePlan,
    speech_parse_rows: list[SpeechParseRow],
) -> ReportLinkRows:
    id_to_update = {update.id: update for update in fresh_parse_plan.updates}
    deleted_ids = frozenset(fresh_parse_plan.deletes)
    stored_rows = []
    planned_rows = []
    for speech_parse_row in speech_parse_rows:
        is_kept = speech_parse_row.id not in deleted_ids
        stored_rows.append(
            StoredLinkRow(
                id=speech_parse_row.id,
                ordinal=speech_parse_row.ordinal,
                speaker=speech_parse_row.speaker,
                transcript=speech_parse_row.transcript,
                kept_id=speech_parse_row.id if is_kept else None,
            )
        )
        if not is_kept:
            continue
        update = id_to_update.get(speech_parse_row.id)
        planned_rows.append(
            PlannedLinkRow(
                id=speech_parse_row.id,
                ordinal=speech_parse_row.ordinal if update is None else update.ordinal,
                speaker=speech_parse_row.speaker if update is None else update.speaker,
                transcript=speech_parse_row.transcript
                if update is None
                else update.transcript,
                kind=speech_parse_row.kind if update is None else update.kind,
            )
        )
    planned_rows.extend(
        PlannedLinkRow(
            id=None,
            ordinal=insert.ordinal,
            speaker=insert.speaker,
            transcript=insert.transcript,
            kind=insert.kind,
        )
        for insert in fresh_parse_plan.inserts
    )
    planned_rows.sort(key=lambda planned_row: planned_row.ordinal)
    if [planned_row.ordinal for planned_row in planned_rows] != list(
        range(1, len(planned_rows) + 1)
    ):
        raise HansardWriteCheckError(
            f"Report {report_id}: the planned ordinals do not run from 1 to {len(planned_rows)}"
        )
    return ReportLinkRows(
        report_id=report_id,
        sprs_report_id=sprs_report_id,
        report_type=report_type,
        sitting_date=sitting_date,
        stored_rows=tuple(stored_rows),
        planned_rows=tuple(planned_rows),
    )


def build_shared_link_rows(plan_path: Path, link_rows_path: Path) -> None:
    plan = ReportRevisionPlan.model_validate_json(plan_path.read_text())
    report_ids = [revision.report_id for revision in plan.revisions]
    with Session(build_read_only_engine(settings.database_url)) as session:
        report_id_to_report = {
            report.id: report for report in CRUDReport(session).get_by_ids(report_ids)
        }
        report_id_to_speech_parse_rows = defaultdict(list)
        for speech_parse_row in CRUDSpeech(session).get_parse_rows_by_report_ids(
            report_ids
        ):
            report_id_to_speech_parse_rows[speech_parse_row.report_id].append(
                speech_parse_row
            )
    report_link_rows = []
    for revision in plan.revisions:
        speech_parse_rows = report_id_to_speech_parse_rows[revision.report_id]
        report = report_id_to_report[revision.report_id]
        if (
            get_stored_digest(report.markdown_content, speech_parse_rows)
            != revision.fresh_parse_plan.stored_digest
        ):
            raise HansardWriteCheckError(
                f"Report {revision.report_id}: the stored rows differ from the plan"
            )
        report_link_rows.append(
            get_report_link_rows(
                revision.report_id,
                revision.sprs_report_id,
                report.report_type,
                report.sitting_date,
                revision.fresh_parse_plan,
                speech_parse_rows,
            )
        )
    link_rows_path.write_text(SharedLinkRows(report_link_rows).model_dump_json())
    logger.info(
        f"Link rows: {len(report_link_rows):,} reports, {sum(len(rows.stored_rows) for rows in report_link_rows):,} stored rows,"
        f" {sum(len(rows.planned_rows) for rows in report_link_rows):,} planned rows"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Read only: write the stored rows and the planned rows of each report a revision plan touches, for the shared-link check (rule D1)"
    )
    parser.add_argument(
        "plan", type=Path, help="a plan file written by apply_report_revisions"
    )
    parser.add_argument("link_rows", type=Path, help="the link rows file to write")
    arguments = parser.parse_args()
    build_shared_link_rows(arguments.plan, arguments.link_rows)
