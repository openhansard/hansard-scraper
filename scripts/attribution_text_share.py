import argparse
from collections import Counter
from pathlib import Path
from typing import Optional

from sqlmodel import Session

from database.init import engine
from enums import AttributionCategory
from logs import logger
from populate.attribution_figures import get_attribution_figures
from services.attribution import (
    ReportTypeFigures,
)

_PERCENT = 100
_NO_DENOMINATOR = "n/a"


def _get_percent(numerator: int, denominator: int) -> str:
    if denominator == 0:
        return _NO_DENOMINATOR
    return f"{_PERCENT * numerator / denominator:.2f}%"


def _get_share(numerator: int, denominator: int) -> str:
    return f"{numerator} / {denominator} = {_get_percent(numerator, denominator)}"


def _get_attributed_count(category_to_count: Counter[AttributionCategory]) -> int:
    return (
        category_to_count[AttributionCategory.LINKED]
        + category_to_count[AttributionCategory.CREDITED]
    )


def _log_report_type_figures(report_type: str, figures: ReportTypeFigures) -> None:
    linked_row_count = figures.category_to_row_count[AttributionCategory.LINKED]
    adr_denominator = (
        linked_row_count
        + figures.category_to_row_count[AttributionCategory.NAMED_UNLINKED]
    )
    attributed_row_count = _get_attributed_count(figures.category_to_row_count)
    attributed_character_count = _get_attributed_count(
        figures.category_to_character_count
    )
    reports_with_rows = figures.report_count - figures.zero_row_report_count
    logger.info(f"  {report_type}: {figures.report_count} reports")
    logger.info(
        f"    1. ADR 0001 rate:  {_get_share(linked_row_count, adr_denominator)}"
    )
    logger.info(
        f"    2. All-rows rate:  {_get_share(attributed_row_count, sum(figures.category_to_row_count.values()))}"
    )
    logger.info(
        f"    3. Text share:     {_get_share(attributed_character_count, figures.body_total)} chars"
    )
    logger.info(
        f"    Zero-row reports:  {_get_share(figures.zero_row_report_count, figures.report_count)}"
    )
    logger.info(
        f"    Single-speaker collapses, reports: {_get_share(figures.collapse_report_count, reports_with_rows)}"
    )
    logger.info(
        f"    Single-speaker collapses, body chars: {_get_share(figures.collapse_character_count, figures.body_total)}"
    )


def _log_rates(
    category_to_row_count: Counter[AttributionCategory],
    category_to_character_count: Counter[AttributionCategory],
    body_total: int,
) -> None:
    rows_total = sum(category_to_row_count.values())
    linked_row_count = category_to_row_count[AttributionCategory.LINKED]
    adr_denominator = (
        linked_row_count + category_to_row_count[AttributionCategory.NAMED_UNLINKED]
    )
    attributed_row_count = _get_attributed_count(category_to_row_count)
    attributed_character_count = _get_attributed_count(category_to_character_count)
    logger.info(
        f"1. ADR 0001 rate:  {linked_row_count} / {adr_denominator} = {_get_percent(linked_row_count, adr_denominator)}"
    )
    logger.info(
        f"2. All-rows rate:  {attributed_row_count} / {rows_total} = {_get_percent(attributed_row_count, rows_total)}"
    )
    logger.info(
        f"3. Text share:     {attributed_character_count} / {body_total} chars = {_get_percent(attributed_character_count, body_total)}"
    )


def attribution_text_share(output_path: Optional[Path]) -> None:
    if output_path is not None:
        logger.add(output_path, format="{message}", mode="w")
    with Session(engine) as session:
        attribution_figures = get_attribution_figures(session)

    headline_figures, *reported_figures = attribution_figures
    category_to_row_count = headline_figures.category_to_row_count
    category_to_character_count = headline_figures.category_to_character_count
    body_total = headline_figures.body_total
    body_in_zero_row_reports = headline_figures.body_in_zero_row_reports
    stored_character_count = sum(category_to_character_count.values())

    logger.info(
        f"{headline_figures.group}: {headline_figures.report_count} reports with markdown, "
        f"{headline_figures.reports_with_rows_count} with speech rows, {sum(category_to_row_count.values())} speech rows"
    )
    _log_rates(category_to_row_count, category_to_character_count, body_total)
    logger.info("Where the body text goes (chars, share of body):")
    for label, character_count in (
        ("linked rows", category_to_character_count[AttributionCategory.LINKED]),
        (
            "credited rows (no label, member credited)",
            category_to_character_count[AttributionCategory.CREDITED],
        ),
        (
            "named but unlinked rows",
            category_to_character_count[AttributionCategory.NAMED_UNLINKED],
        ),
        (
            "ADR-excluded rows (hon. Members, stage directions)",
            category_to_character_count[AttributionCategory.ADR_EXCLUDED],
        ),
        (
            "rows with no speaker",
            category_to_character_count[AttributionCategory.NO_SPEAKER],
        ),
        ("reports with no rows", body_in_zero_row_reports),
        (
            "dropped inside reports with rows (preamble, headings, labels)",
            body_total - stored_character_count - body_in_zero_row_reports,
        ),
    ):
        logger.info(
            f"  {label:<64} {character_count:>12} {_get_percent(character_count, body_total):>7}"
        )
    category_value_to_row_count = {
        category.value: row_count
        for category, row_count in category_to_row_count.items()
    }
    logger.info(f"Rows by category: {category_value_to_row_count}")
    for group_figures in reported_figures:
        logger.info(f"{group_figures.group}, beside the headline:")
        _log_rates(
            group_figures.category_to_row_count,
            group_figures.category_to_character_count,
            group_figures.body_total,
        )

    for group_figures in attribution_figures:
        logger.info(f"{group_figures.group}, by report type:")
        for report_type in sorted(group_figures.report_type_to_figures):
            _log_report_type_figures(
                report_type, group_figures.report_type_to_figures[report_type]
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="The three attribution numbers, by Parliament group and by report type"
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="also write the log lines to this file, such as docs/figures/2026-10-17-round8.txt",
    )
    attribution_text_share(parser.parse_args().output)
