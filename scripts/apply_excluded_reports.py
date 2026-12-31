import argparse
import hashlib
import json
from dataclasses import asdict
from pathlib import Path
from typing import Optional

from sqlmodel import Session

from crud.amendment import CRUDAmendment
from crud.attached_file_pointer import CRUDAttachedFilePointer
from crud.bill_assent import CRUDBillAssent
from crud.bill_key import CRUDBillKey
from crud.bill_report import CRUDBillReport
from crud.bill_report_speaker import CRUDBillReportSpeaker
from crud.bill_stage_line import CRUDBillStageLine
from crud.budget_line import CRUDBudgetLine
from crud.budget_report import CRUDBudgetReport
from crud.division import CRUDDivision
from crud.division_party_count import CRUDDivisionPartyCount
from crud.division_vote import CRUDDivisionVote
from crud.minutes_division import CRUDMinutesDivision
from crud.motion_result import CRUDMotionResult
from crud.party_affiliation import CRUDPartyAffiliation
from crud.put_forward import CRUDPutForward
from crud.recorded_dissent import CRUDRecordedDissent
from crud.report import CRUDReport
from crud.report_asker import CRUDReportAsker
from crud.report_asker_repeat import CRUDReportAskerRepeat
from crud.report_link import CRUDReportLink
from crud.report_participant import CRUDReportParticipant
from crud.report_picture import CRUDReportPicture
from crud.report_put_to import CRUDReportPutTo
from crud.report_question_state import CRUDReportQuestionState
from crud.speech import CRUDSpeech, SpeechRow
from database.attached_file_pointer import AttachedFilePointer
from database.bill import BillReport
from database.bill_assent import BillAssent
from database.bill_key import BillKey
from database.bill_report_speaker import BillReportSpeaker
from database.bill_stage_line import BillStageLine
from database.budget import BudgetLine, BudgetReport
from database.division import Division
from database.division_party_count import DivisionPartyCount
from database.division_vote import DivisionVote
from database.init import engine
from database.minutes_division import MinutesDivision
from database.put_forward import PutForward
from database.report import Report
from database.report_asker import ReportAsker
from database.report_asker_repeat import ReportAskerRepeat
from database.report_link import ReportLink
from database.report_participant import ReportParticipant
from database.report_picture import ReportPicture
from database.report_put_to import ReportPutTo
from database.report_question_state import ReportQuestionState
from database.speech import Speech
from enums import DivisionVoteListSource, PutForwardRule, RecordedDissentSource
from exceptions import HansardBillKeyError, HansardWriteCheckError
from logs import logger
from populate.written_tables import vacuum_analyze_written_tables
from schemas.excluded_report_id import ExcludedReportId
from schemas.excluded_report_plan import ExcludedReportPlan, ReportRemoval
from services.bill_speaker import get_bill_key
from settings import settings
from utils.data_files import get_excluded_report_ids
from utils.title_key import get_title_key
from utils.write_target import validate_can_write


def _get_kept_report_sha256(
    kept_report: Report, kept_speech_rows: list[SpeechRow]
) -> str:
    return hashlib.sha256(
        json.dumps(
            [
                kept_report.title,
                kept_report.content,
                [asdict(speech_row) for speech_row in kept_speech_rows],
            ]
        ).encode()
    ).hexdigest()


def _get_asker_repeat_ids(
    session: Session, asker_ids: list[int], kept_report_ids: list[int]
) -> set[int]:
    return {
        report_asker_repeat_row.id
        for report_asker_repeat_row in CRUDReportAskerRepeat(
            session
        ).get_rows_by_report_asker_ids(asker_ids)
        + CRUDReportAskerRepeat(session).get_rows_by_kept_report_ids(kept_report_ids)
    }


def _validate_can_remove_cited_report(session: Session, report: Report) -> None:
    if any(
        CRUDRecordedDissent(session).get_by_sprs_report_ids_and_source(
            [report.report_id], recorded_dissent_source
        )
        for recorded_dissent_source in RecordedDissentSource
    ):
        raise HansardWriteCheckError(
            f"{report.report_id}: recorded_dissent rows cite it, and this script does not remove them"
        )
    if CRUDPartyAffiliation(session).get_by_source_report_ids([report.id]):
        raise HansardWriteCheckError(
            f"{report.report_id}: partyaffiliation rows cite it, and this script does not remove them"
        )
    if CRUDAmendment(session).get_count_by_cited_sprs_report_id(
        report.report_id
    ) or CRUDMotionResult(session).get_count_by_cited_sprs_report_id(report.report_id):
        raise HansardWriteCheckError(
            f"{report.report_id}: amendment or motion_result rows cite it, and this script does not remove them. Move its entries in data/hand_read_amendments.json and data/hand_read_motion_results.json and run apply_amendments before the removal"
        )


