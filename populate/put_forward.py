from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Optional

from sqlmodel import Session

from crud.attendance_office import CRUDAttendanceOffice
from crud.bill_report import CRUDBillReport
from crud.bill_stage_line import BillStageLineRow, CRUDBillStageLine
from crud.ministry import CRUDMinistry
from crud.office_printed_range import CRUDOfficePrintedRange
from crud.office_title_ministry import CRUDOfficeTitleMinistry
from crud.put_forward import CRUDPutForward, PutForwardRow
from crud.report import CRUDReport, ReportContextRow
from crud.speaker import CRUDSpeaker
from crud.speech import CRUDSpeech, SpeechOrdinalKindRow
from database.put_forward import PutForward
from enums import (
    BillStage,
    PutForwardKind,
    PutForwardRole,
    PutForwardRule,
    ReportType,
)
from exceptions import HansardWriteCheckError
from logs import logger
from schemas.hand_kept_put_forward import HandKeptPutForward
from services.attendance import build_speaker_lookups
from services.office_holder import (
    build_office_holder_index,
    get_attendance_title_key,
    get_ministerial_speaker_ids,
)
from services.put_forward import (
    PutForwardCredit,
    ReportContext,
    SpeakerResolution,
    get_sitting_section_key,
    get_sitting_sequence_key,
    is_after_adjournment_report,
    is_resumed_report,
    read_adjournment_matter_credit,
    read_first_reading_credits,
    read_motion_credits,
    read_second_reading_mover_credit,
)
from utils.data_files import get_hand_kept_put_forwards, get_person_name_spellings
from utils.sitting_dates import parse_sitting_date

_REPORT_BATCH = 200
_ADJOURNMENT_MOTION_TITLES = ["adjournment motion", "motion for adjournment"]
_PUT_FORWARD_REPORT_TYPES = (
    ReportType.MOTION,
    ReportType.ADJOURNMENT_MATTER,
    ReportType.BILL,
    ReportType.BILL_INTRODUCTION,
    ReportType.MINISTERIAL_STATEMENT,
    ReportType.PRESIDENT_ADDRESS,
    ReportType.YANG_DI_MESSAGE,
    ReportType.MISCELLANEOUS,
    ReportType.BUDGET,
    ReportType.PETITION,
)
_MOTION_READ_REPORT_TYPES = frozenset(
    {
        ReportType.MOTION,
        ReportType.BILL_INTRODUCTION,
        ReportType.MINISTERIAL_STATEMENT,
        ReportType.PRESIDENT_ADDRESS,
        ReportType.YANG_DI_MESSAGE,
        ReportType.MISCELLANEOUS,
        ReportType.BUDGET,
    }
)


@dataclass(frozen=True)
class PutForwardPlan:
    sprs_report_ids: list[str]
    put_forwards: list[PutForward]


@dataclass(frozen=True)
class PutForwardCounts:
    kind_role_rule_to_count: Counter[
        tuple[PutForwardKind, PutForwardRole, PutForwardRule]
    ]


def _build_speaker_resolution(session: Session) -> SpeakerResolution:
    speakers = CRUDSpeaker(session).get_all()
    office_title_ministry_rows = CRUDOfficeTitleMinistry(session).get_rows()
    office_printed_to_ministry_names: dict[str, list[str]] = defaultdict(list)
    ministry_id_to_name = {
        ministry.id: ministry.name for ministry in CRUDMinistry(session).get_all()
    }
    for office_title_ministry_row in office_title_ministry_rows:
        office_printed_to_ministry_names[
            office_title_ministry_row.office_printed
        ].append(ministry_id_to_name[office_title_ministry_row.ministry_id])
    date_title_to_speaker_ids: defaultdict[tuple[datetime, str], set[int]] = (
        defaultdict(set)
    )
    for attendance_office_row in CRUDAttendanceOffice(session).get_sitting_rows():
        if attendance_office_row.speaker_id is not None:
            date_title_to_speaker_ids[
                (
                    parse_sitting_date(attendance_office_row.sitting_date),
                    get_attendance_title_key(attendance_office_row.office_printed),
                )
            ].add(attendance_office_row.speaker_id)
    return SpeakerResolution(
        build_speaker_lookups(speakers, get_person_name_spellings()),
        {
            (speaker.name, speaker.parliament_number): speaker.id
            for speaker in speakers
            if speaker.id is not None
        },
        build_office_holder_index(
            CRUDOfficePrintedRange(session).get_rows(),
            dict(office_printed_to_ministry_names),
            list(ministry_id_to_name.values()),
        ),
        {
            date_title: frozenset(speaker_ids)
            for date_title, speaker_ids in date_title_to_speaker_ids.items()
        },
    )


