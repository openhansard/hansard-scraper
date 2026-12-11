import argparse
import hashlib
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Optional
from urllib.parse import unquote, urlparse

from sqlmodel import Session

from crud.minutes import CRUDMinutes
from crud.minutes_attendance_office import CRUDMinutesAttendanceOffice
from crud.minutes_division import CRUDMinutesDivision
from crud.minutes_recorded_dissent import CRUDMinutesRecordedDissent
from database.init import engine
from database.minutes import Minutes
from database.minutes_attendance_office import MinutesAttendanceOffice
from enums import MinutesFileFormat, MinutesStatus
from exceptions import HansardGatewayError, HansardWriteCheckError
from gateway.minutes import get_minutes_file_response
from logs import logger
from populate.minutes_attendance_offices import (
    get_minutes_attendance_office_plan,
    write_minutes_attendance_office_plan,
)
from populate.minutes_divisions import get_minutes_division_plan
from populate.minutes_recorded_dissents import get_minutes_recorded_dissent_plan
from populate.written_tables import vacuum_analyze_written_tables
from schemas.minutes_attendance_office_plan import MinutesAttendanceOfficePlan
from schemas.minutes_fetches import MinutesFetchRecord, MinutesFetchRecords
from schemas.minutes_file_replacement_plan import (
    MinutesFileReplacementPlan,
    PlannedEntryLineChange,
    PlannedMinutesFileReplacement,
)
from services.minutes_attendance_office import get_minutes_attendance_entries
from services.minutes_division import get_minutes_divisions
from services.minutes_recorded_dissent import get_minutes_recorded_dissents
from services.minutes_text import (
    get_minutes_file_format,
    get_minutes_pdf_text,
    get_minutes_text_outcome,
)
from settings import settings
from utils.data_files import get_minutes_file_addresses
from utils.write_target import validate_can_write

_HTTP_OK = 200
_FETCH_RECORDS_FILE = "fetches.json"


def _fetch_minutes_file(file_url: str, files_directory: Path) -> None:
    minutes_response = get_minutes_file_response(file_url)
    if minutes_response.status_code != _HTTP_OK:
        raise HansardGatewayError(
            f"{file_url} answered {minutes_response.status_code} (x-amzn-waf-action: {minutes_response.waf_action})"
        )
    if minutes_response.waf_action is not None:
        raise HansardGatewayError(
            f"{file_url} answered with x-amzn-waf-action: {minutes_response.waf_action}"
        )
    content = minutes_response.content
    file_name = unquote(Path(urlparse(file_url).path).name)
    files_directory.mkdir(parents=True, exist_ok=True)
    (files_directory / file_name).write_bytes(content)
    fetch_record = MinutesFetchRecord(
        file_url=file_url,
        request_url=file_url,
        archive_timestamp=None,
        status_code=minutes_response.status_code,
        size_bytes=len(content),
        sha256=hashlib.sha256(content).hexdigest(),
        file_name=file_name,
        fetched_at=datetime.now(timezone.utc),
        is_signature_passed=get_minutes_file_format(content) == MinutesFileFormat.PDF,
    )
    (files_directory / _FETCH_RECORDS_FILE).write_text(
        MinutesFetchRecords([fetch_record]).model_dump_json(indent=1)
    )
    logger.info(
        f"Fetched {file_url}: {fetch_record.size_bytes:,} bytes, SHA-256 {fetch_record.sha256}"
    )


def _get_fetch_record(file_url: str, files_directory: Path) -> MinutesFetchRecord:
    fetch_records = [
        fetch_record
        for fetch_record in MinutesFetchRecords.model_validate_json(
            (files_directory / _FETCH_RECORDS_FILE).read_text()
        ).root
        if fetch_record.file_url == file_url
    ]
    if len(fetch_records) != 1:
        raise HansardWriteCheckError(
            f"{_FETCH_RECORDS_FILE} holds {len(fetch_records)} records for {file_url}"
        )
    return fetch_records[0]


def _get_file_content(
    fetch_record: MinutesFetchRecord, file_name: str, files_directory: Path
) -> bytes:
    if not fetch_record.is_signature_passed:
        raise HansardWriteCheckError(f"{file_name} is not a PDF file")
    content = (files_directory / file_name).read_bytes()
    if hashlib.sha256(content).hexdigest() != fetch_record.sha256:
        raise HansardWriteCheckError(
            f"{file_name} does not hold the SHA-256 its record gives"
        )
    if len(content) != fetch_record.size_bytes:
        raise HansardWriteCheckError(
            f"{file_name} does not hold the size its record gives"
        )
    return content


