from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Optional

import requests
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import Session

from crud.hansard_website_response import CRUDHansardWebsiteResponse, TopicRow
from crud.recheck_run import CRUDRecheckRun
from crud.report import CRUDReport
from crud.report_recheck import CRUDReportRecheck
from database.recheck_run import RecheckRun
from database.report_recheck import ReportRecheck
from enums import RefreshRunStatus, ReportRecheckOutcome, ReportVersion
from exceptions import (
    HansardForbiddenError,
    HansardGatewayError,
    HansardRecheckHaltError,
    HansardRecheckRunError,
)
from gateway.hansard_search import get_hansard_search_status_response
from gateway.hansard_topic import get_hansard_topic_status_response
from gateway.healthchecks import send_healthchecks_failure_ping, send_healthchecks_ping
from gateway.telegram import send_telegram_message
from logs import logger
from schemas.hansard_topic_status_response import HansardTopicStatusResponse
from services.api_field_mapping import get_topic_field_losses
from services.hansard_website import get_topic_html_content, get_topic_id
from services.refresh import (
    build_answer_status_reason,
    build_changed_report_message,
    build_many_changed_reports_reason,
    build_more_reports_listed_message,
    build_no_current_copy_reason,
    build_no_report_count_reason,
    build_no_text_report_message,
    build_no_text_streak_reason,
    build_recheck_failure_message,
    build_recheck_halt_message,
    build_report_count_status_reason,
    build_report_field_mapping_reason,
    build_unserved_streak_reason,
    get_alert_error_text,
    get_content_hash,
    get_recheck_order,
    get_recheck_outcome,
    get_recheck_start_date,
    get_singapore_today,
    get_telegram_text,
    is_changed_report_alert_due,
    is_changed_report_count_over_limit,
    is_copy_check_due,
    is_nightly_quiet_time,
    is_no_text_alert_due,
    is_no_text_streak_over_limit,
    is_recheck_crawl_over,
    is_unserved_report_answer,
    is_unserved_streak_over_limit,
    parse_listed_report_count,
)
from settings import settings
from utils.data_files import get_recheck_first_sittings
from utils.sitting_dates import parse_sitting_date

_STALE_RUN_HOURS = 12
_MAX_FAILURE_REASON_LENGTH = 1_000
_STALE_RUN_FAILURE_REASON = "Run ended without finishing"
_HTTP_OK = 200
_DRY_RUN_REPORTS_PER_SYSTEM = 10
# NOTE: a minister's correction that SPRS's current copy prints and its outdated copy answers 400 for
_CURRENT_COPY_TOPIC_ROW = TopicRow(
    report_id="written-statement-2628#",
    html_file_name=None,
    report_version=ReportVersion.SPRS3,
    sitting_date="7-3-2025",
)
_COPY_SESSIONS = 8
_REPORTS_PER_COPY_CHECK = 50
# NOTE: SPRS answers from copies that differ, so one total can miss late reports
_REPORT_COUNT_READS = 3
# NOTE: SPRS answers 400 for some reports now and then, and a retry seconds later usually gets the text
_UNSERVED_REPORT_ATTEMPTS = 3
_LAST_TRY_ATTEMPTS = 1
_REPORT_ID_SEPARATOR = ", "


@dataclass
class RecheckResult:
    reports_rechecked: int = 0
    window_reports_rechecked: int = 0
    reports_changed: int = 0
    reports_without_text: int = 0


@dataclass(frozen=True)
class HeldCheck:
    report_recheck: ReportRecheck
    alert_text: Optional[str]
    is_window_report: bool


# NOTE: SPRS's load balancer keeps a session on one copy through a cookie, so each copy has its own session
@dataclass(frozen=True)
class SprsCopies:
    current_session: requests.Session
    outdated_session: Optional[requests.Session]


@dataclass
class RecheckCrawl:
    sprs_copies: SprsCopies
    reports_since_copy_check: int = 0
    held_no_text_checks: list[HeldCheck] = field(default_factory=list)
    new_version_count: int = 0


@dataclass(frozen=True)
class StoredReportSpan:
    first_sitting_date: datetime
    last_sitting_date: datetime
    report_count: int


