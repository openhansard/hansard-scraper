from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time

from sqlmodel import Session

from crud.minutes import CRUDMinutes
from crud.minutes_recorded_dissent import CRUDMinutesRecordedDissent
from crud.recorded_dissent import CRUDRecordedDissent
from crud.recorded_dissent_member import CRUDRecordedDissentMember
from crud.report import CRUDReport
from database.minutes import Minutes
from database.minutes_recorded_dissent import MinutesRecordedDissent
from database.recorded_dissent import RecordedDissent
from database.recorded_dissent_member import RecordedDissentMember
from enums import (
    DivisionListStatus,
    DivisionQuestionSource,
    MinutesRecordedDissentPairing,
    MinutesStatus,
    RecordedDissentChoice,
    RecordedDissentSource,
)
from exceptions import HansardWriteCheckError
from logs import logger
from populate.minutes_divisions import MinutesStatusNote
from populate.recorded_dissents import (
    build_members,
    build_planned_members,
    build_vote_name_lookups,
    get_validated_recorded_dissent_id,
)
from populate.sitting_attendees import get_sitting_date_to_attendees
from schemas.minutes_recorded_dissent_plan import (
    MinutesRecordedDissentPlan,
    PlannedMinutesRecordedDissent,
    PlannedUnreadMinutesMention,
)
from services.minutes_dissent_report import (
    SittingReport,
    get_minutes_dissent_sprs_report_id,
)
from services.minutes_recorded_dissent import (
    ParsedMinutesRecordedDissent,
    get_minutes_lines,
    get_minutes_recorded_dissents,
)
from services.recorded_dissent_pairing import (
    PairableHansardDissent,
    PairableMinutesDissent,
    get_recorded_dissent_pairings,
)
from services.speaker_link import VoteNameLookups

_MINUTES_BATCH = 50


@dataclass(frozen=True)
class _ParsedMinutes:
    minutes_id: int
    sitting_date: date
    parliament_number: int
    lines: list[str]
    recorded_dissents: list[ParsedMinutesRecordedDissent]


def _is_readable(minutes: Minutes) -> bool:
    if minutes.extracted_text is None:
        return False
    if minutes.status == MinutesStatus.TEXT_STORED:
        return True
    return (
        minutes.status == MinutesStatus.NEEDS_REVIEW
        and minutes.status_note in MinutesStatusNote
    )


def _get_pairable_hansard_dissents(
    session: Session, sitting_dates: list[date]
) -> list[PairableHansardDissent]:
    recorded_dissents = CRUDRecordedDissent(session).get_by_sitting_dates_and_source(
        sitting_dates, RecordedDissentSource.HANSARD
    )
    sprs_report_id_to_report = {
        report.report_id: report
        for report in CRUDReport(session).get_by_report_ids(
            sorted(
                {
                    recorded_dissent.sprs_report_id
                    for recorded_dissent in recorded_dissents
                    if recorded_dissent.sprs_report_id is not None
                }
            )
        )
    }
    return [
        PairableHansardDissent(
            recorded_dissent_id=recorded_dissent.id,
            sitting_date=recorded_dissent.sitting_date,
            choice=recorded_dissent.choice,
            sprs_report_id=recorded_dissent.sprs_report_id,
            printed_place=sprs_report_id_to_report[
                recorded_dissent.sprs_report_id
            ].printed_place,
            speech_number=sprs_report_id_to_report[
                recorded_dissent.sprs_report_id
            ].speech_number,
            speech_ordinal=recorded_dissent.speech_ordinal,
            question_text=recorded_dissent.question_text,
            question_referred_text=recorded_dissent.question_referred_text,
        )
        for recorded_dissent in recorded_dissents
        if recorded_dissent.id is not None
        and recorded_dissent.sprs_report_id is not None
        and recorded_dissent.speech_ordinal is not None
    ]