def _get_extracted_text(content: bytes, sitting_date: date) -> str:
    extracted_text = get_minutes_pdf_text(content)
    text_outcome = get_minutes_text_outcome(sitting_date, extracted_text)
    if text_outcome.status != MinutesStatus.TEXT_STORED:
        raise HansardWriteCheckError(
            f"The new file of {sitting_date} would be {text_outcome.status}: {text_outcome.status_note}"
        )
    return extracted_text


def _get_stored_minutes(session: Session, sitting_date: date) -> Minutes:
    stored_minutes_rows = CRUDMinutes(session).get_by_sitting_dates([sitting_date])
    if not stored_minutes_rows:
        raise HansardWriteCheckError(f"No minutes row is stored for {sitting_date}")
    return stored_minutes_rows[0]


def _validate_can_replace_minutes_file(
    session: Session, stored_minutes: Minutes, minutes_id: int
) -> None:
    sitting_date = stored_minutes.sitting_date
    if stored_minutes.status != MinutesStatus.TEXT_STORED:
        raise HansardWriteCheckError(
            f"The minutes of {sitting_date} are {stored_minutes.status}"
        )
    for minutes_file_address in get_minutes_file_addresses():
        if (
            minutes_file_address.sitting_date == sitting_date
            and minutes_file_address.replaced_file_url == stored_minutes.file_url
        ):
            raise HansardWriteCheckError(
                f"The minutes of {sitting_date} still hold an address apply_minutes_addresses moves; run it first"
            )
    if CRUDMinutesDivision(session).get_rows_by_minutes_ids([minutes_id]):
        raise HansardWriteCheckError(f"The minutes of {sitting_date} hold divisions")
    if CRUDMinutesRecordedDissent(session).get_rows_by_minutes_ids([minutes_id]):
        raise HansardWriteCheckError(
            f"The minutes of {sitting_date} hold recorded dissents"
        )


def _get_entry_line_changes(
    stored_text: str, extracted_text: str, sitting_date: date
) -> list[PlannedEntryLineChange]:
    stored_attendance_entries = get_minutes_attendance_entries(stored_text)
    attendance_entries = get_minutes_attendance_entries(extracted_text)
    if stored_attendance_entries is None:
        raise HansardWriteCheckError(
            f"The stored text of {sitting_date} prints no PRESENT heading"
        )
    if attendance_entries is None:
        raise HansardWriteCheckError(
            f"The new file of {sitting_date} prints no PRESENT heading"
        )
    if len(attendance_entries) != len(stored_attendance_entries):
        raise HansardWriteCheckError(
            f"The new file of {sitting_date} reads {len(attendance_entries)} attendance entries, the stored text {len(stored_attendance_entries)}"
        )
    entry_line_changes = []
    for stored_attendance_entry, attendance_entry in zip(
        stored_attendance_entries, attendance_entries, strict=True
    ):
        if attendance_entry.office_printed != stored_attendance_entry.office_printed:
            raise HansardWriteCheckError(
                f"The new file of {sitting_date} prints the office {attendance_entry.office_printed!r} where the stored text prints {stored_attendance_entry.office_printed!r}"
            )
        if attendance_entry.printed_name != stored_attendance_entry.printed_name:
            raise HansardWriteCheckError(
                f"The new file of {sitting_date} prints the name {attendance_entry.printed_name!r} where the stored text prints {stored_attendance_entry.printed_name!r}"
            )
        if (
            attendance_entry.entry_line_printed
            != stored_attendance_entry.entry_line_printed
        ):
            entry_line_changes.append(
                PlannedEntryLineChange(
                    replaced_entry_line_printed=stored_attendance_entry.entry_line_printed,
                    entry_line_printed=attendance_entry.entry_line_printed,
                )
            )
    return entry_line_changes


def _validate_can_keep_divisions_and_recorded_dissents(
    stored_text: str, extracted_text: str, sitting_date: date
) -> None:
    minutes_text_divisions = get_minutes_divisions(extracted_text)
    if minutes_text_divisions != get_minutes_divisions(stored_text):
        raise HansardWriteCheckError(
            f"The new file of {sitting_date} reads different divisions"
        )
    if minutes_text_divisions.divisions:
        raise HansardWriteCheckError(f"The new file of {sitting_date} holds divisions")
    minutes_text_recorded_dissents = get_minutes_recorded_dissents(extracted_text)
    if minutes_text_recorded_dissents != get_minutes_recorded_dissents(stored_text):
        raise HansardWriteCheckError(
            f"The new file of {sitting_date} reads different recorded dissents"
        )
    if minutes_text_recorded_dissents.recorded_dissents:
        raise HansardWriteCheckError(
            f"The new file of {sitting_date} holds recorded dissents"
        )


