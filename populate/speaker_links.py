import re
from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Iterable, Optional, Union

from sqlmodel import Session

from crud.attendance import CRUDAttendance
from crud.report import CRUDReport
from crud.sitting import CRUDSitting
from crud.speaker import CRUDSpeaker
from crud.speech import CRUDSpeech, SpeechRow, SpeechSpeakerRow
from database.report import Report
from enums import SpeechKind
from exceptions import HansardListedTurnError, HansardUnlabelledSpeechError
from logs import logger
from populate.sitting_attendance import get_sitting_date_to_attendance
from populate.sitting_attendees import get_sitting_date_to_attendees
from services.attendance import build_speaker_lookups
from services.speaker_link import (
    BARE_DEPUTY_RE,
    CARRIED_ROLES,
    CHAIRMAN_RE,
    SittingText,
    build_sitting_text_from_markdown,
    build_sitting_text_from_sections,
    get_carried_role_names,
    get_chairman_names,
    get_deputy_speaker_names,
    get_deputy_speaker_names_in_text,
    get_head_of_state_names,
    get_holders_on,
    get_listed_turn_speaker_ids,
    get_office_holder_speaker_id,
    get_office_only_label_key,
    get_sitting_deputy_speaker_names,
    get_speaker_id_for_name,
    get_speaker_ids_for_names,
    get_unlabelled_range_speaker_ids,
    resolve_attendance_rows,
    resolve_near_miss_speech_rows,
    resolve_speech_rows,
    resolve_speech_speaker_id,
)
from utils.data_files import (
    get_person_name_spellings,
    get_report_id_to_listed_turns,
    get_unlabelled_speech_ranges,
)
from utils.near_miss_name import NEAR_MISS_LAST_SITTING_DATE
from utils.sitting_dates import get_sitting_date_key
from utils.speaker_resolution import SpeakerLookups
from utils.speaker_resolution_constants import (
    DEPUTY_SPEAKER_TERMS,
    DEPUTY_SPEAKER_WOMEN,
    OFFICE_TO_HEAD_OF_STATE_TERMS,
)

_WRITE_BATCH = 50_000
REPORT_BATCH = 200
_DEPUTY_SPEAKER_PAIR_SIZE = 2
_ALTERNATION_SEPARATOR = "|"
_LINE_START_ANCHOR = "^"
_LINE_END_ANCHOR = "$"
_SITTING_CACHE_TAG = "sitting"
OFFICE_LABEL_PATTERN = "^(?:The |Prime Minister)"

_ROLE_CONTEXT_PATTERN = _ALTERNATION_SEPARATOR.join(
    [CHAIRMAN_RE.pattern]
    + [
        f"{_LINE_START_ANCHOR}{re.escape(role)}{_LINE_END_ANCHOR}"
        for role in (*CARRIED_ROLES, *OFFICE_TO_HEAD_OF_STATE_TERMS)
    ]
)


def _write_in_batches(
    set_speaker_ids_bulk: Union[
        Callable[[dict[int, int]], None], Callable[[dict[int, Optional[int]]], None]
    ],
    id_to_speaker_id: dict[int, int],
) -> None:
    items = list(id_to_speaker_id.items())
    for start in range(0, len(items), _WRITE_BATCH):
        set_speaker_ids_bulk(dict(items[start : start + _WRITE_BATCH]))


def _get_day_speaker_ids(
    key: object,
    text: str,
    parliament_number: int,
    text_key_to_speaker_ids: dict[object, set[int]],
    lookups: SpeakerLookups,
    name_parliament_number_to_speaker_id: dict[tuple[str, int], int],
) -> set[int]:
    if key not in text_key_to_speaker_ids:
        text_key_to_speaker_ids[key] = get_speaker_ids_for_names(
            get_deputy_speaker_names_in_text(text),
            parliament_number,
            lookups,
            name_parliament_number_to_speaker_id,
        )
    return text_key_to_speaker_ids[key]


@dataclass(frozen=True)
class ReportBatch:
    report_id_to_report: dict[int, Report]
    report_id_to_speech_rows: dict[int, list[SpeechRow]]


def _get_report_batch(session: Session, report_ids: list[int]) -> ReportBatch:
    report_id_to_report = {
        report.id: report for report in CRUDReport(session).get_by_ids(report_ids)
    }
    report_id_to_speech_rows: dict[int, list[SpeechRow]] = {}
    for speech_row in CRUDSpeech(session).get_rows_by_report_ids(report_ids):
        report_id_to_speech_rows.setdefault(speech_row.report_id, []).append(speech_row)
    return ReportBatch(report_id_to_report, report_id_to_speech_rows)


