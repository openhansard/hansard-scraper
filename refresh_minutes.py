import argparse
from datetime import date, datetime, timezone
from typing import Optional

from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import Session

from crud.minutes_run import CRUDMinutesRun
from database.init import build_read_only_engine, engine
from database.minutes_run import MinutesRun
from enums import RefreshRunStatus
from exceptions import (
    HansardForbiddenError,
    HansardGatewayError,
    HansardMinutesIndexError,
    HansardMinutesIndexUnavailableError,
    HansardSettingError,
)
from gateway.telegram import send_telegram_message
from logs import logger
from populate.minutes import (
    MinutesPlan,
    get_minutes_plan,
    get_stored_minutes_file_fault,
    get_stored_minutes_index_differences,
    populate_minutes,
)
from services.refresh import (
    SINGAPORE_TIMEZONE,
    build_minutes_file_fault_message,
    build_minutes_index_differences_message,
    build_minutes_index_not_compared_message,
    build_minutes_index_skipped_message,
    build_minutes_not_fetched_message,
    build_minutes_run_failure_message,
    build_minutes_to_review_message,
    build_unplaced_office_titles_message,
    get_alert_error_text,
    get_dates_between,
    get_recheck_start_date,
    get_singapore_today,
    get_telegram_text,
)
from settings import settings

_NONE_TEXT = "none"
_MAX_FAILURE_REASON_LENGTH = 1_000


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


def _get_dates_text(sitting_dates: list[date]) -> str:
    if not sitting_dates:
        return _NONE_TEXT
    return ", ".join(sitting_date.isoformat() for sitting_date in sitting_dates)


def _get_range_text(sitting_dates: list[date]) -> str:
    if not sitting_dates:
        return _NONE_TEXT
    return f"{sitting_dates[0].isoformat()} to {sitting_dates[-1].isoformat()}"


def _log_minutes_plan(minutes_plan: MinutesPlan) -> None:
    logger.info(
        f"Index page: {len(minutes_plan.listed_sitting_dates)} sittings listed, {_get_range_text(minutes_plan.listed_sitting_dates)}"
    )
    logger.info(
        f"New LISTED rows: {_get_dates_text([index_row.sitting_date for index_row in minutes_plan.new_index_rows])}"
    )
    logger.info(
        f"Rows moved to LISTED: {_get_dates_text([listing_move.index_row.sitting_date for listing_move in minutes_plan.listing_moves])}"
    )
    logger.info(
        f"New NOT_YET_LISTED rows: {_get_dates_text(minutes_plan.not_yet_listed_dates)}"
    )
    logger.info(f"Files to fetch: {_get_dates_text(minutes_plan.file_sitting_dates)}")


def _validate_can_store_minutes() -> None:
    if settings.telegram_bot_token is None:
        raise HansardSettingError(
            "A commit run sends alerts and needs TELEGRAM_BOT_TOKEN"
        )
    if settings.telegram_chat_id is None:
        raise HansardSettingError(
            "A commit run sends alerts and needs TELEGRAM_CHAT_ID"
        )


def _start_minutes_run(session: Session, now: datetime) -> MinutesRun:
    minutes_run = MinutesRun(started_at=now)
    try:
        CRUDMinutesRun(session).create(minutes_run)
    except Exception as error:  # noqa: BLE001 a run that cannot start still alerts before the error propagates
        _send_alert(build_minutes_run_failure_message(get_alert_error_text(error)))
        raise
    return minutes_run


def _finish_minutes_run(
    session: Session,
    minutes_run: MinutesRun,
    status: RefreshRunStatus,
    halt_reason: Optional[str],
    failure_reason: Optional[str],
) -> None:
    minutes_run.status = status
    minutes_run.halt_reason = halt_reason
    minutes_run.failure_reason = failure_reason
    minutes_run.finished_at = datetime.now(timezone.utc)
    CRUDMinutesRun(session).update(minutes_run)


def _record_minutes_run_finish(
    session: Session,
    minutes_run: MinutesRun,
    status: RefreshRunStatus,
    halt_reason: Optional[str],
    failure_reason: Optional[str],
) -> None:
    try:
        session.rollback()
        _finish_minutes_run(session, minutes_run, status, halt_reason, failure_reason)
    except SQLAlchemyError as error:
        logger.error(f"Minutes run not recorded: {type(error).__name__}")


def _check_minutes_index(session: Session) -> bool:
    try:
        sitting_date_to_difference = get_stored_minutes_index_differences(session)
    except HansardGatewayError as error:
        _send_alert(build_minutes_index_not_compared_message(str(error)))
        return False
    except HansardForbiddenError as error:
        _send_alert(build_minutes_index_not_compared_message(str(error)))
        return False
    except HansardMinutesIndexError as error:
        _send_alert(build_minutes_index_not_compared_message(str(error)))
        return False
    logger.info(
        f"Minutes index: {len(sitting_date_to_difference)} sitting dates differ"
    )
    if sitting_date_to_difference:
        _send_alert(build_minutes_index_differences_message(sitting_date_to_difference))
    return True


