import argparse
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from pydantic import TypeAdapter
from sqlmodel import Session

import database.speech  # noqa: F401 registers Speech so the Report relationship resolves
from database.init import build_read_only_engine, engine
from exceptions import (
    HansardGatewayError,
    HansardSelectCommitteeListUnavailableError,
    HansardSettingError,
)
from gateway.select_committee import get_select_committee_search_rows
from gateway.telegram import send_telegram_message
from logs import logger
from populate.select_committee_reports import (
    LinkedSelectCommitteeReport,
    SelectCommitteeReportPlan,
    UnlinkedSelectCommitteeReport,
    get_select_committee_report_plan,
    write_select_committee_report_plan,
)
from schemas.select_committee_search_response import SelectCommitteeSearchRow
from services.refresh import (
    build_select_committee_changes_message,
    build_select_committee_list_skipped_message,
    build_select_committee_run_failure_message,
    get_alert_error_text,
    get_singapore_today,
    get_telegram_text,
)
from settings import settings
from utils.write_target import validate_can_write


def _read_listing_file(listing_file: Path) -> list[SelectCommitteeSearchRow]:
    return TypeAdapter(list[SelectCommitteeSearchRow]).validate_json(
        listing_file.read_bytes()
    )


def _send_alert(text: str) -> None:
    if settings.telegram_bot_token is None:
        return
    if settings.telegram_chat_id is None:
        return
    try:
        send_telegram_message(
            settings.telegram_bot_token,
            settings.telegram_chat_id,
            get_telegram_text(text),
        )
    except HansardGatewayError as error:
        logger.warning(f"Alert not sent: {error}")


def _validate_can_store_select_committee_reports() -> None:
    if settings.telegram_bot_token is None:
        raise HansardSettingError(
            "A commit run sends alerts and needs TELEGRAM_BOT_TOKEN"
        )
    if settings.telegram_chat_id is None:
        raise HansardSettingError(
            "A commit run sends alerts and needs TELEGRAM_CHAT_ID"
        )


def _get_link_text(linked_report: LinkedSelectCommitteeReport) -> str:
    return (
        f"report {linked_report.parliament_report_id} ({linked_report.printed_title}) "
        f"to {linked_report.bill_title} by {linked_report.rule.value}"
    )


def _get_unlinked_report_text(unlinked_report: UnlinkedSelectCommitteeReport) -> str:
    return f"report {unlinked_report.parliament_report_id} ({unlinked_report.printed_title})"


def _log_plan(plan: SelectCommitteeReportPlan) -> None:
    logger.info(
        f"Parliament's list: {plan.listed_report_count:,} reports, {plan.stored_report_count:,} stored"
    )
    logger.info(f"Reports to insert: {len(plan.search_rows_to_insert):,}")
    rule_to_link_count = Counter(link.rule for link in plan.links)
    for rule, link_count in sorted(rule_to_link_count.items()):
        logger.info(f"Links by {rule.value}: {link_count:,}")
    logger.info(
        f"Reports with no Bill: {len(plan.unlinked_reports):,}, "
        f"{sum(unlinked_report.is_new for unlinked_report in plan.unlinked_reports):,} of them new"
    )
    for linked_report in plan.linked_reports:
        logger.info(f"Link: {_get_link_text(linked_report)}")
    for unlinked_report in plan.unlinked_reports:
        if unlinked_report.is_new:
            logger.info(f"No Bill: {_get_unlinked_report_text(unlinked_report)}")


def _send_changes_alert(plan: SelectCommitteeReportPlan) -> None:
    new_unlinked_reports = [
        unlinked_report
        for unlinked_report in plan.unlinked_reports
        if unlinked_report.is_new
    ]
    if not plan.linked_reports and not new_unlinked_reports:
        return
    _send_alert(
        build_select_committee_changes_message(
            [_get_link_text(linked_report) for linked_report in plan.linked_reports],
            [
                _get_unlinked_report_text(unlinked_report)
                for unlinked_report in new_unlinked_reports
            ],
        )
    )


def _refresh_from_listing_file(is_commit: bool, listing_file: Path) -> None:
    search_rows = _read_listing_file(listing_file)
    logger.info(
        f"Parliament's list read from {listing_file}, not fetched: {len(search_rows):,} reports, as the file holds them"
    )
    if not is_commit:
        with Session(build_read_only_engine(settings.database_url)) as session:
            plan = get_select_committee_report_plan(session, search_rows)
        _log_plan(plan)
        logger.info("Dry run: nothing written")
        return

    validate_can_write(settings.database_url)
    with Session(engine) as session:
        plan = get_select_committee_report_plan(session, search_rows)
        write_select_committee_report_plan(session, plan)
        session.commit()
        _log_plan(plan)


def refresh_select_committee_reports(
    now: datetime, is_commit: bool, listing_file: Path | None = None
) -> None:
    if listing_file is not None:
        _refresh_from_listing_file(is_commit, listing_file)
        return

    today = get_singapore_today(now)
    if not is_commit:
        with Session(build_read_only_engine(settings.database_url)) as session:
            plan = get_select_committee_report_plan(
                session, get_select_committee_search_rows(today)
            )
        _log_plan(plan)
        logger.info("Dry run: nothing written")
        return

    _validate_can_store_select_committee_reports()
    validate_can_write(settings.database_url)
    with Session(engine) as session:
        try:
            plan = get_select_committee_report_plan(
                session, get_select_committee_search_rows(today)
            )
            write_select_committee_report_plan(session, plan)
            session.commit()
            _log_plan(plan)
            _send_changes_alert(plan)
        except HansardGatewayError as error:
            _send_alert(build_select_committee_list_skipped_message(str(error)))
            return
        except HansardSelectCommitteeListUnavailableError as error:
            _send_alert(build_select_committee_list_skipped_message(str(error)))
            return
        except Exception as unexpected_failure:  # noqa: BLE001 a failed run alerts before the error propagates
            _send_alert(
                build_select_committee_run_failure_message(
                    get_alert_error_text(unexpected_failure)
                )
            )
            raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Read Parliament's list of Select Committee reports, store the new ones and link each unlinked report to its Bills"
    )
    parser.add_argument(
        "--commit",
        action="store_true",
        help="write the reports and links in one transaction; without it the run reads the list and logs the plan",
    )
    parser.add_argument(
        "--listing-file",
        type=Path,
        help="read Parliament's list from this JSON file of rows instead of fetching it, for a database rebuild; sends no alert and lets errors raise",
    )
    arguments = parser.parse_args()
    refresh_select_committee_reports(
        datetime.now(timezone.utc), arguments.commit, arguments.listing_file
    )
