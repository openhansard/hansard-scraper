import re
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from services.office_holder import (
    OfficeHolderIndex,
    get_attendance_title_speaker_ids,
    get_office_holder_speaker_ids,
)
from services.speaker_link import resolve_speech_speaker_id
from utils.speaker_resolution import SpeakerLookups

_CLAUSE_PUNCTUATION = " ,.;:()_*"
_LEADING_THE_PATTERN = re.compile(r"^the\s+", re.IGNORECASE)
_WHITESPACE_PATTERN = re.compile(r"\s+")
_CHAIR_PATTERN = re.compile(
    r"^(?:the\s+|mr\s+|mdm\s+|madam\s+|mrs\s+|ms\s+)*(?:deputy\s+|assistant\s+)?"
    r"(?:speaker|chairman|chair)\b|^(?:some\s+|several\s+|a\s+)?hon\.?\s+members?\b",
    re.IGNORECASE,
)
_TITLE_WORD = r"(?:BG|RAdm|Mr|Mrs|Ms|Mdm|Dr|Prof|Assoc|Er|Inche|Encik|Tuan|Haji|Dato|Miss|Ir|Rev|Hon|Enche|Che)"
_NAME_SPLIT_PATTERN = re.compile(rf",\s*(?:and\s+)?|\s+and\s+(?={_TITLE_WORD}\b)")
TITLED_NAME_PATTERN = re.compile(rf"\b{_TITLE_WORD}\b\.?\s+[A-Z]")


@dataclass(frozen=True)
class ReportContext:
    sprs_report_id: str
    parliament_number: int
    sitting_date: datetime
    title: str


@dataclass(frozen=True)
class SpeakerResolution:
    lookups: SpeakerLookups
    name_parliament_number_to_speaker_id: dict[tuple[str, int], int]
    office_holder_index: OfficeHolderIndex
    date_title_to_speaker_ids: dict[tuple[datetime, str], frozenset[int]]
    speaker_id_to_name_words: dict[int, frozenset[str]]


def normalise_text(text: str) -> str:
    return _WHITESPACE_PATTERN.sub(" ", text).strip()


def strip_leading_the(text: str) -> str:
    return _LEADING_THE_PATTERN.sub("", text)


def clean_clause(text: str) -> str:
    return normalise_text(text).strip(_CLAUSE_PUNCTUATION)


def is_chair_label(label: Optional[str]) -> bool:
    if label is None:
        return False
    return _CHAIR_PATTERN.match(label.strip()) is not None


def resolve_printed_name(
    label: str, context: ReportContext, speaker_resolution: SpeakerResolution
) -> Optional[int]:
    return resolve_speech_speaker_id(
        strip_leading_the(normalise_text(label)),
        context.parliament_number,
        context.sitting_date,
        speaker_resolution.lookups,
        speaker_resolution.name_parliament_number_to_speaker_id,
    )


def resolve_printed_office(
    office_phrase: str, context: ReportContext, speaker_resolution: SpeakerResolution
) -> Optional[int]:
    holder_speaker_ids = get_office_holder_speaker_ids(
        office_phrase, context.sitting_date, speaker_resolution.office_holder_index
    )
    if len(holder_speaker_ids) == 1:
        return next(iter(holder_speaker_ids))
    listed_speaker_ids = get_attendance_title_speaker_ids(
        office_phrase,
        context.sitting_date,
        speaker_resolution.date_title_to_speaker_ids,
    )
    if len(listed_speaker_ids) == 1:
        return next(iter(listed_speaker_ids))
    if holder_speaker_ids or listed_speaker_ids:
        return None
    return resolve_printed_name(
        f"The {strip_leading_the(clean_clause(office_phrase))}",
        context,
        speaker_resolution,
    )


def get_split_names(names_text: str) -> list[str]:
    return [
        name
        for name in (
            clean_clause(part) for part in _NAME_SPLIT_PATTERN.split(names_text)
        )
        if name != ""
    ]
