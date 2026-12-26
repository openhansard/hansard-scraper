from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Optional, Sequence

from sqlmodel import Session

from crud.division import CRUDDivision
from crud.minutes_recorded_dissent import CRUDMinutesRecordedDissent
from crud.recorded_dissent import CRUDRecordedDissent
from crud.recorded_dissent_member import CRUDRecordedDissentMember
from crud.report import CRUDReport, ReportDivisionRow
from crud.speaker import CRUDSpeaker
from crud.speech import CRUDSpeech, SpeechOrdinalTranscriptRow, SpeechParseRow
from database.recorded_dissent import RecordedDissent
from database.recorded_dissent_member import RecordedDissentMember
from enums import (
    DivisionListStatus,
    DivisionVoteChoice,
    RecordedDissentChoice,
    RecordedDissentSource,
    SpeechKind,
)
from exceptions import HansardWriteCheckError
from logs import logger
from populate.sitting_attendees import get_sitting_date_to_attendees
from schemas.recorded_dissent_plan import (
    PlannedRecordedDissent,
    PlannedRecordedDissentMember,
    PlannedUnreadDissentRow,
    RecordedDissentPlan,
)
from services.attendance import build_inverted_name_to_canonical, build_speaker_lookups
from services.division_question import get_recorded_dissent_question
from services.recorded_dissent import (
    LINE_FILTER_PATTERN,
    get_recorded_dissent_line,
    get_requested_choice,
)
from services.speaker_link import (
    ResolvedVoteName,
    VoteNameLookups,
    resolve_by_attendance_list,
    resolve_vote_speaker,
)
from utils.data_files import get_person_name_spellings
from utils.division_vote_name import (
    ParsedVoteName,
    get_name_to_resolve,
    get_name_words,
)
from utils.names import strip_title
from utils.near_miss_name import SittingAttendees
from utils.recorded_dissent_update import RecordedDissentUpdate

_REPORT_BATCH = 500
_LINE_KINDS = (SpeechKind.PROCEDURAL, SpeechKind.CHAMBER_EVENT)
# NOTE: the vote name resolver takes a side; it reads only the printed name, so the side never changes a link
_CHOICE_TO_VOTE_CHOICE = {
    RecordedDissentChoice.DISSENT: DivisionVoteChoice.NO,
    RecordedDissentChoice.ABSTENTION: DivisionVoteChoice.ABSTAIN,
}


@dataclass(frozen=True)
class RecordedDissentMatch:
    recorded_dissent_updates: list[RecordedDissentUpdate]
    recorded_dissents_to_add: list[PlannedRecordedDissent]
    recorded_dissent_ids_to_delete: list[int]
    recorded_dissent_id_to_members: dict[int, list[PlannedRecordedDissentMember]]
    changed_list_ids: list[int]


def build_vote_name_lookups(session: Session) -> VoteNameLookups:
    speakers = CRUDSpeaker(session).get_all()
    name_parliament_number_to_speaker_count = Counter(
        (speaker.name, speaker.parliament_number) for speaker in speakers
    )
    return VoteNameLookups(
        speaker_lookups=build_speaker_lookups(speakers, get_person_name_spellings()),
        inverted_name_to_canonical=build_inverted_name_to_canonical(
            speakers, get_person_name_spellings()
        ),
        name_parliament_number_to_speaker_id={
            (speaker.name, speaker.parliament_number): speaker.id
            for speaker in speakers
            if speaker.id is not None
            and name_parliament_number_to_speaker_count[
                (speaker.name, speaker.parliament_number)
            ]
            == 1
        },
        speaker_id_to_person_id={
            speaker.id: speaker.person_id
            for speaker in speakers
            if speaker.id is not None
        },
        speaker_id_to_party={
            speaker.id: speaker.party for speaker in speakers if speaker.id is not None
        },
        speaker_id_to_name_words={
            speaker.id: get_name_words(speaker.name)
            for speaker in speakers
            if speaker.id is not None
        },
    )


