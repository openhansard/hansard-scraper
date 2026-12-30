from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Optional

from sqlmodel import Session

from crud.amendment import CRUDAmendment
from crud.amendment_person import CRUDAmendmentPerson
from crud.motion_result import CRUDMotionResult, MotionResultRow
from crud.put_forward import CRUDPutForward, PutForwardRow
from crud.report import CRUDReport, ReportContextRow
from crud.speech import CRUDSpeech, SpeechOrdinalKindRow
from database.amendment import Amendment
from database.amendment_person import AmendmentPerson
from database.motion_result import MotionResult
from enums import (
    AmendmentTarget,
    MotionResultKind,
    PutForwardKind,
    PutForwardRole,
    PutForwardRule,
    ReportType,
)
from exceptions import HansardWriteCheckError
from logs import logger
from populate.sitting_attendees import get_sitting_date_to_attendees
from populate.speaker_resolution import build_speaker_resolution
from schemas.hand_read_amendment import HandReadAmendment
from schemas.hand_read_motion_result import HandReadMotionResult
from services.amendment import (
    AmendmentReading,
    read_bill_amendments,
    read_motion_amendments,
)
from services.amendment_mover import (
    AmendmentCredit,
    AmendmentReportMembers,
    build_amendment_credits,
    build_amendment_report_members,
    resolve_amendment_name,
)
from services.motion_result import (
    get_motion_title_key,
    get_single_motion_result,
    is_debate_adjourned,
    is_debate_resumed,
    read_motion_results,
)
from services.printed_member import ReportContext, SpeakerResolution, normalise_text
from services.unmoved_motion import read_unmoved_motion
from utils.data_files import get_hand_read_amendments, get_hand_read_motion_results
from utils.near_miss_name import SittingAttendees

# NOTE: a person read every sitting up to this date, so the rules read only later ones and the data files hold everything before
HAND_READ_LAST_SITTING_DATE = date(2026, 11, 4)
_MOTION_DECISION_DAYS = 62
_REPORT_BATCH = 200
_MOTION_REPORT_TYPES = (
    ReportType.MOTION,
    ReportType.BILL_INTRODUCTION,
    ReportType.MINISTERIAL_STATEMENT,
    ReportType.PRESIDENT_ADDRESS,
    ReportType.MISCELLANEOUS,
    ReportType.BUDGET,
)
_MOTION_KINDS = (PutForwardKind.MOTION, PutForwardKind.LEAVE_MOTION)


@dataclass(frozen=True)
class AmendmentKey:
    sprs_report_id: str
    ordinal: int
    change_number: int


@dataclass(frozen=True)
class PlannedAmendment:
    amendment: Amendment
    person_credits: list[AmendmentCredit]
    amends_key: Optional[AmendmentKey]


@dataclass(frozen=True)
class AmendmentPlan:
    planned_amendments: list[PlannedAmendment]
    motion_results: list[MotionResult]
    unread_report_ids: list[int]


@dataclass(frozen=True)
class _ReportText:
    context_row: ReportContextRow
    rows: list[SpeechOrdinalKindRow]
    members: AmendmentReportMembers


@dataclass(frozen=True)
class _MoverLinks:
    speaker_resolution: SpeakerResolution
    sitting_date_to_attendees: dict[date, SittingAttendees]


@dataclass(frozen=True)
class _MotionDebate:
    sprs_report_id: str
    ordinal: int
    next_motion_ordinal: Optional[int]
    context_rows: list[ReportContextRow]


def get_amendment_key(amendment: Amendment) -> AmendmentKey:
    return AmendmentKey(
        amendment.sprs_report_id, amendment.ordinal, amendment.change_number
    )


def _get_report_id_to_text(
    session: Session, context_rows: list[ReportContextRow]
) -> dict[int, _ReportText]:
    report_id_to_rows: defaultdict[int, list[SpeechOrdinalKindRow]] = defaultdict(list)
    report_ids = [context_row.id for context_row in context_rows]
    for start in range(0, len(report_ids), _REPORT_BATCH):
        for row in CRUDSpeech(session).get_ordinal_kind_rows_by_report_ids(
            report_ids[start : start + _REPORT_BATCH]
        ):
            report_id_to_rows[row.report_id].append(row)
    return {
        context_row.id: _ReportText(
            context_row,
            report_id_to_rows[context_row.id],
            build_amendment_report_members(report_id_to_rows[context_row.id]),
        )
        for context_row in context_rows
    }