def _get_role_context_speaker_ids_for_report_ids(
    session: Session,
    report_ids: list[int],
    lookups: SpeakerLookups,
    name_parliament_number_to_speaker_id: dict[tuple[str, int], int],
) -> dict[int, int]:
    key_to_speaker_id: dict[tuple[str, int, Optional[datetime]], Optional[int]] = {}
    speech_id_to_speaker_id: dict[int, int] = {}
    total = 0
    for start in range(0, len(report_ids), REPORT_BATCH):
        batch_report_ids = report_ids[start : start + REPORT_BATCH]
        report_batch = _get_report_batch(session, batch_report_ids)
        for report_id, speech_rows in report_batch.report_id_to_speech_rows.items():
            report = report_batch.report_id_to_report[report_id]
            unlinked_speech_ids = {
                speech_row.id
                for speech_row in speech_rows
                if speech_row.speaker_id is None
            }
            speech_id_to_name = get_chairman_names(
                report.markdown_content or "", speech_rows
            )
            speech_id_to_name.update(get_carried_role_names(speech_rows))
            speech_id_to_name.update(
                get_head_of_state_names(report.title, report.sitting_date, speech_rows)
            )
            for speech_id, name in speech_id_to_name.items():
                if speech_id not in unlinked_speech_ids:
                    continue
                total += 1
                key = (name, report.parliament_number, report.sitting_date)
                if key not in key_to_speaker_id:
                    key_to_speaker_id[key] = resolve_speech_speaker_id(
                        name,
                        report.parliament_number,
                        report.sitting_date,
                        lookups,
                        name_parliament_number_to_speaker_id,
                    )
                if key_to_speaker_id[key] is not None:
                    speech_id_to_speaker_id[speech_id] = key_to_speaker_id[key]
    logger.info(
        f"Speech: set speaker_id on {len(speech_id_to_speaker_id)}/{total} role-context records"
    )
    return speech_id_to_speaker_id


def get_role_context_speaker_ids(
    session: Session,
    lookups: SpeakerLookups,
    name_parliament_number_to_speaker_id: dict[tuple[str, int], int],
) -> dict[int, int]:
    report_ids = CRUDSpeech(
        session
    ).get_report_ids_by_speaker_id_null_and_speaker_regex(_ROLE_CONTEXT_PATTERN)
    return _get_role_context_speaker_ids_for_report_ids(
        session, report_ids, lookups, name_parliament_number_to_speaker_id
    )


def _populate_role_context_links(
    session: Session,
    lookups: SpeakerLookups,
    name_parliament_number_to_speaker_id: dict[tuple[str, int], int],
) -> None:
    speech_id_to_speaker_id = get_role_context_speaker_ids(
        session, lookups, name_parliament_number_to_speaker_id
    )
    _write_in_batches(CRUDSpeech(session).set_speaker_ids_bulk, speech_id_to_speaker_id)
    session.commit()