# NOTE: a dissent list prints each name with its title ("Ms Sylvia Lim", "Assoc Prof Jamus Jerome Lim"), which the vote tiers do not strip
def get_dissent_name_to_resolve(printed_name: str) -> str:
    return strip_title(get_name_to_resolve(printed_name))


def build_planned_members(
    printed_names: list[str],
    choice: RecordedDissentChoice,
    parliament_number: int,
    sitting_attendees: SittingAttendees,
    name_lookups: VoteNameLookups,
) -> list[PlannedRecordedDissentMember]:
    resolved_names = resolve_by_attendance_list(
        [
            ResolvedVoteName(
                name=ParsedVoteName(
                    ordinal, printed_name, _CHOICE_TO_VOTE_CHOICE[choice]
                ),
                name_to_resolve=get_dissent_name_to_resolve(printed_name),
                vote_speaker_match=resolve_vote_speaker(
                    get_dissent_name_to_resolve(printed_name),
                    parliament_number,
                    name_lookups.speaker_lookups,
                    name_lookups.inverted_name_to_canonical,
                    name_lookups.name_parliament_number_to_speaker_id,
                    name_lookups.speaker_id_to_person_id,
                ),
            )
            for ordinal, printed_name in enumerate(printed_names, start=1)
        ],
        parliament_number,
        sitting_attendees,
        name_lookups,
    )
    return [
        PlannedRecordedDissentMember(
            ordinal=resolved_name.name.ordinal,
            printed_name=resolved_name.name.printed_name,
            speaker_id=(
                None
                if resolved_name.vote_speaker_match is None
                else resolved_name.vote_speaker_match.speaker_id
            ),
            name_rule=(
                None
                if resolved_name.vote_speaker_match is None
                else resolved_name.vote_speaker_match.name_rule
            ),
        )
        for resolved_name in resolved_names
    ]


def get_choice_and_link_counts(
    recorded_dissents: Sequence[PlannedRecordedDissent],
) -> Counter[tuple[RecordedDissentChoice, bool]]:
    return Counter(
        (recorded_dissent.choice, member.speaker_id is not None)
        for recorded_dissent in recorded_dissents
        for member in recorded_dissent.members
    )


def _get_previous_anchor_ordinal(
    dissent_ordinal: int,
    previous_dissent_ordinal: Optional[int],
    division_ordinals: list[int],
) -> Optional[int]:
    return max(
        (
            ordinal
            for ordinal in (
                previous_dissent_ordinal,
                *(
                    division_ordinal
                    for division_ordinal in division_ordinals
                    if division_ordinal < dissent_ordinal
                ),
            )
            if ordinal is not None
        ),
        default=None,
    )


# NOTE: when only talk stands between two lists of one choice, the Chair took the same list again to add a Member who had not raised a hand, so the later list stands for both
def _is_list_taken_again(
    previous_recorded_dissent: PlannedRecordedDissent,
    choice: RecordedDissentChoice,
    line_ordinal: int,
    speech_parse_rows: list[SpeechParseRow],
) -> bool:
    return previous_recorded_dissent.choice == choice and all(
        speech_parse_row.kind == SpeechKind.SPEECH
        for speech_parse_row in speech_parse_rows
        if previous_recorded_dissent.speech_ordinal
        < speech_parse_row.ordinal
        < line_ordinal
    )


