from dataclasses import dataclass
from datetime import date

from enums import BillNumberSeries, BillSeriesCheckpointMissKind
from schemas.bill_review_list import BillSeriesCheckpoint, BillSeriesCheckpointMiss

_SECOND_SERIES_FIRST_DAY = date(1959, 5, 1)


@dataclass(frozen=True)
class KnownBillNumber:
    first_sitting_date: date
    ordinal: int
    title: str


def _get_bill_number_series(first_sitting_date: date) -> BillNumberSeries:
    if first_sitting_date < _SECOND_SERIES_FIRST_DAY:
        return BillNumberSeries.APRIL_1955_TO_MARCH_1959
    return BillNumberSeries.JULY_1959_TO_DECEMBER_1960


def _get_series_misses(
    series_first_sitting_dates: list[date], known_numbers: list[KnownBillNumber]
) -> list[BillSeriesCheckpointMiss]:
    misses: list[BillSeriesCheckpointMiss] = []
    for known_number in known_numbers:
        bills_before = sum(
            first_sitting_date < known_number.first_sitting_date
            for first_sitting_date in series_first_sitting_dates
        )
        bills_up_to = sum(
            first_sitting_date <= known_number.first_sitting_date
            for first_sitting_date in series_first_sitting_dates
        )
        if bills_before > known_number.ordinal - 1:
            misses.append(
                BillSeriesCheckpointMiss(
                    kind=BillSeriesCheckpointMissKind.MORE_BILLS_THAN_NUMBERS,
                    first_sitting_date=known_number.first_sitting_date,
                    ordinal=known_number.ordinal,
                    bill_count=bills_before,
                    title=known_number.title,
                )
            )
        if bills_up_to < known_number.ordinal:
            misses.append(
                BillSeriesCheckpointMiss(
                    kind=BillSeriesCheckpointMissKind.FEWER_BILLS_THAN_NUMBERS,
                    first_sitting_date=known_number.first_sitting_date,
                    ordinal=known_number.ordinal,
                    bill_count=bills_up_to,
                    title=known_number.title,
                )
            )
    return misses


def get_bill_series_checkpoints(
    first_sitting_dates: list[date], known_numbers: list[KnownBillNumber]
) -> list[BillSeriesCheckpoint]:
    checkpoints: list[BillSeriesCheckpoint] = []
    for series in BillNumberSeries:
        series_first_sitting_dates = [
            first_sitting_date
            for first_sitting_date in first_sitting_dates
            if _get_bill_number_series(first_sitting_date) == series
        ]
        series_known_numbers = sorted(
            (
                known_number
                for known_number in known_numbers
                if _get_bill_number_series(known_number.first_sitting_date) == series
            ),
            key=lambda known_number: (
                known_number.first_sitting_date,
                known_number.ordinal,
            ),
        )
        checkpoints.append(
            BillSeriesCheckpoint(
                series=series,
                bill_count=len(series_first_sitting_dates),
                known_number_count=len(series_known_numbers),
                top_known_number=max(
                    (known_number.ordinal for known_number in series_known_numbers),
                    default=0,
                ),
                misses=_get_series_misses(
                    series_first_sitting_dates, series_known_numbers
                ),
            )
        )
    return checkpoints