def _get_plan(
    session: Session, sitting_date: date, file_url: str, files_directory: Path
) -> MinutesFileReplacementPlan:
    stored_minutes = _get_stored_minutes(session, sitting_date)
    minutes_id = stored_minutes.id
    stored_text = stored_minutes.extracted_text
    stored_file_url = stored_minutes.file_url
    stored_sha256 = stored_minutes.sha256
    stored_size_bytes = stored_minutes.size_bytes
    if minutes_id is None:
        raise HansardWriteCheckError(f"The minutes of {sitting_date} have no id")
    if stored_text is None:
        raise HansardWriteCheckError(f"The minutes of {sitting_date} hold no text")
    if stored_file_url is None:
        raise HansardWriteCheckError(f"The minutes of {sitting_date} hold no address")
    if stored_sha256 is None:
        raise HansardWriteCheckError(f"The minutes of {sitting_date} hold no SHA-256")
    if stored_size_bytes is None:
        raise HansardWriteCheckError(f"The minutes of {sitting_date} hold no size")
    _validate_can_replace_minutes_file(session, stored_minutes, minutes_id)
    fetch_record = _get_fetch_record(file_url, files_directory)
    file_name = fetch_record.file_name
    if file_name is None:
        raise HansardWriteCheckError(f"The record of {file_url} names no file")
    content = _get_file_content(fetch_record, file_name, files_directory)
    extracted_text = _get_extracted_text(content, sitting_date)
    _validate_can_keep_divisions_and_recorded_dissents(
        stored_text, extracted_text, sitting_date
    )
    is_replaced = stored_file_url == file_url and stored_sha256 == fetch_record.sha256
    return MinutesFileReplacementPlan(
        minutes_id=minutes_id,
        sitting_date=sitting_date,
        replacement=None
        if is_replaced
        else PlannedMinutesFileReplacement(
            replaced_file_url=stored_file_url,
            replaced_sha256=stored_sha256,
            replaced_size_bytes=stored_size_bytes,
            file_url=file_url,
            file_name=file_name,
            file_format=MinutesFileFormat.PDF,
            sha256=fetch_record.sha256,
            size_bytes=fetch_record.size_bytes,
            fetched_at=fetch_record.fetched_at,
            extracted_character_count=len(extracted_text),
            extracted_text_sha256=hashlib.sha256(
                extracted_text.encode(encoding="utf-8")
            ).hexdigest(),
        ),
        entry_line_changes=_get_entry_line_changes(
            stored_text, extracted_text, sitting_date
        ),
        minutes_attendance_office_count=len(
            CRUDMinutesAttendanceOffice(session).get_rows_by_minutes_ids([minutes_id])
        ),
    )


def _log_plan(plan: MinutesFileReplacementPlan) -> None:
    replacement = plan.replacement
    if replacement is None:
        logger.info(f"Minutes of {plan.sitting_date}: the file is already stored")
    else:
        logger.info(
            f"Minutes of {plan.sitting_date}: {replacement.replaced_file_url} ({replacement.replaced_size_bytes:,} bytes, SHA-256 {replacement.replaced_sha256})"
            f" to {replacement.file_url} ({replacement.size_bytes:,} bytes, SHA-256 {replacement.sha256}), text of {replacement.extracted_character_count:,} characters"
        )
    logger.info(
        f"The new text prints the office and the name of every attendance entry the stored text prints"
        f" ({plan.minutes_attendance_office_count:,} office rows stored), {len(plan.entry_line_changes):,} entry lines change, and no division or recorded dissent"
    )
    for entry_line_change in plan.entry_line_changes:
        logger.info(
            f"Entry line {entry_line_change.replaced_entry_line_printed!r} becomes {entry_line_change.entry_line_printed!r}"
        )


def _get_member_office_keys(
    session: Session, minutes_id: int
) -> Counter[tuple[Optional[int], str]]:
    return Counter(
        (
            minutes_attendance_office_row.speaker_id,
            minutes_attendance_office_row.office_printed,
        )
        for minutes_attendance_office_row in CRUDMinutesAttendanceOffice(
            session
        ).get_rows_by_minutes_ids([minutes_id])
    )


