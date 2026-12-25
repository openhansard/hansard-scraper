import argparse
from collections import defaultdict
from pathlib import Path

from sqlmodel import Session

import database.speaker  # noqa: F401 registers Speaker so the speech.speaker_id foreign key resolves
from crud.report import CRUDReport
from crud.speech import CRUDSpeech
from database.attached_file import AttachedFile
from database.attached_file_pointer import AttachedFilePointer
from database.init import engine
from database.report import Report
from database.speech import Speech
from exceptions import HansardWriteCheckError
from logs import logger
from populate.attached_files import get_attached_file_plan, write_attached_file_plan
from populate.column_numbers import get_column_number_plan, write_column_number_plan
from populate.fresh_parse import (
    build_report_fresh_parse_plan,
    is_kind_changed,
    is_report_plan_empty,
    write_report_plans,
)
from populate.speaker_links import link_speakers_by_report_ids_and_sitting_ids
from populate.written_tables import vacuum_analyze_written_tables
from schemas.fresh_parse_plan import (
    FreshParsePlan,
    HeldReports,
)
from services.speech import get_parsed_speeches
from settings import settings
from utils.data_files import (
    get_report_id_to_listed_turns,
    get_unlabelled_speech_ranges,
)
from utils.markdown_parser import get_cleaned_report_markdown
from utils.write_target import validate_can_write

_REPORT_BATCH = 200


def _get_plan(
    session: Session, report_ids: list[int], held_report_ids: frozenset[int]
) -> FreshParsePlan:
    report_id_to_unlabelled_range = {
        speech_range.report_id: speech_range
        for speech_range in get_unlabelled_speech_ranges()
    }
    report_id_to_listed_turns = get_report_id_to_listed_turns()
    report_plans = []
    planned_held_report_ids = []
    kind_only_report_ids = []
    unparsed_report_ids_with_rows = []
    for start in range(0, len(report_ids), _REPORT_BATCH):
        batch_report_ids = report_ids[start : start + _REPORT_BATCH]
        report_id_to_speech_parse_rows = defaultdict(list)
        for speech_parse_row in CRUDSpeech(session).get_parse_rows_by_report_ids(
            batch_report_ids
        ):
            report_id_to_speech_parse_rows[speech_parse_row.report_id].append(
                speech_parse_row
            )
        for report in CRUDReport(session).get_by_ids(batch_report_ids):
            speech_parse_rows = report_id_to_speech_parse_rows[report.id]
            markdown = get_cleaned_report_markdown(
                report.content, report.report_version
            )
            parsed_speeches = get_parsed_speeches(
                report,
                markdown,
                report_id_to_unlabelled_range.get(report.report_id),
                report_id_to_listed_turns.get(report.report_id, []),
            )
            if parsed_speeches is None:
                if speech_parse_rows:
                    unparsed_report_ids_with_rows.append(report.id)
                continue
            report_plan = build_report_fresh_parse_plan(
                report, markdown, speech_parse_rows, parsed_speeches
            )
            if is_report_plan_empty(report_plan) and not is_kind_changed(
                speech_parse_rows, parsed_speeches
            ):
                continue
            if report.id in held_report_ids:
                planned_held_report_ids.append(report.id)
                continue
            if is_report_plan_empty(report_plan):
                kind_only_report_ids.append(report.id)
                continue
            report_plans.append(report_plan)
        session.expunge_all()
        logger.info(
            f"Read {min(start + _REPORT_BATCH, len(report_ids)):,}/{len(report_ids):,} reports, {len(report_plans):,} to write"
        )
    return FreshParsePlan(
        report_plans=tuple(report_plans),
        held_report_ids=tuple(planned_held_report_ids),
        kind_only_report_ids=tuple(kind_only_report_ids),
        unparsed_report_ids_with_rows=tuple(unparsed_report_ids_with_rows),
    )