def _plan_minutes_batch(
    session: Session, batch_minutes: list[Minutes], name_lookups: VoteNameLookups
) -> MinutesRecordedDissentPlan:
    sitting_date_to_parliament_numbers: defaultdict[date, set[int]] = defaultdict(set)
    sitting_date_to_reports: defaultdict[date, list[SittingReport]] = defaultdict(list)
    for report in CRUDReport(session).get_by_sitting_dates(
        [
            datetime.combine(sitting_date, time.min)
            for sitting_date in sorted(
                {minutes.sitting_date for minutes in batch_minutes}
            )
        ]
    ):
        sitting_date_to_parliament_numbers[report.sitting_date.date()].add(
            report.parliament_number
        )
        sitting_date_to_reports[report.sitting_date.date()].append(
            SittingReport(report.report_id, report.title, report.printed_place)
        )
    sitting_date_to_attendees = get_sitting_date_to_attendees(
        session, [minutes.sitting_date for minutes in batch_minutes]
    )
    minutes_ids: list[int] = []
    unread_mentions: list[PlannedUnreadMinutesMention] = []
    parsed_by_minutes: list[_ParsedMinutes] = []
    for minutes in batch_minutes:
        if minutes.id is None or minutes.extracted_text is None:
            raise HansardWriteCheckError(
                f"The minutes of {minutes.sitting_date} have no id or no text"
            )
        parliament_numbers = sitting_date_to_parliament_numbers[minutes.sitting_date]
        if len(parliament_numbers) != 1:
            logger.info(
                f"Minutes recorded dissents: skipped minutes {minutes.id}, {len(parliament_numbers)} Parliament numbers in the reports of {minutes.sitting_date}"
            )
            continue
        minutes_ids.append(minutes.id)
        minutes_text_dissents = get_minutes_recorded_dissents(minutes.extracted_text)
        unread_mentions.extend(
            PlannedUnreadMinutesMention(
                minutes_id=minutes.id,
                sitting_date=minutes.sitting_date,
                printed_text=printed_text,
            )
            for printed_text in minutes_text_dissents.unread_mentions
        )
        parsed_by_minutes.append(
            _ParsedMinutes(
                minutes.id,
                minutes.sitting_date,
                next(iter(parliament_numbers)),
                get_minutes_lines(minutes.extracted_text),
                minutes_text_dissents.recorded_dissents,
            )
        )
    pairings = get_recorded_dissent_pairings(
        _get_pairable_hansard_dissents(
            session,
            sorted(
                {parsed_minutes.sitting_date for parsed_minutes in parsed_by_minutes}
            ),
        ),
        [
            PairableMinutesDissent(
                parsed_minutes.sitting_date,
                parsed_dissent.ordinal,
                parsed_dissent.choice,
                parsed_dissent.question_text,
                parsed_dissent.printed_decision,
            )
            for parsed_minutes in parsed_by_minutes
            for parsed_dissent in parsed_minutes.recorded_dissents
        ],
    )
    sitting_date_and_ordinal_to_pairing = {
        (pairing.sitting_date, pairing.minutes_ordinal): pairing for pairing in pairings
    }
    return MinutesRecordedDissentPlan(
        minutes_ids=minutes_ids,
        minutes_recorded_dissents=[
            PlannedMinutesRecordedDissent(
                minutes_id=parsed_minutes.minutes_id,
                sitting_date=parsed_minutes.sitting_date,
                parliament_number=parsed_minutes.parliament_number,
                ordinal=parsed_dissent.ordinal,
                choice=parsed_dissent.choice,
                printed_decision=parsed_dissent.printed_decision,
                question_text=parsed_dissent.question_text,
                printed_count=parsed_dissent.printed_count,
                printed_list=parsed_dissent.printed_list,
                list_status=parsed_dissent.list_status,
                pairing=sitting_date_and_ordinal_to_pairing[
                    (parsed_minutes.sitting_date, parsed_dissent.ordinal)
                ].pairing,
                recorded_dissent_id=sitting_date_and_ordinal_to_pairing[
                    (parsed_minutes.sitting_date, parsed_dissent.ordinal)
                ].recorded_dissent_id,
                sprs_report_id=(
                    get_minutes_dissent_sprs_report_id(
                        parsed_minutes.lines[: parsed_dissent.decision_line_index],
                        sitting_date_to_reports[parsed_minutes.sitting_date],
                    )
                    if sitting_date_and_ordinal_to_pairing[
                        (parsed_minutes.sitting_date, parsed_dissent.ordinal)
                    ].recorded_dissent_id
                    is None
                    else None
                ),
                members=build_planned_members(
                    parsed_dissent.printed_names,
                    parsed_dissent.choice,
                    parsed_minutes.parliament_number,
                    sitting_date_to_attendees[parsed_minutes.sitting_date],
                    name_lookups,
                ),
            )
            for parsed_minutes in parsed_by_minutes
            for parsed_dissent in parsed_minutes.recorded_dissents
        ],
        unread_mentions=unread_mentions,
    )