def _plan_report(
    report_row: ReportDivisionRow,
    line_rows: list[SpeechOrdinalTranscriptRow],
    speech_parse_rows: list[SpeechParseRow],
    division_ordinals: list[int],
    sitting_attendees: SittingAttendees,
    name_lookups: VoteNameLookups,
) -> tuple[list[PlannedRecordedDissent], list[PlannedUnreadDissentRow]]:
    recorded_dissents: list[PlannedRecordedDissent] = []
    unread_rows: list[PlannedUnreadDissentRow] = []
    first_list_ordinal = line_rows[0].ordinal
    for line_row in line_rows:
        recorded_dissent_line = get_recorded_dissent_line(line_row.transcript)
        choice = (
            None
            if recorded_dissent_line is None
            else recorded_dissent_line.choice
            or get_requested_choice(
                [
                    speech_parse_row.transcript
                    for speech_parse_row in speech_parse_rows
                    if speech_parse_row.ordinal < line_row.ordinal
                ]
            )
        )
        if recorded_dissent_line is None or choice is None:
            unread_rows.append(
                PlannedUnreadDissentRow(
                    report_id=report_row.id,
                    sprs_report_id=report_row.report_id,
                    speech_ordinal=line_row.ordinal,
                    printed_text=line_row.transcript,
                )
            )
            continue
        if recorded_dissents and _is_list_taken_again(
            recorded_dissents[-1], choice, line_row.ordinal, speech_parse_rows
        ):
            recorded_dissents.pop()
        else:
            first_list_ordinal = line_row.ordinal
        division_question = get_recorded_dissent_question(
            speech_parse_rows,
            first_list_ordinal,
            _get_previous_anchor_ordinal(
                first_list_ordinal,
                recorded_dissents[-1].speech_ordinal if recorded_dissents else None,
                division_ordinals,
            ),
        )
        recorded_dissents.append(
            PlannedRecordedDissent(
                sprs_report_id=report_row.report_id,
                sitting_date=report_row.sitting_date.date(),
                parliament_number=report_row.parliament_number,
                report_dissent_number=len(recorded_dissents) + 1,
                speech_ordinal=line_row.ordinal,
                choice=choice,
                list_status=DivisionListStatus.STORED,
                printed_list=line_row.transcript,
                question_text=division_question.question_text,
                question_speech_ordinal=division_question.question_speech_ordinal,
                question_source=division_question.question_source,
                question_referred_text=division_question.question_referred_text,
                question_referred_speech_ordinal=division_question.question_referred_speech_ordinal,
                members=build_planned_members(
                    recorded_dissent_line.printed_names,
                    choice,
                    report_row.parliament_number,
                    sitting_attendees,
                    name_lookups,
                ),
            )
        )
    return recorded_dissents, unread_rows


def _plan_report_batch(
    session: Session, report_ids: list[int], name_lookups: VoteNameLookups
) -> tuple[list[PlannedRecordedDissent], list[PlannedUnreadDissentRow]]:
    report_id_to_line_rows: defaultdict[int, list[SpeechOrdinalTranscriptRow]] = (
        defaultdict(list)
    )
    for line_row in CRUDSpeech(
        session
    ).get_ordinal_transcript_rows_by_report_ids_and_kinds_and_transcript_regex_and_transcript_not_regexes(
        report_ids, _LINE_KINDS, LINE_FILTER_PATTERN, ()
    ):
        report_id_to_line_rows[line_row.report_id].append(line_row)
    if not report_id_to_line_rows:
        return [], []
    line_report_ids = sorted(report_id_to_line_rows)
    report_rows = CRUDReport(session).get_division_report_rows_by_ids(line_report_ids)
    report_id_to_speech_parse_rows: defaultdict[int, list[SpeechParseRow]] = (
        defaultdict(list)
    )
    for speech_parse_row in CRUDSpeech(session).get_parse_rows_by_report_ids(
        line_report_ids
    ):
        report_id_to_speech_parse_rows[speech_parse_row.report_id].append(
            speech_parse_row
        )
    sprs_report_id_to_division_ordinals: defaultdict[str, list[int]] = defaultdict(list)
    for division in CRUDDivision(session).get_by_sprs_report_ids(
        [report_row.report_id for report_row in report_rows]
    ):
        if division.sprs_report_id is not None and division.speech_ordinal is not None:
            sprs_report_id_to_division_ordinals[division.sprs_report_id].append(
                division.speech_ordinal
            )
    sitting_date_to_attendees = get_sitting_date_to_attendees(
        session, [report_row.sitting_date.date() for report_row in report_rows]
    )
    recorded_dissents: list[PlannedRecordedDissent] = []
    unread_rows: list[PlannedUnreadDissentRow] = []
    for report_row in report_rows:
        report_recorded_dissents, report_unread_rows = _plan_report(
            report_row,
            report_id_to_line_rows[report_row.id],
            report_id_to_speech_parse_rows[report_row.id],
            sprs_report_id_to_division_ordinals[report_row.report_id],
            sitting_date_to_attendees[report_row.sitting_date.date()],
            name_lookups,
        )
        recorded_dissents.extend(report_recorded_dissents)
        unread_rows.extend(report_unread_rows)
    return recorded_dissents, unread_rows