def _build_mover_links(
    session: Session, context_rows: list[ReportContextRow]
) -> _MoverLinks:
    return _MoverLinks(
        build_speaker_resolution(session),
        get_sitting_date_to_attendees(
            session, {context_row.sitting_date.date() for context_row in context_rows}
        ),
    )


def _build_context(context_row: ReportContextRow) -> ReportContext:
    return ReportContext(
        context_row.report_id,
        context_row.parliament_number,
        context_row.sitting_date,
        context_row.title,
    )


def _build_planned_amendment(
    amendment: Amendment,
    credits: list[AmendmentCredit],
    amends_key: Optional[AmendmentKey],
) -> PlannedAmendment:
    mover = next(
        (credit for credit in credits if credit.role == PutForwardRole.MOVER), None
    )
    if mover is not None:
        amendment.printed_name = mover.printed_name
        amendment.rule = mover.rule
        amendment.on_behalf_of = mover.on_behalf_of
        amendment.speaker_id = mover.speaker_id
    return PlannedAmendment(
        amendment,
        [credit for credit in credits if credit.role != PutForwardRole.MOVER],
        amends_key,
    )


def _get_hand_read_speaker_id(
    entry: HandReadAmendment, speaker_resolution: SpeakerResolution
) -> int:
    speaker_id = speaker_resolution.name_parliament_number_to_speaker_id.get(
        (str(entry.speaker_name), entry.speaker_parliament_number or 0)
    )
    if speaker_id is None:
        raise HansardWriteCheckError(
            f"Hand-read amendment in {entry.sprs_report_id}: no speaker {entry.speaker_name!r} is registered for Parliament {entry.speaker_parliament_number}"
        )
    return speaker_id


def _build_hand_read_credits(
    entry: HandReadAmendment, text: _ReportText, mover_links: _MoverLinks
) -> list[AmendmentCredit]:
    if entry.printed_name is None or entry.rule is None:
        return []
    context = _build_context(text.context_row)
    sitting_attendees = mover_links.sitting_date_to_attendees[
        text.context_row.sitting_date.date()
    ]
    if entry.speaker_name is not None:
        mover = AmendmentCredit(
            PutForwardRole.MOVER,
            PutForwardRule.HAND_KEPT,
            entry.printed_name,
            entry.on_behalf_of,
            _get_hand_read_speaker_id(entry, mover_links.speaker_resolution),
        )
    else:
        mover = AmendmentCredit(
            PutForwardRole.MOVER,
            entry.rule,
            entry.printed_name,
            entry.on_behalf_of,
            resolve_amendment_name(
                entry.printed_name,
                text.members,
                sitting_attendees,
                context,
                mover_links.speaker_resolution,
            ),
        )
    return build_amendment_credits(
        mover,
        entry.also_named,
        text.members,
        sitting_attendees,
        context,
        mover_links.speaker_resolution,
    )


def _build_hand_read_amendment(
    entry: HandReadAmendment, text: _ReportText, mover_links: _MoverLinks
) -> PlannedAmendment:
    return _build_planned_amendment(
        Amendment(
            target=entry.target,
            target_motion=entry.target_motion,
            ordinal=entry.ordinal,
            change_number=entry.change_number,
            printed_text=entry.printed_text,
            outcome=entry.outcome,
            outcome_text=entry.outcome_text,
            outcome_ordinal=entry.outcome_ordinal,
            implied_outcome=entry.implied_outcome,
            implied_outcome_text=entry.implied_outcome_text,
            implied_outcome_ordinal=entry.implied_outcome_ordinal,
            motion_ordinal=entry.motion_ordinal,
            sprs_report_id=entry.sprs_report_id,
            outcome_sprs_report_id=entry.outcome_sprs_report_id,
            motion_sprs_report_id=entry.motion_sprs_report_id,
        ),
        _build_hand_read_credits(entry, text, mover_links),
        None
        if entry.amends is None
        else AmendmentKey(
            entry.amends.sprs_report_id,
            entry.amends.ordinal,
            entry.amends.change_number,
        ),
    )