@dataclass(frozen=True)
class RecheckPreview:
    report_id: str
    report_version: str
    sitting_date: str
    outcome: ReportRecheckOutcome


def _get_utc_now() -> datetime:
    return datetime.now(timezone.utc)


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


def _send_success_ping() -> None:
    if settings.healthchecks_recheck_ping_url is None:
        return
    try:
        send_healthchecks_ping(settings.healthchecks_recheck_ping_url)
    except HansardGatewayError as error:
        logger.warning(f"Ping not sent: {error}")


def _send_failure_ping() -> None:
    if settings.healthchecks_recheck_ping_url is None:
        return
    try:
        send_healthchecks_failure_ping(settings.healthchecks_recheck_ping_url)
    except HansardGatewayError as error:
        logger.warning(f"Failure ping not sent: {error}")


def _insert_recheck_run(session: Session, now: datetime) -> int:
    stale_run_ids = [
        recheck_run.id
        for recheck_run in CRUDRecheckRun(session).get_by_status_and_started_at_before(
            RefreshRunStatus.RUNNING, now - timedelta(hours=_STALE_RUN_HOURS)
        )
        if recheck_run.id is not None
    ]
    for stale_run_id in stale_run_ids:
        stale_run = CRUDRecheckRun(session).get_by_id_for_update(stale_run_id)
        if stale_run is None:
            session.rollback()
            continue
        if stale_run.status != RefreshRunStatus.RUNNING:
            session.rollback()
            continue
        stale_run.status = RefreshRunStatus.FAILED
        stale_run.failure_reason = _STALE_RUN_FAILURE_REASON
        stale_run.finished_at = datetime.now(timezone.utc)
        CRUDRecheckRun(session).update(stale_run)
    recheck_run = RecheckRun(started_at=now)
    CRUDRecheckRun(session).create(recheck_run)
    if recheck_run.id is None:
        raise HansardRecheckRunError("Run row has no id after commit")
    return recheck_run.id


def _start_recheck_run(session: Session, now: datetime) -> int:
    try:
        return _insert_recheck_run(session, now)
    except Exception as error:  # noqa: BLE001 a run that cannot start still alerts and pings before the error propagates
        logger.error(f"Recheck run could not start: {type(error).__name__}")
        _send_alert(build_recheck_failure_message(get_alert_error_text(error)))
        _send_failure_ping()
        raise


def _validate_can_run(session: Session, recheck_run_id: int, now: datetime) -> None:
    for recheck_run in CRUDRecheckRun(session).get_by_status_and_started_at_from(
        RefreshRunStatus.RUNNING, now - timedelta(hours=_STALE_RUN_HOURS)
    ):
        if recheck_run.id != recheck_run_id:
            raise HansardRecheckRunError("Another run is in progress")


def _finish_recheck_run(
    session: Session,
    recheck_run_id: int,
    recheck_result: RecheckResult,
    status: RefreshRunStatus,
    halt_reason: Optional[str],
    failure_reason: Optional[str],
) -> None:
    stored_run = CRUDRecheckRun(session).get_by_id_for_update(recheck_run_id)
    if stored_run is None:
        raise HansardRecheckRunError(f"Run {recheck_run_id} is not stored")
    if stored_run.status != RefreshRunStatus.RUNNING:
        raise HansardRecheckRunError(
            f"Run {recheck_run_id} is already {stored_run.status}"
        )
    stored_run.reports_rechecked = recheck_result.reports_rechecked
    stored_run.window_reports_rechecked = recheck_result.window_reports_rechecked
    stored_run.reports_changed = recheck_result.reports_changed
    stored_run.reports_without_text = recheck_result.reports_without_text
    stored_run.status = status
    stored_run.finished_at = datetime.now(timezone.utc)
    stored_run.halt_reason = halt_reason
    stored_run.failure_reason = failure_reason
    CRUDRecheckRun(session).update(stored_run)


