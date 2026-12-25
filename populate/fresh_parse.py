import difflib
import hashlib
import json
from collections import defaultdict
from typing import Optional

from sqlmodel import Session

from crud.report import CRUDReport
from crud.speech import CRUDSpeech, SpeechParseRow
from database.report import Report
from database.speech import Speech
from enums import SpeechKind
from exceptions import HansardWriteCheckError
from schemas.fresh_parse_plan import (
    FreshParsePlan,
    ReportFreshParsePlan,
    SpeechRowInsert,
    SpeechRowUpdate,
)
from services.speech import ParsedSpeech
from utils.speech_update import SpeechUpdate
from utils.text import TextChange


def get_stored_digest(
    markdown_content: Optional[str], speech_parse_rows: list[SpeechParseRow]
) -> str:
    stored_state = [
        markdown_content,
        [
            [
                speech_parse_row.id,
                speech_parse_row.ordinal,
                speech_parse_row.speaker,
                speech_parse_row.transcript,
                speech_parse_row.kind,
                speech_parse_row.speaker_id,
                speech_parse_row.language_note,
            ]
            for speech_parse_row in speech_parse_rows
        ],
    ]
    return hashlib.sha256(json.dumps(stored_state).encode("utf-8")).hexdigest()


def build_report_fresh_parse_plan(
    report: Report,
    markdown: str,
    speech_parse_rows: list[SpeechParseRow],
    parsed_speeches: list[ParsedSpeech],
) -> ReportFreshParsePlan:
    updates = []
    deletes = []
    inserts = []
    stored_pairs = [
        (speech_parse_row.speaker, speech_parse_row.transcript)
        for speech_parse_row in speech_parse_rows
    ]
    parsed_pairs = [
        (parsed_speech.speaker, parsed_speech.transcript)
        for parsed_speech in parsed_speeches
    ]
    for (
        _tag,
        stored_start,
        stored_end,
        parsed_start,
        parsed_end,
    ) in difflib.SequenceMatcher(
        a=stored_pairs, b=parsed_pairs, autojunk=False
    ).get_opcodes():
        paired_count = min(stored_end - stored_start, parsed_end - parsed_start)
        for offset in range(paired_count):
            speech_parse_row = speech_parse_rows[stored_start + offset]
            parsed_speech = parsed_speeches[parsed_start + offset]
            ordinal = parsed_start + offset + 1
            is_speaker_changed = speech_parse_row.speaker != parsed_speech.speaker
            is_transcript_changed = (
                speech_parse_row.transcript != parsed_speech.transcript
            )
            is_ordinal_changed = speech_parse_row.ordinal != ordinal
            is_language_note_changed = (
                speech_parse_row.language_note != parsed_speech.language_note
            )
            is_newly_heading = (
                parsed_speech.kind == SpeechKind.HEADING
                and speech_parse_row.kind != SpeechKind.HEADING
            )
            if (
                not is_newly_heading
                and not is_speaker_changed
                and not is_transcript_changed
                and not is_ordinal_changed
                and not is_language_note_changed
            ):
                continue
            updates.append(
                SpeechRowUpdate(
                    id=speech_parse_row.id,
                    ordinal=ordinal,
                    speaker=parsed_speech.speaker,
                    transcript=parsed_speech.transcript,
                    kind=parsed_speech.kind
                    if is_speaker_changed or is_transcript_changed or is_newly_heading
                    else speech_parse_row.kind,
                    language_note=parsed_speech.language_note,
                    is_speaker_changed=is_speaker_changed,
                    is_transcript_changed=is_transcript_changed,
                    is_ordinal_changed=is_ordinal_changed,
                    is_language_note_changed=is_language_note_changed,
                )
            )
        deletes.extend(
            speech_parse_row.id
            for speech_parse_row in speech_parse_rows[
                stored_start + paired_count : stored_end
            ]
        )
        inserts.extend(
            SpeechRowInsert(
                ordinal=index + 1,
                speaker=parsed_speeches[index].speaker,
                transcript=parsed_speeches[index].transcript,
                kind=parsed_speeches[index].kind,
                language_note=parsed_speeches[index].language_note,
            )
            for index in range(parsed_start + paired_count, parsed_end)
        )
    return ReportFreshParsePlan(
        report_id=report.id,
        stored_digest=get_stored_digest(report.markdown_content, speech_parse_rows),
        stored_row_count=len(speech_parse_rows),
        parsed_row_count=len(parsed_speeches),
        markdown_content=None if markdown == report.markdown_content else markdown,
        updates=tuple(updates),
        deletes=tuple(deletes),
        inserts=tuple(inserts),
    )