def _get_hand_kept_credit(
    hand_kept: HandKeptPutForward, rows: list[SpeechOrdinalKindRow]
) -> PutForwardCredit:
    row = next((row for row in rows if row.ordinal == hand_kept.ordinal), None)
    if (
        row is None
        or hand_kept.extract is None
        or hand_kept.extract not in row.transcript
    ):
        raise HansardWriteCheckError(
            f"Hand-kept put forward in {hand_kept.sprs_report_id}: the extract is not in paragraph {hand_kept.ordinal}"
        )
    return PutForwardCredit(
        hand_kept.kind,
        hand_kept.role,
        PutForwardRule.HAND_KEPT,
        row.speaker if row.speaker is not None else "",
        None,
        hand_kept.ordinal,
        row.speaker_id,
    )


def _link_hand_kept_speakers(
    credits: list[PutForwardCredit],
    hand_kept_links: list[HandKeptPutForward],
    parliament_number: int,
    speaker_resolution: SpeakerResolution,
) -> list[PutForwardCredit]:
    linked_credits = list(credits)
    for hand_kept in hand_kept_links:
        credit_index = next(
            (
                credit_index
                for credit_index, credit in enumerate(linked_credits)
                if (credit.kind, credit.role, credit.ordinal, credit.printed_name)
                == (
                    hand_kept.kind,
                    hand_kept.role,
                    hand_kept.ordinal,
                    hand_kept.printed_name,
                )
                and credit.speaker_id is None
            ),
            None,
        )
        speaker_id = speaker_resolution.name_parliament_number_to_speaker_id.get(
            (
                str(hand_kept.speaker_name),
                parliament_number
                if hand_kept.speaker_parliament_number is None
                else hand_kept.speaker_parliament_number,
            )
        )
        if credit_index is None or speaker_id is None:
            raise HansardWriteCheckError(
                f"Hand-kept put forward in {hand_kept.sprs_report_id}: no unlinked credit prints {hand_kept.printed_name!r} at paragraph {hand_kept.ordinal}, or no speaker {hand_kept.speaker_name!r} is registered for the Parliament it names"
            )
        linked_credits[credit_index] = replace(
            linked_credits[credit_index],
            rule=PutForwardRule.HAND_KEPT,
            speaker_id=speaker_id,
        )
    return linked_credits


def _get_first_second_reading_keys(
    session: Session,
    report_context_rows: list[ReportContextRow],
    stage_lines: list[BillStageLineRow],
) -> frozenset[tuple[str, int]]:
    order_lines = [
        stage_line
        for stage_line in stage_lines
        if stage_line.stage == BillStage.SECOND_READING_ORDER
    ]
    if not order_lines:
        return frozenset()
    report_ids = [row.id for row in report_context_rows]
    bill_ids = sorted(
        {
            bill_report_row.bill_id
            for bill_report_row in CRUDBillReport(
                session
            ).get_sitting_date_report_type_rows_by_report_ids(report_ids)
        }
    )
    bill_report_rows = CRUDBillReport(
        session
    ).get_sitting_date_report_type_rows_by_bill_ids(bill_ids)
    sprs_report_id_to_sitting_date = {
        bill_report_row.sprs_report_id: bill_report_row.sitting_date
        for bill_report_row in bill_report_rows
    }
    all_order_lines = CRUDBillStageLine(session).get_rows_by_sprs_report_ids(
        sorted(sprs_report_id_to_sitting_date)
    )
    bill_id_to_order_keys: defaultdict[int, list[tuple[datetime, str, int]]] = (
        defaultdict(list)
    )
    sprs_report_id_to_bill_ids: defaultdict[str, list[int]] = defaultdict(list)
    for bill_report_row in bill_report_rows:
        sprs_report_id_to_bill_ids[bill_report_row.sprs_report_id].append(
            bill_report_row.bill_id
        )
    for stage_line in all_order_lines:
        if stage_line.stage != BillStage.SECOND_READING_ORDER:
            continue
        for bill_id in sprs_report_id_to_bill_ids[stage_line.sprs_report_id]:
            bill_id_to_order_keys[bill_id].append(
                (
                    sprs_report_id_to_sitting_date[stage_line.sprs_report_id],
                    stage_line.sprs_report_id,
                    stage_line.ordinal,
                )
            )
    return frozenset(
        (sprs_report_id, ordinal)
        for _, sprs_report_id, ordinal in map(min, bill_id_to_order_keys.values())
    )