def _record_finish(
    session: Session,
    recheck_run_id: int,
    recheck_result: RecheckResult,
    status: RefreshRunStatus,
    halt_reason: Optional[str],
    failure_reason: Optional[str],
) -> None:
    try:
        session.rollback()
        _finish_recheck_run(
            session, recheck_run_id, recheck_result, status, halt_reason, failure_reason
        )
    except SQLAlchemyError as error:
        logger.error(f"Run {recheck_run_id} not recorded: {type(error).__name__}")
    except HansardRecheckRunError as error:
        logger.error(f"Run {recheck_run_id} not recorded: {error}")


def _get_ordered_topic_rows(session: Session, today: date) -> list[TopicRow]:
    topic_rows = CRUDHansardWebsiteResponse(
        session
    ).get_topic_rows_by_content_not_empty()
    report_id_to_checked_at = {
        report_checked_at_row.report_id: report_checked_at_row.checked_at
        for report_checked_at_row in CRUDReportRecheck(
            session
        ).get_max_checked_at_rows()
    }
    # NOTE: nothing is pending; the commit ends the read transaction so none stays open through the crawl
    session.commit()
    sitting_date_to_recheck_from = {
        recheck_first_sitting.sitting_date: recheck_first_sitting.recheck_from
        for recheck_first_sitting in get_recheck_first_sittings()
    }
    return get_recheck_order(
        topic_rows, report_id_to_checked_at, sitting_date_to_recheck_from, today
    )


def _get_stored_content(session: Session, report_id: str) -> str:
    for hansard_website_response in CRUDHansardWebsiteResponse(
        session
    ).get_by_report_ids({report_id}):
        content = hansard_website_response.content
        if content is not None and content != "":
            return content
    raise HansardRecheckRunError(f"Report {report_id} has no stored text")


def _get_topic_status_response(
    topic_row: TopicRow, attempt_count: int, requests_session: requests.Session
) -> HansardTopicStatusResponse:
    topic_id = get_topic_id(
        topic_row.report_id, topic_row.html_file_name, topic_row.report_version
    )
    hansard_topic_status_response = get_hansard_topic_status_response(
        topic_id, requests_session
    )
    for _ in range(attempt_count - 1):
        if not is_unserved_report_answer(
            hansard_topic_status_response.status_code,
            hansard_topic_status_response.waf_action,
        ):
            return hansard_topic_status_response
        hansard_topic_status_response = get_hansard_topic_status_response(
            topic_id, requests_session
        )
    return hansard_topic_status_response


def _get_fetched_content(
    topic_row: TopicRow, hansard_topic_status_response: HansardTopicStatusResponse
) -> Optional[str]:
    if hansard_topic_status_response.status_code != _HTTP_OK:
        raise HansardRecheckHaltError(
            build_answer_status_reason(
                topic_row.report_id,
                hansard_topic_status_response.status_code,
                hansard_topic_status_response.waf_action,
                hansard_topic_status_response.cache_status,
            )
        )
    hansard_topic_response = hansard_topic_status_response.hansard_topic_response
    if hansard_topic_response is None:
        raise HansardRecheckRunError(
            f"SPRS answered {_HTTP_OK} for report {topic_row.report_id} with no body"
        )
    html_content = get_topic_html_content(
        hansard_topic_response, topic_row.report_version
    )
    field_losses = get_topic_field_losses(hansard_topic_response, html_content)
    if field_losses:
        raise HansardRecheckHaltError(
            build_report_field_mapping_reason(topic_row.report_id, field_losses)
        )
    return html_content


def _check_current_copy(requests_session: requests.Session) -> bool:
    hansard_topic_status_response = _get_topic_status_response(
        _CURRENT_COPY_TOPIC_ROW, attempt_count=1, requests_session=requests_session
    )
    if is_unserved_report_answer(
        hansard_topic_status_response.status_code,
        hansard_topic_status_response.waf_action,
    ):
        return False
    return bool(
        _get_fetched_content(_CURRENT_COPY_TOPIC_ROW, hansard_topic_status_response)
    )


