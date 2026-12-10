from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlmodel import Session

from crud.report import CRUDReport
from crud.report_asker import CRUDReportAsker, ReportAskerCreditRow
from crud.report_asker_repeat import CRUDReportAskerRepeat
from crud.report_question_state import CRUDReportQuestionState
from crud.speaker import CRUDSpeaker
from crud.speech import CRUDSpeech, SpeechAskerRow
from database.report_asker_repeat import ReportAskerRepeat
from enums import QuestionState, RepeatKind, RepeatRule, ReportAskerSource, ReportType
from exceptions import HansardWriteCheckError
from logs import logger
from schemas.hand_kept_question_repeat import HandKeptQuestionRepeat
from services.question_reading import (
    get_cited_date,
    get_question_blocks,
    has_cross_reference,
    is_question_answered,
)
from services.report_asker_repeat import (
    WINDOW_DAYS,
    RepeatMark,
    RepeatQuestion,
    RepeatReport,
    get_repeat_marks,
    get_unmatched_hand_kept_repeats,
)
from utils.data_files import get_hand_kept_question_repeats

_REPORT_BATCH = 200


@dataclass(frozen=True)
class ReportAskerRepeatPlan:
    report_asker_repeats: list[ReportAskerRepeat] = field(default_factory=list)
    credit_count: int = 0
    person_count: int = 0
    rule_to_row_count: Counter[RepeatRule] = field(default_factory=Counter)
    kind_to_row_count: Counter[RepeatKind] = field(default_factory=Counter)


@dataclass(frozen=True)
class _RepeatInputs:
    reports: list[RepeatReport] = field(default_factory=list)
    questions: list[RepeatQuestion] = field(default_factory=list)


def _get_speaker_id_to_person_id(session: Session) -> dict[int, int]:
    return {
        speaker.id: speaker.person_id
        for speaker in CRUDSpeaker(session).get_all()
        if speaker.id is not None and speaker.person_id is not None
    }


def _build_repeat_inputs(
    session: Session,
    credit_rows: list[ReportAskerCreditRow],
    speaker_id_to_person_id: dict[int, int],
) -> _RepeatInputs:
    report_id_to_credit_rows: defaultdict[int, list[ReportAskerCreditRow]] = (
        defaultdict(list)
    )
    for credit_row in credit_rows:
        report_id_to_credit_rows[credit_row.report_id].append(credit_row)
    sorted_report_ids = sorted(report_id_to_credit_rows)
    repeat_inputs = _RepeatInputs()
    for start in range(0, len(sorted_report_ids), _REPORT_BATCH):
        batch_report_ids = sorted_report_ids[start : start + _REPORT_BATCH]
        report_id_to_speech_asker_rows: defaultdict[int, list[SpeechAskerRow]] = (
            defaultdict(list)
        )
        for speech_asker_row in CRUDSpeech(session).get_asker_rows_by_report_ids(
            batch_report_ids
        ):
            report_id_to_speech_asker_rows[speech_asker_row.report_id].append(
                speech_asker_row
            )
        not_asked_aloud_report_ids = {
            state_row.report_id
            for state_row in CRUDReportQuestionState(session).get_rows_by_report_ids(
                batch_report_ids
            )
            if state_row.state == QuestionState.NOT_ASKED_ALOUD
        }
        for placement_row in CRUDReport(session).get_placement_rows_by_ids(
            batch_report_ids
        ):
            speech_asker_rows = report_id_to_speech_asker_rows[placement_row.id]
            sitting_date = placement_row.sitting_date.date()
            repeat_inputs.reports.append(
                RepeatReport(
                    placement_row.id,
                    placement_row.report_id,
                    ReportType(placement_row.report_type),
                    sitting_date,
                    placement_row.title,
                    get_cited_date(speech_asker_rows, sitting_date),
                    has_cross_reference(speech_asker_rows),
                )
            )
            for credit_row in report_id_to_credit_rows[placement_row.id]:
                question_blocks = get_question_blocks(
                    speech_asker_rows,
                    credit_row.person_id,
                    credit_row.printed_name,
                    speaker_id_to_person_id,
                )
                for position, question_block in enumerate(question_blocks, 1):
                    repeat_inputs.questions.append(
                        RepeatQuestion(
                            credit_row.id,
                            credit_row.person_id,
                            placement_row.id,
                            position,
                            question_block.cleaned_text,
                            question_block.is_matchable,
                            credit_row.source == ReportAskerSource.ASKED_LINE,
                            is_question_answered(
                                speech_asker_rows,
                                question_block.row_index,
                                credit_row.person_id,
                                speaker_id_to_person_id,
                                placement_row.id in not_asked_aloud_report_ids,
                            ),
                        )
                    )
    return repeat_inputs


def _build_rows(marks: list[RepeatMark]) -> list[ReportAskerRepeat]:
    return [
        ReportAskerRepeat(
            rule=mark.rule,
            kind=mark.kind,
            report_asker_id=mark.report_asker_id,
            kept_report_id=mark.kept_report_id,
        )
        for mark in marks
    ]


def _get_unmatched_description(
    unmatched_hand_kept_repeats: list[HandKeptQuestionRepeat],
) -> str:
    return "; ".join(
        f"person {hand_kept_repeat.person_id}, reports {hand_kept_repeat.first_report_id} and {hand_kept_repeat.second_report_id}"
        for hand_kept_repeat in unmatched_hand_kept_repeats
    )