def _get_deputy_speaker_ids_for_report_ids(
    session: Session,
    report_ids: list[int],
    lookups: SpeakerLookups,
    name_parliament_number_to_speaker_id: dict[tuple[str, int], int],
) -> dict[int, int]:
    speech_id_to_speaker_id: dict[int, int] = {}
    total = 0
    text_key_to_speaker_ids: dict[object, set[int]] = {}

    for start in range(0, len(report_ids), REPORT_BATCH):
        batch_report_ids = report_ids[start : start + REPORT_BATCH]
        report_batch = _get_report_batch(session, batch_report_ids)
        pending_reports = []
        for report_id, speech_rows in report_batch.report_id_to_speech_rows.items():
            report = report_batch.report_id_to_report[report_id]
            bare_deputy_rows = [
                speech_row
                for speech_row in speech_rows
                if speech_row.speaker_id is None
                and BARE_DEPUTY_RE.match(speech_row.speaker or "")
            ]
            day = report.sitting_date.date()
            holders = get_holders_on(DEPUTY_SPEAKER_TERMS, day)
            if not bare_deputy_rows or len(holders) != _DEPUTY_SPEAKER_PAIR_SIZE:
                continue
            total += len(bare_deputy_rows)
            parliament_number = report.parliament_number
            holder_to_speaker_id = {
                holder: get_speaker_id_for_name(
                    holder,
                    parliament_number,
                    lookups,
                    name_parliament_number_to_speaker_id,
                )
                for holder in holders
            }
            if None in holder_to_speaker_id.values():
                continue
            valid_holder_ids = set(holder_to_speaker_id.values())
            deputy_names = get_deputy_speaker_names(
                report.markdown_content or "", speech_rows
            )
            named_holder_ids = (
                get_speaker_ids_for_names(
                    deputy_names.mentioned,
                    parliament_number,
                    lookups,
                    name_parliament_number_to_speaker_id,
                )
                & valid_holder_ids
            )
            if len(named_holder_ids) > 1:
                continue
            male_holders = [
                holder for holder in holders if holder not in DEPUTY_SPEAKER_WOMEN
            ]
            if len(male_holders) == 1:
                if named_holder_ids <= {holder_to_speaker_id[male_holders[0]]}:
                    speech_id_to_speaker_id.update(
                        {
                            speech_row.id: holder_to_speaker_id[male_holders[0]]
                            for speech_row in bare_deputy_rows
                        }
                    )
                continue
            if len(male_holders) != _DEPUTY_SPEAKER_PAIR_SIZE:
                continue
            labelled_ids = (
                get_speaker_ids_for_names(
                    deputy_names.labelled,
                    parliament_number,
                    lookups,
                    name_parliament_number_to_speaker_id,
                )
                & valid_holder_ids
            )
            speech_id_to_candidate_id = {}
            for speech_row in bare_deputy_rows:
                deputy_name = deputy_names.speech_id_to_deputy_name.get(speech_row.id)
                if deputy_name is not None:
                    found_speaker_ids = (
                        get_speaker_ids_for_names(
                            [deputy_name],
                            parliament_number,
                            lookups,
                            name_parliament_number_to_speaker_id,
                        )
                        & valid_holder_ids
                    )
                    candidate_id = (
                        next(iter(found_speaker_ids)) if found_speaker_ids else None
                    )
                else:
                    candidate_id = (
                        next(iter(labelled_ids)) if len(labelled_ids) == 1 else None
                    )
                if candidate_id is not None:
                    speech_id_to_candidate_id[speech_row.id] = candidate_id
            if speech_id_to_candidate_id:
                pending_reports.append(
                    (report, speech_id_to_candidate_id, valid_holder_ids)
                )
        if not pending_reports:
            continue
        sitting_dates = {report.sitting_date for report, _, _ in pending_reports}
        sitting_date_to_reports: dict[datetime, list[Report]] = {}
        for sitting_date_report in CRUDReport(session).get_by_sitting_dates(
            list(sitting_dates)
        ):
            sitting_date_to_reports.setdefault(
                sitting_date_report.sitting_date, []
            ).append(sitting_date_report)
        sitting_date_key_to_markdown = {
            date_markdown_row.sitting_date: date_markdown_row.markdown_content
            for date_markdown_row in CRUDSitting(
                session
            ).get_date_markdown_rows_by_sitting_dates_and_markdown_content_not_null(
                [get_sitting_date_key(sitting_date) for sitting_date in sitting_dates]
            )
        }
        for report, speech_id_to_candidate_id, valid_holder_ids in pending_reports:
            sitting_date, parliament_number = (
                report.sitting_date,
                report.parliament_number,
            )
            named_today = _get_day_speaker_ids(
                (_SITTING_CACHE_TAG, sitting_date),
                sitting_date_key_to_markdown.get(
                    get_sitting_date_key(sitting_date), ""
                ),
                parliament_number,
                text_key_to_speaker_ids,
                lookups,
                name_parliament_number_to_speaker_id,
            )
            for other_report in sitting_date_to_reports.get(sitting_date, []):
                if other_report.id != report.id:
                    named_today = named_today | _get_day_speaker_ids(
                        other_report.id,
                        other_report.markdown_content or "",
                        parliament_number,
                        text_key_to_speaker_ids,
                        lookups,
                        name_parliament_number_to_speaker_id,
                    )
            for speech_id, candidate_id in speech_id_to_candidate_id.items():
                if not (named_today & valid_holder_ids) - {candidate_id}:
                    speech_id_to_speaker_id[speech_id] = candidate_id
    logger.info(
        f"Speech: set speaker_id on {len(speech_id_to_speaker_id)}/{total} deputy-speaker records"
    )
    return speech_id_to_speaker_id


def get_deputy_speaker_ids(
    session: Session,
    lookups: SpeakerLookups,
    name_parliament_number_to_speaker_id: dict[tuple[str, int], int],
) -> dict[int, int]:
    report_ids = CRUDSpeech(
        session
    ).get_report_ids_by_speaker_id_null_and_speaker_regex(BARE_DEPUTY_RE.pattern)
    return _get_deputy_speaker_ids_for_report_ids(
        session, report_ids, lookups, name_parliament_number_to_speaker_id
    )