def _build_report_credits(
    report_context_row: ReportContextRow,
    rows: list[SpeechOrdinalKindRow],
    stage_lines: list[BillStageLineRow],
    first_second_reading_keys: frozenset[tuple[str, int]],
    adjournment_section_keys: frozenset[tuple[str, str]],
    adjournment_sequence_starts: dict[str, int],
    speaker_resolution: SpeakerResolution,
) -> list[PutForwardCredit]:
    context = ReportContext(
        report_context_row.report_id,
        report_context_row.parliament_number,
        report_context_row.sitting_date,
        report_context_row.title,
    )
    credits: list[PutForwardCredit] = []
    has_first_reading = False
    for stage_line in stage_lines:
        if stage_line.stage == BillStage.FIRST_READING:
            has_first_reading = True
            credits.extend(
                read_first_reading_credits(
                    stage_line, rows, context, speaker_resolution
                )
            )
        if (
            stage_line.stage == BillStage.SECOND_READING_ORDER
            and (stage_line.sprs_report_id, stage_line.ordinal)
            in first_second_reading_keys
        ):
            credits.extend(
                read_second_reading_mover_credit(
                    rows, stage_line.ordinal, context, speaker_resolution
                )
            )
    is_titled_adjournment_motion = (
        report_context_row.title.strip().lower() in _ADJOURNMENT_MOTION_TITLES
    )
    is_after_adjournment_motion = (
        report_context_row.report_type == ReportType.MOTION
        and not is_titled_adjournment_motion
        and is_after_adjournment_report(
            report_context_row.report_id, adjournment_sequence_starts
        )
    )
    if not is_after_adjournment_motion and (
        report_context_row.report_type in _MOTION_READ_REPORT_TYPES
        or (report_context_row.report_type == ReportType.BILL and not credits)
    ):
        credits.extend(
            read_motion_credits(rows, context, speaker_resolution, has_first_reading)
        )
    is_adjournment_section_motion = (
        report_context_row.report_type == ReportType.MOTION
        and not is_titled_adjournment_motion
        and not is_resumed_report(rows)
        and (
            is_after_adjournment_motion
            or (
                not credits
                and get_sitting_section_key(report_context_row.report_id)
                in adjournment_section_keys
            )
        )
    )
    if (
        report_context_row.report_type == ReportType.ADJOURNMENT_MATTER
        or is_adjournment_section_motion
    ):
        credits.extend(
            read_adjournment_matter_credit(
                rows,
                context,
                speaker_resolution,
                get_ministerial_speaker_ids(
                    context.sitting_date, speaker_resolution.office_holder_index
                ),
            )
        )
    return credits


def _get_adjournment_section_keys(
    adjournment_sprs_report_ids: list[str],
) -> frozenset[tuple[str, str]]:
    return frozenset(
        section_key
        for section_key in map(get_sitting_section_key, adjournment_sprs_report_ids)
        if section_key is not None
    )


def _get_adjournment_sequence_starts(
    adjournment_sprs_report_ids: list[str],
) -> dict[str, int]:
    sequence_starts: dict[str, int] = {}
    for sequence_key in map(get_sitting_sequence_key, adjournment_sprs_report_ids):
        if sequence_key is None:
            continue
        file_number, report_number = sequence_key
        sequence_starts[file_number] = min(
            report_number, sequence_starts.get(file_number, report_number)
        )
    return sequence_starts