def _log_plan(plan: FreshParsePlan) -> None:
    updates = [
        update for report_plan in plan.report_plans for update in report_plan.updates
    ]
    delete_count = sum(len(report_plan.deletes) for report_plan in plan.report_plans)
    logger.info(
        f"Plan: {len(plan.report_plans):,} reports, {sum(report_plan.stored_row_count for report_plan in plan.report_plans):,} stored rows become"
        f" {sum(report_plan.parsed_row_count for report_plan in plan.report_plans):,}. {len(updates):,} updates"
        f" ({sum(update.is_speaker_changed for update in updates):,} change speaker, {sum(update.is_ordinal_changed for update in updates):,} change ordinal,"
        f" {sum(update.is_language_note_changed for update in updates):,} change language note),"
        f" {delete_count:,} deletes, {sum(len(report_plan.inserts) for report_plan in plan.report_plans):,} inserts,"
        f" {sum(report_plan.markdown_content is not None for report_plan in plan.report_plans):,} report markdowns."
        f" Stored (report, ordinal) pairs that move: {sum(update.is_ordinal_changed for update in updates) + delete_count:,}"
        f" ({sum(update.is_ordinal_changed for update in updates):,} rows take another ordinal, {delete_count:,} rows go)."
        f" Not written: {len(plan.held_report_ids):,} held reports that differ, {len(plan.kind_only_report_ids):,} reports that differ in kind only,"
        f" {len(plan.unparsed_report_ids_with_rows):,} reports with rows that do not parse"
    )


def _validate_can_commit_fresh_parse(session: Session, report_ids: list[int]) -> None:
    plan = _get_plan(session, report_ids, frozenset())
    if plan.report_plans:
        raise HansardWriteCheckError(
            f"{len(plan.report_plans):,} written reports still differ from the parse after the write"
        )


def apply_fresh_parse(
    plan_path: Path, held_path: Path, report_ids: list[int], is_commit: bool
) -> None:
    held_report_ids = frozenset(
        held_report.report_id
        for held_report in HeldReports.model_validate_json(held_path.read_text()).root
    )
    if not is_commit:
        with Session(engine) as session:
            plan = _get_plan(
                session,
                report_ids
                or CRUDReport(session).get_ids_by_markdown_content_not_null(),
                held_report_ids,
            )
        plan_path.write_text(plan.model_dump_json(indent=1))
        _log_plan(plan)
        logger.info("Dry run: nothing written")
        return

    validate_can_write(settings.database_url)
    reviewed_plan = FreshParsePlan.model_validate_json(plan_path.read_text())
    planned_report_ids = [
        report_plan.report_id for report_plan in reviewed_plan.report_plans
    ]
    with Session(engine) as session:
        CRUDReport(session).get_by_ids_for_update(planned_report_ids)
        plan = _get_plan(
            session,
            report_ids or CRUDReport(session).get_ids_by_markdown_content_not_null(),
            held_report_ids,
        )
        if plan != reviewed_plan:
            raise HansardWriteCheckError("The plan differs from the reviewed plan")
        _log_plan(plan)
        write_report_plans(session, plan)
        _validate_can_commit_fresh_parse(session, planned_report_ids)
        link_speakers_by_report_ids_and_sitting_ids(session, planned_report_ids, [])
        column_number_plan = get_column_number_plan(session, planned_report_ids)
        write_column_number_plan(session, column_number_plan)
        attached_file_plan = get_attached_file_plan(session, planned_report_ids, [])
        write_attached_file_plan(session, attached_file_plan, is_every_sitting=False)
        session.commit()
        logger.info(
            f"Committed: {len(planned_report_ids):,} reports. Column pass over them: {len(column_number_plan.report_column_ranges):,} report column ranges,"
            f" {len(column_number_plan.speech_id_to_column_start):,} speech start columns and {len(column_number_plan.speech_column_notes):,} speech column notes rewritten."
            f" Attached file pointers: {len(attached_file_plan.attached_file_pointers):,} planned"
        )
        vacuum_analyze_written_tables(
            session,
            [
                Speech.__tablename__,
                Report.__tablename__,
                AttachedFile.__tablename__,
                AttachedFilePointer.__tablename__,
            ],
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Rewrite the stored speech rows of every report whose fresh parse differs, checked against a reviewed plan"
    )
    parser.add_argument(
        "plan", type=Path, help="the plan file: written by a dry run, read by --commit"
    )
    parser.add_argument(
        "--held",
        type=Path,
        required=True,
        help="a JSON list of {report_id, reason}: reports the write leaves as stored",
    )
    parser.add_argument(
        "--report-id",
        type=int,
        nargs="+",
        action="extend",
        default=[],
        help="only these reports (report.id), given again to --commit; without it every report",
    )
    parser.add_argument(
        "--commit",
        action="store_true",
        help="lock the planned reports, check the plan is unchanged, write it, link and set column numbers",
    )
    arguments = parser.parse_args()
    apply_fresh_parse(
        arguments.plan, arguments.held, arguments.report_id, arguments.commit
    )
