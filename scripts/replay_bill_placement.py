import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Optional
from unittest.mock import patch

from sqlmodel import Session

import services.bill as bill_service
from crud.bill import BillRow, CRUDBill
from crud.bill_key import CRUDBillKey
from crud.bill_report import BillReportSittingDateReportTypeRow, CRUDBillReport
from crud.report import CRUDReport, ReportPlacementRow
from database.init import build_repeatable_read_engine
from enums import (
    BillLeftOutReason,
    BillReplayDifferenceKind,
    BillReportRole,
    ReportType,
)
from logs import logger
from populate.bill_speakers import get_matching_report_ids
from populate.hand_kept_reports import get_report_id_to_row_id
from services.bill import (
    BILL_TITLE_END_PATTERN,
    FIRST_READING_PATTERN,
    NOT_FIRST_READING_PATTERNS,
    NOT_THIRD_READING_PATTERNS,
    SECOND_READING_PATTERN,
    THIRD_READING_PATTERN,
    BillPlacement,
    is_other_type_bill_reading,
    place_bill_reports,
    should_start_new_bill,
)
from services.hand_kept_report import (
    resolve_bill_title_corrections,
    resolve_hand_kept_bills,
)
from settings import settings
from utils.data_files import get_bill_title_corrections, get_hand_kept_bills
from utils.title_key import get_title_key

_BILL_REPORT_TYPES = (ReportType.BILL, ReportType.BILL_INTRODUCTION)
_REPLAYED_REPORT_COUNT = 300


@dataclass(frozen=True)
class BillReplayDifference:
    sprs_report_id: str
    title: str
    kind: BillReplayDifferenceKind


@dataclass(frozen=True)
class BillReplay:
    replayed_report_count: int
    placed_report_count: int
    left_out_reason_to_report_count: dict[BillLeftOutReason, int]
    explained_differences: list[BillReplayDifference]
    listed_differences: list[BillReplayDifference]


@dataclass(frozen=True)
class _StoredBills:
    report_id_to_bill_id: dict[int, int]
    bill_id_to_report_ids: dict[int, frozenset[int]]


def _get_candidate_report_rows(session: Session) -> list[ReportPlacementRow]:
    bill_type_report_rows = CRUDReport(session).get_placement_rows_by_report_types(
        _BILL_REPORT_TYPES
    )
    other_type_report_rows = CRUDReport(
        session
    ).get_placement_rows_by_report_types_not_in_and_title_regex(
        _BILL_REPORT_TYPES, BILL_TITLE_END_PATTERN
    )
    other_report_ids = [report_row.id for report_row in other_type_report_rows]
    first_reading_report_ids = get_matching_report_ids(
        session, other_report_ids, FIRST_READING_PATTERN, NOT_FIRST_READING_PATTERNS
    )
    second_reading_report_ids = get_matching_report_ids(
        session, other_report_ids, SECOND_READING_PATTERN, ()
    )
    third_reading_report_ids = get_matching_report_ids(
        session, other_report_ids, THIRD_READING_PATTERN, NOT_THIRD_READING_PATTERNS
    )
    return sorted(
        bill_type_report_rows
        + [
            report_row
            for report_row in other_type_report_rows
            if is_other_type_bill_reading(
                report_row.title,
                report_row.id in first_reading_report_ids,
                report_row.id in second_reading_report_ids,
                report_row.id in third_reading_report_ids,
            )
        ],
        key=lambda report_row: (report_row.sitting_date, report_row.id),
    )


def _build_bill_rows_before_replay(
    session: Session,
    stored_bill_rows: list[BillRow],
    bill_id_to_reading_bill_report_rows: dict[
        int, list[BillReportSittingDateReportTypeRow]
    ],
    replayed_report_ids: frozenset[int],
) -> list[BillRow]:
    bill_rows_before_replay: list[BillRow] = []
    for stored_bill_row in stored_bill_rows:
        kept_bill_report_rows = [
            reading_bill_report_row
            for reading_bill_report_row in bill_id_to_reading_bill_report_rows.get(
                stored_bill_row.id, []
            )
            if reading_bill_report_row.report_id not in replayed_report_ids
        ]
        if not kept_bill_report_rows:
            continue
        third_reading_report_ids = get_matching_report_ids(
            session,
            [
                kept_bill_report_row.report_id
                for kept_bill_report_row in kept_bill_report_rows
            ],
            THIRD_READING_PATTERN,
            NOT_THIRD_READING_PATTERNS,
        )
        bill_rows_before_replay.append(
            replace(
                stored_bill_row,
                first_sitting_date=min(
                    kept_bill_report_row.sitting_date
                    for kept_bill_report_row in kept_bill_report_rows
                ),
                last_sitting_date=max(
                    kept_bill_report_row.sitting_date
                    for kept_bill_report_row in kept_bill_report_rows
                ),
                is_passed=bool(third_reading_report_ids),
            )
        )
    return bill_rows_before_replay