def get_recorded_dissent_plan(
    session: Session, report_ids: list[int]
) -> RecordedDissentPlan:
    name_lookups = build_vote_name_lookups(session)
    sorted_report_ids = sorted(set(report_ids))
    recorded_dissents: list[PlannedRecordedDissent] = []
    unread_rows: list[PlannedUnreadDissentRow] = []
    for start in range(0, len(sorted_report_ids), _REPORT_BATCH):
        batch_recorded_dissents, batch_unread_rows = _plan_report_batch(
            session, sorted_report_ids[start : start + _REPORT_BATCH], name_lookups
        )
        recorded_dissents.extend(batch_recorded_dissents)
        unread_rows.extend(batch_unread_rows)
    sprs_report_ids = sorted(
        report_row.report_id
        for start in range(0, len(sorted_report_ids), _REPORT_BATCH)
        for report_row in CRUDReport(session).get_division_report_rows_by_ids(
            sorted_report_ids[start : start + _REPORT_BATCH]
        )
    )
    return RecordedDissentPlan(
        report_ids=sorted_report_ids,
        sprs_report_ids=sprs_report_ids,
        recorded_dissents=recorded_dissents,
        unread_rows=unread_rows,
    )


def _build_recorded_dissent(
    planned_recorded_dissent: PlannedRecordedDissent,
) -> RecordedDissent:
    return RecordedDissent(
        sitting_date=planned_recorded_dissent.sitting_date,
        parliament_number=planned_recorded_dissent.parliament_number,
        report_dissent_number=planned_recorded_dissent.report_dissent_number,
        speech_ordinal=planned_recorded_dissent.speech_ordinal,
        source=RecordedDissentSource.HANSARD,
        choice=planned_recorded_dissent.choice,
        list_status=planned_recorded_dissent.list_status,
        printed_list=planned_recorded_dissent.printed_list,
        question_text=planned_recorded_dissent.question_text,
        question_speech_ordinal=planned_recorded_dissent.question_speech_ordinal,
        question_source=planned_recorded_dissent.question_source,
        question_referred_text=planned_recorded_dissent.question_referred_text,
        question_referred_speech_ordinal=planned_recorded_dissent.question_referred_speech_ordinal,
        sprs_report_id=planned_recorded_dissent.sprs_report_id,
    )


def build_members(
    members: list[PlannedRecordedDissentMember],
    list_source: RecordedDissentSource,
    recorded_dissent_id: int,
) -> list[RecordedDissentMember]:
    return [
        RecordedDissentMember(
            ordinal=member.ordinal,
            printed_name=member.printed_name,
            list_source=list_source,
            name_rule=member.name_rule,
            recorded_dissent_id=recorded_dissent_id,
            speaker_id=member.speaker_id,
        )
        for member in members
    ]


def get_validated_recorded_dissent_id(recorded_dissent: RecordedDissent) -> int:
    if recorded_dissent.id is None:
        raise HansardWriteCheckError("A recorded dissent was stored with no id")
    return recorded_dissent.id