def _validate_can_commit_minutes_file_replacement(
    session: Session,
    plan: MinutesFileReplacementPlan,
    minutes_attendance_office_plan: MinutesAttendanceOfficePlan,
    member_office_keys: Counter[tuple[Optional[int], str]],
) -> None:
    planned_member_office_keys = Counter(
        (planned_row.speaker_id, planned_row.office_printed)
        for planned_row in minutes_attendance_office_plan.minutes_attendance_offices
    )
    if planned_member_office_keys != member_office_keys:
        raise HansardWriteCheckError(
            f"The new file plans {planned_member_office_keys.total()} attendance office rows whose Members or offices differ from the {member_office_keys.total()} stored"
        )
    minutes_division_plan = get_minutes_division_plan(session, [plan.minutes_id])
    if minutes_division_plan.minutes_divisions:
        raise HansardWriteCheckError("The new file plans divisions")
    if minutes_division_plan.minutes_to_review:
        raise HansardWriteCheckError("The new file plans a division review")
    if get_minutes_recorded_dissent_plan(
        session, [plan.minutes_id]
    ).minutes_recorded_dissents:
        raise HansardWriteCheckError("The new file plans recorded dissents")


def apply_minutes_file_replacement(
    sitting_date: date,
    file_url: str,
    files_directory: Path,
    plan_path: Path,
    is_commit: bool,
) -> None:
    if not is_commit:
        with Session(engine) as session:
            plan = _get_plan(session, sitting_date, file_url, files_directory)
        _log_plan(plan)
        plan_path.write_text(plan.model_dump_json(indent=1))
        logger.info("Dry run: nothing written")
        return

    validate_can_write(settings.database_url)
    reviewed_plan = MinutesFileReplacementPlan.model_validate_json(
        plan_path.read_text()
    )
    with Session(engine) as session:
        plan = _get_plan(session, sitting_date, file_url, files_directory)
        if plan != reviewed_plan:
            raise HansardWriteCheckError("The plan differs from the reviewed plan")
        _log_plan(plan)
        replacement = plan.replacement
        if replacement is None:
            logger.info("Nothing to write")
            return
        member_office_keys = _get_member_office_keys(session, plan.minutes_id)
        content = (files_directory / replacement.file_name).read_bytes()
        CRUDMinutes(session).update_file_by_id_and_sha256(
            plan.minutes_id,
            replacement.replaced_sha256,
            replacement.file_url,
            replacement.file_format,
            None,
            replacement.sha256,
            replacement.size_bytes,
            content,
            replacement.fetched_at,
            _get_extracted_text(content, sitting_date),
        )
        minutes_attendance_office_plan = get_minutes_attendance_office_plan(
            session, [plan.minutes_id]
        )
        _validate_can_commit_minutes_file_replacement(
            session, plan, minutes_attendance_office_plan, member_office_keys
        )
        if not plan.entry_line_changes:
            session.commit()
            logger.info("Committed")
            vacuum_analyze_written_tables(session, [str(Minutes.__tablename__)])
            return
        # NOTE: the office write commits its one batch, and with it the new file
        write_minutes_attendance_office_plan(session, minutes_attendance_office_plan)
        logger.info("Committed")
        vacuum_analyze_written_tables(
            session,
            [
                str(Minutes.__tablename__),
                str(MinutesAttendanceOffice.__tablename__),
            ],
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Replace one sitting's stored minutes file with the file Parliament now lists, when the new text reads the same attendance entries and no division or recorded dissent, checked against a reviewed plan"
    )
    parser.add_argument(
        "--sitting-date",
        type=date.fromisoformat,
        required=True,
        help="the sitting, as YYYY-MM-DD",
    )
    parser.add_argument(
        "--file-url",
        required=True,
        help="the address Parliament's index now gives for the sitting's file",
    )
    parser.add_argument(
        "--files-directory",
        type=Path,
        required=True,
        help="the file and its fetch record: written by --fetch, read by the dry run and --commit",
    )
    parser.add_argument(
        "--plan-file",
        type=Path,
        required=True,
        help="the plan file: written by a dry run, read by --commit",
    )
    parser.add_argument(
        "--fetch",
        action="store_true",
        help="read the file from Parliament into the files directory, and nothing else",
    )
    parser.add_argument(
        "--commit",
        action="store_true",
        help="check the plan is unchanged, then store the new file, its address and its text",
    )
    arguments = parser.parse_args()
    if arguments.fetch:
        _fetch_minutes_file(arguments.file_url, arguments.files_directory)
    else:
        apply_minutes_file_replacement(
            arguments.sitting_date,
            arguments.file_url,
            arguments.files_directory,
            arguments.plan_file,
            arguments.commit,
        )