def get_minutes_recorded_dissent_plan(
    session: Session, minutes_ids: list[int]
) -> MinutesRecordedDissentPlan:
    name_lookups = build_vote_name_lookups(session)
    planned_minutes_ids: list[int] = []
    minutes_recorded_dissents: list[PlannedMinutesRecordedDissent] = []
    unread_mentions: list[PlannedUnreadMinutesMention] = []
    sorted_minutes_ids = sorted(minutes_ids)
    for start in range(0, len(sorted_minutes_ids), _MINUTES_BATCH):
        batch_minutes = [
            minutes
            for minutes in CRUDMinutes(session).get_by_ids(
                sorted_minutes_ids[start : start + _MINUTES_BATCH]
            )
            if _is_readable(minutes)
        ]
        batch_plan = _plan_minutes_batch(session, batch_minutes, name_lookups)
        planned_minutes_ids.extend(batch_plan.minutes_ids)
        minutes_recorded_dissents.extend(batch_plan.minutes_recorded_dissents)
        unread_mentions.extend(batch_plan.unread_mentions)
    return MinutesRecordedDissentPlan(
        minutes_ids=planned_minutes_ids,
        minutes_recorded_dissents=minutes_recorded_dissents,
        unread_mentions=unread_mentions,
    )


def get_choice_status_and_pairing_counts(
    minutes_recorded_dissents: list[PlannedMinutesRecordedDissent],
) -> Counter[
    tuple[RecordedDissentChoice, DivisionListStatus, MinutesRecordedDissentPairing]
]:
    return Counter(
        (planned.choice, planned.list_status, planned.pairing)
        for planned in minutes_recorded_dissents
    )


def get_minutes_member_link_counts(
    minutes_recorded_dissents: list[PlannedMinutesRecordedDissent],
) -> Counter[tuple[RecordedDissentChoice, bool]]:
    return Counter(
        (planned.choice, member.speaker_id is not None)
        for planned in minutes_recorded_dissents
        for member in planned.members
    )


def _build_minutes_only_recorded_dissent(
    planned: PlannedMinutesRecordedDissent,
) -> RecordedDissent:
    return RecordedDissent(
        sitting_date=planned.sitting_date,
        parliament_number=planned.parliament_number,
        report_dissent_number=None,
        speech_ordinal=None,
        source=RecordedDissentSource.MINUTES,
        choice=planned.choice,
        list_status=DivisionListStatus.NOT_PRINTED,
        printed_list=None,
        question_source=DivisionQuestionSource.NOT_READ,
        sprs_report_id=planned.sprs_report_id,
    )


def _validate_can_commit_minutes_recorded_dissents(
    session: Session, plan: MinutesRecordedDissentPlan
) -> None:
    stored_rows = CRUDMinutesRecordedDissent(session).get_rows_by_minutes_ids(
        plan.minutes_ids
    )
    stored_counts = Counter(
        (stored_row.choice, stored_row.list_status, stored_row.pairing)
        for stored_row in stored_rows
    )
    if stored_counts != get_choice_status_and_pairing_counts(
        plan.minutes_recorded_dissents
    ):
        raise HansardWriteCheckError(
            "The stored minutes recorded dissents by choice, list status and pairing differ from the plan"
        )
    recorded_dissent_id_to_choice = {
        stored_row.recorded_dissent_id: stored_row.choice for stored_row in stored_rows
    }
    stored_member_counts = Counter(
        (
            recorded_dissent_id_to_choice[member_row.recorded_dissent_id],
            member_row.speaker_id is not None,
        )
        for member_row in CRUDRecordedDissentMember(
            session
        ).get_rows_by_recorded_dissent_ids_and_list_source(
            sorted(recorded_dissent_id_to_choice), RecordedDissentSource.MINUTES
        )
    )
    planned_member_counts = get_minutes_member_link_counts(
        plan.minutes_recorded_dissents
    )
    if stored_member_counts != planned_member_counts:
        raise HansardWriteCheckError(
            f"The stored minutes dissent members by choice and link {dict(stored_member_counts)} differ from the plan {dict(planned_member_counts)}"
        )