def is_report_plan_empty(report_plan: ReportFreshParsePlan) -> bool:
    return (
        report_plan.markdown_content is None
        and not report_plan.updates
        and not report_plan.deletes
        and not report_plan.inserts
    )


def is_kind_changed(
    speech_parse_rows: list[SpeechParseRow], parsed_speeches: list[ParsedSpeech]
) -> bool:
    return [speech_parse_row.kind for speech_parse_row in speech_parse_rows] != [
        parsed_speech.kind for parsed_speech in parsed_speeches
    ]


def _build_speech_updates(
    report_plan: ReportFreshParsePlan, speech_parse_rows: list[SpeechParseRow]
) -> list[SpeechUpdate]:
    id_to_speaker_id = {
        speech_parse_row.id: speech_parse_row.speaker_id
        for speech_parse_row in speech_parse_rows
    }
    return [
        SpeechUpdate(
            id=update.id,
            ordinal=update.ordinal,
            speaker=update.speaker,
            transcript=update.transcript,
            kind=update.kind,
            speaker_id=None
            if update.is_speaker_changed
            else id_to_speaker_id[update.id],
            language_note=update.language_note,
        )
        for update in report_plan.updates
    ]


def write_report_plans(session: Session, plan: FreshParsePlan) -> None:
    report_ids = [report_plan.report_id for report_plan in plan.report_plans]
    report_id_to_speech_parse_rows = defaultdict(list)
    for speech_parse_row in CRUDSpeech(session).get_parse_rows_by_report_ids(
        report_ids
    ):
        report_id_to_speech_parse_rows[speech_parse_row.report_id].append(
            speech_parse_row
        )
    report_id_to_report = {
        report.id: report for report in CRUDReport(session).get_by_ids(report_ids)
    }
    speech_updates = [
        speech_update
        for report_plan in plan.report_plans
        for speech_update in _build_speech_updates(
            report_plan, report_id_to_speech_parse_rows[report_plan.report_id]
        )
    ]
    speech_ids_to_delete = [
        speech_id
        for report_plan in plan.report_plans
        for speech_id in report_plan.deletes
    ]
    markdown_changes = [
        TextChange(
            report_plan.report_id,
            report_id_to_report[report_plan.report_id].markdown_content,
            report_plan.markdown_content,
        )
        for report_plan in plan.report_plans
        if report_plan.markdown_content is not None
    ]
    speeches_to_insert = [
        Speech(
            ordinal=insert.ordinal,
            speaker=insert.speaker,
            transcript=insert.transcript,
            kind=insert.kind,
            language_note=insert.language_note,
            sitting_date=report_id_to_report[report_plan.report_id].sitting_date,
            report_type=report_id_to_report[report_plan.report_id].report_type,
            report_id=report_plan.report_id,
        )
        for report_plan in plan.report_plans
        for insert in report_plan.inserts
    ]

    updated_count = CRUDSpeech(session).update_many(speech_updates)
    if updated_count != len(speech_updates):
        raise HansardWriteCheckError(
            f"Updated {updated_count:,} speech rows, planned {len(speech_updates):,}"
        )
    deleted_count = CRUDSpeech(session).delete_by_ids(speech_ids_to_delete)
    if deleted_count != len(speech_ids_to_delete):
        raise HansardWriteCheckError(
            f"Deleted {deleted_count:,} speech rows, planned {len(speech_ids_to_delete):,}"
        )
    CRUDSpeech(session).add_many(speeches_to_insert)
    markdown_count = CRUDReport(session).set_markdown_contents_bulk_by_markdown_content(
        markdown_changes
    )
    if markdown_count != len(markdown_changes):
        raise HansardWriteCheckError(
            f"Updated {markdown_count:,} report markdowns, planned {len(markdown_changes):,}"
        )