def _should_start_new_bill_against_the_rule(
    is_passed: bool,
    last_sitting_date: datetime,
    sitting_date: datetime,
    is_first_reading: bool,
) -> bool:
    return not should_start_new_bill(
        is_passed, last_sitting_date, sitting_date, is_first_reading
    )


def _place_replayed_reports(
    is_flip_start_new_bill: bool,
    report_rows: list[ReportPlacementRow],
    first_reading_report_ids: frozenset[int],
    second_reading_report_ids: frozenset[int],
    third_reading_report_ids: frozenset[int],
    stored_bill_rows: list[BillRow],
    bill_id_to_bill_key: dict[int, str],
) -> BillPlacement:
    if not is_flip_start_new_bill:
        return place_bill_reports(
            report_rows,
            first_reading_report_ids,
            second_reading_report_ids,
            third_reading_report_ids,
            stored_bill_rows,
            bill_id_to_bill_key,
        )
    with patch.object(
        bill_service,
        "should_start_new_bill",
        _should_start_new_bill_against_the_rule,
    ):
        return place_bill_reports(
            report_rows,
            first_reading_report_ids,
            second_reading_report_ids,
            third_reading_report_ids,
            stored_bill_rows,
            bill_id_to_bill_key,
        )


def _classify_difference_kind(
    report_id: int,
    stored_bills: _StoredBills,
    replayed_report_ids: frozenset[int],
    hand_kept_report_id_groups: list[frozenset[int]],
    corrected_report_ids: frozenset[int],
) -> Optional[BillReplayDifferenceKind]:
    stored_bill_id = stored_bills.report_id_to_bill_id.get(report_id)
    if stored_bill_id is None:
        return BillReplayDifferenceKind.PLACED_BUT_NOT_STORED
    stored_report_ids = stored_bills.bill_id_to_report_ids[stored_bill_id]
    if stored_report_ids == replayed_report_ids:
        return None
    if any(
        hand_kept_report_ids & (stored_report_ids | replayed_report_ids)
        for hand_kept_report_ids in hand_kept_report_id_groups
    ):
        return BillReplayDifferenceKind.HAND_KEPT_BILL
    if corrected_report_ids & (stored_report_ids | replayed_report_ids):
        return BillReplayDifferenceKind.TITLE_CORRECTION
    return BillReplayDifferenceKind.DIFFERENT_BILL


def _build_differences(
    session: Session,
    bill_placement: BillPlacement,
    bill_id_to_kept_report_ids: dict[int, frozenset[int]],
    stored_bills: _StoredBills,
) -> list[BillReplayDifference]:
    bill_title_corrections = get_bill_title_corrections()
    hand_kept_bills = get_hand_kept_bills()
    report_id_to_row_id = get_report_id_to_row_id(
        session, bill_title_corrections, hand_kept_bills, []
    )
    hand_kept_report_id_groups = [
        frozenset(hand_kept_bill.report_ids)
        for hand_kept_bill in resolve_hand_kept_bills(
            hand_kept_bills, report_id_to_row_id
        )
    ]
    corrected_report_ids = frozenset(
        title_correction.report_id
        for title_correction in resolve_bill_title_corrections(
            bill_title_corrections, report_id_to_row_id
        )
    )
    differences: list[BillReplayDifference] = []
    for left_out_report in bill_placement.left_out_reports:
        report_row = left_out_report.report_row
        if report_row.id in stored_bills.report_id_to_bill_id:
            differences.append(
                BillReplayDifference(
                    report_row.report_id,
                    report_row.title,
                    BillReplayDifferenceKind.LEFT_OUT_BY_RULE,
                )
            )
    for placed_bill in bill_placement.placed_bills:
        kept_report_ids = (
            frozenset()
            if placed_bill.bill_id is None
            else bill_id_to_kept_report_ids.get(placed_bill.bill_id, frozenset())
        )
        replayed_report_ids = (
            frozenset(report_row.id for report_row in placed_bill.report_rows)
            | kept_report_ids
        )
        for report_row in placed_bill.report_rows:
            kind = _classify_difference_kind(
                report_row.id,
                stored_bills,
                replayed_report_ids,
                hand_kept_report_id_groups,
                corrected_report_ids,
            )
            if kind is None:
                continue
            differences.append(
                BillReplayDifference(report_row.report_id, report_row.title, kind)
            )
    return differences