def _build_planned_rows(
    session: Session,
    report_ids: list[int],
) -> PutForwardPlan:
    speaker_resolution = _build_speaker_resolution(session)
    adjournment_sprs_report_ids = CRUDReport(session).get_sprs_report_ids_by_titles(
        ReportType.MOTION, _ADJOURNMENT_MOTION_TITLES
    )
    adjournment_section_keys = _get_adjournment_section_keys(
        adjournment_sprs_report_ids
    )
    adjournment_sequence_starts = _get_adjournment_sequence_starts(
        adjournment_sprs_report_ids
    )
    sprs_report_id_to_hand_kept: defaultdict[str, list[HandKeptPutForward]] = (
        defaultdict(list)
    )
    for hand_kept in get_hand_kept_put_forwards():
        sprs_report_id_to_hand_kept[hand_kept.sprs_report_id].append(hand_kept)
    sprs_report_ids: list[str] = []
    put_forwards: list[PutForward] = []
    sorted_report_ids = sorted(report_ids)
    for start in range(0, len(sorted_report_ids), _REPORT_BATCH):
        batch_report_ids = sorted_report_ids[start : start + _REPORT_BATCH]
        report_context_rows = CRUDReport(session).get_context_rows_by_ids(
            batch_report_ids
        )
        sprs_report_ids.extend(row.report_id for row in report_context_rows)
        report_id_to_rows: defaultdict[int, list[SpeechOrdinalKindRow]] = defaultdict(
            list
        )
        for speech_row in CRUDSpeech(session).get_ordinal_kind_rows_by_report_ids(
            batch_report_ids
        ):
            report_id_to_rows[speech_row.report_id].append(speech_row)
        stage_lines = CRUDBillStageLine(session).get_rows_by_sprs_report_ids(
            [row.report_id for row in report_context_rows]
        )
        sprs_report_id_to_stage_lines: defaultdict[str, list[BillStageLineRow]] = (
            defaultdict(list)
        )
        for stage_line in stage_lines:
            sprs_report_id_to_stage_lines[stage_line.sprs_report_id].append(stage_line)
        first_second_reading_keys = _get_first_second_reading_keys(
            session, report_context_rows, stage_lines
        )
        for report_context_row in report_context_rows:
            rows = report_id_to_rows[report_context_row.id]
            credits = _build_report_credits(
                report_context_row,
                rows,
                sprs_report_id_to_stage_lines[report_context_row.report_id],
                first_second_reading_keys,
                adjournment_section_keys,
                adjournment_sequence_starts,
                speaker_resolution,
            )
            hand_kept_entries = sprs_report_id_to_hand_kept[
                report_context_row.report_id
            ]
            credits = _link_hand_kept_speakers(
                credits,
                [
                    hand_kept
                    for hand_kept in hand_kept_entries
                    if hand_kept.extract is None
                ],
                report_context_row.parliament_number,
                speaker_resolution,
            )
            credits.extend(
                _get_hand_kept_credit(hand_kept, rows)
                for hand_kept in hand_kept_entries
                if hand_kept.extract is not None
            )
            put_forwards.extend(
                PutForward(
                    kind=credit.kind,
                    role=credit.role,
                    rule=credit.rule,
                    printed_name=credit.printed_name,
                    on_behalf_of=credit.on_behalf_of,
                    extract=_get_extract(
                        credit,
                        sprs_report_id_to_hand_kept,
                        report_context_row.report_id,
                    ),
                    ordinal=credit.ordinal,
                    sprs_report_id=report_context_row.report_id,
                    speaker_id=credit.speaker_id,
                )
                for credit in credits
            )
    return PutForwardPlan(sprs_report_ids, put_forwards)


def _get_extract(
    credit: PutForwardCredit,
    sprs_report_id_to_hand_kept: dict[str, list[HandKeptPutForward]],
    sprs_report_id: str,
) -> Optional[str]:
    return next(
        (
            hand_kept.extract
            for hand_kept in sprs_report_id_to_hand_kept[sprs_report_id]
            if hand_kept.extract is not None
            and hand_kept.ordinal == credit.ordinal
            and hand_kept.kind == credit.kind
        ),
        None,
    )


