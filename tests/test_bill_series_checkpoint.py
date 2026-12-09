from datetime import date

from enums import BillNumberSeries, BillSeriesCheckpointMissKind
from services.bill_series_checkpoint import (
    KnownBillNumber,
    get_bill_series_checkpoints,
)


def _get_known_numbers(
    entries: list[tuple[date, int]],
) -> list[KnownBillNumber]:
    return [
        KnownBillNumber(first_sitting_date, ordinal, f"Bill {ordinal}")
        for first_sitting_date, ordinal in entries
    ]


def test_each_series_counts_its_bills_and_known_numbers() -> None:
    first_sitting_dates = [
        date(1957, 2, 1),
        date(1957, 2, 8),
        date(1957, 3, 1),
        date(1959, 7, 6),
        date(1959, 7, 13),
    ]
    known_numbers = _get_known_numbers(
        [(date(1957, 2, 8), 2), (date(1957, 3, 1), 3), (date(1959, 7, 13), 2)]
    )

    first_checkpoint, second_checkpoint = get_bill_series_checkpoints(
        first_sitting_dates, known_numbers
    )

    assert first_checkpoint.series == BillNumberSeries.APRIL_1955_TO_MARCH_1959
    assert (
        first_checkpoint.bill_count,
        first_checkpoint.known_number_count,
        first_checkpoint.top_known_number,
        first_checkpoint.misses,
    ) == (3, 2, 3, [])
    assert second_checkpoint.series == BillNumberSeries.JULY_1959_TO_DECEMBER_1960
    assert (
        second_checkpoint.bill_count,
        second_checkpoint.known_number_count,
        second_checkpoint.top_known_number,
        second_checkpoint.misses,
    ) == (2, 1, 2, [])


def test_a_series_with_no_known_number_has_top_number_zero() -> None:
    (first_checkpoint, second_checkpoint) = get_bill_series_checkpoints(
        [date(1957, 2, 1)], []
    )

    assert (first_checkpoint.known_number_count, first_checkpoint.top_known_number) == (
        0,
        0,
    )
    assert second_checkpoint.bill_count == 0


def test_a_missing_bill_makes_a_later_number_miss() -> None:
    known_numbers = _get_known_numbers([(date(1957, 3, 1), 3)])

    (first_checkpoint, _) = get_bill_series_checkpoints(
        [date(1957, 2, 1), date(1957, 3, 1)], known_numbers
    )

    (miss,) = first_checkpoint.misses
    assert miss.kind == BillSeriesCheckpointMissKind.FEWER_BILLS_THAN_NUMBERS
    assert (miss.first_sitting_date, miss.ordinal, miss.bill_count) == (
        date(1957, 3, 1),
        3,
        2,
    )


def test_an_extra_bill_makes_a_number_miss() -> None:
    known_numbers = _get_known_numbers([(date(1957, 3, 1), 2)])

    (first_checkpoint, _) = get_bill_series_checkpoints(
        [date(1957, 2, 1), date(1957, 2, 8), date(1957, 3, 1)], known_numbers
    )

    (miss,) = first_checkpoint.misses
    assert miss.kind == BillSeriesCheckpointMissKind.MORE_BILLS_THAN_NUMBERS
    assert (miss.first_sitting_date, miss.ordinal, miss.bill_count) == (
        date(1957, 3, 1),
        2,
        2,
    )


def test_bills_read_on_the_same_day_count_as_read_before_a_later_day_only() -> None:
    known_numbers = _get_known_numbers([(date(1957, 3, 1), 1), (date(1957, 3, 1), 2)])

    (first_checkpoint, _) = get_bill_series_checkpoints(
        [date(1957, 3, 1), date(1957, 3, 1)], known_numbers
    )

    assert first_checkpoint.misses == []


def test_the_second_series_starts_on_the_first_of_may_1959() -> None:
    (first_checkpoint, second_checkpoint) = get_bill_series_checkpoints(
        [date(1959, 4, 30), date(1959, 5, 1)], []
    )

    assert (first_checkpoint.bill_count, second_checkpoint.bill_count) == (1, 1)