def _validate_can_remove_bill_and_put_forward_rows(
    report: Report, kept_report: Report
) -> None:
    both_types_and_titles = f"{report.report_type} {report.title!r} against {kept_report.report_type} {kept_report.title!r}"
    if report.report_type != kept_report.report_type:
        raise HansardWriteCheckError(
            f"{report.report_id}: report type differs from {kept_report.report_id}, which may not get the removed rows back ({both_types_and_titles})"
        )
    if get_title_key(report.title) != get_title_key(kept_report.title):
        raise HansardWriteCheckError(
            f"{report.report_id}: title differs from {kept_report.report_id}, which may not get the removed rows back ({both_types_and_titles})"
        )


def _get_remaining_bill_key(
    session: Session, bill_id: int, excluded_sprs_report_ids: frozenset[str]
) -> Optional[str]:
    try:
        return get_bill_key(
            bill_id,
            [
                bill_report_row
                for bill_report_row in CRUDBillReport(
                    session
                ).get_sitting_date_report_type_rows_by_bill_ids([bill_id])
                if bill_report_row.sprs_report_id not in excluded_sprs_report_ids
            ],
        )
    except HansardBillKeyError:
        return None


def _get_validated_removal(
    session: Session,
    report: Report,
    kept_report: Report,
    excluded_sprs_report_ids: frozenset[str],
) -> ReportRemoval:
    if report.sitting_date != kept_report.sitting_date:
        raise HansardWriteCheckError(
            f"{report.report_id}: sitting date differs from {kept_report.report_id}"
        )
    if report.content and report.content != kept_report.content:
        raise HansardWriteCheckError(
            f"{report.report_id}: text differs from {kept_report.report_id}"
        )
    speech_rows = CRUDSpeech(session).get_rows_by_report_ids([report.id])
    kept_speech_rows = CRUDSpeech(session).get_rows_by_report_ids([kept_report.id])
    if speech_rows and [
        (
            speech_row.ordinal,
            speech_row.speaker,
            speech_row.transcript,
            speech_row.speaker_id,
        )
        for speech_row in speech_rows
    ] != [
        (
            speech_row.ordinal,
            speech_row.speaker,
            speech_row.transcript,
            speech_row.speaker_id,
        )
        for speech_row in kept_speech_rows
    ]:
        raise HansardWriteCheckError(
            f"{report.report_id}: speech rows differ from {kept_report.report_id}"
        )
    _validate_can_remove_cited_report(session, report)
    division_ids = [
        division.id
        for division in CRUDDivision(session).get_by_sprs_report_ids([report.report_id])
        if division.id is not None
    ]
    asker_ids = CRUDReportAsker(session).get_ids_by_report_ids([report.id])
    bill_report_rows = CRUDBillReport(
        session
    ).get_sitting_date_report_type_rows_by_report_ids([report.id])
    kept_bill_report_rows = CRUDBillReport(
        session
    ).get_sitting_date_report_type_rows_by_report_ids([kept_report.id])
    bill_key_rows = CRUDBillKey(session).get_rows_by_bill_keys([report.report_id])
    bill_assent_rows = CRUDBillAssent(session).get_rows_by_report_ids([report.id])
    put_forward_rows = CRUDPutForward(session).get_rows_by_sprs_report_ids(
        [report.report_id]
    )
    if bill_report_rows or bill_key_rows or bill_assent_rows or put_forward_rows:
        _validate_can_remove_bill_and_put_forward_rows(report, kept_report)
    if any(
        put_forward_row.rule == PutForwardRule.HAND_KEPT
        for put_forward_row in put_forward_rows
    ):
        raise HansardWriteCheckError(
            f"{report.report_id}: a hand-kept put forward cites it. Move its entry in data/hand_kept_put_forward.json to {kept_report.report_id} and run apply_put_forward before the removal"
        )
    bill_id_to_remaining_key = {
        bill_key_row.bill_id: _get_remaining_bill_key(
            session, bill_key_row.bill_id, excluded_sprs_report_ids
        )
        for bill_key_row in bill_key_rows
    }
    return ReportRemoval(
        report_id=report.report_id,
        id=report.id,
        kept_report_id=kept_report.report_id,
        kept_id=kept_report.id,
        kept_report_sha256=_get_kept_report_sha256(kept_report, kept_speech_rows),
        speech_count=len(speech_rows),
        asker_count=len(asker_ids),
        asker_repeat_ids=sorted(
            _get_asker_repeat_ids(
                session, asker_ids=asker_ids, kept_report_ids=[report.id]
            )
        ),
        participant_count=len(
            CRUDReportParticipant(session).get_rows_by_report_ids([report.id])
        ),
        picture_count=len(
            CRUDReportPicture(session).get_rows_by_report_ids([report.id])
        ),
        question_state_count=len(
            CRUDReportQuestionState(session).get_rows_by_report_ids([report.id])
        ),
        put_to_count=len(
            CRUDReportPutTo(session).get_rows_by_sprs_report_ids([report.report_id])
        ),
        link_ids=sorted(
            {
                report_link_row.id
                for report_link_row in CRUDReportLink(
                    session
                ).get_rows_by_source_report_ids([report.report_id])
                + CRUDReportLink(session).get_rows_by_target_report_ids(
                    [report.report_id]
                )
            }
        ),
        bill_report_count=len(bill_report_rows),
        removed_only_bill_ids=sorted(
            {bill_report_row.bill_id for bill_report_row in bill_report_rows}
            - {bill_report_row.bill_id for bill_report_row in kept_bill_report_rows}
        ),
        bill_id_to_moved_key={
            bill_id: bill_key
            for bill_id, bill_key in bill_id_to_remaining_key.items()
            if bill_key is not None
        },
        deleted_key_bill_ids=[
            bill_id
            for bill_id, bill_key in bill_id_to_remaining_key.items()
            if bill_key is None
        ],
        bill_assent_count=len(bill_assent_rows),
        put_forward_count=len(put_forward_rows),
        bill_report_speaker_count=len(
            CRUDBillReportSpeaker(session).get_rows_by_sprs_report_ids(
                [report.report_id]
            )
        ),
        bill_stage_line_count=len(
            CRUDBillStageLine(session).get_rows_by_sprs_report_ids([report.report_id])
        ),
        budget_report_count=len(
            CRUDBudgetReport(session).get_rows_by_sprs_report_ids([report.report_id])
        ),
        budget_line_count=len(
            CRUDBudgetLine(session).get_rows_by_sprs_report_ids([report.report_id])
        ),
        pointer_count=len(
            CRUDAttachedFilePointer(session).get_rows_by_sprs_report_ids(
                [report.report_id]
            )
        ),
        division_count=len(division_ids),
        party_count_count=len(
            CRUDDivisionPartyCount(session).get_rows_by_division_ids(division_ids)
        ),
        minutes_division_count=len(
            CRUDMinutesDivision(session).get_rows_by_division_ids(division_ids)
        ),
        division_vote_count=sum(
            len(
                CRUDDivisionVote(session).get_rows_by_division_ids_and_list_source(
                    division_ids, list_source
                )
            )
            for list_source in DivisionVoteListSource
        ),
        sitting_date=report.sitting_date.date().isoformat(),
    )