def get_put_forward_plan(session: Session) -> PutForwardPlan:
    return _build_planned_rows(
        session,
        CRUDReport(session).get_ids_by_report_types(_PUT_FORWARD_REPORT_TYPES),
    )


def get_report_put_forward_plan(
    session: Session, report_ids: list[int]
) -> PutForwardPlan:
    report_context_rows = CRUDReport(session).get_context_rows_by_ids(report_ids)
    typed_report_ids = [
        row.id
        for row in report_context_rows
        if row.report_type in _PUT_FORWARD_REPORT_TYPES
    ]
    if not typed_report_ids:
        return PutForwardPlan([], [])
    return _build_planned_rows(session, typed_report_ids)


def get_put_forward_counts(
    put_forwards: list[PutForward] | list[PutForwardRow],
) -> PutForwardCounts:
    return PutForwardCounts(
        Counter(
            (put_forward.kind, put_forward.role, put_forward.rule)
            for put_forward in put_forwards
        )
    )


def _validate_can_commit_counts(
    planned_counts: PutForwardCounts, stored_counts: PutForwardCounts
) -> None:
    if stored_counts != planned_counts:
        raise HansardWriteCheckError(
            f"Stored put forwards by kind, role and rule {dict(stored_counts.kind_role_rule_to_count)}, the plan has {dict(planned_counts.kind_role_rule_to_count)}"
        )


def write_put_forward_plan(session: Session, plan: PutForwardPlan) -> None:
    stored_count = len(CRUDPutForward(session).get_rows())
    deleted_count = CRUDPutForward(session).delete_all()
    if deleted_count != stored_count:
        raise HansardWriteCheckError(
            f"Deleted {deleted_count} put forwards, read {stored_count}"
        )
    CRUDPutForward(session).add_many(plan.put_forwards)
    _validate_can_commit_counts(
        get_put_forward_counts(plan.put_forwards),
        get_put_forward_counts(CRUDPutForward(session).get_rows()),
    )


def write_report_put_forward_plan(session: Session, plan: PutForwardPlan) -> None:
    for start in range(0, len(plan.sprs_report_ids), _REPORT_BATCH):
        batch_sprs_report_ids = plan.sprs_report_ids[start : start + _REPORT_BATCH]
        stored_count = len(
            CRUDPutForward(session).get_rows_by_sprs_report_ids(batch_sprs_report_ids)
        )
        deleted_count = CRUDPutForward(session).delete_by_sprs_report_ids(
            batch_sprs_report_ids
        )
        if deleted_count != stored_count:
            raise HansardWriteCheckError(
                f"Deleted {deleted_count} put forwards, read {stored_count}"
            )
    CRUDPutForward(session).add_many(plan.put_forwards)
    stored_rows: list[PutForwardRow] = []
    for start in range(0, len(plan.sprs_report_ids), _REPORT_BATCH):
        stored_rows.extend(
            CRUDPutForward(session).get_rows_by_sprs_report_ids(
                plan.sprs_report_ids[start : start + _REPORT_BATCH]
            )
        )
    _validate_can_commit_counts(
        get_put_forward_counts(plan.put_forwards), get_put_forward_counts(stored_rows)
    )


# NOTE: inserts only, because the refresh role has no DELETE grant, and a report whose rows are stored is skipped so a rerun adds nothing
def populate_put_forward(session: Session, report_ids: list[int]) -> None:
    plan = get_report_put_forward_plan(session, report_ids)
    stored_sprs_report_ids = {
        stored_row.sprs_report_id
        for start in range(0, len(plan.sprs_report_ids), _REPORT_BATCH)
        for stored_row in CRUDPutForward(session).get_rows_by_sprs_report_ids(
            plan.sprs_report_ids[start : start + _REPORT_BATCH]
        )
    }
    new_put_forwards = [
        put_forward
        for put_forward in plan.put_forwards
        if put_forward.sprs_report_id not in stored_sprs_report_ids
    ]
    CRUDPutForward(session).add_many(new_put_forwards)
    logger.info(
        f"Put forwards: read {len(plan.sprs_report_ids)} reports, added {len(new_put_forwards)} rows"
    )