def _validate_can_plan_hand_read_texts(
    amendments: list[HandReadAmendment],
    motion_results: list[HandReadMotionResult],
    key_to_transcript: dict[tuple[str, int], str],
) -> None:
    cited_texts = [
        *(
            (entry.outcome_sprs_report_id, entry.outcome_ordinal, entry.outcome_text)
            for entry in amendments
        ),
        *(
            (
                entry.sprs_report_id,
                entry.implied_outcome_ordinal,
                entry.implied_outcome_text,
            )
            for entry in amendments
        ),
        *(
            (entry.result_sprs_report_id, entry.result_ordinal, entry.result_text)
            for entry in motion_results
        ),
    ]
    for sprs_report_id, ordinal, text in cited_texts:
        if sprs_report_id is None or ordinal is None or text is None:
            continue
        if text not in normalise_text(
            key_to_transcript.get((sprs_report_id, ordinal), "")
        ):
            raise HansardWriteCheckError(
                f"Hand-read outcome in {sprs_report_id}: {text!r} is not in paragraph {ordinal}"
            )
    for entry in (*amendments, *motion_results):
        if (entry.sprs_report_id, entry.ordinal) not in key_to_transcript:
            raise HansardWriteCheckError(
                f"Hand-read entry in {entry.sprs_report_id}: there is no paragraph {entry.ordinal}"
            )


def _get_context_rows_by_sprs_report_ids(
    session: Session, sprs_report_ids: set[str]
) -> list[ReportContextRow]:
    sorted_report_ids = sorted(sprs_report_ids)
    return [
        context_row
        for start in range(0, len(sorted_report_ids), _REPORT_BATCH)
        for context_row in CRUDReport(session).get_context_rows_by_report_ids(
            sorted_report_ids[start : start + _REPORT_BATCH]
        )
    ]


def _build_hand_read_plan(session: Session) -> AmendmentPlan:
    amendments = get_hand_read_amendments()
    motion_results = get_hand_read_motion_results()
    context_rows = _get_context_rows_by_sprs_report_ids(
        session,
        {
            sprs_report_id
            for sprs_report_id in (
                *(entry.sprs_report_id for entry in amendments),
                *(entry.outcome_sprs_report_id for entry in amendments),
                *(entry.sprs_report_id for entry in motion_results),
                *(entry.result_sprs_report_id for entry in motion_results),
            )
            if sprs_report_id is not None
        },
    )
    sprs_report_id_to_text = {
        text.context_row.report_id: text
        for text in _get_report_id_to_text(session, context_rows).values()
    }
    _validate_can_plan_hand_read_texts(
        amendments,
        motion_results,
        {
            (sprs_report_id, row.ordinal): row.transcript
            for sprs_report_id, text in sprs_report_id_to_text.items()
            for row in text.rows
        },
    )
    mover_links = _build_mover_links(session, context_rows)
    return AmendmentPlan(
        [
            _build_hand_read_amendment(
                entry, sprs_report_id_to_text[entry.sprs_report_id], mover_links
            )
            for entry in amendments
        ],
        [MotionResult(**entry.model_dump()) for entry in motion_results],
        [],
    )


def _build_rule_amendment(
    reading: AmendmentReading,
    target: AmendmentTarget,
    debate: Optional[_MotionDebate],
    report_id_to_text: dict[int, _ReportText],
    mover_links: _MoverLinks,
) -> PlannedAmendment:
    text = report_id_to_text[reading.report_id]
    context = _build_context(text.context_row)
    sitting_attendees = mover_links.sitting_date_to_attendees[
        text.context_row.sitting_date.date()
    ]
    speaker_id = reading.speaker_id
    if speaker_id is None:
        speaker_id = resolve_amendment_name(
            reading.printed_name,
            text.members,
            sitting_attendees,
            context,
            mover_links.speaker_resolution,
        )
    return _build_planned_amendment(
        Amendment(
            target=target,
            ordinal=reading.ordinal,
            change_number=reading.change_number,
            printed_text=reading.printed_text,
            outcome=reading.outcome,
            outcome_text=reading.outcome_text,
            outcome_ordinal=reading.outcome_ordinal,
            implied_outcome=reading.implied_outcome,
            implied_outcome_text=reading.implied_outcome_text,
            implied_outcome_ordinal=reading.implied_outcome_ordinal,
            motion_ordinal=None if debate is None else debate.ordinal,
            sprs_report_id=text.context_row.report_id,
            outcome_sprs_report_id=None
            if reading.outcome_report_id is None
            else report_id_to_text[reading.outcome_report_id].context_row.report_id,
            motion_sprs_report_id=None if debate is None else debate.sprs_report_id,
        ),
        build_amendment_credits(
            AmendmentCredit(
                PutForwardRole.MOVER,
                PutForwardRule.SPEECH_LINK,
                reading.printed_name,
                reading.on_behalf_of,
                speaker_id,
            ),
            reading.also_named_names,
            text.members,
            sitting_attendees,
            context,
            mover_links.speaker_resolution,
        ),
        None,
    )


