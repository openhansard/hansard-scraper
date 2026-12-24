import argparse
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Optional

from sqlmodel import Session

from crud.attached_file_pointer import CRUDAttachedFilePointer
from crud.bill_report_speaker import CRUDBillReportSpeaker
from crud.bill_stage_line import CRUDBillStageLine
from crud.budget_line import CRUDBudgetLine
from crud.budget_report import CRUDBudgetReport
from crud.division import CRUDDivision
from crud.division_party_count import CRUDDivisionPartyCount
from crud.division_vote import CRUDDivisionVote
from crud.minutes_division import CRUDMinutesDivision
from crud.report import CRUDReport
from crud.report_asker import CRUDReportAsker
from crud.report_asker_repeat import CRUDReportAskerRepeat
from crud.report_link import CRUDReportLink
from crud.report_participant import CRUDReportParticipant
from crud.report_picture import CRUDReportPicture
from crud.report_put_to import CRUDReportPutTo
from crud.report_question_state import CRUDReportQuestionState
from crud.speech import CRUDSpeech
from database.attached_file_pointer import AttachedFilePointer
from database.bill_report_speaker import BillReportSpeaker
from database.bill_stage_line import BillStageLine
from database.budget import BudgetLine, BudgetReport
from database.division import Division
from database.division_party_count import DivisionPartyCount
from database.division_vote import DivisionVote
from database.init import engine
from database.minutes_division import MinutesDivision
from database.report import Report
from database.report_asker import ReportAsker
from database.report_asker_repeat import ReportAskerRepeat
from database.report_link import ReportLink
from database.report_participant import ReportParticipant
from database.report_picture import ReportPicture
from database.report_put_to import ReportPutTo
from database.report_question_state import ReportQuestionState
from database.speech import Speech
from enums import DivisionVoteListSource
from exceptions import HansardWriteCheckError
from logs import logger
from populate.written_tables import (
    refresh_report_search_views,
    vacuum_analyze_written_tables,
)
from schemas.excluded_report_id import ExcludedReportId
from settings import settings
from utils.data_files import get_excluded_report_ids
from utils.write_target import validate_can_write


@dataclass(frozen=True)
class ReportRemoval:
    report_id: str
    id: int
    kept_report_id: str
    kept_id: int
    speech_count: int
    asker_count: int
    asker_repeat_ids: list[int]
    participant_count: int
    picture_count: int
    question_state_count: int
    put_to_count: int
    link_count: int
    bill_report_speaker_count: int
    bill_stage_line_count: int
    budget_report_count: int
    budget_line_count: int
    pointer_count: int
    division_count: int
    party_count_count: int
    minutes_division_count: int
    division_vote_count: int
    sitting_date: str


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