def _populate_deputy_speaker_links(
    session: Session,
    lookups: SpeakerLookups,
    name_parliament_number_to_speaker_id: dict[tuple[str, int], int],
) -> None:
    speech_id_to_speaker_id = get_deputy_speaker_ids(
        session, lookups, name_parliament_number_to_speaker_id
    )
    _write_in_batches(CRUDSpeech(session).set_speaker_ids_bulk, speech_id_to_speaker_id)
    session.commit()


def _build_sitting_text(
    markdown: Optional[str], sections: Optional[str]
) -> Optional[SittingText]:
    if markdown is not None:
        return build_sitting_text_from_markdown(markdown)
    if sections is not None:
        return build_sitting_text_from_sections(sections)
    return None


def _get_sitting_deputy_speaker_ids_for_report_ids(
    session: Session,
    report_ids: list[int],
    lookups: SpeakerLookups,
    name_parliament_number_to_speaker_id: dict[tuple[str, int], int],
) -> dict[int, int]:
    speech_id_to_speaker_id: dict[int, int] = {}
    total = 0

    for start in range(0, len(report_ids), REPORT_BATCH):
        batch_report_ids = report_ids[start : start + REPORT_BATCH]
        report_batch = _get_report_batch(session, batch_report_ids)
        sitting_date_keys = list(
            {
                get_sitting_date_key(report.sitting_date)
                for report in report_batch.report_id_to_report.values()
            }
        )
        sitting_date_key_to_markdown = {
            date_markdown_row.sitting_date: date_markdown_row.markdown_content
            for date_markdown_row in CRUDSitting(
                session
            ).get_date_markdown_rows_by_sitting_dates_and_markdown_content_not_null(
                sitting_date_keys
            )
        }
        sitting_date_key_to_sections = {
            date_sections_row.sitting_date: date_sections_row.sections
            for date_sections_row in CRUDSitting(
                session
            ).get_date_sections_rows_by_sitting_dates_and_sections_not_null(
                sitting_date_keys
            )
        }
        sitting_date_key_to_sitting_text: dict[str, Optional[SittingText]] = {}
        for report_id, speech_rows in report_batch.report_id_to_speech_rows.items():
            report = report_batch.report_id_to_report[report_id]
            bare_deputy_rows = [
                speech_row
                for speech_row in speech_rows
                if speech_row.speaker_id is None
                and BARE_DEPUTY_RE.match(speech_row.speaker or "")
            ]
            day = report.sitting_date.date()
            holders = get_holders_on(DEPUTY_SPEAKER_TERMS, day)
            if not bare_deputy_rows or len(holders) != _DEPUTY_SPEAKER_PAIR_SIZE:
                continue
            total += len(bare_deputy_rows)
            holder_to_speaker_id = {
                holder: get_speaker_id_for_name(
                    holder,
                    report.parliament_number,
                    lookups,
                    name_parliament_number_to_speaker_id,
                )
                for holder in holders
            }
            if None in holder_to_speaker_id.values():
                continue
            male_holder_ids = {
                speaker_id
                for holder, speaker_id in holder_to_speaker_id.items()
                if holder not in DEPUTY_SPEAKER_WOMEN
            }
            sitting_date_key = get_sitting_date_key(report.sitting_date)
            if sitting_date_key not in sitting_date_key_to_sitting_text:
                sitting_date_key_to_sitting_text[sitting_date_key] = (
                    _build_sitting_text(
                        sitting_date_key_to_markdown.get(sitting_date_key),
                        sitting_date_key_to_sections.get(sitting_date_key),
                    )
                )
            sitting_text = sitting_date_key_to_sitting_text[sitting_date_key]
            if sitting_text is None:
                continue
            speech_id_to_deputy_name = get_sitting_deputy_speaker_names(
                sitting_text, report.title, speech_rows
            )
            for speech_row in bare_deputy_rows:
                deputy_name = speech_id_to_deputy_name.get(speech_row.id)
                if deputy_name is None:
                    continue
                found_speaker_ids = (
                    get_speaker_ids_for_names(
                        [deputy_name],
                        report.parliament_number,
                        lookups,
                        name_parliament_number_to_speaker_id,
                    )
                    & male_holder_ids
                )
                if len(found_speaker_ids) == 1:
                    speech_id_to_speaker_id[speech_row.id] = next(
                        iter(found_speaker_ids)
                    )
    logger.info(
        f"Sitting-level deputy speaker: {len(speech_id_to_speaker_id)}/{total} bare records resolved"
    )
    return speech_id_to_speaker_id