def _get_unlinked_report_ids(
    planned_amendments: list[PlannedAmendment],
    report_id_to_text: dict[int, _ReportText],
) -> list[int]:
    unlinked_sprs_report_ids = {
        planned_amendment.amendment.sprs_report_id
        for planned_amendment in planned_amendments
        if planned_amendment.amendment.speaker_id is None
    }
    return [
        report_id
        for report_id, text in report_id_to_text.items()
        if text.context_row.report_id in unlinked_sprs_report_ids
    ]


def _build_bill_plan(
    session: Session, context_rows: list[ReportContextRow]
) -> AmendmentPlan:
    report_id_to_text = _get_report_id_to_text(session, context_rows)
    report_id_to_reading = {
        report_id: read_bill_amendments(text.rows)
        for report_id, text in report_id_to_text.items()
    }
    unread_report_ids = [
        report_id
        for report_id, report in report_id_to_reading.items()
        if report.is_unread
    ]
    readings = [
        reading
        for report in report_id_to_reading.values()
        for reading in report.readings
    ]
    if not readings:
        return AmendmentPlan([], [], unread_report_ids)
    mover_links = _build_mover_links(session, context_rows)
    planned_amendments = [
        _build_rule_amendment(
            reading, AmendmentTarget.BILL, None, report_id_to_text, mover_links
        )
        for reading in readings
    ]
    return AmendmentPlan(
        planned_amendments,
        [],
        [
            *unread_report_ids,
            *_get_unlinked_report_ids(planned_amendments, report_id_to_text),
        ],
    )


def _get_debate_context_rows(
    motion_context_row: ReportContextRow,
    context_rows: list[ReportContextRow],
    motion_sprs_report_ids: frozenset[str],
) -> list[ReportContextRow]:
    title_key = get_motion_title_key(motion_context_row.title)
    last_sitting_date = motion_context_row.sitting_date + timedelta(
        days=_MOTION_DECISION_DAYS
    )
    return [
        motion_context_row,
        *(
            context_row
            for context_row in context_rows
            if context_row.report_id not in motion_sprs_report_ids
            and motion_context_row.sitting_date
            <= context_row.sitting_date
            <= last_sitting_date
            and get_motion_title_key(context_row.title) == title_key
        ),
    ]


def _get_motion_rows(
    session: Session, context_rows: list[ReportContextRow]
) -> list[PutForwardRow]:
    return [
        put_forward_row
        for put_forward_row in CRUDPutForward(session).get_rows_by_sprs_report_ids(
            sorted(context_row.report_id for context_row in context_rows)
        )
        if put_forward_row.kind in _MOTION_KINDS
        and put_forward_row.role == PutForwardRole.MOVER
    ]


def _get_undecided_debates(
    session: Session,
    context_rows: list[ReportContextRow],
    decided_results: list[MotionResultRow],
) -> list[_MotionDebate]:
    sprs_report_id_to_context_row = {
        context_row.report_id: context_row for context_row in context_rows
    }
    motions = _get_motion_rows(session, context_rows)
    motion_sprs_report_ids = frozenset(motion.sprs_report_id for motion in motions)
    decided_keys = {
        (result_row.sprs_report_id, result_row.ordinal)
        for result_row in (*decided_results, *get_hand_read_motion_results())
    }
    return [
        _MotionDebate(
            motion.sprs_report_id,
            motion.ordinal,
            min(
                (
                    later_motion.ordinal
                    for later_motion in motions
                    if later_motion.sprs_report_id == motion.sprs_report_id
                    and later_motion.ordinal > motion.ordinal
                ),
                default=None,
            ),
            _get_debate_context_rows(
                sprs_report_id_to_context_row[motion.sprs_report_id],
                context_rows,
                motion_sprs_report_ids,
            ),
        )
        for motion in motions
        if (motion.sprs_report_id, motion.ordinal) not in decided_keys
    ]