def get_recorded_dissent_match(
    session: Session, plan: RecordedDissentPlan
) -> RecordedDissentMatch:
    key_to_stored = {
        (stored.sprs_report_id, stored.report_dissent_number): stored
        for stored in CRUDRecordedDissent(session).get_by_sprs_report_ids_and_source(
            plan.sprs_report_ids, RecordedDissentSource.HANSARD
        )
    }
    recorded_dissent_updates: list[RecordedDissentUpdate] = []
    recorded_dissents_to_add: list[PlannedRecordedDissent] = []
    recorded_dissent_id_to_members: dict[int, list[PlannedRecordedDissentMember]] = {}
    changed_list_ids: list[int] = []
    planned_keys: set[tuple[Optional[str], Optional[int]]] = set()
    for planned in plan.recorded_dissents:
        key = (planned.sprs_report_id, planned.report_dissent_number)
        planned_keys.add(key)
        stored = key_to_stored.get(key)
        if stored is None:
            recorded_dissents_to_add.append(planned)
            continue
        stored_id = get_validated_recorded_dissent_id(stored)
        recorded_dissent_id_to_members[stored_id] = planned.members
        if (stored.choice, stored.printed_list) != (
            planned.choice,
            planned.printed_list,
        ):
            changed_list_ids.append(stored_id)
        recorded_dissent_updates.append(
            RecordedDissentUpdate(
                id=stored_id,
                sitting_date=planned.sitting_date,
                parliament_number=planned.parliament_number,
                speech_ordinal=planned.speech_ordinal,
                choice=planned.choice,
                list_status=planned.list_status,
                printed_list=planned.printed_list,
                question_text=planned.question_text,
                question_speech_ordinal=planned.question_speech_ordinal,
                question_source=planned.question_source,
                question_referred_text=planned.question_referred_text,
                question_referred_speech_ordinal=planned.question_referred_speech_ordinal,
            )
        )
    return RecordedDissentMatch(
        recorded_dissent_updates=recorded_dissent_updates,
        recorded_dissents_to_add=recorded_dissents_to_add,
        recorded_dissent_ids_to_delete=sorted(
            get_validated_recorded_dissent_id(stored)
            for key, stored in key_to_stored.items()
            if key not in planned_keys
        ),
        recorded_dissent_id_to_members=recorded_dissent_id_to_members,
        changed_list_ids=changed_list_ids,
    )


def _validate_can_commit_recorded_dissents(
    session: Session, plan: RecordedDissentPlan
) -> None:
    stored_recorded_dissents = CRUDRecordedDissent(
        session
    ).get_by_sprs_report_ids_and_source(
        plan.sprs_report_ids, RecordedDissentSource.HANSARD
    )
    if Counter(
        (stored.choice, stored.list_status) for stored in stored_recorded_dissents
    ) != Counter(
        (planned.choice, planned.list_status) for planned in plan.recorded_dissents
    ):
        raise HansardWriteCheckError(
            "The stored recorded dissents by choice and list status differ from the plan"
        )
    stored_id_to_choice = {
        get_validated_recorded_dissent_id(stored): stored.choice
        for stored in stored_recorded_dissents
    }
    stored_member_counts = Counter(
        (
            stored_id_to_choice[member_row.recorded_dissent_id],
            member_row.speaker_id is not None,
        )
        for member_row in CRUDRecordedDissentMember(
            session
        ).get_rows_by_recorded_dissent_ids_and_list_source(
            sorted(stored_id_to_choice), RecordedDissentSource.HANSARD
        )
    )
    planned_member_counts = get_choice_and_link_counts(plan.recorded_dissents)
    if stored_member_counts != planned_member_counts:
        raise HansardWriteCheckError(
            f"The stored Hansard dissent members by choice and link {dict(stored_member_counts)} differ from the plan {dict(planned_member_counts)}"
        )


