import re
from collections import defaultdict
from dataclasses import dataclass
from typing import Optional

from crud.speech import SpeechOrdinalKindRow
from enums import PutForwardRole, PutForwardRule
from services.printed_member import (
    TITLED_NAME_PATTERN,
    ReportContext,
    SpeakerResolution,
    normalise_text,
    resolve_printed_name,
    resolve_printed_office,
    strip_leading_the,
)
from utils.division_vote_name import get_name_words
from utils.near_miss_name import SittingAttendees, get_near_miss_speaker_id

_MINISTER_RE = re.compile(r"\bminister\b", re.IGNORECASE)
_OWN_MINISTER_RE = re.compile(r"^(?:the\s+)?minister$", re.IGNORECASE)
_FULL_OFFICE_RE = re.compile(
    r"(?:\bfor\s+the\s+|^clause\s+\d+\W+(?:the\s+)?)((?:deputy\s+prime\s+)?minister\s+for\s+[^().;]+?)\W*(?:$|[).;])",
    re.IGNORECASE,
)
_NAME_TITLE_RE = re.compile(
    r"^(?:the\s+)?(?:(?:hon|asst|assoc|prof|mr|mrs|ms|mdm|dr|miss|inche|encik|enche|che|tuan|haji|dato|tun|sir|er|bg)\b\.?\s*)+",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class AmendmentCredit:
    role: PutForwardRole
    rule: PutForwardRule
    printed_name: str
    on_behalf_of: Optional[str]
    speaker_id: Optional[int]


@dataclass(frozen=True)
class AmendmentReportMembers:
    label_to_speaker_ids: dict[str, frozenset[int]]
    speaker_ids: frozenset[int]
    first_full_office: Optional[str]


def build_amendment_report_members(
    rows: list[SpeechOrdinalKindRow],
) -> AmendmentReportMembers:
    label_to_speaker_ids: defaultdict[str, set[int]] = defaultdict(set)
    for row in rows:
        if row.speaker is not None and row.speaker_id is not None:
            label_to_speaker_ids[normalise_text(row.speaker)].add(row.speaker_id)
    return AmendmentReportMembers(
        {
            label: frozenset(speaker_ids)
            for label, speaker_ids in label_to_speaker_ids.items()
        },
        frozenset(row.speaker_id for row in rows if row.speaker_id is not None),
        next(
            (
                office_match.group(1)
                for row in rows
                for text in (row.speaker, row.transcript)
                if text is not None
                and (office_match := _FULL_OFFICE_RE.search(normalise_text(text)))
                is not None
            ),
            None,
        ),
    )


def _get_single_speaker_id_by_name_words(
    printed_name: str,
    candidate_speaker_ids: frozenset[int],
    speaker_id_to_name_words: dict[int, frozenset[str]],
) -> Optional[int]:
    name_words = get_name_words(_NAME_TITLE_RE.sub("", printed_name))
    if not name_words:
        return None
    matched_speaker_ids = [
        speaker_id
        for speaker_id in candidate_speaker_ids
        if name_words <= speaker_id_to_name_words.get(speaker_id, frozenset())
    ]
    return matched_speaker_ids[0] if len(matched_speaker_ids) == 1 else None


# NOTE: a bare surname is read against the Members who speak in the same report, then those on the sitting's attendance list, and is left unlinked where two of them share it
def resolve_amendment_name(
    printed_name: str,
    report_members: AmendmentReportMembers,
    sitting_attendees: SittingAttendees,
    context: ReportContext,
    speaker_resolution: SpeakerResolution,
) -> Optional[int]:
    label_speaker_ids = report_members.label_to_speaker_ids.get(
        normalise_text(printed_name), frozenset()
    )
    if len(label_speaker_ids) == 1:
        return next(iter(label_speaker_ids))
    is_name = TITLED_NAME_PATTERN.search(printed_name) is not None
    speaker_id = (
        resolve_printed_name(printed_name, context, speaker_resolution)
        if is_name
        else resolve_printed_office(printed_name, context, speaker_resolution)
    )
    if speaker_id is not None or not is_name:
        return speaker_id
    for candidate_speaker_ids in (
        report_members.speaker_ids,
        sitting_attendees.speaker_ids,
    ):
        speaker_id = _get_single_speaker_id_by_name_words(
            printed_name,
            candidate_speaker_ids,
            speaker_resolution.speaker_id_to_name_words,
        )
        if speaker_id is not None:
            return speaker_id
    return get_near_miss_speaker_id(
        _NAME_TITLE_RE.sub("", printed_name),
        context.parliament_number,
        speaker_resolution.lookups.near_miss_roster,
        sitting_attendees,
        frozenset(),
    )


def _get_office_phrase(on_behalf_of: str, first_full_office: Optional[str]) -> str:
    if (
        _OWN_MINISTER_RE.match(on_behalf_of) is not None
        and first_full_office is not None
    ):
        return f"the {strip_leading_the(first_full_office)}"
    return on_behalf_of


# NOTE: a colleague who moves an amendment standing in a Minister's name acts for the Minister, so the Minister is the mover and the colleague a stand-in, as on the motions
def build_amendment_credits(
    mover: AmendmentCredit,
    also_named_names: tuple[str, ...],
    report_members: AmendmentReportMembers,
    sitting_attendees: SittingAttendees,
    context: ReportContext,
    speaker_resolution: SpeakerResolution,
) -> list[AmendmentCredit]:
    credits = [mover]
    if (
        mover.on_behalf_of is not None
        and _MINISTER_RE.search(mover.on_behalf_of) is not None
    ):
        office_phrase = _get_office_phrase(
            mover.on_behalf_of, report_members.first_full_office
        )
        credits = [
            AmendmentCredit(
                PutForwardRole.MOVER,
                PutForwardRule.OFFICE_ON_DATE,
                mover.on_behalf_of,
                None,
                resolve_printed_office(office_phrase, context, speaker_resolution),
            ),
            AmendmentCredit(
                PutForwardRole.STAND_IN,
                mover.rule,
                mover.printed_name,
                None,
                mover.speaker_id,
            ),
        ]
    also_named_credits = [
        AmendmentCredit(
            PutForwardRole.ALSO_NAMED,
            PutForwardRule.FOOTNOTE,
            name,
            None,
            resolve_amendment_name(
                name, report_members, sitting_attendees, context, speaker_resolution
            ),
        )
        for name in also_named_names
    ]
    named_speaker_ids = {credit.speaker_id for credit in credits}
    return [
        *credits,
        *(
            credit
            for credit in also_named_credits
            if credit.speaker_id is None or credit.speaker_id not in named_speaker_ids
        ),
    ]
