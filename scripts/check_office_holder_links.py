from collections import Counter
from dataclasses import dataclass
from enum import StrEnum

from sqlmodel import Session

from crud.report import CRUDReport
from crud.speaker import CRUDSpeaker
from crud.speech import CRUDSpeech
from database.init import build_repeatable_read_engine
from exceptions import HansardOfficeHolderCheckError
from logs import logger
from populate.sitting_attendance import get_sitting_date_to_attendance
from populate.speaker_links import OFFICE_LABEL_PATTERN
from services.attendance import build_speaker_lookups
from services.speaker_link import (
    get_office_holder_speaker_id,
    get_office_only_label_key,
)
from settings import settings

# NOTE: the dated-role table credits a quoted "The Prime Minister:" line of 1 August 1986 to a Prime Minister printed absent.
_KNOWN_QUOTATION_REPORT_IDS = frozenset({31718})


class OfficeHolderOutcome(StrEnum):
    AGREE_PRESENT = "AGREE_PRESENT"
    AGREE_ABSENT = "AGREE_ABSENT"
    DISAGREE = "DISAGREE"
    NO_HOLDER = "NO_HOLDER"


@dataclass(frozen=True)
class OfficeHolderRow:
    report_id: int
    label: str
    outcome: OfficeHolderOutcome


def get_office_holder_rows(session: Session) -> list[OfficeHolderRow]:
    speakers = CRUDSpeaker(session).get_all()
    lookups = build_speaker_lookups(speakers)
    linked_label_rows = CRUDSpeech(
        session
    ).get_linked_label_rows_by_speaker_id_not_null_and_speaker_regex(
        OFFICE_LABEL_PATTERN
    )
    report_id_to_sitting_date = {
        report_sitting_date_title_row.id: report_sitting_date_title_row.sitting_date
        for report_sitting_date_title_row in CRUDReport(
            session
        ).get_sitting_date_title_rows_by_ids(
            sorted(
                {linked_label_row.report_id for linked_label_row in linked_label_rows}
            )
        )
    }
    sitting_date_to_attendance = get_sitting_date_to_attendance(
        session, sorted(set(report_id_to_sitting_date.values())), lookups
    )
    office_holder_rows = []
    for linked_label_row in linked_label_rows:
        if linked_label_row.speaker is None:
            continue
        office_key = get_office_only_label_key(linked_label_row.speaker)
        if office_key is None:
            continue
        attendance = sitting_date_to_attendance[
            report_id_to_sitting_date[linked_label_row.report_id]
        ]
        # NOTE: every listed member counts as present here, so the outcome says whether the match holds and presence is read apart.
        holder_speaker_id = get_office_holder_speaker_id(
            office_key,
            {
                speaker_id: office.printed
                for speaker_id, office in attendance.offices.items()
            },
            attendance.listed_speaker_ids,
            attendance.unlinked_offices_printed,
        )
        if holder_speaker_id is None:
            outcome = OfficeHolderOutcome.NO_HOLDER
        elif holder_speaker_id != linked_label_row.speaker_id:
            outcome = OfficeHolderOutcome.DISAGREE
        elif holder_speaker_id in attendance.present_speaker_ids:
            outcome = OfficeHolderOutcome.AGREE_PRESENT
        else:
            outcome = OfficeHolderOutcome.AGREE_ABSENT
        office_holder_rows.append(
            OfficeHolderRow(
                linked_label_row.report_id,
                linked_label_row.speaker,
                outcome,
            )
        )
    return office_holder_rows


def get_office_holder_faults(
    office_holder_rows: list[OfficeHolderRow],
) -> list[OfficeHolderRow]:
    return [
        office_holder_row
        for office_holder_row in office_holder_rows
        if office_holder_row.outcome == OfficeHolderOutcome.DISAGREE
        or (
            office_holder_row.outcome == OfficeHolderOutcome.AGREE_ABSENT
            and office_holder_row.report_id not in _KNOWN_QUOTATION_REPORT_IDS
        )
    ]


def check_office_holder_links() -> None:
    read_only_engine = build_repeatable_read_engine(settings.database_url)
    with Session(read_only_engine) as session:
        office_holder_rows = get_office_holder_rows(session)
    label_and_outcome_to_count = Counter(
        (office_holder_row.label, office_holder_row.outcome)
        for office_holder_row in office_holder_rows
    )
    for (label, outcome), count in sorted(label_and_outcome_to_count.items()):
        logger.info(f"{label}: {outcome} {count}")
    report_id_to_absent_count = Counter(
        office_holder_row.report_id
        for office_holder_row in office_holder_rows
        if office_holder_row.outcome == OfficeHolderOutcome.AGREE_ABSENT
    )
    for report_id, count in sorted(report_id_to_absent_count.items()):
        logger.info(
            f"Report {report_id}: {count} rows agree with a holder printed absent"
        )
    faults = get_office_holder_faults(office_holder_rows)
    if faults:
        raise HansardOfficeHolderCheckError(
            f"{len(faults)} linked office-only rows disagree with the sitting's attendance or agree with a holder printed absent"
        )
    logger.info(f"Checked {len(office_holder_rows)} linked office-only rows: no fault")


if __name__ == "__main__":
    check_office_holder_links()
