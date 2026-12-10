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


@dataclass(frozen=True)
class PairableMinutesDissent:
    sitting_date: date
    ordinal: int
    choice: RecordedDissentChoice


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
        return _get_unpaired(
            minutes_group, MinutesRecordedDissentPairing.UNEQUAL_NUMBER
        )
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


# NOTE: pairs by date and choice in printed order only; the names are never compared, so a list the two sources print differently still pairs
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