def _get_both_report_ids(excluded_report_ids: list[ExcludedReportId]) -> list[str]:
    return [
        excluded_report_id.report_id for excluded_report_id in excluded_report_ids
    ] + [
        excluded_report_id.kept_report_id for excluded_report_id in excluded_report_ids
    ]


def _get_removals(
    session: Session, excluded_report_ids: list[ExcludedReportId]
) -> list[ReportRemoval]:
    report_ids = _get_both_report_ids(excluded_report_ids)
    report_id_to_report = {
        report.report_id: report
        for report in CRUDReport(session).get_by_report_ids(report_ids)
    }
    excluded_sprs_report_ids = frozenset(
        excluded_report_id.report_id for excluded_report_id in excluded_report_ids
    )
    removals = []
    for excluded_report_id in excluded_report_ids:
        try:
            kept_report = report_id_to_report[excluded_report_id.kept_report_id]
        except KeyError as error:
            raise HansardWriteCheckError(
                f"{excluded_report_id.report_id}: the kept report {excluded_report_id.kept_report_id} is not stored"
            ) from error
        report = report_id_to_report.get(excluded_report_id.report_id)
        if report is None:
            logger.info(
                f"{excluded_report_id.report_id}: not stored, nothing to remove"
            )
            continue
        removals.append(
            _get_validated_removal(
                session, report, kept_report, excluded_sprs_report_ids
            )
        )
    return removals