def _open_sprs_copies() -> SprsCopies:
    current_sessions = []
    outdated_sessions = []
    for _ in range(_COPY_SESSIONS):
        requests_session = requests.Session()
        is_current_copy = _check_current_copy(requests_session)
        if is_current_copy:
            current_sessions.append(requests_session)
        else:
            outdated_sessions.append(requests_session)
        if current_sessions and outdated_sessions:
            break
    if not current_sessions:
        raise HansardRecheckHaltError(build_no_current_copy_reason(_COPY_SESSIONS))
    if not outdated_sessions:
        logger.warning(
            f"All {_COPY_SESSIONS} sessions reached the current copy of SPRS. Changed reports are stored without the outdated copy's text"
        )
    return SprsCopies(current_sessions[0], next(iter(outdated_sessions), None))


def _check_current_session(recheck_crawl: RecheckCrawl) -> bool:
    recheck_crawl.reports_since_copy_check = 0
    is_current_copy = _check_current_copy(recheck_crawl.sprs_copies.current_session)
    if not is_current_copy:
        logger.warning(
            "The session left the current copy of SPRS, so the run opens new ones"
        )
        recheck_crawl.sprs_copies = _open_sprs_copies()
    return is_current_copy


def _get_outdated_copy_content(
    topic_row: TopicRow, outdated_session: Optional[requests.Session]
) -> Optional[str]:
    if outdated_session is None:
        return None
    is_current_copy = _check_current_copy(outdated_session)
    if is_current_copy:
        logger.warning(
            f"The session left the outdated copy of SPRS, so {topic_row.report_id} is stored without that copy's text"
        )
        return None
    hansard_topic_status_response = _get_topic_status_response(
        topic_row, _UNSERVED_REPORT_ATTEMPTS, outdated_session
    )
    if is_unserved_report_answer(
        hansard_topic_status_response.status_code,
        hansard_topic_status_response.waf_action,
    ):
        return ""
    return _get_fetched_content(topic_row, hansard_topic_status_response) or ""


def _get_held_check(
    session: Session,
    recheck_run_id: int,
    topic_row: TopicRow,
    outcome: ReportRecheckOutcome,
    fetched_content: Optional[str],
    outdated_copy_content: Optional[str],
    recheck_start_date: date,
) -> HeldCheck:
    latest_report_recheck = CRUDReportRecheck(session).get_latest_by_report_id(
        topic_row.report_id
    )
    is_window_report = (
        parse_sitting_date(topic_row.sitting_date).date() >= recheck_start_date
    )
    checked_at = _get_utc_now()
    if fetched_content is None or outcome == ReportRecheckOutcome.NO_TEXT:
        latest_outcome = (
            None if latest_report_recheck is None else latest_report_recheck.outcome
        )
        return HeldCheck(
            ReportRecheck(
                report_id=topic_row.report_id,
                checked_at=checked_at,
                outcome=ReportRecheckOutcome.NO_TEXT,
                recheck_run_id=recheck_run_id,
            ),
            build_no_text_report_message(topic_row.report_id, topic_row.sitting_date)
            if is_no_text_alert_due(latest_outcome)
            else None,
            is_window_report,
        )
    fetched_content_hash = get_content_hash(fetched_content)
    if outcome == ReportRecheckOutcome.SAME:
        return HeldCheck(
            ReportRecheck(
                report_id=topic_row.report_id,
                fetched_content_hash=fetched_content_hash,
                checked_at=checked_at,
                outcome=outcome,
                recheck_run_id=recheck_run_id,
            ),
            None,
            is_window_report,
        )
    latest_fetched_content_hash = (
        None
        if latest_report_recheck is None
        else latest_report_recheck.fetched_content_hash
    )
    return HeldCheck(
        ReportRecheck(
            report_id=topic_row.report_id,
            fetched_content_hash=fetched_content_hash,
            fetched_content=fetched_content,
            outdated_copy_content=outdated_copy_content,
            checked_at=checked_at,
            outcome=outcome,
            recheck_run_id=recheck_run_id,
        ),
        build_changed_report_message(topic_row.report_id, topic_row.sitting_date)
        if is_changed_report_alert_due(
            fetched_content_hash, latest_fetched_content_hash
        )
        else None,
        is_window_report,
    )


