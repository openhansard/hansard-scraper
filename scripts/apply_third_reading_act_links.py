import argparse
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from typing import Optional

from sqlmodel import Session

import database.speech  # noqa: F401 registers Speech so the Report relationship resolves
from crud.act import ActRow, CRUDAct
from crud.act_history_entry import ActHistoryEntryRow, CRUDActHistoryEntry
from crud.bill import BillRow, CRUDBill
from crud.bill_key import BillKeyRow, CRUDBillKey
from crud.bill_report import BillReportSittingDateReportTypeRow, CRUDBillReport
from crud.speech import CRUDSpeech
from database.act import ActHistoryEntry
from database.bill_key import BillKey
from database.init import engine
from enums import ActHistoryEntryKind, BillLinkSource, BillReportRole
from exceptions import HansardWriteCheckError
from logs import logger
from populate.written_tables import vacuum_analyze_written_tables
from services.act_link import (
    BillLink,
    LinkableBill,
    build_bill_lookups,
    get_stored_third_reading_bill_link,
)
from services.bill import NOT_THIRD_READING_PATTERNS, THIRD_READING_PATTERN
from settings import settings
from utils.act_link_update import ActHistoryEntryBillLinkUpdate, BillKeyActCountUpdate
from utils.write_target import validate_can_write

_LINKABLE_KINDS = frozenset({ActHistoryEntryKind.ACT, ActHistoryEntryKind.ORDINANCE})
_TITLE_LINK_SOURCES = frozenset(
    {
        BillLinkSource.FIRST_READING_DATE,
        BillLinkSource.THIRD_READING_DATE,
        BillLinkSource.SECOND_READING_DATE,
        BillLinkSource.LOOSE_TITLE_READING_DATES,
    }
)


@dataclass(frozen=True)
class ThirdReadingMove:
    act_history_entry_id: int
    sso_code: str
    ordinal: int
    printed_title: str
    third_reading_date: date
    stored_bill_id: int
    stored_bill_link_source: BillLinkSource
    bill_id: int
    bill_link_source: BillLinkSource


@dataclass(frozen=True)
class _TitleLinkedEntry:
    entry_row: ActHistoryEntryRow
    bill_id: int
    bill_link_source: BillLinkSource
    third_reading_date: date


def _get_title_linked_entries(
    act_history_entry_rows: list[ActHistoryEntryRow],
) -> list[_TitleLinkedEntry]:
    return [
        _TitleLinkedEntry(
            entry_row,
            entry_row.bill_id,
            entry_row.bill_link_source,
            entry_row.third_reading_date,
        )
        for entry_row in act_history_entry_rows
        if entry_row.kind in _LINKABLE_KINDS
        and entry_row.bill_id is not None
        and entry_row.bill_link_source is not None
        and entry_row.bill_link_source in _TITLE_LINK_SOURCES
        and entry_row.third_reading_date is not None
    ]


def get_unmatched_third_reading_report_ids(
    act_history_entry_rows: list[ActHistoryEntryRow],
    bill_report_rows: list[BillReportSittingDateReportTypeRow],
) -> list[int]:
    bill_id_to_report_dates: dict[int, set[date]] = defaultdict(set)
    for bill_report_row in bill_report_rows:
        bill_id_to_report_dates[bill_report_row.bill_id].add(
            bill_report_row.sitting_date.date()
        )
    unmatched_third_reading_dates = {
        title_linked_entry.third_reading_date
        for title_linked_entry in _get_title_linked_entries(act_history_entry_rows)
        if title_linked_entry.third_reading_date
        not in bill_id_to_report_dates[title_linked_entry.bill_id]
    }
    return sorted(
        {
            bill_report_row.report_id
            for bill_report_row in bill_report_rows
            if bill_report_row.sitting_date.date() in unmatched_third_reading_dates
        }
    )