def _remove_reports(session: Session, removals: list[ReportRemoval]) -> None:
    report_ids = [removal.id for removal in removals]
    sprs_report_ids = [removal.report_id for removal in removals]
    planned_link_ids = {link_id for removal in removals for link_id in removal.link_ids}
    deleted_link_count = CRUDReportLink(session).delete_by_source_report_ids(
        sprs_report_ids
    ) + CRUDReportLink(session).delete_by_target_report_ids(sprs_report_ids)
    division_ids = [
        division.id
        for division in CRUDDivision(session).get_by_sprs_report_ids(sprs_report_ids)
        if division.id is not None
    ]
    deleted_party_count = CRUDDivisionPartyCount(session).delete_by_division_ids(
        division_ids
    )
    deleted_vote_count = CRUDDivisionVote(session).delete_by_division_ids(division_ids)
    deleted_minutes_division_count = CRUDMinutesDivision(
        session
    ).delete_by_division_ids(division_ids)
    deleted_division_count = CRUDDivision(session).delete_by_ids(division_ids)
    asker_ids = CRUDReportAsker(session).get_ids_by_report_ids(report_ids)
    planned_asker_repeat_ids = {
        asker_repeat_id
        for removal in removals
        for asker_repeat_id in removal.asker_repeat_ids
    }
    deleted_asker_repeat_count = CRUDReportAskerRepeat(
        session
    ).delete_by_report_asker_ids(asker_ids) + CRUDReportAskerRepeat(
        session
    ).delete_by_kept_report_ids(report_ids)
    deleted_asker_count = CRUDReportAsker(session).delete_by_report_ids(report_ids)
    deleted_participant_count = CRUDReportParticipant(session).delete_by_report_ids(
        report_ids
    )
    deleted_picture_count = CRUDReportPicture(session).delete_by_report_ids(report_ids)
    deleted_question_state_count = CRUDReportQuestionState(
        session
    ).delete_by_report_ids(report_ids)
    deleted_put_to_count = CRUDReportPutTo(session).delete_by_sprs_report_ids(
        sprs_report_ids
    )
    moved_key_count = sum(
        CRUDBillKey(session).set_bill_key(bill_id, bill_key)
        for removal in removals
        for bill_id, bill_key in removal.bill_id_to_moved_key.items()
    )
    deleted_key_count = CRUDBillKey(session).delete_by_bill_keys(sprs_report_ids)
    deleted_bill_assent_count = CRUDBillAssent(session).delete_by_report_ids(report_ids)
    deleted_bill_report_count = CRUDBillReport(session).delete_by_report_ids(report_ids)
    deleted_put_forward_count = CRUDPutForward(session).delete_by_sprs_report_ids(
        sprs_report_ids
    )
    deleted_bill_report_speaker_count = CRUDBillReportSpeaker(
        session
    ).delete_by_sprs_report_ids(sprs_report_ids)
    deleted_bill_stage_line_count = CRUDBillStageLine(
        session
    ).delete_by_sprs_report_ids(sprs_report_ids)
    deleted_budget_report_count = CRUDBudgetReport(session).delete_by_sprs_report_ids(
        sprs_report_ids
    )
    deleted_budget_line_count = CRUDBudgetLine(session).delete_by_sprs_report_ids(
        sprs_report_ids
    )
    deleted_pointer_count = CRUDAttachedFilePointer(session).delete_by_sprs_report_ids(
        sprs_report_ids
    )
    deleted_speech_count = CRUDSpeech(session).delete_by_report_ids(report_ids)
    deleted_report_count = CRUDReport(session).delete_by_ids(report_ids)
    if deleted_link_count != len(planned_link_ids):
        raise HansardWriteCheckError(
            f"Deleted {deleted_link_count} report link rows, planned {len(planned_link_ids)}"
        )
    if deleted_party_count != sum(removal.party_count_count for removal in removals):
        raise HansardWriteCheckError(
            f"Deleted {deleted_party_count} party count rows, planned {sum(removal.party_count_count for removal in removals)}"
        )
    if deleted_vote_count != sum(removal.division_vote_count for removal in removals):
        raise HansardWriteCheckError(
            f"Deleted {deleted_vote_count} division vote rows, planned {sum(removal.division_vote_count for removal in removals)}"
        )
    if deleted_minutes_division_count != sum(
        removal.minutes_division_count for removal in removals
    ):
        raise HansardWriteCheckError(
            f"Deleted {deleted_minutes_division_count} minutes division rows, planned {sum(removal.minutes_division_count for removal in removals)}"
        )
    if deleted_division_count != sum(removal.division_count for removal in removals):
        raise HansardWriteCheckError(
            f"Deleted {deleted_division_count} division rows, planned {sum(removal.division_count for removal in removals)}"
        )
    if deleted_asker_count != sum(removal.asker_count for removal in removals):
        raise HansardWriteCheckError(
            f"Deleted {deleted_asker_count} asker rows, planned {sum(removal.asker_count for removal in removals)}"
        )
    if deleted_asker_repeat_count != len(planned_asker_repeat_ids):
        raise HansardWriteCheckError(
            f"Deleted {deleted_asker_repeat_count} asker repeat rows, planned {len(planned_asker_repeat_ids)}"
        )
    if deleted_participant_count != sum(
        removal.participant_count for removal in removals
    ):
        raise HansardWriteCheckError(
            f"Deleted {deleted_participant_count} participant rows, planned {sum(removal.participant_count for removal in removals)}"
        )
    if deleted_picture_count != sum(removal.picture_count for removal in removals):
        raise HansardWriteCheckError(
            f"Deleted {deleted_picture_count} picture rows, planned {sum(removal.picture_count for removal in removals)}"
        )
    if deleted_question_state_count != sum(
        removal.question_state_count for removal in removals
    ):
        raise HansardWriteCheckError(
            f"Deleted {deleted_question_state_count} question state rows, planned {sum(removal.question_state_count for removal in removals)}"
        )
    if deleted_put_to_count != sum(removal.put_to_count for removal in removals):
        raise HansardWriteCheckError(
            f"Deleted {deleted_put_to_count} put-to rows, planned {sum(removal.put_to_count for removal in removals)}"
        )
    if moved_key_count != sum(
        len(removal.bill_id_to_moved_key) for removal in removals
    ):
        raise HansardWriteCheckError(
            f"Moved {moved_key_count} bill keys, planned {sum(len(removal.bill_id_to_moved_key) for removal in removals)}"
        )
    if deleted_key_count != sum(
        len(removal.deleted_key_bill_ids) for removal in removals
    ):
        raise HansardWriteCheckError(
            f"Deleted {deleted_key_count} bill key rows, planned {sum(len(removal.deleted_key_bill_ids) for removal in removals)}"
        )
    if deleted_bill_assent_count != sum(
        removal.bill_assent_count for removal in removals
    ):
        raise HansardWriteCheckError(
            f"Deleted {deleted_bill_assent_count} bill assent rows, planned {sum(removal.bill_assent_count for removal in removals)}"
        )
    if deleted_bill_report_count != sum(
        removal.bill_report_count for removal in removals
    ):
        raise HansardWriteCheckError(
            f"Deleted {deleted_bill_report_count} bill report rows, planned {sum(removal.bill_report_count for removal in removals)}"
        )
    if deleted_put_forward_count != sum(
        removal.put_forward_count for removal in removals
    ):
        raise HansardWriteCheckError(
            f"Deleted {deleted_put_forward_count} put forward rows, planned {sum(removal.put_forward_count for removal in removals)}"
        )
    if deleted_bill_report_speaker_count != sum(
        removal.bill_report_speaker_count for removal in removals
    ):
        raise HansardWriteCheckError(
            f"Deleted {deleted_bill_report_speaker_count} bill report speaker rows, planned {sum(removal.bill_report_speaker_count for removal in removals)}"
        )
    if deleted_bill_stage_line_count != sum(
        removal.bill_stage_line_count for removal in removals
    ):
        raise HansardWriteCheckError(
            f"Deleted {deleted_bill_stage_line_count} bill stage line rows, planned {sum(removal.bill_stage_line_count for removal in removals)}"
        )
    if deleted_budget_report_count != sum(
        removal.budget_report_count for removal in removals
    ):
        raise HansardWriteCheckError(
            f"Deleted {deleted_budget_report_count} budget report rows, planned {sum(removal.budget_report_count for removal in removals)}"
        )
    if deleted_budget_line_count != sum(
        removal.budget_line_count for removal in removals
    ):
        raise HansardWriteCheckError(
            f"Deleted {deleted_budget_line_count} budget line rows, planned {sum(removal.budget_line_count for removal in removals)}"
        )
    if deleted_pointer_count != sum(removal.pointer_count for removal in removals):
        raise HansardWriteCheckError(
            f"Deleted {deleted_pointer_count} pointer rows, planned {sum(removal.pointer_count for removal in removals)}"
        )
    if deleted_speech_count != sum(removal.speech_count for removal in removals):
        raise HansardWriteCheckError(
            f"Deleted {deleted_speech_count} speech rows, planned {sum(removal.speech_count for removal in removals)}"
        )
    if deleted_report_count != len(removals):
        raise HansardWriteCheckError(
            f"Deleted {deleted_report_count} reports, planned {len(removals)}"
        )
    kept_ids = {removal.kept_id for removal in removals}
    if len(CRUDReport(session).get_by_ids(list(kept_ids))) != len(kept_ids):
        raise HansardWriteCheckError("A kept report is missing after the delete")