def get_bill_replay(session: Session, is_flip_start_new_bill: bool) -> BillReplay:
    replayed_report_rows = _get_candidate_report_rows(session)[-_REPLAYED_REPORT_COUNT:]
    replayed_report_ids = [report_row.id for report_row in replayed_report_rows]
    replayed_report_id_set = frozenset(replayed_report_ids)
    first_reading_report_ids = get_matching_report_ids(
        session, replayed_report_ids, FIRST_READING_PATTERN, NOT_FIRST_READING_PATTERNS
    )
    second_reading_report_ids = get_matching_report_ids(
        session, replayed_report_ids, SECOND_READING_PATTERN, ()
    )
    third_reading_report_ids = get_matching_report_ids(
        session, replayed_report_ids, THIRD_READING_PATTERN, NOT_THIRD_READING_PATTERNS
    )
    stored_bill_rows = CRUDBill(session).get_rows_by_title_keys(
        sorted({get_title_key(report_row.title) for report_row in replayed_report_rows})
    )
    bill_id_to_reading_bill_report_rows: defaultdict[
        int, list[BillReportSittingDateReportTypeRow]
    ] = defaultdict(list)
    report_id_to_bill_id: dict[int, int] = {}
    for bill_report_row in CRUDBillReport(session).get_sitting_date_report_type_rows():
        if bill_report_row.role != BillReportRole.READING:
            continue
        bill_id_to_reading_bill_report_rows[bill_report_row.bill_id].append(
            bill_report_row
        )
        report_id_to_bill_id[bill_report_row.report_id] = bill_report_row.bill_id
    stored_bills = _StoredBills(
        report_id_to_bill_id,
        {
            bill_id: frozenset(
                reading_bill_report_row.report_id
                for reading_bill_report_row in reading_bill_report_rows
            )
            for bill_id, reading_bill_report_rows in bill_id_to_reading_bill_report_rows.items()
        },
    )
    bill_rows_before_replay = _build_bill_rows_before_replay(
        session,
        stored_bill_rows,
        bill_id_to_reading_bill_report_rows,
        replayed_report_id_set,
    )
    bill_id_to_kept_report_ids = {
        bill_row.id: frozenset(
            reading_bill_report_row.report_id
            for reading_bill_report_row in bill_id_to_reading_bill_report_rows[
                bill_row.id
            ]
            if reading_bill_report_row.report_id not in replayed_report_id_set
        )
        for bill_row in bill_rows_before_replay
    }
    bill_id_to_bill_key = {
        bill_key_row.bill_id: bill_key_row.bill_key
        for bill_key_row in CRUDBillKey(session).get_rows_by_bill_ids(
            [bill_row.id for bill_row in bill_rows_before_replay]
        )
    }
    bill_placement = _place_replayed_reports(
        is_flip_start_new_bill,
        replayed_report_rows,
        first_reading_report_ids,
        second_reading_report_ids,
        third_reading_report_ids,
        bill_rows_before_replay,
        bill_id_to_bill_key,
    )
    differences = _build_differences(
        session,
        bill_placement,
        bill_id_to_kept_report_ids,
        stored_bills,
    )
    return BillReplay(
        len(replayed_report_rows),
        sum(
            len(placed_bill.report_rows) for placed_bill in bill_placement.placed_bills
        ),
        dict(
            Counter(
                left_out_report.reason
                for left_out_report in bill_placement.left_out_reports
            )
        ),
        [
            difference
            for difference in differences
            if difference.kind != BillReplayDifferenceKind.PLACED_BUT_NOT_STORED
            and difference.kind != BillReplayDifferenceKind.DIFFERENT_BILL
        ],
        [
            difference
            for difference in differences
            if difference.kind == BillReplayDifferenceKind.PLACED_BUT_NOT_STORED
            or difference.kind == BillReplayDifferenceKind.DIFFERENT_BILL
        ],
    )


def replay_bill_placement(is_flip_start_new_bill: bool) -> None:
    read_only_engine = build_repeatable_read_engine(settings.database_url)
    with Session(read_only_engine) as session:
        bill_replay = get_bill_replay(session, is_flip_start_new_bill)
    logger.info(
        f"Replayed {bill_replay.replayed_report_count:,} reports: placed {bill_replay.placed_report_count:,}, left out {sum(bill_replay.left_out_reason_to_report_count.values()):,} ({dict(bill_replay.left_out_reason_to_report_count)}), {len(bill_replay.explained_differences):,} explained differences, {len(bill_replay.listed_differences):,} listed differences"
    )
    for difference in bill_replay.listed_differences:
        logger.info(
            f"{difference.kind}: {difference.sprs_report_id} {difference.title}"
        )
    logger.info("Nothing written")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Place the latest 300 Bill reports against the Bills stored before them with the daily rule and compare with billreport, read only"
    )
    parser.add_argument(
        "--flip-start-new-bill",
        action="store_true",
        help="invert the start-a-new-Bill test for this run, the known-bad case that must list differences before a clean replay counts",
    )
    arguments = parser.parse_args()
    replay_bill_placement(arguments.flip_start_new_bill)