# NOTE: the record does not print a bracket at every change of chair, so this pass can credit the wrong one of two Deputies; ADR 0002 accepts that risk for the rows the report-level pass leaves unlinked.
def get_sitting_deputy_speaker_ids(
    session: Session,
    lookups: SpeakerLookups,
    name_parliament_number_to_speaker_id: dict[tuple[str, int], int],
) -> dict[int, int]:
    report_ids = CRUDSpeech(
        session
    ).get_report_ids_by_speaker_id_null_and_speaker_regex(BARE_DEPUTY_RE.pattern)
    return _get_sitting_deputy_speaker_ids_for_report_ids(
        session, report_ids, lookups, name_parliament_number_to_speaker_id
    )


def _populate_sitting_deputy_speaker_links(
    session: Session,
    lookups: SpeakerLookups,
    name_parliament_number_to_speaker_id: dict[tuple[str, int], int],
) -> None:
    speech_id_to_speaker_id = get_sitting_deputy_speaker_ids(
        session, lookups, name_parliament_number_to_speaker_id
    )
    _write_in_batches(CRUDSpeech(session).set_speaker_ids_bulk, speech_id_to_speaker_id)
    session.commit()
    logger.info(
        f"Speech: set speaker_id on {len(speech_id_to_speaker_id)} sitting-level deputy-speaker records"
    )


def _get_credited_speech_speaker_ids_for_report_ids(
    session: Session,
    report_ids: list[int],
    lookups: SpeakerLookups,
    name_parliament_number_to_speaker_id: dict[tuple[str, int], int],
) -> dict[int, int]:
    report_id_to_range = {
        speech_range.report_id: speech_range
        for speech_range in get_unlabelled_speech_ranges()
    }
    speech_id_to_speaker_id: dict[int, int] = {}
    for report in CRUDReport(session).get_by_report_ids(list(report_id_to_range)):
        if report.id not in report_ids:
            continue
        speech_range = report_id_to_range[report.report_id]
        try:
            speaker_id = name_parliament_number_to_speaker_id[
                (speech_range.credited_speaker_name, report.parliament_number)
            ]
        except KeyError as error:
            raise HansardUnlabelledSpeechError(
                f"Report {report.id}: no speaker named {speech_range.credited_speaker_name!r} in Parliament {report.parliament_number}"
            ) from error
        speech_id_to_speaker_id.update(
            get_unlabelled_range_speaker_ids(
                speech_range,
                CRUDSpeech(session).get_kind_rows_by_report_id(report.id),
                speaker_id,
            )
        )
    logger.info(
        f"Speech: set speaker_id on {len(speech_id_to_speaker_id)} credited records"
    )
    return speech_id_to_speaker_id


def get_credited_speech_speaker_ids(
    session: Session,
    lookups: SpeakerLookups,
    name_parliament_number_to_speaker_id: dict[tuple[str, int], int],
) -> dict[int, int]:
    return _get_credited_speech_speaker_ids_for_report_ids(
        session,
        CRUDReport(session).get_ids(),
        lookups,
        name_parliament_number_to_speaker_id,
    )


def _populate_credited_speech_links(
    session: Session,
    lookups: SpeakerLookups,
    name_parliament_number_to_speaker_id: dict[tuple[str, int], int],
) -> None:
    speech_id_to_speaker_id = get_credited_speech_speaker_ids(
        session, lookups, name_parliament_number_to_speaker_id
    )
    _write_in_batches(CRUDSpeech(session).set_speaker_ids_bulk, speech_id_to_speaker_id)
    session.commit()


def _get_listed_turn_speaker_ids_for_report_ids(
    session: Session,
    report_ids: list[int],
    lookups: SpeakerLookups,
    name_parliament_number_to_speaker_id: dict[tuple[str, int], int],
) -> dict[int, int]:
    report_id_to_listed_turns = get_report_id_to_listed_turns()
    speech_id_to_speaker_id: dict[int, int] = {}
    for report in CRUDReport(session).get_by_report_ids(
        list(report_id_to_listed_turns)
    ):
        if report.id not in report_ids:
            continue
        for listed_turn in report_id_to_listed_turns[report.report_id]:
            if listed_turn.credited_speaker_name is None:
                continue
            speaker_id = resolve_speech_speaker_id(
                listed_turn.credited_speaker_name,
                report.parliament_number,
                report.sitting_date,
                lookups,
                name_parliament_number_to_speaker_id,
            )
            if speaker_id is None:
                raise HansardListedTurnError(
                    f"Report {report.id}: no speaker for {listed_turn.credited_speaker_name!r} in Parliament {report.parliament_number}"
                )
            speech_id_to_speaker_id.update(
                get_listed_turn_speaker_ids(
                    listed_turn,
                    CRUDSpeech(session).get_kind_rows_by_report_id(report.id),
                    speaker_id,
                )
            )
    logger.info(
        f"Speech: set speaker_id on {len(speech_id_to_speaker_id)} listed-turn records"
    )
    return speech_id_to_speaker_id


