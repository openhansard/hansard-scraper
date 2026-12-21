import argparse
from collections import defaultdict
from pathlib import Path
from typing import Optional

from sqlmodel import Session

import database.speaker  # noqa: F401 registers Speaker so the speech.speaker_id foreign key resolves
from crud.hansard_website_response import CRUDHansardWebsiteResponse
from crud.report import CRUDReport
from crud.report_recheck import CRUDReportRecheck
from crud.speech import CRUDSpeech, SpeechParseRow
from database.attached_file import AttachedFile
from database.attached_file_pointer import AttachedFilePointer
from database.hansard_website_response import HansardWebsiteResponse
from database.init import engine
from database.report import Report
from database.report_recheck import ReportRecheck
from database.speech import Speech
from enums import ReportRecheckOutcome, ReportRevisionHoldReason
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
from schemas.fresh_parse_plan import FreshParsePlan, HeldReports
from schemas.listed_turn import ListedTurn
from schemas.report_revision_plan import (
    HeldRevision,
    ReportRevision,
    ReportRevisionPlan,
)
from schemas.unlabelled_speech import UnlabelledSpeechRange
from services.refresh import get_content_hash
from services.report_picture import get_inline_pictures
from services.speech import get_parsed_speeches
from settings import settings
from utils.data_files import (
    get_excluded_report_ids,
    get_report_id_to_listed_turns,
    get_unlabelled_speech_ranges,
)
from utils.markdown_parser import get_cleaned_report_markdown
from utils.text import TextChange
from utils.write_target import validate_can_write

_MINIMUM_MARKDOWN_SHARE = 0.5


def _is_stored_rows_parse(
    report: Report,
    stored_markdown: str,
    speech_parse_rows: list[SpeechParseRow],
    unlabelled_range: Optional[UnlabelledSpeechRange],
    listed_turns: list[ListedTurn],
) -> bool:
    parsed_speeches = get_parsed_speeches(
        report, stored_markdown, unlabelled_range, listed_turns
    )
    if parsed_speeches is None:
        return False
    stored_plan = build_report_fresh_parse_plan(
        report, stored_markdown, speech_parse_rows, parsed_speeches
    )
    return is_report_plan_empty(stored_plan) and not is_kind_changed(
        speech_parse_rows, parsed_speeches
    )


def _is_pictures_changed(stored_content: str, revised_content: str) -> bool:
    return [
        (inline_picture.media_type, inline_picture.picture_bytes)
        for inline_picture in get_inline_pictures(stored_content)
    ] != [
        (inline_picture.media_type, inline_picture.picture_bytes)
        for inline_picture in get_inline_pictures(revised_content)
    ]


def _get_target_content(
    latest_report_recheck: ReportRecheck,
    hansard_website_responses: list[HansardWebsiteResponse],
) -> Optional[str]:
    if latest_report_recheck.outcome == ReportRecheckOutcome.CHANGED:
        return latest_report_recheck.fetched_content
    if (
        latest_report_recheck.outcome == ReportRecheckOutcome.SAME
        and len(hansard_website_responses) == 1
    ):
        return hansard_website_responses[0].content
    return None


def _get_hold_reason(
    report: Report,
    latest_report_recheck: ReportRecheck,
    hansard_website_responses: list[HansardWebsiteResponse],
    changed_content_hashes: frozenset[str],
    excluded_report_ids: frozenset[str],
    held_report_ids: frozenset[int],
) -> Optional[ReportRevisionHoldReason]:
    if report.id in held_report_ids:
        return ReportRevisionHoldReason.LISTED
    if latest_report_recheck.outcome == ReportRecheckOutcome.NO_TEXT:
        return ReportRevisionHoldReason.LATEST_CHECK_NO_TEXT
    if report.report_id in excluded_report_ids:
        return ReportRevisionHoldReason.EXCLUDED
    if len(hansard_website_responses) != 1:
        return ReportRevisionHoldReason.NOT_ONE_RAW_ROW
    # NOTE: a report this write revised holds the text of one of its CHANGED checks, so a later version or a return to the first text can follow it
    if (
        report.content != hansard_website_responses[0].content
        and get_content_hash(report.content or "") not in changed_content_hashes
    ):
        return ReportRevisionHoldReason.STORED_TEXT_NOT_A_FETCHED_VERSION
    return None