def _insert_recorded_dissents(
    session: Session, planned_recorded_dissents: list[PlannedRecordedDissent]
) -> list[RecordedDissentMember]:
    added_recorded_dissents = [
        _build_recorded_dissent(planned) for planned in planned_recorded_dissents
    ]
    CRUDRecordedDissent(session).add_many(added_recorded_dissents)
    return [
        member
        for planned, added in zip(
            planned_recorded_dissents, added_recorded_dissents, strict=True
        )
        for member in build_members(
            planned.members,
            RecordedDissentSource.HANSARD,
            get_validated_recorded_dissent_id(added),
        )
    ]


def write_recorded_dissent_plan(session: Session, plan: RecordedDissentPlan) -> None:
    recorded_dissent_match = get_recorded_dissent_match(session, plan)
    # NOTE: a row whose list changes in place may now be another event, so it is refused like a deleted row; rerun the minutes reader after the fix
    paired_rows = CRUDMinutesRecordedDissent(session).get_rows_by_recorded_dissent_ids(
        sorted(
            recorded_dissent_match.recorded_dissent_ids_to_delete
            + recorded_dissent_match.changed_list_ids
        )
    )
    if paired_rows:
        raise HansardWriteCheckError(
            f"Recorded dissents {sorted({paired_row.recorded_dissent_id for paired_row in paired_rows})} would be deleted or change their list, and minutes rows of minutes {sorted({paired_row.minutes_id for paired_row in paired_rows})} pair with them"
        )
    changed_ids = sorted(
        [
            recorded_dissent_update.id
            for recorded_dissent_update in recorded_dissent_match.recorded_dissent_updates
        ]
        + recorded_dissent_match.recorded_dissent_ids_to_delete
    )
    stored_member_count = len(
        CRUDRecordedDissentMember(
            session
        ).get_rows_by_recorded_dissent_ids_and_list_source(
            changed_ids, RecordedDissentSource.HANSARD
        )
    )
    deleted_member_count = CRUDRecordedDissentMember(
        session
    ).delete_by_recorded_dissent_ids_and_list_source(
        changed_ids, RecordedDissentSource.HANSARD
    )
    if deleted_member_count != stored_member_count:
        raise HansardWriteCheckError(
            f"Deleted {deleted_member_count} Hansard dissent members, read {stored_member_count}"
        )
    deleted_count = CRUDRecordedDissent(session).delete_by_ids(
        recorded_dissent_match.recorded_dissent_ids_to_delete
    )
    if deleted_count != len(recorded_dissent_match.recorded_dissent_ids_to_delete):
        raise HansardWriteCheckError(
            f"Deleted {deleted_count} recorded dissents, planned {len(recorded_dissent_match.recorded_dissent_ids_to_delete)}"
        )
    CRUDRecordedDissent(session).update_many(
        recorded_dissent_match.recorded_dissent_updates
    )
    members = [
        member
        for recorded_dissent_id, planned_members in sorted(
            recorded_dissent_match.recorded_dissent_id_to_members.items()
        )
        for member in build_members(
            planned_members, RecordedDissentSource.HANSARD, recorded_dissent_id
        )
    ] + _insert_recorded_dissents(
        session, recorded_dissent_match.recorded_dissents_to_add
    )
    CRUDRecordedDissentMember(session).add_many(members)
    _validate_can_commit_recorded_dissents(session, plan)


# NOTE: inserts only, because the refresh role has no DELETE grant and a new report has no stored rows
def populate_recorded_dissents(session: Session, report_ids: list[int]) -> None:
    plan = get_recorded_dissent_plan(session, report_ids)
    CRUDRecordedDissentMember(session).add_many(
        _insert_recorded_dissents(session, plan.recorded_dissents)
    )
    _validate_can_commit_recorded_dissents(session, plan)
    logger.info(
        f"Recorded dissents: added {len(plan.recorded_dissents)} rows for {len(plan.report_ids)} reports, {len(plan.unread_rows)} lines not read"
    )