def get_listed_turn_speech_speaker_ids(
    session: Session,
    lookups: SpeakerLookups,
    name_parliament_number_to_speaker_id: dict[tuple[str, int], int],
) -> dict[int, int]:
    return _get_listed_turn_speaker_ids_for_report_ids(
        session,
        CRUDReport(session).get_ids(),
        lookups,
        name_parliament_number_to_speaker_id,
    )


def _populate_listed_turn_links(
    session: Session,
    lookups: SpeakerLookups,
    name_parliament_number_to_speaker_id: dict[tuple[str, int], int],
) -> None:
    speech_id_to_speaker_id = get_listed_turn_speech_speaker_ids(
        session, lookups, name_parliament_number_to_speaker_id
    )
    _write_in_batches(CRUDSpeech(session).set_speaker_ids_bulk, speech_id_to_speaker_id)
    session.commit()


def _get_near_miss_speaker_ids_for_speech_rows(
    session: Session,
    speech_rows: Iterable[SpeechSpeakerRow],
    lookups: SpeakerLookups,
    name_parliament_number_to_speaker_id: dict[tuple[str, int], int],
) -> dict[int, int]:
    older_speech_rows = [
        speech_row
        for speech_row in speech_rows
        if speech_row.sitting_date.date() <= NEAR_MISS_LAST_SITTING_DATE
    ]
    resolved_speech_speaker_ids = resolve_speech_rows(
        older_speech_rows, lookups, name_parliament_number_to_speaker_id
    )
    unlinked_speech_rows = [
        speech_row
        for speech_row in older_speech_rows
        if speech_row.id not in resolved_speech_speaker_ids.id_to_speaker_id
    ]
    speech_id_to_speaker_id = resolve_near_miss_speech_rows(
        unlinked_speech_rows,
        get_sitting_date_to_attendees(
            session,
            {speech_row.sitting_date.date() for speech_row in unlinked_speech_rows},
        ),
        lookups,
    )
    logger.info(
        f"Speech: set speaker_id on {len(speech_id_to_speaker_id)}/{len(unlinked_speech_rows)} near-miss records"
    )
    return speech_id_to_speaker_id


def get_near_miss_speaker_ids(
    session: Session,
    lookups: SpeakerLookups,
    name_parliament_number_to_speaker_id: dict[tuple[str, int], int],
) -> dict[int, int]:
    return _get_near_miss_speaker_ids_for_speech_rows(
        session,
        CRUDSpeech(session).get_speaker_rows_by_speaker_id_null(),
        lookups,
        name_parliament_number_to_speaker_id,
    )


def _populate_near_miss_links(
    session: Session,
    lookups: SpeakerLookups,
    name_parliament_number_to_speaker_id: dict[tuple[str, int], int],
) -> None:
    speech_id_to_speaker_id = get_near_miss_speaker_ids(
        session, lookups, name_parliament_number_to_speaker_id
    )
    _write_in_batches(CRUDSpeech(session).set_speaker_ids_bulk, speech_id_to_speaker_id)
    session.commit()