def _get_revision_or_hold_reason(
    report: Report,
    latest_report_recheck: ReportRecheck,
    revised_content: str,
    speech_parse_rows: list[SpeechParseRow],
    unlabelled_range: Optional[UnlabelledSpeechRange],
    listed_turns: list[ListedTurn],
) -> ReportRevision | ReportRevisionHoldReason:
    stored_content = report.content or ""
    stored_markdown = get_cleaned_report_markdown(stored_content, report.report_version)
    if stored_markdown != report.markdown_content or not _is_stored_rows_parse(
        report, stored_markdown, speech_parse_rows, unlabelled_range, listed_turns
    ):
        return ReportRevisionHoldReason.STORED_ROWS_DIFFER_FROM_PARSE
    revised_markdown = get_cleaned_report_markdown(
        revised_content, report.report_version
    )
    parsed_speeches = get_parsed_speeches(
        report, revised_markdown, unlabelled_range, listed_turns
    )
    if parsed_speeches is None:
        return ReportRevisionHoldReason.REVISION_DOES_NOT_PARSE
    if _is_pictures_changed(stored_content, revised_content):
        return ReportRevisionHoldReason.PICTURES_DIFFER
    if len(revised_markdown) < _MINIMUM_MARKDOWN_SHARE * len(stored_markdown):
        return ReportRevisionHoldReason.REVISION_TOO_SHORT
    return ReportRevision(
        report_id=report.id,
        sprs_report_id=report.report_id,
        report_recheck_id=latest_report_recheck.id,
        stored_content_hash=get_content_hash(stored_content),
        revised_content_hash=get_content_hash(revised_content),
        is_return_to_first_fetch=latest_report_recheck.outcome
        == ReportRecheckOutcome.SAME,
        fresh_parse_plan=build_report_fresh_parse_plan(
            report, revised_markdown, speech_parse_rows, parsed_speeches
        ),
    )


def _get_plan(session: Session, held_report_ids: frozenset[int]) -> ReportRevisionPlan:
    sprs_report_ids = CRUDReportRecheck(session).get_report_ids_by_outcome(
        ReportRecheckOutcome.CHANGED
    )
    reports = sorted(
        CRUDReport(session).get_by_report_ids(sprs_report_ids),
        key=lambda report: report.report_id,
    )
    report_id_to_speech_parse_rows = defaultdict(list)
    for speech_parse_row in CRUDSpeech(session).get_parse_rows_by_report_ids(
        [report.id for report in reports]
    ):
        report_id_to_speech_parse_rows[speech_parse_row.report_id].append(
            speech_parse_row
        )
    sprs_report_id_to_hansard_website_responses = defaultdict(list)
    for hansard_website_response in CRUDHansardWebsiteResponse(
        session
    ).get_by_report_ids(set(sprs_report_ids)):
        sprs_report_id_to_hansard_website_responses[
            hansard_website_response.report_id
        ].append(hansard_website_response)
    excluded_report_ids = frozenset(
        excluded_report_id.report_id for excluded_report_id in get_excluded_report_ids()
    )
    report_id_to_unlabelled_range = {
        speech_range.report_id: speech_range
        for speech_range in get_unlabelled_speech_ranges()
    }
    report_id_to_listed_turns = get_report_id_to_listed_turns()
    revisions = []
    held_revisions = []
    applied_sprs_report_ids = []
    for report in reports:
        latest_report_recheck = CRUDReportRecheck(session).get_latest_by_report_id(
            report.report_id
        )
        if latest_report_recheck is None:
            raise HansardWriteCheckError(f"Report {report.report_id} has no check")
        hansard_website_responses = sprs_report_id_to_hansard_website_responses[
            report.report_id
        ]
        target_content = _get_target_content(
            latest_report_recheck, hansard_website_responses
        )
        if target_content is not None and report.content == target_content:
            applied_sprs_report_ids.append(report.report_id)
            continue
        hold_reason = _get_hold_reason(
            report,
            latest_report_recheck,
            hansard_website_responses,
            frozenset(
                CRUDReportRecheck(
                    session
                ).get_fetched_content_hashes_by_report_id_and_outcome(
                    report.report_id, ReportRecheckOutcome.CHANGED
                )
            ),
            excluded_report_ids,
            held_report_ids,
        )
        revision_or_hold_reason = (
            _get_revision_or_hold_reason(
                report,
                latest_report_recheck,
                target_content,
                report_id_to_speech_parse_rows[report.id],
                report_id_to_unlabelled_range.get(report.report_id),
                report_id_to_listed_turns.get(report.report_id, []),
            )
            if hold_reason is None and target_content is not None
            else hold_reason
        )
        if revision_or_hold_reason is None:
            raise HansardWriteCheckError(
                f"Report {report.report_id} has no text to write and no hold reason"
            )
        if isinstance(revision_or_hold_reason, ReportRevision):
            revisions.append(revision_or_hold_reason)
            continue
        held_revisions.append(
            HeldRevision(
                report_id=report.id,
                sprs_report_id=report.report_id,
                reason=revision_or_hold_reason,
            )
        )
    return ReportRevisionPlan(
        revisions=tuple(revisions),
        held_revisions=tuple(held_revisions),
        applied_sprs_report_ids=tuple(applied_sprs_report_ids),
    )