def _get_debate_rows(
    debate: _MotionDebate, report_id_to_text: dict[int, _ReportText]
) -> list[SpeechOrdinalKindRow]:
    motion_context_row, *later_context_rows = debate.context_rows
    return [
        *(
            row
            for row in report_id_to_text[motion_context_row.id].rows
            if row.ordinal >= debate.ordinal
            and (
                debate.next_motion_ordinal is None
                or row.ordinal < debate.next_motion_ordinal
            )
        ),
        *(
            row
            for context_row in later_context_rows
            for row in report_id_to_text[context_row.id].rows
        ),
    ]


def _get_later_sprs_report_id_to_debate_count(
    debates: list[_MotionDebate],
) -> Counter[str]:
    return Counter(
        context_row.report_id
        for debate in debates
        for context_row in debate.context_rows[1:]
    )


def _get_unpaired_report_ids(
    debates: list[_MotionDebate],
    report_id_to_text: dict[int, _ReportText],
    decided_results: list[MotionResultRow],
) -> list[int]:
    paired_sprs_report_ids = {
        *(
            context_row.report_id
            for debate in debates
            for context_row in debate.context_rows
        ),
        *(result_row.result_sprs_report_id for result_row in decided_results),
        *(entry.result_sprs_report_id for entry in get_hand_read_motion_results()),
    }
    return [
        report_id
        for report_id, text in report_id_to_text.items()
        if text.context_row.report_id not in paired_sprs_report_ids
        and is_debate_resumed(text.rows)
        and read_motion_results(text.rows) != []
    ]


def _build_debate_plan(
    debate: _MotionDebate,
    report_id_to_text: dict[int, _ReportText],
    mover_links: _MoverLinks,
    later_sprs_report_id_to_debate_count: Counter[str],
) -> AmendmentPlan:
    if any(
        later_sprs_report_id_to_debate_count[context_row.report_id] > 1
        for context_row in debate.context_rows[1:]
    ):
        return AmendmentPlan([], [], [debate.context_rows[-1].id])
    rows = _get_debate_rows(debate, report_id_to_text)
    unmoved_motion = read_unmoved_motion(rows)
    if unmoved_motion is not None:
        return AmendmentPlan(
            [],
            [
                MotionResult(
                    ordinal=debate.ordinal,
                    result=MotionResultKind.NOT_MOVED,
                    result_text=unmoved_motion.result_text,
                    result_ordinal=unmoved_motion.result_ordinal,
                    sprs_report_id=debate.sprs_report_id,
                    result_sprs_report_id=debate.sprs_report_id,
                )
            ],
            [],
        )
    result_readings = read_motion_results(rows)
    result_reading = get_single_motion_result(result_readings)
    if result_reading is None:
        is_unread = result_readings != [] or not is_debate_adjourned(rows)
        return AmendmentPlan([], [], [debate.context_rows[-1].id] if is_unread else [])
    amendment_report = read_motion_amendments(rows)
    planned_amendments = [
        _build_rule_amendment(
            reading, AmendmentTarget.MOTION, debate, report_id_to_text, mover_links
        )
        for reading in amendment_report.readings
    ]
    return AmendmentPlan(
        planned_amendments,
        [
            MotionResult(
                ordinal=debate.ordinal,
                result=result_reading.result,
                result_text=result_reading.result_text,
                result_ordinal=result_reading.ordinal,
                sprs_report_id=debate.sprs_report_id,
                result_sprs_report_id=report_id_to_text[
                    result_reading.report_id
                ].context_row.report_id,
            )
        ],
        [
            *([result_reading.report_id] if amendment_report.is_unread else []),
            *_get_unlinked_report_ids(planned_amendments, report_id_to_text),
        ],
    )


def _merge_plans(plans: list[AmendmentPlan]) -> AmendmentPlan:
    return AmendmentPlan(
        [
            planned_amendment
            for plan in plans
            for planned_amendment in plan.planned_amendments
        ],
        [motion_result for plan in plans for motion_result in plan.motion_results],
        sorted({report_id for plan in plans for report_id in plan.unread_report_ids}),
    )


