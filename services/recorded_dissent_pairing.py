import re
from dataclasses import dataclass
from datetime import date
from typing import Optional

from enums import MinutesRecordedDissentPairing, RecordedDissentChoice


@dataclass(frozen=True)
class PairableHansardDissent:
    recorded_dissent_id: int
    sitting_date: date
    choice: RecordedDissentChoice
    sprs_report_id: str
    printed_place: Optional[int]
    speech_number: int
    speech_ordinal: int
    question_text: Optional[str] = None
    question_referred_text: Optional[str] = None


@dataclass(frozen=True)
class PairableMinutesDissent:
    sitting_date: date
    ordinal: int
    choice: RecordedDissentChoice
    question_text: Optional[str] = None
    printed_decision: Optional[str] = None


@dataclass(frozen=True)
class RecordedDissentPairing:
    sitting_date: date
    minutes_ordinal: int
    pairing: MinutesRecordedDissentPairing
    recorded_dissent_id: Optional[int]


def _is_report_sort_key_tied(hansard_group: list[PairableHansardDissent]) -> bool:
    report_sort_key_to_sprs_report_ids: dict[tuple[Optional[int], int], set[str]] = {}
    for hansard_dissent in hansard_group:
        report_sort_key_to_sprs_report_ids.setdefault(
            (hansard_dissent.printed_place, hansard_dissent.speech_number), set()
        ).add(hansard_dissent.sprs_report_id)
    return any(
        len(sprs_report_ids) > 1
        for sprs_report_ids in report_sort_key_to_sprs_report_ids.values()
    )


_SPACE_PATTERN = re.compile(r"\s+")
_TEXT_TRIM_CHARACTERS = " .,;:\"'“”‘’"
# NOTE: "Question put, and agreed to" decides every question the same way, so it names none and never pairs by itself
_BARE_DECISION_PATTERN = re.compile(r"^question put,? and agreed to$")


def _normalise_text(text: Optional[str]) -> str:
    if text is None:
        return ""
    return _SPACE_PATTERN.sub(" ", text).strip(_TEXT_TRIM_CHARACTERS).lower()


def _is_question_match(
    hansard_dissent: PairableHansardDissent, minutes_dissent: PairableMinutesDissent
) -> bool:
    hansard_question = _normalise_text(hansard_dissent.question_text)
    minutes_question = _normalise_text(minutes_dissent.question_text)
    minutes_decision = _normalise_text(minutes_dissent.printed_decision)
    if minutes_question != "" and any(
        minutes_question in hansard_text
        for hansard_text in (
            hansard_question,
            _normalise_text(hansard_dissent.question_referred_text),
        )
    ):
        return True
    return (
        minutes_decision != ""
        and _BARE_DECISION_PATTERN.match(minutes_decision) is None
        and minutes_decision == hansard_question
    )


# NOTE: pairs a row only when its question matches exactly one Hansard row and that row matches no other minutes row; the names are never compared
def _pair_unequal_group_by_question(
    hansard_group: list[PairableHansardDissent],
    minutes_group: list[PairableMinutesDissent],
) -> list[RecordedDissentPairing]:
    minutes_ordinal_to_matches = {
        minutes_dissent.ordinal: [
            hansard_dissent
            for hansard_dissent in hansard_group
            if _is_question_match(hansard_dissent, minutes_dissent)
        ]
        for minutes_dissent in minutes_group
    }
    hansard_id_to_match_count: dict[int, int] = {}
    for matches in minutes_ordinal_to_matches.values():
        for hansard_dissent in matches:
            hansard_id_to_match_count[hansard_dissent.recorded_dissent_id] = (
                hansard_id_to_match_count.get(hansard_dissent.recorded_dissent_id, 0)
                + 1
            )
    pairings: list[RecordedDissentPairing] = []
    for minutes_dissent in minutes_group:
        matches = minutes_ordinal_to_matches[minutes_dissent.ordinal]
        is_unique = (
            len(matches) == 1
            and hansard_id_to_match_count[matches[0].recorded_dissent_id] == 1
        )
        pairings.append(
            RecordedDissentPairing(
                minutes_dissent.sitting_date,
                minutes_dissent.ordinal,
                MinutesRecordedDissentPairing.PAIRED
                if is_unique
                else MinutesRecordedDissentPairing.UNEQUAL_NUMBER,
                matches[0].recorded_dissent_id if is_unique else None,
            )
        )
    return pairings


def _get_unpaired(
    minutes_group: list[PairableMinutesDissent],
    pairing: MinutesRecordedDissentPairing,
) -> list[RecordedDissentPairing]:
    return [
        RecordedDissentPairing(
            minutes_dissent.sitting_date, minutes_dissent.ordinal, pairing, None
        )
        for minutes_dissent in minutes_group
    ]


def _pair_group(
    hansard_group: list[PairableHansardDissent],
    minutes_group: list[PairableMinutesDissent],
) -> list[RecordedDissentPairing]:
    if len(hansard_group) == 0:
        return _get_unpaired(
            minutes_group, MinutesRecordedDissentPairing.NO_MATCHING_DISSENT
        )
    if _is_report_sort_key_tied(hansard_group):
        return _get_unpaired(minutes_group, MinutesRecordedDissentPairing.TIED)
    if len(hansard_group) != len(minutes_group):
        return _pair_unequal_group_by_question(hansard_group, minutes_group)
    return [
        RecordedDissentPairing(
            minutes_dissent.sitting_date,
            minutes_dissent.ordinal,
            MinutesRecordedDissentPairing.PAIRED,
            hansard_dissent.recorded_dissent_id,
        )
        for hansard_dissent, minutes_dissent in zip(
            hansard_group, minutes_group, strict=True
        )
    ]


# NOTE: pairs by date and choice in printed order; when the two sources hold a different number, by the question each prints instead. The names are never compared, so a list the two sources print differently still pairs
def get_recorded_dissent_pairings(
    hansard_dissents: list[PairableHansardDissent],
    minutes_dissents: list[PairableMinutesDissent],
) -> list[RecordedDissentPairing]:
    group_to_hansard_dissents: dict[
        tuple[date, RecordedDissentChoice], list[PairableHansardDissent]
    ] = {}
    for hansard_dissent in hansard_dissents:
        group_to_hansard_dissents.setdefault(
            (hansard_dissent.sitting_date, hansard_dissent.choice), []
        ).append(hansard_dissent)
    group_to_minutes_dissents: dict[
        tuple[date, RecordedDissentChoice], list[PairableMinutesDissent]
    ] = {}
    for minutes_dissent in minutes_dissents:
        group_to_minutes_dissents.setdefault(
            (minutes_dissent.sitting_date, minutes_dissent.choice), []
        ).append(minutes_dissent)
    pairings: list[RecordedDissentPairing] = []
    for group, minutes_group in group_to_minutes_dissents.items():
        hansard_group = sorted(
            group_to_hansard_dissents.get(group, []),
            key=lambda hansard_dissent: (
                hansard_dissent.printed_place is None,
                hansard_dissent.printed_place or 0,
                hansard_dissent.speech_number,
                hansard_dissent.speech_ordinal,
            ),
        )
        pairings.extend(
            _pair_group(
                hansard_group,
                sorted(
                    minutes_group, key=lambda minutes_dissent: minutes_dissent.ordinal
                ),
            )
        )
    return sorted(
        pairings, key=lambda pairing: (pairing.sitting_date, pairing.minutes_ordinal)
    )