def _log_plan(plan: ReportRevisionPlan) -> None:
    for revision in plan.revisions:
        fresh_parse_plan = revision.fresh_parse_plan
        logger.info(
            f"Report {revision.report_id} ({revision.sprs_report_id}), check {revision.report_recheck_id}"
            f"{', back to the first fetch' if revision.is_return_to_first_fetch else ''}:"
            f" {fresh_parse_plan.stored_row_count:,} rows become {fresh_parse_plan.parsed_row_count:,}."
            f" {sum(update.is_transcript_changed for update in fresh_parse_plan.updates):,} change text,"
            f" {sum(update.is_speaker_changed for update in fresh_parse_plan.updates):,} change speaker,"
            f" {sum(update.is_ordinal_changed for update in fresh_parse_plan.updates):,} change ordinal,"
            f" {len(fresh_parse_plan.inserts):,} inserts, {len(fresh_parse_plan.deletes):,} deletes"
        )
    for held_revision in plan.held_revisions:
        logger.info(
            f"Held: report {held_revision.report_id} ({held_revision.sprs_report_id}), {held_revision.reason}"
        )
    logger.info(
        f"Plan: {len(plan.revisions):,} reports to revise, {len(plan.held_revisions):,} held,"
        f" {len(plan.applied_sprs_report_ids):,} already hold the text of their latest check"
    )


def _get_revised_content(session: Session, revision: ReportRevision) -> Optional[str]:
    if revision.is_return_to_first_fetch:
        hansard_website_responses = CRUDHansardWebsiteResponse(
            session
        ).get_by_report_ids({revision.sprs_report_id})
        return (
            hansard_website_responses[0].content
            if len(hansard_website_responses) == 1
            else None
        )
    report_recheck = CRUDReportRecheck(session).get_by_id(revision.report_recheck_id)
    return None if report_recheck is None else report_recheck.fetched_content


def _write_revisions(session: Session, plan: ReportRevisionPlan) -> None:
    report_id_to_report = {
        report.id: report
        for report in CRUDReport(session).get_by_ids(
            [revision.report_id for revision in plan.revisions]
        )
    }
    content_changes = []
    for revision in plan.revisions:
        revised_content = _get_revised_content(session, revision)
        if (
            revised_content is None
            or get_content_hash(revised_content) != revision.revised_content_hash
        ):
            raise HansardWriteCheckError(
                f"Check {revision.report_recheck_id} no longer leads to the planned text"
            )
        content_changes.append(
            TextChange(
                revision.report_id,
                report_id_to_report[revision.report_id].content or "",
                revised_content,
            )
        )
    content_count = CRUDReport(session).set_contents_bulk_by_content(content_changes)
    if content_count != len(content_changes):
        raise HansardWriteCheckError(
            f"Updated {content_count:,} report texts, planned {len(content_changes):,}"
        )
    write_report_plans(
        session,
        FreshParsePlan(
            report_plans=tuple(
                revision.fresh_parse_plan for revision in plan.revisions
            ),
            held_report_ids=(),
            kind_only_report_ids=(),
            unparsed_report_ids_with_rows=(),
        ),
    )