def _get_office_holder_speaker_ids_for_report_ids(
    session: Session,
    report_ids: list[int],
    lookups: SpeakerLookups,
    name_parliament_number_to_speaker_id: dict[tuple[str, int], int],
) -> dict[int, int]:
    speech_id_to_speaker_id: dict[int, int] = {}
    total = 0
    for start in range(0, len(report_ids), REPORT_BATCH):
        report_id_to_sitting_date: dict[int, datetime] = {}
        report_id_to_speech_id_to_office_key: dict[int, dict[int, str]] = {}
        for report_sitting_date_title_row in CRUDReport(
            session
        ).get_sitting_date_title_rows_by_ids(report_ids[start : start + REPORT_BATCH]):
            speech_id_to_office_key = {
                speech_kind_row.id: office_key
                for speech_kind_row in CRUDSpeech(session).get_kind_rows_by_report_id(
                    report_sitting_date_title_row.id
                )
                if speech_kind_row.speaker_id is None
                and speech_kind_row.kind == SpeechKind.SPEECH
                and speech_kind_row.speaker is not None
                and (office_key := get_office_only_label_key(speech_kind_row.speaker))
                is not None
            }
            if not speech_id_to_office_key:
                continue
            report_id_to_sitting_date[report_sitting_date_title_row.id] = (
                report_sitting_date_title_row.sitting_date
            )
            report_id_to_speech_id_to_office_key[report_sitting_date_title_row.id] = (
                speech_id_to_office_key
            )
        sitting_date_to_attendance = get_sitting_date_to_attendance(
            session, sorted(set(report_id_to_sitting_date.values())), lookups
        )
        for (
            report_id,
            speech_id_to_office_key,
        ) in report_id_to_speech_id_to_office_key.items():
            attendance = sitting_date_to_attendance[
                report_id_to_sitting_date[report_id]
            ]
            speaker_id_to_office_printed = {
                speaker_id: office.printed
                for speaker_id, office in attendance.offices.items()
            }
            office_key_to_speaker_id: dict[str, Optional[int]] = {}
            for speech_id, office_key in speech_id_to_office_key.items():
                total += 1
                if office_key not in office_key_to_speaker_id:
                    office_key_to_speaker_id[office_key] = get_office_holder_speaker_id(
                        office_key,
                        speaker_id_to_office_printed,
                        attendance.present_speaker_ids,
                        attendance.unlinked_offices_printed,
                    )
                speaker_id = office_key_to_speaker_id[office_key]
                if speaker_id is not None:
                    speech_id_to_speaker_id[speech_id] = speaker_id
    logger.info(
        f"Speech: set speaker_id on {len(speech_id_to_speaker_id)}/{total} office-holder records"
    )
    return speech_id_to_speaker_id


def get_office_holder_speaker_ids(
    session: Session,
    lookups: SpeakerLookups,
    name_parliament_number_to_speaker_id: dict[tuple[str, int], int],
) -> dict[int, int]:
    report_ids = CRUDSpeech(
        session
    ).get_report_ids_by_speaker_id_null_and_speaker_regex(OFFICE_LABEL_PATTERN)
    return _get_office_holder_speaker_ids_for_report_ids(
        session, report_ids, lookups, name_parliament_number_to_speaker_id
    )


def _populate_office_holder_links(
    session: Session,
    lookups: SpeakerLookups,
    name_parliament_number_to_speaker_id: dict[tuple[str, int], int],
) -> None:
    speech_id_to_speaker_id = get_office_holder_speaker_ids(
        session, lookups, name_parliament_number_to_speaker_id
    )
    _write_in_batches(CRUDSpeech(session).set_speaker_ids_bulk, speech_id_to_speaker_id)
    session.commit()


def populate_speaker_links(session: Session) -> None:
    speakers = CRUDSpeaker(session).get_all()
    name_parliament_number_to_speaker_id = {
        (speaker.name, speaker.parliament_number): speaker.id
        for speaker in speakers
        if speaker.id is not None
    }
    lookups = build_speaker_lookups(speakers, get_person_name_spellings())

    resolved_attendance_speaker_ids = resolve_attendance_rows(
        CRUDAttendance(session).get_speaker_rows_by_speaker_id_null(),
        lookups,
        name_parliament_number_to_speaker_id,
    )
    logger.info(
        f"Attendance: set speaker_id on {len(resolved_attendance_speaker_ids.id_to_speaker_id)}/{resolved_attendance_speaker_ids.row_count} records"
    )
    _write_in_batches(
        CRUDAttendance(session).set_speaker_ids_bulk,
        resolved_attendance_speaker_ids.id_to_speaker_id,
    )
    session.commit()

    resolved_speech_speaker_ids = resolve_speech_rows(
        CRUDSpeech(session).get_speaker_rows_by_speaker_id_null(),
        lookups,
        name_parliament_number_to_speaker_id,
    )
    logger.info(
        f"Speech: set speaker_id on {len(resolved_speech_speaker_ids.id_to_speaker_id)}/{resolved_speech_speaker_ids.row_count} records"
    )
    _write_in_batches(
        CRUDSpeech(session).set_speaker_ids_bulk,
        resolved_speech_speaker_ids.id_to_speaker_id,
    )
    session.commit()
    _populate_role_context_links(session, lookups, name_parliament_number_to_speaker_id)
    _populate_deputy_speaker_links(
        session, lookups, name_parliament_number_to_speaker_id
    )
    _populate_sitting_deputy_speaker_links(
        session, lookups, name_parliament_number_to_speaker_id
    )
    _populate_credited_speech_links(
        session, lookups, name_parliament_number_to_speaker_id
    )
    _populate_listed_turn_links(session, lookups, name_parliament_number_to_speaker_id)
    _populate_near_miss_links(session, lookups, name_parliament_number_to_speaker_id)
    _populate_office_holder_links(
        session, lookups, name_parliament_number_to_speaker_id
    )