def _store_held_checks(
    session: Session, held_checks: list[HeldCheck], recheck_result: RecheckResult
) -> None:
    # NOTE: read before the commit expires the rows; a read after it opens a transaction that stays open through the next request
    outcomes = [held_check.report_recheck.outcome for held_check in held_checks]
    CRUDReportRecheck(session).create_many(
        [held_check.report_recheck for held_check in held_checks]
    )
    for held_check, outcome in zip(held_checks, outcomes, strict=True):
        recheck_result.reports_rechecked += 1
        if held_check.is_window_report:
            recheck_result.window_reports_rechecked += 1
        if outcome == ReportRecheckOutcome.CHANGED:
            recheck_result.reports_changed += 1
        if outcome == ReportRecheckOutcome.NO_TEXT:
            recheck_result.reports_without_text += 1
        if held_check.alert_text is not None:
            _send_alert(held_check.alert_text)


def _get_stored_report_span(session: Session) -> Optional[StoredReportSpan]:
    parliament_number = CRUDReport(session).get_max_parliament_number()
    if parliament_number is None:
        return None
    first_sitting_date = CRUDReport(session).get_min_sitting_date_by_parliament_number(
        parliament_number
    )
    last_sitting_date = CRUDReport(session).get_max_sitting_date_by_parliament_number(
        parliament_number
    )
    if first_sitting_date is None or last_sitting_date is None:
        raise HansardRecheckRunError(
            f"Parliament {parliament_number} has no stored sitting date"
        )
    report_count = CRUDReport(
        session
    ).get_count_by_sitting_date_from_and_sitting_date_to(
        first_sitting_date, last_sitting_date
    )
    # NOTE: nothing is pending; the commit ends the read transaction so none stays open through the requests
    session.commit()
    return StoredReportSpan(first_sitting_date, last_sitting_date, report_count)


def _get_listed_report_count(first_date: date, last_date: date) -> int:
    hansard_search_status_response = get_hansard_search_status_response(
        first_date, last_date
    )
    hansard_search_results = hansard_search_status_response.hansard_search_results
    if hansard_search_results is None:
        raise HansardRecheckHaltError(
            build_report_count_status_reason(
                hansard_search_status_response.status_code,
                hansard_search_status_response.waf_action,
                hansard_search_status_response.cache_status,
            )
        )
    listed_report_count = parse_listed_report_count(hansard_search_results)
    if listed_report_count is None:
        raise HansardRecheckHaltError(build_no_report_count_reason())
    return listed_report_count


def _check_report_count(session: Session) -> None:
    stored_report_span = _get_stored_report_span(session)
    if stored_report_span is None:
        return
    first_date = stored_report_span.first_sitting_date.date()
    last_date = stored_report_span.last_sitting_date.date()
    listed_report_counts = [
        _get_listed_report_count(first_date, last_date)
        for _ in range(_REPORT_COUNT_READS)
    ]
    logger.info(
        f"Report count from {first_date} to {last_date}: SPRS listed {listed_report_counts}, {stored_report_span.report_count} stored"
    )
    highest_listed_report_count = max(listed_report_counts)
    if highest_listed_report_count > stored_report_span.report_count:
        _send_alert(
            build_more_reports_listed_message(
                highest_listed_report_count,
                stored_report_span.report_count,
                first_date,
                last_date,
            )
        )