def get_third_reading_moves(
    act_rows: list[ActRow],
    act_history_entry_rows: list[ActHistoryEntryRow],
    bill_rows: list[BillRow],
    bill_report_rows: list[BillReportSittingDateReportTypeRow],
    third_reading_report_ids: frozenset[int],
) -> list[ThirdReadingMove]:
    bill_id_to_report_dates: dict[int, list[date]] = defaultdict(list)
    bill_id_to_third_reading_dates: dict[int, list[date]] = defaultdict(list)
    for bill_report_row in bill_report_rows:
        sitting_date = bill_report_row.sitting_date.date()
        bill_id_to_report_dates[bill_report_row.bill_id].append(sitting_date)
        if bill_report_row.report_id in third_reading_report_ids:
            bill_id_to_third_reading_dates[bill_report_row.bill_id].append(sitting_date)
    bill_ids = [bill_row.id for bill_row in bill_rows]
    bill_id_to_index = {
        bill_id: bill_index for bill_index, bill_id in enumerate(bill_ids)
    }
    title_key_to_linkable_bills: dict[str, list[LinkableBill]] = defaultdict(list)
    for bill_index, bill_row in enumerate(bill_rows):
        title_key_to_linkable_bills[bill_row.title_key].append(
            LinkableBill(
                bill_index,
                bill_id_to_report_dates[bill_row.id],
                bill_id_to_third_reading_dates[bill_row.id],
            )
        )
    bill_lookups = build_bill_lookups(title_key_to_linkable_bills, {})
    act_id_to_sso_code = {act_row.id: act_row.sso_code for act_row in act_rows}
    third_reading_moves = []
    for title_linked_entry in _get_title_linked_entries(act_history_entry_rows):
        stored_bill_link = BillLink(
            bill_id_to_index[title_linked_entry.bill_id],
            title_linked_entry.bill_link_source,
        )
        bill_link = get_stored_third_reading_bill_link(
            title_linked_entry.entry_row.printed_title,
            stored_bill_link,
            title_linked_entry.third_reading_date,
            bill_lookups,
        )
        if bill_link == stored_bill_link:
            continue
        third_reading_moves.append(
            ThirdReadingMove(
                title_linked_entry.entry_row.id,
                act_id_to_sso_code[title_linked_entry.entry_row.act_id],
                title_linked_entry.entry_row.ordinal,
                title_linked_entry.entry_row.printed_title,
                title_linked_entry.third_reading_date,
                title_linked_entry.bill_id,
                title_linked_entry.bill_link_source,
                bill_ids[bill_link.bill_index],
                bill_link.source,
            )
        )
    return third_reading_moves


def _get_bill_id_to_act_count(
    act_rows: list[ActRow],
    act_history_entry_rows: list[ActHistoryEntryRow],
    third_reading_moves: list[ThirdReadingMove],
) -> dict[int, int]:
    entry_id_to_moved_bill_id = {
        third_reading_move.act_history_entry_id: third_reading_move.bill_id
        for third_reading_move in third_reading_moves
    }
    bill_id_to_act_ids: dict[int, set[int]] = defaultdict(set)
    for entry_row in act_history_entry_rows:
        bill_id = entry_id_to_moved_bill_id.get(entry_row.id, entry_row.bill_id)
        if bill_id is not None:
            bill_id_to_act_ids[bill_id].add(entry_row.act_id)
    for act_row in act_rows:
        if act_row.bill_id is not None:
            bill_id_to_act_ids[act_row.bill_id].add(act_row.id)
    return {bill_id: len(act_ids) for bill_id, act_ids in bill_id_to_act_ids.items()}


def _get_moved_bill_ids(third_reading_moves: list[ThirdReadingMove]) -> set[int]:
    return {
        bill_id
        for third_reading_move in third_reading_moves
        for bill_id in (third_reading_move.stored_bill_id, third_reading_move.bill_id)
    }


def get_act_count_updates(
    act_rows: list[ActRow],
    act_history_entry_rows: list[ActHistoryEntryRow],
    bill_key_rows: list[BillKeyRow],
    third_reading_moves: list[ThirdReadingMove],
) -> list[BillKeyActCountUpdate]:
    bill_id_to_act_count = _get_bill_id_to_act_count(
        act_rows, act_history_entry_rows, third_reading_moves
    )
    moved_bill_ids = _get_moved_bill_ids(third_reading_moves)
    return [
        BillKeyActCountUpdate(
            bill_key_row.id, bill_id_to_act_count.get(bill_key_row.bill_id, 0)
        )
        for bill_key_row in bill_key_rows
        if bill_key_row.bill_id in moved_bill_ids
        and bill_key_row.act_count != bill_id_to_act_count.get(bill_key_row.bill_id, 0)
    ]


def _get_session_third_reading_moves(session: Session) -> list[ThirdReadingMove]:
    act_history_entry_rows = CRUDActHistoryEntry(session).get_rows()
    bill_report_rows = [
        bill_report_row
        for bill_report_row in CRUDBillReport(
            session
        ).get_sitting_date_report_type_rows()
        if bill_report_row.role == BillReportRole.READING
    ]
    third_reading_report_ids = frozenset(
        CRUDSpeech(
            session
        ).get_report_ids_by_report_ids_and_transcript_regex_and_transcript_not_regexes(
            get_unmatched_third_reading_report_ids(
                act_history_entry_rows, bill_report_rows
            ),
            THIRD_READING_PATTERN,
            NOT_THIRD_READING_PATTERNS,
        )
    )
    return get_third_reading_moves(
        CRUDAct(session).get_rows(),
        act_history_entry_rows,
        CRUDBill(session).get_rows(),
        bill_report_rows,
        third_reading_report_ids,
    )