def link_speakers_by_report_ids_and_sitting_ids(
    session: Session, report_ids: list[int], sitting_ids: list[int]
) -> None:
    speakers = CRUDSpeaker(session).get_all()
    name_parliament_number_to_speaker_id = {
        (speaker.name, speaker.parliament_number): speaker.id
        for speaker in speakers
        if speaker.id is not None
    }
    lookups = build_speaker_lookups(speakers, get_person_name_spellings())

    resolved_attendance_speaker_ids = resolve_attendance_rows(
        CRUDAttendance(session).get_speaker_rows_by_sitting_ids_and_speaker_id_null(
            sitting_ids
        ),
        lookups,
        name_parliament_number_to_speaker_id,
    )
    logger.info(
        f"Attendance: set speaker_id on {len(resolved_attendance_speaker_ids.id_to_speaker_id)}/{resolved_attendance_speaker_ids.row_count} records"
    )
    _write_in_batches(
        CRUDAttendance(session).set_speaker_ids_bulk,
        resolved_attendance_speaker_ids.id_to_speaker_id,
    )
    resolved_speech_speaker_ids = resolve_speech_rows(
        CRUDSpeech(session).get_speaker_rows_by_report_ids_and_speaker_id_null(
            report_ids
        ),
        lookups,
        name_parliament_number_to_speaker_id,
    )
    logger.info(
        f"Speech: set speaker_id on {len(resolved_speech_speaker_ids.id_to_speaker_id)}/{resolved_speech_speaker_ids.row_count} records"
    )
    _write_in_batches(
        CRUDSpeech(session).set_speaker_ids_bulk,
        resolved_speech_speaker_ids.id_to_speaker_id,
    )
    session.flush()
    for pattern, get_pass_speaker_ids in (
        (_ROLE_CONTEXT_PATTERN, _get_role_context_speaker_ids_for_report_ids),
        (BARE_DEPUTY_RE.pattern, _get_deputy_speaker_ids_for_report_ids),
        (BARE_DEPUTY_RE.pattern, _get_sitting_deputy_speaker_ids_for_report_ids),
    ):
        candidate_report_ids = CRUDSpeech(
            session
        ).get_report_ids_by_report_ids_and_speaker_id_null_and_speaker_regex(
            report_ids, pattern
        )
        _write_in_batches(
            CRUDSpeech(session).set_speaker_ids_bulk,
            get_pass_speaker_ids(
                session,
                candidate_report_ids,
                lookups,
                name_parliament_number_to_speaker_id,
            ),
        )
        session.flush()
    _write_in_batches(
        CRUDSpeech(session).set_speaker_ids_bulk,
        _get_credited_speech_speaker_ids_for_report_ids(
            session, report_ids, lookups, name_parliament_number_to_speaker_id
        ),
    )
    session.flush()
    _write_in_batches(
        CRUDSpeech(session).set_speaker_ids_bulk,
        _get_listed_turn_speaker_ids_for_report_ids(
            session, report_ids, lookups, name_parliament_number_to_speaker_id
        ),
    )
    session.flush()
    _write_in_batches(
        CRUDSpeech(session).set_speaker_ids_bulk,
        _get_near_miss_speaker_ids_for_speech_rows(
            session,
            CRUDSpeech(session).get_speaker_rows_by_report_ids_and_speaker_id_null(
                report_ids
            ),
            lookups,
            name_parliament_number_to_speaker_id,
        ),
    )
    session.flush()
    _write_in_batches(
        CRUDSpeech(session).set_speaker_ids_bulk,
        _get_office_holder_speaker_ids_for_report_ids(
            session,
            CRUDSpeech(
                session
            ).get_report_ids_by_report_ids_and_speaker_id_null_and_speaker_regex(
                report_ids, OFFICE_LABEL_PATTERN
            ),
            lookups,
            name_parliament_number_to_speaker_id,
        ),
    )
    session.flush()