def _insert_minutes_recorded_dissents(
    session: Session, plan: MinutesRecordedDissentPlan
) -> int:
    planned_minutes_only = [
        planned
        for planned in plan.minutes_recorded_dissents
        if planned.recorded_dissent_id is None
    ]
    minutes_only_recorded_dissents = [
        _build_minutes_only_recorded_dissent(planned)
        for planned in planned_minutes_only
    ]
    CRUDRecordedDissent(session).add_many(minutes_only_recorded_dissents)
    minutes_id_and_ordinal_to_new_id = {
        (planned.minutes_id, planned.ordinal): get_validated_recorded_dissent_id(added)
        for planned, added in zip(
            planned_minutes_only, minutes_only_recorded_dissents, strict=True
        )
    }
    minutes_recorded_dissents: list[MinutesRecordedDissent] = []
    members: list[RecordedDissentMember] = []
    for planned in plan.minutes_recorded_dissents:
        recorded_dissent_id = (
            planned.recorded_dissent_id
            if planned.recorded_dissent_id is not None
            else minutes_id_and_ordinal_to_new_id[(planned.minutes_id, planned.ordinal)]
        )
        minutes_recorded_dissents.append(
            MinutesRecordedDissent(
                ordinal=planned.ordinal,
                choice=planned.choice,
                printed_decision=planned.printed_decision,
                question_text=planned.question_text,
                printed_count=planned.printed_count,
                printed_list=planned.printed_list,
                list_status=planned.list_status,
                pairing=planned.pairing,
                minutes_id=planned.minutes_id,
                recorded_dissent_id=recorded_dissent_id,
            )
        )
        members.extend(
            build_members(
                planned.members, RecordedDissentSource.MINUTES, recorded_dissent_id
            )
        )
    CRUDMinutesRecordedDissent(session).add_many(minutes_recorded_dissents)
    CRUDRecordedDissentMember(session).add_many(members)
    _validate_can_commit_minutes_recorded_dissents(session, plan)
    return (
        len(minutes_only_recorded_dissents)
        + len(minutes_recorded_dissents)
        + len(members)
    )


def _delete_stored_minutes_recorded_dissents(
    session: Session, minutes_ids: list[int]
) -> None:
    stored_rows = CRUDMinutesRecordedDissent(session).get_rows_by_minutes_ids(
        minutes_ids
    )
    recorded_dissent_ids = sorted(
        {stored_row.recorded_dissent_id for stored_row in stored_rows}
    )
    stored_member_count = len(
        CRUDRecordedDissentMember(
            session
        ).get_rows_by_recorded_dissent_ids_and_list_source(
            recorded_dissent_ids, RecordedDissentSource.MINUTES
        )
    )
    deleted_member_count = CRUDRecordedDissentMember(
        session
    ).delete_by_recorded_dissent_ids_and_list_source(
        recorded_dissent_ids, RecordedDissentSource.MINUTES
    )
    if deleted_member_count != stored_member_count:
        raise HansardWriteCheckError(
            f"Deleted {deleted_member_count} minutes dissent members, read {stored_member_count}"
        )
    deleted_row_count = CRUDMinutesRecordedDissent(session).delete_by_minutes_ids(
        minutes_ids
    )
    if deleted_row_count != len(stored_rows):
        raise HansardWriteCheckError(
            f"Deleted {deleted_row_count} minutes recorded dissents, read {len(stored_rows)}"
        )
    minutes_only_ids = [
        recorded_dissent.id
        for recorded_dissent in CRUDRecordedDissent(session).get_by_ids(
            recorded_dissent_ids
        )
        if recorded_dissent.id is not None
        and recorded_dissent.source == RecordedDissentSource.MINUTES
    ]
    deleted_count = CRUDRecordedDissent(session).delete_by_ids(minutes_only_ids)
    if deleted_count != len(minutes_only_ids):
        raise HansardWriteCheckError(
            f"Deleted {deleted_count} minutes-only recorded dissents, planned {len(minutes_only_ids)}"
        )


def write_minutes_recorded_dissent_plan(
    session: Session, plan: MinutesRecordedDissentPlan
) -> None:
    for start in range(0, len(plan.minutes_ids), _MINUTES_BATCH):
        _delete_stored_minutes_recorded_dissents(
            session, plan.minutes_ids[start : start + _MINUTES_BATCH]
        )
    _insert_minutes_recorded_dissents(session, plan)


# NOTE: inserts only, because the refresh role has no DELETE grant; a minutes file the daily job reads for the first time has no stored rows
def populate_minutes_recorded_dissents(session: Session, minutes_id: int) -> None:
    plan = get_minutes_recorded_dissent_plan(session, [minutes_id])
    for unread_mention in plan.unread_mentions:
        logger.info(
            f"Minutes recorded dissents: minutes {minutes_id} mentions a dissent not read: {unread_mention.printed_text[:200]!r}"
        )
    if not plan.minutes_recorded_dissents:
        return
    added_count = _insert_minutes_recorded_dissents(session, plan)
    logger.info(
        f"Minutes recorded dissents: added {added_count} rows for minutes {minutes_id}"
    )