def _check_stored_minutes(session: Session, today: date) -> None:
    month_started_at = datetime(
        today.year, today.month, day=1, tzinfo=SINGAPORE_TIMEZONE
    )
    # NOTE: this run is already stored as SUCCEEDED, so a count of 1 means it is the month's first
    succeeded_run_count = CRUDMinutesRun(
        session
    ).get_count_by_status_and_started_at_from(
        RefreshRunStatus.SUCCEEDED, month_started_at
    )
    session.commit()
    if succeeded_run_count == 1:
        is_index_compared = _check_minutes_index(session)
        # NOTE: a refused or unreadable answer ends the run's requests to Parliament
        if not is_index_compared:
            return
    minutes_file_fault = get_stored_minutes_file_fault(session, today)
    if minutes_file_fault is None:
        return
    _send_alert(
        build_minutes_file_fault_message(
            minutes_file_fault.sitting_date,
            minutes_file_fault.file_url,
            minutes_file_fault.reason,
        )
    )


def log_minutes_index_differences() -> None:
    with Session(build_read_only_engine(settings.database_url)) as session:
        sitting_date_to_difference = get_stored_minutes_index_differences(session)
    for sitting_date, difference in sitting_date_to_difference.items():
        logger.info(f"{sitting_date.isoformat()}: {difference}")
    logger.info(
        f"Minutes index: {len(sitting_date_to_difference)} sitting dates differ"
    )


def refresh_minutes(now: datetime, is_commit: bool) -> None:
    today = get_singapore_today(now)
    recheck_window_dates = set(get_dates_between(get_recheck_start_date(today), today))
    if not is_commit:
        with Session(build_read_only_engine(settings.database_url)) as session:
            minutes_plan = get_minutes_plan(session, recheck_window_dates)
        _log_minutes_plan(minutes_plan)
        logger.info("Dry run: nothing written")
        return

    _validate_can_store_minutes()
    with Session(engine) as session:
        minutes_run = _start_minutes_run(session, now)
        try:
            minutes_step_result = populate_minutes(session, recheck_window_dates)
            _finish_minutes_run(
                session, minutes_run, RefreshRunStatus.SUCCEEDED, None, None
            )
        except HansardGatewayError as error:
            _record_minutes_run_finish(
                session,
                minutes_run,
                RefreshRunStatus.HALTED,
                str(error),
                None,
            )
            _send_alert(build_minutes_index_skipped_message(str(error)))
            return
        except HansardMinutesIndexUnavailableError as error:
            _record_minutes_run_finish(
                session,
                minutes_run,
                RefreshRunStatus.HALTED,
                str(error),
                None,
            )
            _send_alert(build_minutes_index_skipped_message(str(error)))
            return
        except Exception as unexpected_failure:  # noqa: BLE001 a failed run alerts and records its row before the error propagates
            _send_alert(
                build_minutes_run_failure_message(
                    get_alert_error_text(unexpected_failure)
                )
            )
            failure_reason = (
                f"{type(unexpected_failure).__name__}: {unexpected_failure}"
            )
            _record_minutes_run_finish(
                session,
                minutes_run,
                RefreshRunStatus.FAILED,
                None,
                failure_reason[:_MAX_FAILURE_REASON_LENGTH],
            )
            raise
    for minutes_to_review in minutes_step_result.minutes_to_review:
        _send_alert(
            build_minutes_to_review_message(
                minutes_to_review.sitting_date, minutes_to_review.status_note
            )
        )
    if minutes_step_result.minutes_not_fetched:
        _send_alert(
            build_minutes_not_fetched_message(
                {
                    minutes_not_fetched.sitting_date: minutes_not_fetched.reason
                    for minutes_not_fetched in minutes_step_result.minutes_not_fetched
                }
            )
        )
    if minutes_step_result.unplaced_office_titles:
        _send_alert(
            build_unplaced_office_titles_message(
                minutes_step_result.unplaced_office_titles
            )
        )
    # NOTE: after the step's alerts, so a check that fails cannot lose one
    with Session(engine) as session:
        try:
            _check_stored_minutes(session, today)
        except Exception as unexpected_failure:  # noqa: BLE001 a failed check alerts before the error propagates
            _send_alert(
                build_minutes_run_failure_message(
                    get_alert_error_text(unexpected_failure)
                )
            )
            raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Run the minutes step of the daily refresh on its own: read the minutes index page and store the files of listed sittings"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--commit",
        action="store_true",
        help="write the rows and files; without it the run only reads the index page and logs the plan",
    )
    mode.add_argument(
        "--check-index",
        action="store_true",
        help="only compare Parliament's whole minutes index with the stored files and log the differences",
    )
    arguments = parser.parse_args()
    if arguments.check_index:
        log_minutes_index_differences()
    else:
        refresh_minutes(datetime.now(timezone.utc), arguments.commit)