# NOTE: a motion is often decided at a later sitting, so each new report is read with the earlier reports of the same debate, and an amendment to a motion is stored only when the motion's result is, because the refresh role cannot update a row
def _build_motion_plan(
    session: Session,
    report_ids: frozenset[int],
    sitting_date_from: datetime,
    decided_results: list[MotionResultRow],
) -> AmendmentPlan:
    context_rows = CRUDReport(
        session
    ).get_context_rows_by_report_types_and_sitting_date_from(
        _MOTION_REPORT_TYPES,
        sitting_date_from - timedelta(days=_MOTION_DECISION_DAYS),
    )
    debates = [
        debate
        for debate in _get_undecided_debates(session, context_rows, decided_results)
        if any(context_row.id in report_ids for context_row in debate.context_rows)
    ]
    debate_report_ids = {
        context_row.id for debate in debates for context_row in debate.context_rows
    }
    debate_context_rows = [
        context_row
        for context_row in context_rows
        if context_row.id in debate_report_ids or context_row.id in report_ids
    ]
    report_id_to_text = _get_report_id_to_text(session, debate_context_rows)
    unpaired_report_ids = _get_unpaired_report_ids(
        debates, report_id_to_text, decided_results
    )
    if not debates:
        return AmendmentPlan([], [], unpaired_report_ids)
    mover_links = _build_mover_links(session, debate_context_rows)
    later_sprs_report_id_to_debate_count = _get_later_sprs_report_id_to_debate_count(
        debates
    )
    return _merge_plans(
        [
            *(
                _build_debate_plan(
                    debate,
                    report_id_to_text,
                    mover_links,
                    later_sprs_report_id_to_debate_count,
                )
                for debate in debates
            ),
            AmendmentPlan([], [], unpaired_report_ids),
        ]
    )


def _leave_out_hand_read_amendments(
    plan: AmendmentPlan, hand_read_sprs_report_ids: frozenset[str]
) -> AmendmentPlan:
    return AmendmentPlan(
        [
            planned_amendment
            for planned_amendment in plan.planned_amendments
            if planned_amendment.amendment.sprs_report_id
            not in hand_read_sprs_report_ids
        ],
        plan.motion_results,
        plan.unread_report_ids,
    )


def _build_rule_plan(
    session: Session,
    context_rows: list[ReportContextRow],
    decided_results: list[MotionResultRow],
) -> AmendmentPlan:
    later_context_rows = [
        context_row
        for context_row in context_rows
        if context_row.sitting_date.date() > HAND_READ_LAST_SITTING_DATE
    ]
    if not later_context_rows:
        return AmendmentPlan([], [], [])
    hand_read_sprs_report_ids = frozenset(
        entry.sprs_report_id for entry in get_hand_read_amendments()
    )
    return _merge_plans(
        [
            _build_bill_plan(
                session,
                [
                    context_row
                    for context_row in later_context_rows
                    if context_row.report_type == ReportType.BILL
                    and context_row.report_id not in hand_read_sprs_report_ids
                ],
            ),
            _leave_out_hand_read_amendments(
                _build_motion_plan(
                    session,
                    frozenset(context_row.id for context_row in later_context_rows),
                    min(context_row.sitting_date for context_row in later_context_rows),
                    decided_results,
                ),
                hand_read_sprs_report_ids,
            ),
        ]
    )


# NOTE: the plan replaces every stored row, so it reads each motion again instead of taking a stored result as decided
def get_amendment_plan(session: Session) -> AmendmentPlan:
    return _merge_plans(
        [
            _build_hand_read_plan(session),
            _build_rule_plan(
                session,
                CRUDReport(
                    session
                ).get_context_rows_by_report_types_and_sitting_date_from(
                    (ReportType.BILL, *_MOTION_REPORT_TYPES),
                    datetime.combine(
                        HAND_READ_LAST_SITTING_DATE + timedelta(days=1), time.min
                    ),
                ),
                [],
            ),
        ]
    )


def _get_insertable_amendments(
    waiting_amendments: list[PlannedAmendment], key_to_id: dict[AmendmentKey, int]
) -> list[PlannedAmendment]:
    return [
        planned_amendment
        for planned_amendment in waiting_amendments
        if planned_amendment.amends_key is None
        or planned_amendment.amends_key in key_to_id
    ]