def _recheck_topic_rows(
    session: Session,
    recheck_run_id: int,
    topic_rows: list[TopicRow],
    attempt_count: int,
    recheck_start_date: date,
    crawl_started_at: datetime,
    recheck_crawl: RecheckCrawl,
    recheck_result: RecheckResult,
) -> list[TopicRow]:
    unserved_topic_rows = []
    unserved_streak = 0
    for topic_row in topic_rows:
        if is_recheck_crawl_over(crawl_started_at, _get_utc_now()):
            break
        if recheck_crawl.reports_since_copy_check >= _REPORTS_PER_COPY_CHECK:
            _check_current_session(recheck_crawl)
        recheck_crawl.reports_since_copy_check += 1
        hansard_topic_status_response = _get_topic_status_response(
            topic_row, attempt_count, recheck_crawl.sprs_copies.current_session
        )
        if is_unserved_report_answer(
            hansard_topic_status_response.status_code,
            hansard_topic_status_response.waf_action,
        ):
            logger.info(
                f"SPRS answered {hansard_topic_status_response.status_code} for {topic_row.report_id} after {attempt_count} attempts"
            )
            unserved_topic_rows.append(topic_row)
            unserved_streak += 1
            if is_unserved_streak_over_limit(unserved_streak):
                raise HansardRecheckHaltError(
                    build_unserved_streak_reason(unserved_streak)
                )
            continue
        unserved_streak = 0
        fetched_content = _get_fetched_content(topic_row, hansard_topic_status_response)
        outcome = get_recheck_outcome(
            _get_stored_content(session, topic_row.report_id), fetched_content
        )
        latest_report_recheck = CRUDReportRecheck(session).get_latest_by_report_id(
            topic_row.report_id
        )
        latest_outcome = (
            None if latest_report_recheck is None else latest_report_recheck.outcome
        )
        # NOTE: nothing is pending; the commit ends the read so no transaction stays open through the next request
        session.commit()
        if is_copy_check_due(outcome, latest_outcome):
            is_current_session = _check_current_session(recheck_crawl)
            if not is_current_session:
                unserved_topic_rows.append(topic_row)
                continue
        outdated_copy_content = (
            _get_outdated_copy_content(
                topic_row, recheck_crawl.sprs_copies.outdated_session
            )
            if outcome == ReportRecheckOutcome.CHANGED
            else None
        )
        held_check = _get_held_check(
            session,
            recheck_run_id,
            topic_row,
            outcome,
            fetched_content,
            outdated_copy_content,
            recheck_start_date,
        )
        logger.info(
            f"Rechecked {topic_row.report_id}: {held_check.report_recheck.outcome}"
        )
        if held_check.report_recheck.outcome == ReportRecheckOutcome.NO_TEXT:
            recheck_crawl.held_no_text_checks.append(held_check)
            # NOTE: nothing is pending; a held answer is stored only when a text answer ends its streak
            session.commit()
            if is_no_text_streak_over_limit(len(recheck_crawl.held_no_text_checks)):
                raise HansardRecheckHaltError(
                    build_no_text_streak_reason(len(recheck_crawl.held_no_text_checks))
                )
            continue
        _store_held_checks(session, recheck_crawl.held_no_text_checks, recheck_result)
        recheck_crawl.held_no_text_checks = []
        is_new_version = (
            held_check.report_recheck.outcome == ReportRecheckOutcome.CHANGED
            and held_check.alert_text is not None
        )
        if is_new_version and is_changed_report_count_over_limit(
            recheck_crawl.new_version_count + 1
        ):
            raise HansardRecheckHaltError(build_many_changed_reports_reason())
        _store_held_checks(session, [held_check], recheck_result)
        if is_new_version:
            recheck_crawl.new_version_count += 1
    return unserved_topic_rows


def _recheck_reports(
    session: Session,
    recheck_run_id: int,
    topic_rows: list[TopicRow],
    today: date,
    crawl_started_at: datetime,
    recheck_result: RecheckResult,
) -> None:
    recheck_start_date = get_recheck_start_date(today)
    recheck_crawl = RecheckCrawl(_open_sprs_copies())
    unserved_topic_rows = _recheck_topic_rows(
        session,
        recheck_run_id,
        topic_rows,
        _UNSERVED_REPORT_ATTEMPTS,
        recheck_start_date,
        crawl_started_at,
        recheck_crawl,
        recheck_result,
    )
    # NOTE: the reports SPRS did not serve get one last try at the end, which gives SPRS the whole crawl to recover
    unserved_topic_rows = _recheck_topic_rows(
        session,
        recheck_run_id,
        unserved_topic_rows,
        _LAST_TRY_ATTEMPTS,
        recheck_start_date,
        crawl_started_at,
        recheck_crawl,
        recheck_result,
    )
    _store_held_checks(session, recheck_crawl.held_no_text_checks, recheck_result)
    if unserved_topic_rows:
        logger.warning(
            f"SPRS did not serve {len(unserved_topic_rows)} reports, left unchecked: "
            f"{_REPORT_ID_SEPARATOR.join(topic_row.report_id for topic_row in unserved_topic_rows)}"
        )
    logger.info(
        f"Rechecked {recheck_result.reports_rechecked} reports, "
        f"{recheck_result.window_reports_rechecked} in the window: "
        f"{recheck_result.reports_changed} changed, "
        f"{recheck_result.reports_without_text} without text"
    )