def apply_excluded_reports(plan_path: Path, is_commit: bool) -> None:
    if is_commit:
        validate_can_write(settings.database_url)
    excluded_report_ids = get_excluded_report_ids()
    with Session(engine) as session:
        if is_commit:
            # NOTE: locked before the plan is read, so an edit under way lands first and changes the plan
            CRUDReport(session).get_by_report_ids_for_update(
                _get_both_report_ids(excluded_report_ids)
            )
        plan = ExcludedReportPlan(removals=_get_removals(session, excluded_report_ids))
        if is_commit:
            reviewed_plan = ExcludedReportPlan.model_validate_json(
                plan_path.read_text()
            )
            if plan != reviewed_plan:
                raise HansardWriteCheckError("The plan differs from the reviewed plan")
        removals = plan.removals
        for removal in removals:
            logger.info(
                f"Remove report {removal.id} ({removal.report_id}), {removal.speech_count} speech rows, {removal.asker_count} asker rows, {len(removal.asker_repeat_ids)} asker repeat rows, {removal.participant_count} participant rows, {removal.picture_count} picture rows, {removal.question_state_count} question state rows, {removal.put_to_count} put-to rows, {len(removal.link_ids)} link rows, {removal.bill_report_count} bill report rows, {len(removal.bill_id_to_moved_key)} bill keys moved, {len(removal.deleted_key_bill_ids)} bill keys deleted, {removal.bill_assent_count} bill assent rows, {removal.put_forward_count} put forward rows, {removal.bill_report_speaker_count} bill report speaker rows, {removal.bill_stage_line_count} bill stage line rows, {removal.budget_report_count} budget report rows, {removal.budget_line_count} budget line rows, {removal.pointer_count} pointer rows, {removal.division_count} division rows, {removal.party_count_count} party count rows, {removal.minutes_division_count} minutes division rows, {removal.division_vote_count} division vote rows; keep {removal.kept_id}"
            )
            if removal.asker_repeat_ids:
                logger.info(
                    "Rerun apply_report_asker_repeats, so the repeat marks are drawn again without this report"
                )
            for bill_id, bill_key in removal.bill_id_to_moved_key.items():
                logger.info(f"Move the key of bill id {bill_id} to {bill_key}")
            if removal.deleted_key_bill_ids:
                logger.info(
                    f"Delete the key of bill ids {removal.deleted_key_bill_ids}, because no reading report is left. The site hides them until apply_act_links and the passes after it commit"
                )
            if removal.removed_only_bill_ids:
                logger.info(
                    f"Rerun apply_act_links, then apply_bill_fixes, apply_bill_speakers, apply_put_forward, apply_budget_reports, apply_bill_assents, apply_hand_kept_lapsed_bills and refresh_select_committee_reports, because the kept report holds no row for bill ids {removal.removed_only_bill_ids}. The site hides a bill apply_act_links inserts until apply_bill_speakers commits"
                )
            if removal.bill_assent_count > 0:
                logger.info(
                    "Rerun apply_bill_assents, so the assent is read again without this report"
                )
            if removal.put_forward_count > 0:
                logger.info(
                    "Rerun apply_put_forward without --report-id, so the credits are drawn again without this report"
                )
            if removal.minutes_division_count > 0:
                logger.info(
                    f"Rerun apply_minutes_divisions for the minutes of {removal.sitting_date}, then apply_division_party_counts"
                )
        logger.info(
            f"Plan: {len(removals)} reports, {sum(removal.speech_count for removal in removals)} speech rows, {sum(removal.asker_count for removal in removals)} asker rows, {len({asker_repeat_id for removal in removals for asker_repeat_id in removal.asker_repeat_ids})} asker repeat rows, {sum(removal.participant_count for removal in removals)} participant rows, {sum(removal.picture_count for removal in removals)} picture rows, {sum(removal.question_state_count for removal in removals)} question state rows, {sum(removal.put_to_count for removal in removals)} put-to rows, {len({link_id for removal in removals for link_id in removal.link_ids})} link rows, {sum(removal.bill_report_count for removal in removals)} bill report rows, {sum(len(removal.bill_id_to_moved_key) for removal in removals)} bill keys moved, {sum(len(removal.deleted_key_bill_ids) for removal in removals)} bill keys deleted, {sum(removal.bill_assent_count for removal in removals)} bill assent rows, {sum(removal.put_forward_count for removal in removals)} put forward rows, {sum(removal.bill_report_speaker_count for removal in removals)} bill report speaker rows, {sum(removal.bill_stage_line_count for removal in removals)} bill stage line rows, {sum(removal.budget_report_count for removal in removals)} budget report rows, {sum(removal.budget_line_count for removal in removals)} budget line rows, {sum(removal.pointer_count for removal in removals)} pointer rows, {sum(removal.division_count for removal in removals)} division rows, {sum(removal.party_count_count for removal in removals)} party count rows, {sum(removal.minutes_division_count for removal in removals)} minutes division rows, {sum(removal.division_vote_count for removal in removals)} division vote rows"
        )
        if not is_commit:
            plan_path.write_text(plan.model_dump_json(indent=1))
            logger.info("Dry run: nothing written")
            return

        _remove_reports(session, removals)
        session.commit()
        logger.info(f"Committed: {len(removals)} reports removed")
        vacuum_analyze_written_tables(
            session,
            [
                Speech.__tablename__,
                ReportAskerRepeat.__tablename__,
                ReportAsker.__tablename__,
                ReportParticipant.__tablename__,
                ReportPicture.__tablename__,
                ReportQuestionState.__tablename__,
                ReportPutTo.__tablename__,
                ReportLink.__tablename__,
                BillKey.__tablename__,
                BillAssent.__tablename__,
                BillReport.__tablename__,
                PutForward.__tablename__,
                BillReportSpeaker.__tablename__,
                BillStageLine.__tablename__,
                BudgetReport.__tablename__,
                BudgetLine.__tablename__,
                AttachedFilePointer.__tablename__,
                Division.__tablename__,
                MinutesDivision.__tablename__,
                DivisionVote.__tablename__,
                DivisionPartyCount.__tablename__,
                Report.__tablename__,
            ],
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Delete the stored reports listed in data/excluded_report_ids.json and their speech, asker, asker repeat, participant, picture, question state, report link, bill report, bill assent, put forward, bill report speaker, bill stage line, budget and attached file pointer rows. A bill key on a removed report moves to the bill's next reading report, and is deleted when there is none"
    )
    parser.add_argument(
        "--plan-file",
        type=Path,
        required=True,
        help="the plan file: written by a dry run, read by --commit",
    )
    parser.add_argument(
        "--commit",
        action="store_true",
        help="check the plan is unchanged, then delete the rows it lists",
    )
    arguments = parser.parse_args()
    apply_excluded_reports(arguments.plan_file, arguments.commit)