def _validate_can_commit_write(
    session: Session,
    third_reading_moves: list[ThirdReadingMove],
    moved_count: int,
    act_count_updates: list[BillKeyActCountUpdate],
    updated_act_count: int,
) -> None:
    if moved_count != len(third_reading_moves):
        raise HansardWriteCheckError(
            f"Moved {moved_count} entries, planned {len(third_reading_moves)}"
        )
    if updated_act_count != len(act_count_updates):
        raise HansardWriteCheckError(
            f"Updated {updated_act_count} bill key Act counts, planned {len(act_count_updates)}"
        )
    act_history_entry_rows = CRUDActHistoryEntry(session).get_rows()
    entry_id_to_row = {entry_row.id: entry_row for entry_row in act_history_entry_rows}
    for third_reading_move in third_reading_moves:
        entry_row = entry_id_to_row[third_reading_move.act_history_entry_id]
        if (
            entry_row.bill_id != third_reading_move.bill_id
            or entry_row.bill_link_source != third_reading_move.bill_link_source
        ):
            raise HansardWriteCheckError(
                f"Entry {third_reading_move.sso_code} {third_reading_move.ordinal} reads bill {entry_row.bill_id} {entry_row.bill_link_source} after the write"
            )
    bill_id_to_act_count = _get_bill_id_to_act_count(
        CRUDAct(session).get_rows(), act_history_entry_rows, []
    )
    for bill_key_row in CRUDBillKey(session).get_rows_by_bill_ids(
        sorted(_get_moved_bill_ids(third_reading_moves))
    ):
        if bill_key_row.act_count != bill_id_to_act_count.get(bill_key_row.bill_id, 0):
            raise HansardWriteCheckError(
                f"Bill {bill_key_row.bill_id}: stored Act count {bill_key_row.act_count}, its links give {bill_id_to_act_count.get(bill_key_row.bill_id, 0)}"
            )
    remaining_moves = _get_session_third_reading_moves(session)
    if remaining_moves:
        raise HansardWriteCheckError(
            f"{len(remaining_moves)} entries still move after the write"
        )


def apply_third_reading_act_links(
    is_commit: bool, expected_entry_ids: Optional[list[int]]
) -> None:
    if is_commit:
        validate_can_write(settings.database_url)
    with Session(engine) as session:
        third_reading_moves = _get_session_third_reading_moves(session)
        for third_reading_move in third_reading_moves:
            logger.info(
                f"{third_reading_move.sso_code} {third_reading_move.ordinal} "
                f"(entry {third_reading_move.act_history_entry_id}) "
                f"{third_reading_move.printed_title!r}, third reading {third_reading_move.third_reading_date}: "
                f"bill {third_reading_move.stored_bill_id} {third_reading_move.stored_bill_link_source} -> "
                f"bill {third_reading_move.bill_id} {third_reading_move.bill_link_source}"
            )
        act_count_updates = get_act_count_updates(
            CRUDAct(session).get_rows(),
            CRUDActHistoryEntry(session).get_rows(),
            CRUDBillKey(session).get_rows_by_bill_ids(
                sorted(_get_moved_bill_ids(third_reading_moves))
            ),
            third_reading_moves,
        )
        for act_count_update in act_count_updates:
            logger.info(
                f"billkey {act_count_update.id}: Act count -> {act_count_update.act_count}"
            )
        logger.info(
            f"Plan: {len(third_reading_moves):,} entries to move, {len(act_count_updates):,} bill key Act counts to update"
        )
        if not is_commit:
            logger.info("Dry run: nothing written")
            return

        planned_entry_ids = sorted(
            third_reading_move.act_history_entry_id
            for third_reading_move in third_reading_moves
        )
        if planned_entry_ids != sorted(expected_entry_ids or []):
            raise HansardWriteCheckError(
                f"The plan moves entries {planned_entry_ids}, not the expected {sorted(expected_entry_ids or [])}"
            )
        moved_count = CRUDActHistoryEntry(session).set_bill_links_bulk(
            [
                ActHistoryEntryBillLinkUpdate(
                    third_reading_move.act_history_entry_id,
                    third_reading_move.bill_id,
                    third_reading_move.bill_link_source,
                )
                for third_reading_move in third_reading_moves
            ]
        )
        updated_act_count = CRUDBillKey(session).set_act_counts_bulk(act_count_updates)
        _validate_can_commit_write(
            session,
            third_reading_moves,
            moved_count,
            act_count_updates,
            updated_act_count,
        )
        session.commit()
        logger.info("Committed")
        vacuum_analyze_written_tables(
            session, [ActHistoryEntry.__tablename__, BillKey.__tablename__]
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Move each title-linked Legislative History entry whose printed third-reading date is on no report of its bill to the one bill of the same loose title key read a third time that day, and update the Act count of each bill key the moves touch"
    )
    parser.add_argument(
        "--commit",
        action="store_true",
        help="write, then check that every moved entry reads its new bill, that each touched bill key holds the Act count its links give, and that no entry still moves; without it the script only logs the moves",
    )
    parser.add_argument(
        "--expected-entry-ids",
        type=lambda value: [int(entry_id) for entry_id in value.split(",")],
        help="with --commit: the acthistoryentry ids the dry run listed, comma separated; the commit refuses a plan that moves any other set",
    )
    arguments = parser.parse_args()
    apply_third_reading_act_links(arguments.commit, arguments.expected_entry_ids)
