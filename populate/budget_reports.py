from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Optional, Union

from sqlmodel import Session

from crud.bill_report import BillReadingRow, CRUDBillReport
from crud.budget_line import BudgetLineRow, CRUDBudgetLine
from crud.budget_report import BudgetReportRow, CRUDBudgetReport
from crud.report import CRUDReport, ReportSubtitleRow
from crud.speech import CRUDSpeech, SpeechOrdinalKindRow
from database.budget import BudgetLine, BudgetReport
from enums import (
    BillClass,
    BillReportRole,
    BudgetLineFlag,
    BudgetLineKind,
    BudgetReportKind,
    ReportType,
)
from exceptions import HansardHandKeptEntryError, HansardWriteCheckError
from logs import logger
from services.budget import (
    BudgetReportReading,
    build_budget_readings,
    build_supply_bill_readings,
    join_head_codes_by_body,
)
from utils.data_files import get_hand_kept_budget_kinds

_REPORT_BATCH = 200
_BUDGET_REPORT_TYPES = (ReportType.BUDGET,)


@dataclass(frozen=True)
class BudgetPlan:
    budget_reports: list[BudgetReport]
    budget_lines: list[BudgetLine]
    year_to_report_count: Counter[int]
    unread_report_ids: list[int]


@dataclass(frozen=True)
class BudgetRefresh:
    unread_report_ids: list[int]
    failure_name: Optional[str]


@dataclass(frozen=True)
class BudgetCounts:
    year_kind_to_report_count: Counter[tuple[int, BudgetReportKind]]
    kind_flag_to_line_count: Counter[tuple[BudgetLineKind, Optional[BudgetLineFlag]]]


def _get_report_id_to_speech_rows(
    session: Session, report_ids: list[int]
) -> dict[int, list[SpeechOrdinalKindRow]]:
    report_id_to_speech_rows: defaultdict[int, list[SpeechOrdinalKindRow]] = (
        defaultdict(list)
    )
    for start in range(0, len(report_ids), _REPORT_BATCH):
        for speech_row in CRUDSpeech(session).get_ordinal_kind_rows_by_report_ids(
            report_ids[start : start + _REPORT_BATCH]
        ):
            report_id_to_speech_rows[speech_row.report_id].append(speech_row)
    return dict(report_id_to_speech_rows)


def _build_supply_bill_readings(
    session: Session, bill_reading_rows: list[BillReadingRow]
) -> list[BudgetReportReading]:
    return build_supply_bill_readings(
        bill_reading_rows,
        _get_report_id_to_speech_rows(
            session, sorted({row.report_id for row in bill_reading_rows})
        ),
    )


def _get_hand_kept_kinds() -> dict[str, Optional[BudgetReportKind]]:
    return {
        hand_kept.sprs_report_id: hand_kept.kind
        for hand_kept in get_hand_kept_budget_kinds()
    }


def _validate_can_apply_hand_kept_kinds(
    hand_kept_kinds: dict[str, Optional[BudgetReportKind]],
    report_rows: list[ReportSubtitleRow],
) -> None:
    missing_sprs_report_ids = hand_kept_kinds.keys() - {
        report_row.report_id for report_row in report_rows
    }
    if missing_sprs_report_ids:
        raise HansardHandKeptEntryError(
            f"hand_kept_budget_kinds.json: no budget report is stored under {sorted(missing_sprs_report_ids)}"
        )


def _build_plan(
    readings: list[BudgetReportReading],
    year_to_report_count: Counter[int],
    report_rows: list[ReportSubtitleRow],
) -> BudgetPlan:
    sprs_report_id_to_report_id = {
        report_row.report_id: report_row.id for report_row in report_rows
    }
    return BudgetPlan(
        [
            BudgetReport(
                financial_year=reading.financial_year,
                kind=reading.kind,
                body_printed=reading.body_printed,
                head_code=reading.head_code,
                is_on_account=reading.is_on_account,
                period_printed=reading.period_printed,
                sprs_report_id=reading.sprs_report_id,
            )
            for reading in readings
        ],
        [
            BudgetLine(
                ordinal=line.ordinal,
                position=line.position,
                kind=line.kind,
                side=line.side,
                head_printed=line.head_printed,
                head_code=line.head_code,
                amount_printed=line.amount_printed,
                flag=line.flag,
                paper_printed=line.paper_printed,
                period_printed=line.period_printed,
                wording_printed=line.wording_printed,
                sprs_report_id=reading.sprs_report_id,
            )
            for reading in readings
            for line in reading.lines
        ],
        year_to_report_count,
        sorted(
            sprs_report_id_to_report_id[reading.sprs_report_id]
            for reading in readings
            if reading.has_unread_line
        ),
    )


def get_budget_plan(session: Session) -> BudgetPlan:
    report_rows = CRUDReport(session).get_subtitle_rows_by_report_types(
        _BUDGET_REPORT_TYPES
    )
    hand_kept_kinds = _get_hand_kept_kinds()
    _validate_can_apply_hand_kept_kinds(hand_kept_kinds, report_rows)
    budget_readings = build_budget_readings(
        report_rows,
        _get_report_id_to_speech_rows(
            session, [report_row.id for report_row in report_rows]
        ),
        hand_kept_kinds,
    )
    supply_bill_readings = _build_supply_bill_readings(
        session,
        CRUDBillReport(session).get_reading_rows_by_bill_class_and_role(
            BillClass.SUPPLY, BillReportRole.READING
        ),
    )
    return _build_plan(
        [*join_head_codes_by_body(budget_readings.reports), *supply_bill_readings],
        budget_readings.year_to_report_count,
        report_rows,
    )


