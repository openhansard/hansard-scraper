import argparse
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Optional, Union

from sqlmodel import Session

from crud.budget_line import BudgetLineRow, CRUDBudgetLine
from crud.budget_report import BudgetReportRow, CRUDBudgetReport
from database.budget import BudgetLine, BudgetReport
from database.init import engine
from enums import BudgetReportKind
from logs import logger
from populate.budget_reports import (
    BudgetPlan,
    get_budget_counts,
    get_budget_plan,
    write_budget_plan,
)
from populate.written_tables import vacuum_analyze_written_tables
from settings import settings
from utils.write_target import validate_can_write

_LOGGED_INVOLVED_LIMIT = 20
_KEY_TO_VALUE = dict[tuple[object, ...], object]
_LIST_SEPARATOR = ", "
_NONE_TEXT = "none"


@dataclass(frozen=True)
class _TableDifference:
    added_count: int
    removed_count: int
    changed_count: int
    involved_ids: list[str]


@dataclass(frozen=True)
class _BudgetReportValue:
    financial_year: int
    kind: str
    body_printed: Optional[str]
    head_code: Optional[str]
    is_on_account: bool
    period_printed: Optional[str]


@dataclass(frozen=True)
class _BudgetLineValue:
    kind: str
    side: Optional[str]
    head_printed: Optional[str]
    head_code: Optional[str]
    amount_printed: Optional[str]
    flag: Optional[str]
    paper_printed: Optional[str]
    period_printed: Optional[str]
    wording_printed: Optional[str]


def _build_table_difference(
    stored_key_to_value: _KEY_TO_VALUE, planned_key_to_value: _KEY_TO_VALUE
) -> _TableDifference:
    added_keys = planned_key_to_value.keys() - stored_key_to_value.keys()
    removed_keys = stored_key_to_value.keys() - planned_key_to_value.keys()
    changed_keys = {
        key
        for key in planned_key_to_value.keys() & stored_key_to_value.keys()
        if planned_key_to_value[key] != stored_key_to_value[key]
    }
    return _TableDifference(
        len(added_keys),
        len(removed_keys),
        len(changed_keys),
        sorted(
            {
                str(involved_id)
                for involved_id, *_ in added_keys | removed_keys | changed_keys
            }
        ),
    )


def _log_table_difference(label: str, difference: _TableDifference) -> None:
    shown_ids = difference.involved_ids[:_LOGGED_INVOLVED_LIMIT]
    hidden_count = len(difference.involved_ids) - len(shown_ids)
    involved = _LIST_SEPARATOR.join(shown_ids) or _NONE_TEXT
    if hidden_count > 0:
        involved = f"{involved} and {hidden_count:,} more"
    logger.info(
        f"{label}: {difference.added_count:,} to add, {difference.removed_count:,} to remove, {difference.changed_count:,} to change; involved: {involved}"
    )


def _get_budget_report_map(
    budget_reports: Sequence[Union[BudgetReport, BudgetReportRow]],
) -> _KEY_TO_VALUE:
    return {
        (budget_report.sprs_report_id,): _BudgetReportValue(
            budget_report.financial_year,
            budget_report.kind,
            budget_report.body_printed,
            budget_report.head_code,
            budget_report.is_on_account,
            budget_report.period_printed,
        )
        for budget_report in budget_reports
    }


def _get_budget_line_map(
    budget_lines: Sequence[Union[BudgetLine, BudgetLineRow]],
) -> _KEY_TO_VALUE:
    return {
        (
            budget_line.sprs_report_id,
            budget_line.ordinal,
            budget_line.position,
        ): _BudgetLineValue(
            budget_line.kind,
            budget_line.side,
            budget_line.head_printed,
            budget_line.head_code,
            budget_line.amount_printed,
            budget_line.flag,
            budget_line.paper_printed,
            budget_line.period_printed,
            budget_line.wording_printed,
        )
        for budget_line in budget_lines
    }


def _log_counts(plan: BudgetPlan) -> None:
    year_to_row_count = Counter(
        budget_report.financial_year for budget_report in plan.budget_reports
    )
    for year in sorted(plan.year_to_report_count.keys() | year_to_row_count.keys()):
        logger.info(
            f"FY{year}: {plan.year_to_report_count[year]:,} reports of a main Budget, {year_to_row_count[year]:,} rows"
        )
    counts = get_budget_counts(plan.budget_reports, plan.budget_lines)
    kind_to_row_count: Counter[BudgetReportKind] = Counter()
    for (_, kind), row_count in counts.year_kind_to_report_count.items():
        kind_to_row_count[kind] += row_count
    for kind, row_count in sorted(kind_to_row_count.items()):
        logger.info(f"{kind}: {row_count:,} budget reports")
    for (kind, flag), line_count in sorted(
        counts.kind_flag_to_line_count.items(), key=str
    ):
        logger.info(f"{kind} {flag or _NONE_TEXT}: {line_count:,} budget lines")
    numberless_debate_count = sum(
        1
        for budget_report in plan.budget_reports
        if budget_report.kind == BudgetReportKind.HEAD_DEBATE
        and budget_report.head_code is None
        and not budget_report.is_on_account
    )
    logger.info(f"Head debates with no head number: {numberless_debate_count:,}")
    logger.info(
        f"Reports with a sum line or list of heads the rule cannot read: {_LIST_SEPARATOR.join(map(str, plan.unread_report_ids)) or _NONE_TEXT}"
    )


def _apply_budget_plan(session: Session, is_commit: bool) -> None:
    plan = get_budget_plan(session)
    _log_counts(plan)
    logger.info(
        f"Plan: {len(plan.budget_reports):,} budget reports and {len(plan.budget_lines):,} budget lines"
    )
    _log_table_difference(
        "Budget reports",
        _build_table_difference(
            _get_budget_report_map(CRUDBudgetReport(session).get_rows()),
            _get_budget_report_map(plan.budget_reports),
        ),
    )
    _log_table_difference(
        "Budget lines",
        _build_table_difference(
            _get_budget_line_map(CRUDBudgetLine(session).get_rows()),
            _get_budget_line_map(plan.budget_lines),
        ),
    )
    if not is_commit:
        logger.info("Dry run: nothing written")
        return

    write_budget_plan(session, plan)
    session.commit()
    logger.info("Committed")
    vacuum_analyze_written_tables(
        session, [BudgetReport.__tablename__, BudgetLine.__tablename__]
    )


def apply_budget_reports(is_commit: bool) -> None:
    if is_commit:
        validate_can_write(settings.database_url)
    with Session(engine) as session:
        _apply_budget_plan(session, is_commit)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Store what each Budget report prints: its year, kind and head, and the sums voted"
    )
    parser.add_argument(
        "--commit",
        action="store_true",
        help="write both tables afresh, and check the stored counts against the plan; without it the script only reports the plan and the rows it would add, remove and change",
    )
    arguments = parser.parse_args()
    apply_budget_reports(arguments.commit)