# NOTE: an amendment to an amendment goes in after the one it amends, because its row holds that row's id and the refresh role cannot update a row
def _add_planned_amendments(
    session: Session, planned_amendments: list[PlannedAmendment]
) -> None:
    key_to_id: dict[AmendmentKey, int] = {}
    waiting_amendments = planned_amendments
    while waiting_amendments:
        insertable_amendments = _get_insertable_amendments(
            waiting_amendments, key_to_id
        )
        if not insertable_amendments:
            raise HansardWriteCheckError(
                f"{len(waiting_amendments)} amendments amend one that is not in the plan"
            )
        for planned_amendment in insertable_amendments:
            if planned_amendment.amends_key is not None:
                planned_amendment.amendment.amends_id = key_to_id[
                    planned_amendment.amends_key
                ]
        CRUDAmendment(session).add_many(
            [planned_amendment.amendment for planned_amendment in insertable_amendments]
        )
        for planned_amendment in insertable_amendments:
            if planned_amendment.amendment.id is not None:
                key_to_id[get_amendment_key(planned_amendment.amendment)] = (
                    planned_amendment.amendment.id
                )
        inserted_keys = {
            get_amendment_key(planned_amendment.amendment)
            for planned_amendment in insertable_amendments
        }
        waiting_amendments = [
            planned_amendment
            for planned_amendment in waiting_amendments
            if get_amendment_key(planned_amendment.amendment) not in inserted_keys
        ]
    CRUDAmendmentPerson(session).add_many(
        [
            AmendmentPerson(
                role=person_credit.role,
                rule=person_credit.rule,
                printed_name=person_credit.printed_name,
                amendment_id=key_to_id[get_amendment_key(planned_amendment.amendment)],
                speaker_id=person_credit.speaker_id,
            )
            for planned_amendment in planned_amendments
            for person_credit in planned_amendment.person_credits
        ]
    )


def _validate_can_commit_amendments(session: Session, plan: AmendmentPlan) -> None:
    stored_counts = (
        len(CRUDAmendment(session).get_rows()),
        len(CRUDAmendmentPerson(session).get_rows()),
        len(CRUDMotionResult(session).get_rows()),
    )
    planned_counts = (
        len(plan.planned_amendments),
        sum(
            len(planned_amendment.person_credits)
            for planned_amendment in plan.planned_amendments
        ),
        len(plan.motion_results),
    )
    if stored_counts != planned_counts:
        raise HansardWriteCheckError(
            f"Stored {stored_counts} amendments, amendment persons and motion results, the plan has {planned_counts}"
        )


def write_amendment_plan(session: Session, plan: AmendmentPlan) -> None:
    CRUDAmendmentPerson(session).delete_all()
    CRUDAmendment(session).delete_all()
    CRUDMotionResult(session).delete_all()
    _add_planned_amendments(session, plan.planned_amendments)
    CRUDMotionResult(session).add_many(plan.motion_results)
    _validate_can_commit_amendments(session, plan)


# NOTE: inserts only, because the refresh role has no DELETE grant, and a report whose amendments are stored is skipped so a rerun adds nothing
def populate_amendments(session: Session, report_ids: list[int]) -> list[int]:
    plan = _build_rule_plan(
        session,
        CRUDReport(session).get_context_rows_by_ids(report_ids),
        CRUDMotionResult(session).get_rows(),
    )
    stored_sprs_report_ids = set(
        CRUDAmendment(session).get_distinct_sprs_report_ids_by_sprs_report_ids(
            sorted(
                {
                    planned_amendment.amendment.sprs_report_id
                    for planned_amendment in plan.planned_amendments
                }
            )
        )
    )
    new_amendments = [
        planned_amendment
        for planned_amendment in plan.planned_amendments
        if planned_amendment.amendment.sprs_report_id not in stored_sprs_report_ids
    ]
    _add_planned_amendments(session, new_amendments)
    CRUDMotionResult(session).add_many(plan.motion_results)
    logger.info(
        f"Amendments: read {len(report_ids)} reports, added {len(new_amendments)} amendments and {len(plan.motion_results)} motion results, {len(plan.unread_report_ids)} reports not read"
    )
    return plan.unread_report_ids