def get_report_budget_plan(session: Session, report_ids: list[int]) -> BudgetPlan:
    context_rows = CRUDReport(session).get_context_rows_by_ids(report_ids)
    day_report_rows = CRUDReport(
        session
    ).get_subtitle_rows_by_report_types_and_sitting_dates(
        _BUDGET_REPORT_TYPES,
        sorted(
            {
                context_row.sitting_date
                for context_row in context_rows
                if context_row.report_type == ReportType.BUDGET
            }
        ),
    )
    budget_readings = build_budget_readings(
        day_report_rows,
        _get_report_id_to_speech_rows(
            session, [report_row.id for report_row in day_report_rows]
        ),
        _get_hand_kept_kinds(),
    )
    sprs_report_ids = {context_row.report_id for context_row in context_rows}
    supply_bill_readings = _build_supply_bill_readings(
        session,
        CRUDBillReport(session).get_reading_rows_by_bill_class_and_role_and_report_ids(
            BillClass.SUPPLY, BillReportRole.READING, report_ids
        ),
    )
    return _build_plan(
        [
            *(
                reading
                for reading in budget_readings.reports
                if reading.sprs_report_id in sprs_report_ids
            ),
            *supply_bill_readings,
        ],
        budget_readings.year_to_report_count,
        day_report_rows,
    )


def get_budget_counts(
    budget_reports: Sequence[Union[BudgetReport, BudgetReportRow]],
    budget_lines: Sequence[Union[BudgetLine, BudgetLineRow]],
) -> BudgetCounts:
    return BudgetCounts(
        Counter(
            (budget_report.financial_year, budget_report.kind)
            for budget_report in budget_reports
        ),
        Counter((budget_line.kind, budget_line.flag) for budget_line in budget_lines),
    )


def _validate_can_commit_counts(
    planned_counts: BudgetCounts, stored_counts: BudgetCounts
) -> None:
    if (
        stored_counts.year_kind_to_report_count
        != planned_counts.year_kind_to_report_count
    ):
        raise HansardWriteCheckError(
            f"Stored budget reports by year and kind {dict(stored_counts.year_kind_to_report_count)}, the plan has {dict(planned_counts.year_kind_to_report_count)}"
        )
    if stored_counts.kind_flag_to_line_count != planned_counts.kind_flag_to_line_count:
        raise HansardWriteCheckError(
            f"Stored budget lines by kind and flag {dict(stored_counts.kind_flag_to_line_count)}, the plan has {dict(planned_counts.kind_flag_to_line_count)}"
        )


def write_budget_plan(session: Session, plan: BudgetPlan) -> None:
    stored_report_count = len(CRUDBudgetReport(session).get_rows())
    deleted_report_count = CRUDBudgetReport(session).delete_all()
    if deleted_report_count != stored_report_count:
        raise HansardWriteCheckError(
            f"Deleted {deleted_report_count} budget reports, read {stored_report_count}"
        )
    stored_line_count = len(CRUDBudgetLine(session).get_rows())
    deleted_line_count = CRUDBudgetLine(session).delete_all()
    if deleted_line_count != stored_line_count:
        raise HansardWriteCheckError(
            f"Deleted {deleted_line_count} budget lines, read {stored_line_count}"
        )
    CRUDBudgetReport(session).add_many(plan.budget_reports)
    CRUDBudgetLine(session).add_many(plan.budget_lines)
    _validate_can_commit_counts(
        get_budget_counts(plan.budget_reports, plan.budget_lines),
        get_budget_counts(
            CRUDBudgetReport(session).get_rows(), CRUDBudgetLine(session).get_rows()
        ),
    )


# NOTE: inserts only, because the refresh role has no DELETE grant, and a report whose row is stored is skipped so a rerun adds nothing
def _add_report_budget_rows(session: Session, report_ids: list[int]) -> list[int]:
    plan = get_report_budget_plan(session, report_ids)
    # NOTE: a day with no Budget report reads neither table, so it does not alert before the migration
    if not plan.budget_reports:
        return plan.unread_report_ids
    stored_sprs_report_ids = {
        stored_row.sprs_report_id
        for stored_row in CRUDBudgetReport(session).get_rows_by_sprs_report_ids(
            [budget_report.sprs_report_id for budget_report in plan.budget_reports]
        )
    }
    new_budget_reports = [
        budget_report
        for budget_report in plan.budget_reports
        if budget_report.sprs_report_id not in stored_sprs_report_ids
    ]
    new_budget_lines = [
        budget_line
        for budget_line in plan.budget_lines
        if budget_line.sprs_report_id not in stored_sprs_report_ids
    ]
    CRUDBudgetReport(session).add_many(new_budget_reports)
    CRUDBudgetLine(session).add_many(new_budget_lines)
    logger.info(
        f"Budget: added {len(new_budget_reports)} reports and {len(new_budget_lines)} lines"
    )
    return plan.unread_report_ids


def populate_budget_reports(session: Session, report_ids: list[int]) -> BudgetRefresh:
    try:
        with session.begin_nested():
            return BudgetRefresh(_add_report_budget_rows(session, report_ids), None)
    except Exception as unexpected_failure:  # noqa: BLE001 apply_budget_reports can rebuild these rows, so a failure here must not cost the day's reports
        failure_name = type(unexpected_failure).__name__
        logger.error(
            f"Budget: the step failed and added nothing: {failure_name}: {unexpected_failure}"
        )
        return BudgetRefresh([], failure_name)