def get_report_asker_repeat_plan(session: Session) -> ReportAskerRepeatPlan:
    credit_rows = CRUDReportAsker(session).get_credit_rows()
    repeat_inputs = _build_repeat_inputs(
        session, credit_rows, _get_speaker_id_to_person_id(session)
    )
    hand_kept_repeats = get_hand_kept_question_repeats()
    unmatched_hand_kept_repeats = get_unmatched_hand_kept_repeats(
        repeat_inputs.reports, repeat_inputs.questions, hand_kept_repeats
    )
    if unmatched_hand_kept_repeats:
        raise HansardWriteCheckError(
            f"{len(unmatched_hand_kept_repeats)} hand-kept question repeats match no stored question: {_get_unmatched_description(unmatched_hand_kept_repeats)}"
        )
    marks = get_repeat_marks(
        repeat_inputs.reports, repeat_inputs.questions, hand_kept_repeats
    )
    credit_id_to_person_id = {
        credit_row.id: credit_row.person_id for credit_row in credit_rows
    }
    marked_credit_ids = {mark.report_asker_id for mark in marks}
    return ReportAskerRepeatPlan(
        _build_rows(marks),
        len(marked_credit_ids),
        len({credit_id_to_person_id[credit_id] for credit_id in marked_credit_ids}),
        Counter(mark.rule for mark in marks),
        Counter(mark.kind for mark in marks),
    )


def write_report_asker_repeat_plan(
    session: Session, plan: ReportAskerRepeatPlan
) -> None:
    CRUDReportAskerRepeat(session).delete_all()
    CRUDReportAskerRepeat(session).add_many(plan.report_asker_repeats)
    stored_count = len(CRUDReportAskerRepeat(session).get_rows())
    if stored_count != len(plan.report_asker_repeats):
        raise HansardWriteCheckError(
            f"Stored {stored_count} report asker repeats, the plan has {len(plan.report_asker_repeats)}"
        )


def rebuild_report_asker_repeats(session: Session) -> ReportAskerRepeatPlan:
    plan = get_report_asker_repeat_plan(session)
    write_report_asker_repeat_plan(session, plan)
    return plan


def _get_refresh_credit_rows(
    session: Session,
    new_credit_rows: list[ReportAskerCreditRow],
    new_repeat_inputs: _RepeatInputs,
) -> list[ReportAskerCreditRow]:
    person_ids = sorted({credit_row.person_id for credit_row in new_credit_rows})
    sitting_dates = [report.sitting_date for report in new_repeat_inputs.reports]
    window = timedelta(days=WINDOW_DAYS)
    credit_rows = CRUDReportAsker(
        session
    ).get_credit_rows_by_person_ids_and_sitting_date_between(
        person_ids,
        datetime.combine(min(sitting_dates) - window, datetime.min.time()),
        datetime.combine(max(sitting_dates) + window, datetime.min.time()),
    )
    cited_dates = [
        report.cited_date
        for report in new_repeat_inputs.reports
        if report.cited_date is not None
    ]
    if cited_dates:
        credit_rows += CRUDReportAsker(
            session
        ).get_credit_rows_by_person_ids_and_sitting_dates(
            person_ids,
            [
                datetime.combine(cited_date, datetime.min.time())
                for cited_date in cited_dates
            ],
        )
    return credit_rows


# NOTE: inserts only, because the refresh role has no DELETE or UPDATE grant. A mark is never changed here, so a credit that already has a mark is left alone, and a mark between two stored reports, or one whose kept credit is itself marked, is left for a supervised run of scripts/apply_report_asker_repeats.py
def populate_report_asker_repeats(session: Session, report_ids: list[int]) -> None:
    new_credit_rows = CRUDReportAsker(session).get_credit_rows_by_report_ids(report_ids)
    if not new_credit_rows:
        return
    speaker_id_to_person_id = _get_speaker_id_to_person_id(session)
    new_repeat_inputs = _build_repeat_inputs(
        session, new_credit_rows, speaker_id_to_person_id
    )
    credit_rows_by_id = {
        credit_row.id: credit_row
        for credit_row in _get_refresh_credit_rows(
            session, new_credit_rows, new_repeat_inputs
        )
    }
    repeat_inputs = _build_repeat_inputs(
        session, list(credit_rows_by_id.values()), speaker_id_to_person_id
    )
    marks = get_repeat_marks(
        repeat_inputs.reports,
        repeat_inputs.questions,
        get_hand_kept_question_repeats(),
    )
    new_report_ids = set(report_ids)
    person_and_report_to_credit_id = {
        (credit_row.person_id, credit_row.report_id): credit_row.id
        for credit_row in credit_rows_by_id.values()
    }
    stored_marked_credit_ids = {
        repeat_row.report_asker_id
        for repeat_row in CRUDReportAskerRepeat(session).get_rows_by_report_asker_ids(
            list(credit_rows_by_id)
        )
    }
    unmarked_marks = [
        mark for mark in marks if mark.report_asker_id not in stored_marked_credit_ids
    ]
    inserted_marks = [
        mark
        for mark in unmarked_marks
        if (
            credit_rows_by_id[mark.report_asker_id].report_id in new_report_ids
            or mark.kept_report_id in new_report_ids
        )
        and person_and_report_to_credit_id.get(
            (
                credit_rows_by_id[mark.report_asker_id].person_id,
                mark.kept_report_id,
            )
        )
        not in stored_marked_credit_ids
    ]
    CRUDReportAskerRepeat(session).add_many(_build_rows(inserted_marks))
    logger.info(
        f"Report asker repeats: added {len(inserted_marks)} rows, left {len(unmarked_marks) - len(inserted_marks)} for a supervised run"
    )