def _validate_can_commit_revisions(
    session: Session, plan: ReportRevisionPlan, held_report_ids: frozenset[int]
) -> None:
    session.expire_all()
    written_plan = _get_plan(session, held_report_ids)
    unwritten_sprs_report_ids = {
        revision.sprs_report_id for revision in plan.revisions
    } - set(written_plan.applied_sprs_report_ids)
    if unwritten_sprs_report_ids:
        raise HansardWriteCheckError(
            f"{len(unwritten_sprs_report_ids):,} written reports do not hold the text of their latest check after the write"
        )
    report_id_to_report = {
        report.id: report
        for report in CRUDReport(session).get_by_ids(
            [revision.report_id for revision in plan.revisions]
        )
    }
    report_id_to_speech_parse_rows = defaultdict(list)
    for speech_parse_row in CRUDSpeech(session).get_parse_rows_by_report_ids(
        list(report_id_to_report)
    ):
        report_id_to_speech_parse_rows[speech_parse_row.report_id].append(
            speech_parse_row
        )
    report_id_to_unlabelled_range = {
        speech_range.report_id: speech_range
        for speech_range in get_unlabelled_speech_ranges()
    }
    report_id_to_listed_turns = get_report_id_to_listed_turns()
    for report in report_id_to_report.values():
        if not _is_stored_rows_parse(
            report,
            report.markdown_content or "",
            report_id_to_speech_parse_rows[report.id],
            report_id_to_unlabelled_range.get(report.report_id),
            report_id_to_listed_turns.get(report.report_id, []),
        ):
            raise HansardWriteCheckError(
                f"Report {report.id} still differs from the parse of its revised text after the write"
            )


def apply_report_revisions(plan_path: Path, held_path: Path, is_commit: bool) -> None:
    held_report_ids = frozenset(
        held_report.report_id
        for held_report in HeldReports.model_validate_json(held_path.read_text()).root
    )
    if not is_commit:
        with Session(engine) as session:
            plan = _get_plan(session, held_report_ids)
        plan_path.write_text(plan.model_dump_json(indent=1))
        _log_plan(plan)
        logger.info("Dry run: nothing written")
        return

    validate_can_write(settings.database_url)
    reviewed_plan = ReportRevisionPlan.model_validate_json(plan_path.read_text())
    report_ids = [revision.report_id for revision in reviewed_plan.revisions]
    with Session(engine) as session:
        CRUDReport(session).get_by_ids_for_update(report_ids)
        plan = _get_plan(session, held_report_ids)
        if plan != reviewed_plan:
            raise HansardWriteCheckError("The plan differs from the reviewed plan")
        _log_plan(plan)
        _write_revisions(session, plan)
        _validate_can_commit_revisions(session, plan, held_report_ids)
        link_speakers_by_report_ids_and_sitting_ids(session, report_ids, [])
        column_number_plan = get_column_number_plan(session, report_ids)
        write_column_number_plan(session, column_number_plan)
        attached_file_plan = get_attached_file_plan(session, report_ids, [])
        write_attached_file_plan(session, attached_file_plan, is_every_sitting=False)
        session.commit()
        logger.info(
            f"Committed: {len(report_ids):,} reports take the text of their latest check. Column pass over them:"
            f" {len(column_number_plan.report_column_ranges):,} report column ranges,"
            f" {len(column_number_plan.speech_id_to_column_start):,} speech start columns and"
            f" {len(column_number_plan.speech_column_notes):,} speech column notes rewritten."
            f" Attached file pointers: {len(attached_file_plan.attached_file_pointers):,} planned"
        )
        vacuum_analyze_written_tables(
            session,
            [
                str(Speech.__tablename__),
                str(Report.__tablename__),
                str(AttachedFile.__tablename__),
                str(AttachedFilePointer.__tablename__),
            ],
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Give each report with a CHANGED recheck the text of its latest check and rebuild its speech rows, checked against a reviewed plan"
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
        "--commit",
        action="store_true",
        help="lock the planned reports, check the plan is unchanged, write it, link and set column numbers",
    )
    arguments = parser.parse_args()
    apply_report_revisions(arguments.plan, arguments.held, arguments.commit)