def _halt_recheck_run(
    session: Session,
    recheck_run_id: int,
    recheck_result: RecheckResult,
    reason: str,
) -> RefreshRunStatus:
    _record_finish(
        session, recheck_run_id, recheck_result, RefreshRunStatus.HALTED, reason, None
    )
    _send_alert(build_recheck_halt_message(reason))
    _send_failure_ping()
    return RefreshRunStatus.HALTED


def populate_report_rechecks(session: Session, now: datetime) -> RefreshRunStatus:
    recheck_run_id = _start_recheck_run(session, now)
    today = get_singapore_today(now)
    recheck_result = RecheckResult()
    try:
        _validate_can_run(session, recheck_run_id, now)
        topic_rows = _get_ordered_topic_rows(session, today)
        crawl_started_at = _get_utc_now()
        if not is_nightly_quiet_time(crawl_started_at):
            _check_report_count(session)
            _recheck_reports(
                session,
                recheck_run_id,
                topic_rows,
                today,
                crawl_started_at,
                recheck_result,
            )
        _send_success_ping()
        _finish_recheck_run(
            session,
            recheck_run_id,
            recheck_result,
            RefreshRunStatus.SUCCEEDED,
            None,
            None,
        )
        return RefreshRunStatus.SUCCEEDED
    except HansardRecheckHaltError as error:
        return _halt_recheck_run(session, recheck_run_id, recheck_result, str(error))
    except HansardForbiddenError as error:
        return _halt_recheck_run(session, recheck_run_id, recheck_result, str(error))
    except HansardGatewayError as error:
        return _halt_recheck_run(session, recheck_run_id, recheck_result, str(error))
    except Exception as unexpected_failure:  # noqa: BLE001 a failed run is recorded, alerted and pinged before the error propagates
        failure_reason = f"{type(unexpected_failure).__name__}: {unexpected_failure}"
        _record_finish(
            session,
            recheck_run_id,
            recheck_result,
            RefreshRunStatus.FAILED,
            None,
            failure_reason[:_MAX_FAILURE_REASON_LENGTH],
        )
        _send_alert(
            build_recheck_failure_message(get_alert_error_text(unexpected_failure))
        )
        _send_failure_ping()
        raise


def get_recheck_previews(session: Session, now: datetime) -> list[RecheckPreview]:
    topic_rows = _get_ordered_topic_rows(session, get_singapore_today(now))
    newer_system_topic_rows = [
        topic_row
        for topic_row in topic_rows
        if topic_row.report_version == ReportVersion.SPRS3
    ]
    older_system_topic_rows = [
        topic_row
        for topic_row in topic_rows
        if topic_row.report_version == ReportVersion.SPRS2
    ]
    sprs_copies = _open_sprs_copies()
    recheck_previews = []
    for topic_row in (
        newer_system_topic_rows[:_DRY_RUN_REPORTS_PER_SYSTEM]
        + older_system_topic_rows[:_DRY_RUN_REPORTS_PER_SYSTEM]
    ):
        fetched_content = _get_fetched_content(
            topic_row,
            _get_topic_status_response(
                topic_row, _UNSERVED_REPORT_ATTEMPTS, sprs_copies.current_session
            ),
        )
        outcome = get_recheck_outcome(
            _get_stored_content(session, topic_row.report_id), fetched_content
        )
        # NOTE: nothing is pending; the commit ends the read so no transaction stays open through the next request
        session.commit()
        recheck_previews.append(
            RecheckPreview(
                topic_row.report_id,
                topic_row.report_version,
                topic_row.sitting_date,
                outcome,
            )
        )
    return recheck_previews
