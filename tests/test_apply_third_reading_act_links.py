from datetime import date, datetime

from crud.act import ActRow
from crud.act_history_entry import ActHistoryEntryRow
from crud.bill import BillRow
from crud.bill_key import BillKeyRow
from crud.bill_report import BillReportSittingDateReportTypeRow
from enums import ActHistoryEntryKind, BillLinkSource, BillReportRole
from scripts.apply_third_reading_act_links import (
    ThirdReadingMove,
    get_act_count_updates,
    get_third_reading_moves,
    get_unmatched_third_reading_report_ids,
)
from utils.act_link_update import BillKeyActCountUpdate

_ACT_ROWS = [ActRow(1, "NCCA1972", "National Cadet Corps Act 1972", None, None, None)]
_BILL_ROWS = [
    BillRow(
        819,
        "NATIONAL CADET CORPS BILL",
        "nationalcadetcorpsbill",
        datetime(1972, 6, 2),
        datetime(1972, 6, 2),
        False,
        "24/1972",
        None,
        None,
        None,
        None,
        None,
        None,
        None,
    ),
    BillRow(
        823,
        "NATIONAL CADET CORPS BILL",
        "nationalcadetcorpsbill",
        datetime(1972, 10, 24),
        datetime(1972, 11, 22),
        True,
        "38/1972",
        None,
        None,
        None,
        None,
        None,
        None,
        None,
    ),
]
_BILL_REPORT_ROWS = [
    BillReportSittingDateReportTypeRow(
        819, 10, "a", datetime(1972, 6, 2), "bill", BillReportRole.READING
    ),
    BillReportSittingDateReportTypeRow(
        823, 11, "b", datetime(1972, 10, 24), "bill", BillReportRole.READING
    ),
    BillReportSittingDateReportTypeRow(
        823, 12, "c", datetime(1972, 11, 22), "bill", BillReportRole.READING
    ),
]


def _build_entry_row(
    bill_id: int, bill_link_source: BillLinkSource
) -> ActHistoryEntryRow:
    return ActHistoryEntryRow(
        5994,
        1,
        11,
        "National Cadet Corps Act, 1972 (Act 35 of 1972)",
        "35 of 1972",
        "National Cadet Corps Act, 1972",
        "24/1972",
        date(1972, 6, 2),
        date(1972, 11, 22),
        date(1972, 11, 22),
        None,
        ActHistoryEntryKind.ACT,
        bill_link_source,
        bill_id,
    )


def test_the_scan_reads_only_the_reports_on_an_unmatched_third_reading_date() -> None:
    assert get_unmatched_third_reading_report_ids(
        [_build_entry_row(819, BillLinkSource.FIRST_READING_DATE)], _BILL_REPORT_ROWS
    ) == [12]


def test_a_stored_entry_moves_to_the_bill_read_a_third_time_on_its_date() -> None:
    assert get_third_reading_moves(
        _ACT_ROWS,
        [_build_entry_row(819, BillLinkSource.FIRST_READING_DATE)],
        _BILL_ROWS,
        _BILL_REPORT_ROWS,
        frozenset({12}),
    ) == [
        ThirdReadingMove(
            5994,
            "NCCA1972",
            11,
            "National Cadet Corps Act, 1972",
            date(1972, 11, 22),
            819,
            BillLinkSource.FIRST_READING_DATE,
            823,
            BillLinkSource.THIRD_READING_DATE,
        )
    ]


def test_a_moved_entry_does_not_move_again() -> None:
    assert (
        get_third_reading_moves(
            _ACT_ROWS,
            [_build_entry_row(823, BillLinkSource.THIRD_READING_DATE)],
            _BILL_ROWS,
            _BILL_REPORT_ROWS,
            frozenset({12}),
        )
        == []
    )


def test_a_hand_kept_entry_never_moves() -> None:
    assert (
        get_third_reading_moves(
            _ACT_ROWS,
            [_build_entry_row(819, BillLinkSource.HAND_KEPT)],
            _BILL_ROWS,
            _BILL_REPORT_ROWS,
            frozenset({12}),
        )
        == []
    )


def test_a_move_updates_the_act_count_of_both_bills() -> None:
    entry_row = _build_entry_row(819, BillLinkSource.FIRST_READING_DATE)
    third_reading_moves = get_third_reading_moves(
        _ACT_ROWS, [entry_row], _BILL_ROWS, _BILL_REPORT_ROWS, frozenset({12})
    )

    assert get_act_count_updates(
        _ACT_ROWS,
        [entry_row],
        [BillKeyRow(1, "a", 1, 819), BillKeyRow(2, "b", 0, 823)],
        third_reading_moves,
    ) == [BillKeyActCountUpdate(1, 0), BillKeyActCountUpdate(2, 1)]