def _get_validated_removal(
    session: Session, report: Report, kept_report: Report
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
    division_ids = [
        division.id
        for division in CRUDDivision(session).get_by_sprs_report_ids([report.report_id])
        if division.id is not None
    ]
    asker_ids = CRUDReportAsker(session).get_ids_by_report_ids([report.id])
    return ReportRemoval(
        report.report_id,
        report.id,
        kept_report.report_id,
        kept_report.id,
        len(speech_rows),
        len(asker_ids),
        sorted(
            _get_asker_repeat_ids(
                session, asker_ids=asker_ids, kept_report_ids=[report.id]
            )
        ),
        len(CRUDReportParticipant(session).get_rows_by_report_ids([report.id])),
        len(CRUDReportPicture(session).get_rows_by_report_ids([report.id])),
        len(CRUDReportQuestionState(session).get_rows_by_report_ids([report.id])),
        len(CRUDReportPutTo(session).get_rows_by_sprs_report_ids([report.report_id])),
        len(CRUDReportLink(session).get_rows_by_source_report_ids([report.report_id]))
        + len(
            CRUDReportLink(session).get_rows_by_target_report_ids([report.report_id])
        ),
        len(
            CRUDBillReportSpeaker(session).get_rows_by_sprs_report_ids(
                [report.report_id]
            )
        ),
        len(CRUDBillStageLine(session).get_rows_by_sprs_report_ids([report.report_id])),
        len(CRUDBudgetReport(session).get_rows_by_sprs_report_ids([report.report_id])),
        len(CRUDBudgetLine(session).get_rows_by_sprs_report_ids([report.report_id])),
        len(
            CRUDAttachedFilePointer(session).get_rows_by_sprs_report_ids(
                [report.report_id]
            )
        ),
        len(division_ids),
        len(CRUDDivisionPartyCount(session).get_rows_by_division_ids(division_ids)),
        len(CRUDMinutesDivision(session).get_rows_by_division_ids(division_ids)),
        sum(
            len(
                CRUDDivisionVote(session).get_rows_by_division_ids_and_list_source(
                    division_ids, list_source
                )
            )
            for list_source in DivisionVoteListSource
        ),
        report.sitting_date.date().isoformat(),
    )


def _get_removals(
    session: Session, excluded_report_ids: list[ExcludedReportId]
) -> list[ReportRemoval]:
    report_ids = [
        excluded_report_id.report_id for excluded_report_id in excluded_report_ids
    ] + [
        excluded_report_id.kept_report_id for excluded_report_id in excluded_report_ids
    ]
    report_id_to_report = {
        report.report_id: report
        for report in CRUDReport(session).get_by_report_ids(report_ids)
    }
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
        removals.append(_get_validated_removal(session, report, kept_report))
    return removals


def _remove_reports(session: Session, removals: list[ReportRemoval]) -> None:
    report_ids = [removal.id for removal in removals]
    sprs_report_ids = [removal.report_id for removal in removals]
    planned_link_ids = {
        report_link_row.id
        for report_link_row in CRUDReportLink(session).get_rows_by_source_report_ids(
            sprs_report_ids
        )
        + CRUDReportLink(session).get_rows_by_target_report_ids(sprs_report_ids)
    }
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


def remove_excluded_reports(is_commit: bool, plan_path: Optional[Path]) -> None:
    if is_commit:
        validate_can_write(settings.database_url)
    excluded_report_ids = get_excluded_report_ids()
    with Session(engine) as session:
        removals = _get_removals(session, excluded_report_ids)
        for removal in removals:
            logger.info(
                f"Remove report {removal.id} ({removal.report_id}), {removal.speech_count} speech rows, {removal.asker_count} asker rows, {len(removal.asker_repeat_ids)} asker repeat rows, {removal.participant_count} participant rows, {removal.picture_count} picture rows, {removal.question_state_count} question state rows, {removal.put_to_count} put-to rows, {removal.link_count} link rows, {removal.bill_report_speaker_count} bill report speaker rows, {removal.bill_stage_line_count} bill stage line rows, {removal.budget_report_count} budget report rows, {removal.budget_line_count} budget line rows, {removal.pointer_count} pointer rows, {removal.division_count} division rows, {removal.party_count_count} party count rows, {removal.minutes_division_count} minutes division rows, {removal.division_vote_count} division vote rows; keep {removal.kept_id}"
            )
            if removal.asker_repeat_ids:
                logger.info(
                    "Rerun apply_report_asker_repeats, so the repeat marks are drawn again without this report"
                )
            if removal.minutes_division_count > 0:
                logger.info(
                    f"Rerun apply_minutes_divisions for the minutes of {removal.sitting_date}, then apply_division_party_counts"
                )
        logger.info(
            f"Plan: {len(removals)} reports, {sum(removal.speech_count for removal in removals)} speech rows, {sum(removal.asker_count for removal in removals)} asker rows, {len({asker_repeat_id for removal in removals for asker_repeat_id in removal.asker_repeat_ids})} asker repeat rows, {sum(removal.participant_count for removal in removals)} participant rows, {sum(removal.picture_count for removal in removals)} picture rows, {sum(removal.question_state_count for removal in removals)} question state rows, {sum(removal.put_to_count for removal in removals)} put-to rows, {sum(removal.link_count for removal in removals)} link rows, {sum(removal.bill_report_speaker_count for removal in removals)} bill report speaker rows, {sum(removal.bill_stage_line_count for removal in removals)} bill stage line rows, {sum(removal.budget_report_count for removal in removals)} budget report rows, {sum(removal.budget_line_count for removal in removals)} budget line rows, {sum(removal.pointer_count for removal in removals)} pointer rows, {sum(removal.division_count for removal in removals)} division rows, {sum(removal.party_count_count for removal in removals)} party count rows, {sum(removal.minutes_division_count for removal in removals)} minutes division rows, {sum(removal.division_vote_count for removal in removals)} division vote rows"
        )
        if plan_path is not None:
            plan_path.write_text(
                json.dumps([asdict(removal) for removal in removals], indent=2)
            )
        if not is_commit:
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
        refresh_report_search_views(session)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Delete the stored reports listed in data/excluded_report_ids.json and their speech, asker, asker repeat, participant, picture, question state, report link, bill report speaker, bill stage line, budget and attached file pointer rows"
    )
    parser.add_argument(
        "--commit",
        action="store_true",
        help="write; without it the script only reports the plan",
    )
    parser.add_argument("--plan", type=Path, help="write the plan as JSON to this path")
    arguments = parser.parse_args()
    remove_excluded_reports(arguments.commit, arguments.plan)
