import argparse
import json
import re
from collections import Counter
from enum import StrEnum
from typing import Optional

from sqlmodel import Session

from crud.sitting import CRUDSitting
from crud.speaker import CRUDSpeaker
from database.init import engine
from logs import logger
from services.attendance import (
    build_constituency_lookups,
    build_sitting_attendances_from_markdown,
    build_speaker_lookups,
)
from utils.data_files import get_constituency_names, get_person_name_spellings
from utils.parliament_numbers import infer_parliament
from utils.speaker_resolution import SpeakerLookups, resolve_canonical_name
from utils.speaker_resolution_constants import (
    COLONIAL_PARLIAMENT_FALLBACKS,
    COLONIAL_PARLIAMENT_NUMBER,
)

_MIN_ALLCAPS_HEADER_LETTERS = 4
_PROGRESS_INTERVAL = 100
_COUNT_COLUMN_WIDTH = 6
_NAME_COLUMN_WIDTH = 50
_TEMPLATE_PARTY = "Unknown"

_OFFICIAL_TITLE_RE = re.compile(
    r",\s*(?:Financial|Chief|Colonial|Acting\s+Chief)\s+Secretary"
    r"|,\s*Attorney[-\s]General"
    r"|\b(?:Q\.C\.|C\.M\.G\.|O\.B\.E\.)\b",
    re.I,
)
_PRESIDING_RE = re.compile(r"\bSpeaker\b|\bChairman\b", re.I)
_DOCUMENT_NOISE_RE = re.compile(
    r"^\|"
    r"|^\*\*Column"
    r"|^[0-9]"
    r"|\b(the|have|been|informed|that|following|shall|order|read|resumption|debate|motion|question|bill|report|budget|committee|national|total|year|country)\b",
    re.I,
)
_NON_LETTER_RE = re.compile(r"[^A-Za-z]")


class UnmatchedCategory(StrEnum):
    CANDIDATE = "candidate"
    OFFICIAL_WITH_TITLE = "official_with_title"
    PRESIDING = "presiding"
    ALLCAPS_HEADER = "allcaps_header"
    DOCUMENT_NOISE = "document_noise"
    BLANK = "blank"


def _get_category(name: str) -> UnmatchedCategory:
    stripped_name = name.strip()
    if not stripped_name:
        return UnmatchedCategory.BLANK
    if _PRESIDING_RE.search(stripped_name):
        return UnmatchedCategory.PRESIDING
    if _OFFICIAL_TITLE_RE.search(stripped_name):
        return UnmatchedCategory.OFFICIAL_WITH_TITLE
    alpha = _NON_LETTER_RE.sub("", stripped_name)
    if alpha and alpha == alpha.upper() and len(alpha) >= _MIN_ALLCAPS_HEADER_LETTERS:
        return UnmatchedCategory.ALLCAPS_HEADER
    if _DOCUMENT_NOISE_RE.search(stripped_name):
        return UnmatchedCategory.DOCUMENT_NOISE
    return UnmatchedCategory.CANDIDATE


def _is_resolved(name: str, parliament_number: int, lookups: SpeakerLookups) -> bool:
    if resolve_canonical_name(name, parliament_number, lookups) is not None:
        return True
    if parliament_number == COLONIAL_PARLIAMENT_NUMBER:
        for fallback_parliament_number in COLONIAL_PARLIAMENT_FALLBACKS:
            if (
                resolve_canonical_name(name, fallback_parliament_number, lookups)
                is not None
            ):
                return True
    return False


def find_unmatched(is_verbose: bool = False) -> dict[UnmatchedCategory, Counter[str]]:
    with Session(engine) as session:
        sittings = CRUDSitting(session).get_all()
        speakers = CRUDSpeaker(session).get_all()

    lookups = build_speaker_lookups(speakers, get_person_name_spellings())
    constituency_lookups = build_constituency_lookups(get_constituency_names())

    category_to_name_to_count: dict[UnmatchedCategory, Counter[str]] = {
        category: Counter() for category in UnmatchedCategory
    }
    total = len(sittings)

    for sitting_number, sitting in enumerate(sittings, start=1):
        if is_verbose and sitting_number % _PROGRESS_INTERVAL == 0:
            logger.info(f"  {sitting_number}/{total} sittings processed…")
        parliament_number = infer_parliament(sitting.parlement_no, sitting.volume_no)
        if parliament_number is None:
            continue
        for attendance_record in build_sitting_attendances_from_markdown(
            sitting, lookups, constituency_lookups
        ):
            if not attendance_record.speaker_name:
                continue
            if _is_resolved(attendance_record.speaker_name, parliament_number, lookups):
                continue
            category = _get_category(attendance_record.speaker_name)
            category_to_name_to_count[category][attendance_record.speaker_name] += 1

    return category_to_name_to_count


def find_unmatched_attendees(json_path: Optional[str], is_verbose: bool) -> None:
    logger.info("Scanning sittings…")
    category_to_name_to_count = find_unmatched(is_verbose=is_verbose)

    candidate_name_to_count = category_to_name_to_count[UnmatchedCategory.CANDIDATE]
    total_unmatched = sum(
        sum(name_to_count.values())
        for name_to_count in category_to_name_to_count.values()
    )
    total_candidates = sum(candidate_name_to_count.values())

    logger.info(f"\nUnmatched attendance rows: {total_unmatched}")
    logger.info(
        f"  Candidates (likely real people, no Speaker entry): {total_candidates}"
    )
    for category, name_to_count in category_to_name_to_count.items():
        if category == UnmatchedCategory.CANDIDATE:
            continue
        if name_to_count:
            logger.info(f"  {category}: {sum(name_to_count.values())}")

    if candidate_name_to_count:
        logger.info(
            f"\nTop candidates ({len(candidate_name_to_count)} distinct names):\n"
        )
        logger.info(f"  {'Count':>{_COUNT_COLUMN_WIDTH}}  Name")
        logger.info(f"  {'─' * _COUNT_COLUMN_WIDTH}  {'─' * _NAME_COLUMN_WIDTH}")
        for name, count in candidate_name_to_count.most_common():
            logger.info(f"  {count:>{_COUNT_COLUMN_WIDTH}}  {name}")

    if json_path:
        template = [
            {
                "name": name,
                "party": _TEMPLATE_PARTY,
                "parliament_number": COLONIAL_PARLIAMENT_NUMBER,
                "is_legislative_assembly": True,
                "comments": None,
            }
            for name, _ in candidate_name_to_count.most_common()
        ]
        with open(json_path, "w") as file:
            json.dump(template, file, indent=2, ensure_ascii=False)
        logger.info(f"\nWrote {len(template)}-entry template to {json_path}")
        logger.info(
            "Edit party/parliament_number/comments, then append to data/colonial_la_members.json"
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--json",
        metavar="FILE",
        help="Write candidate JSON template to FILE (ready to merge into colonial_la_members.json)",
    )
    parser.add_argument("--verbose", action="store_true")
    arguments = parser.parse_args()
    find_unmatched_attendees(arguments.json, arguments.verbose)
