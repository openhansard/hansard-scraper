from datetime import date, datetime, time, timedelta, timezone

from crud.hansard_website_response import TopicRow
from enums import ReportRecheckOutcome, ReportVersion
from services.refresh import (
    SINGAPORE_TIMEZONE,
    build_answer_status_reason,
    build_many_changed_reports_reason,
    build_no_text_report_message,
    build_no_text_streak_reason,
    build_recheck_failure_message,
    build_recheck_halt_message,
    build_report_field_mapping_reason,
    get_content_hash,
    get_recheck_order,
    get_recheck_outcome,
    get_recheck_start_date,
    is_changed_report_alert_due,
    is_changed_report_count_over_limit,
    is_copy_check_due,
    is_no_text_alert_due,
    is_no_text_streak_over_limit,
    is_recheck_crawl_over,
)
from utils.sitting_dates import get_sitting_date_key

_TODAY = date(2026, 12, 4)
_EARLY_CHECKED_AT = datetime(2026, 11, 1, tzinfo=timezone.utc)
_LATE_CHECKED_AT = datetime(2026, 11, 20, tzinfo=timezone.utc)
_CONTENT = "<p>The Minister replied.</p>"
_CHANGED_CONTENT = "<p>The Minister replies.</p>"
_REPORT_ID = "oral-answer-1234"
_SITTING_DATE_TEXT = "3-11-2026"
_BUDGET_SECONDS = 1_320
_DAYTIME_START = datetime(2026, 12, 4, 10, 0, tzinfo=SINGAPORE_TIMEZONE)
_NO_TEXT_STREAK_LIMIT = 10
_CHANGED_REPORT_LIMIT = 5
_ACCEPTED_STATUS = 202
_RECENT_DAYS = 120
_RECENT_INTERVAL_DAYS = 30
_SINGAPORE_RUN_TIME = time(2, 30)


def _build_topic_row(report_id: str, sitting_date: date) -> TopicRow:
    return TopicRow(
        report_id=report_id,
        html_file_name=None,
        report_version=ReportVersion.SPRS3,
        sitting_date=get_sitting_date_key(sitting_date),
    )


def _get_report_ids(topic_rows: list[TopicRow]) -> list[str]:
    return [topic_row.report_id for topic_row in topic_rows]


def test_window_rows_come_first_never_checked_before_checked() -> None:
    window_date = _TODAY - timedelta(days=3)
    older_date = _TODAY - timedelta(days=100)
    topic_rows = [
        _build_topic_row("older", older_date),
        _build_topic_row("window-late", window_date),
        _build_topic_row("window-never", window_date),
        _build_topic_row("window-early", window_date),
    ]
    report_id_to_checked_at = {
        "window-late": _LATE_CHECKED_AT,
        "window-early": _EARLY_CHECKED_AT,
    }

    recheck_order = get_recheck_order(topic_rows, report_id_to_checked_at, {}, _TODAY)

    assert _get_report_ids(recheck_order) == [
        "window-never",
        "window-early",
        "window-late",
        "older",
    ]


def test_window_ties_break_on_report_id() -> None:
    window_date = _TODAY - timedelta(days=1)
    topic_rows = [
        _build_topic_row("window-b", window_date),
        _build_topic_row("window-a", window_date),
    ]

    recheck_order = get_recheck_order(topic_rows, {}, {}, _TODAY)

    assert _get_report_ids(recheck_order) == ["window-a", "window-b"]


def test_older_never_checked_rows_go_newest_sitting_first() -> None:
    topic_rows = [
        _build_topic_row("oldest", date(1960, 3, 1)),
        _build_topic_row("newer-b", date(2010, 5, 4)),
        _build_topic_row("newer-a", date(2010, 5, 4)),
        _build_topic_row("middle", date(1990, 7, 2)),
    ]

    recheck_order = get_recheck_order(topic_rows, {}, {}, _TODAY)

    assert _get_report_ids(recheck_order) == [
        "newer-a",
        "newer-b",
        "middle",
        "oldest",
    ]


def test_older_checked_rows_follow_every_never_checked_row_oldest_check_first() -> None:
    topic_rows = [
        _build_topic_row("checked-late", date(2010, 5, 4)),
        _build_topic_row("checked-early", date(1970, 1, 6)),
        _build_topic_row("never", date(1960, 3, 1)),
    ]
    report_id_to_checked_at = {
        "checked-late": _LATE_CHECKED_AT,
        "checked-early": _EARLY_CHECKED_AT,
    }

    recheck_order = get_recheck_order(topic_rows, report_id_to_checked_at, {}, _TODAY)

    assert _get_report_ids(recheck_order) == [
        "never",
        "checked-early",
        "checked-late",
    ]


def test_row_dated_on_the_window_start_is_a_window_row() -> None:
    recheck_start_date = get_recheck_start_date(_TODAY)
    topic_rows = [
        _build_topic_row("before-window", recheck_start_date - timedelta(days=1)),
        _build_topic_row("window-start", recheck_start_date),
    ]
    report_id_to_checked_at = {"window-start": _LATE_CHECKED_AT}

    recheck_order = get_recheck_order(topic_rows, report_id_to_checked_at, {}, _TODAY)

    assert recheck_start_date == _TODAY - timedelta(days=14)
    assert _get_report_ids(recheck_order) == ["window-start", "before-window"]


def _get_singapore_run_at(days_ago: int) -> datetime:
    return datetime.combine(
        _TODAY - timedelta(days=days_ago), _SINGAPORE_RUN_TIME, SINGAPORE_TIMEZONE
    )


def test_a_recent_report_checked_a_month_ago_follows_the_window() -> None:
    topic_rows = [
        _build_topic_row("older-never", date(2010, 5, 4)),
        _build_topic_row("recent", _TODAY - timedelta(days=60)),
        _build_topic_row("window", _TODAY - timedelta(days=2)),
    ]
    report_id_to_checked_at = {
        "recent": _get_singapore_run_at(_RECENT_INTERVAL_DAYS),
        "window": _LATE_CHECKED_AT,
    }

    recheck_order = get_recheck_order(topic_rows, report_id_to_checked_at, {}, _TODAY)

    assert _get_report_ids(recheck_order) == ["window", "recent", "older-never"]


def test_a_recent_report_checked_inside_the_month_waits_in_the_rotation() -> None:
    topic_rows = [
        _build_topic_row("recent-checked-lately", _TODAY - timedelta(days=60)),
        _build_topic_row("older-checked-early", date(1970, 1, 6)),
        _build_topic_row("older-never", date(2010, 5, 4)),
    ]
    report_id_to_checked_at = {
        "recent-checked-lately": _get_singapore_run_at(_RECENT_INTERVAL_DAYS - 1),
        "older-checked-early": _EARLY_CHECKED_AT,
    }

    recheck_order = get_recheck_order(topic_rows, report_id_to_checked_at, {}, _TODAY)

    assert _get_report_ids(recheck_order) == [
        "older-never",
        "older-checked-early",
        "recent-checked-lately",
    ]


def test_a_check_counts_by_its_singapore_date() -> None:
    checked_at = _get_singapore_run_at(_RECENT_INTERVAL_DAYS - 1).astimezone(
        timezone.utc
    )
    topic_rows = [
        _build_topic_row("older-never", date(2010, 5, 4)),
        _build_topic_row("recent", _TODAY - timedelta(days=60)),
    ]

    recheck_order = get_recheck_order(topic_rows, {"recent": checked_at}, {}, _TODAY)

    assert checked_at.date() == _TODAY - timedelta(days=_RECENT_INTERVAL_DAYS)
    assert _get_report_ids(recheck_order) == ["older-never", "recent"]


def test_a_report_dated_on_the_recent_start_is_recent() -> None:
    recent_start_date = _TODAY - timedelta(days=_RECENT_DAYS)
    topic_rows = [
        _build_topic_row("older-never", date(2010, 5, 4)),
        _build_topic_row("before-recent", recent_start_date - timedelta(days=1)),
        _build_topic_row("recent-start", recent_start_date),
    ]
    report_id_to_checked_at = {
        "before-recent": _EARLY_CHECKED_AT,
        "recent-start": _EARLY_CHECKED_AT,
    }

    recheck_order = get_recheck_order(topic_rows, report_id_to_checked_at, {}, _TODAY)

    assert _get_report_ids(recheck_order) == [
        "recent-start",
        "older-never",
        "before-recent",
    ]


def test_recent_reports_go_never_checked_then_oldest_check_first() -> None:
    recent_date = _TODAY - timedelta(days=50)
    topic_rows = [
        _build_topic_row("recent-late", recent_date),
        _build_topic_row("recent-never", recent_date),
        _build_topic_row("recent-early", recent_date),
    ]
    report_id_to_checked_at = {
        "recent-late": _get_singapore_run_at(_RECENT_INTERVAL_DAYS),
        "recent-early": _get_singapore_run_at(_RECENT_INTERVAL_DAYS + 10),
    }

    recheck_order = get_recheck_order(topic_rows, report_id_to_checked_at, {}, _TODAY)

    assert _get_report_ids(recheck_order) == [
        "recent-never",
        "recent-early",
        "recent-late",
    ]


def test_recent_reports_take_one_place_in_four_after_the_window() -> None:
    recent_date = _TODAY - timedelta(days=50)
    topic_rows = [
        _build_topic_row("window", _TODAY - timedelta(days=1)),
        *[_build_topic_row(f"recent-{i}", recent_date) for i in range(3)],
        *[_build_topic_row(f"older-{i}", date(2010, 5, 4)) for i in range(5)],
    ]

    recheck_order = get_recheck_order(topic_rows, {}, {}, _TODAY)

    assert _get_report_ids(recheck_order) == [
        "window",
        "recent-0",
        "older-0",
        "older-1",
        "older-2",
        "recent-1",
        "older-3",
        "older-4",
        "recent-2",
    ]


def test_recent_reports_left_over_by_the_rotation_follow_in_a_run() -> None:
    recent_date = _TODAY - timedelta(days=50)
    topic_rows = [
        *[_build_topic_row(f"recent-{i}", recent_date) for i in range(3)],
        _build_topic_row("older", date(2010, 5, 4)),
    ]

    recheck_order = get_recheck_order(topic_rows, {}, {}, _TODAY)

    assert _get_report_ids(recheck_order) == [
        "recent-0",
        "older",
        "recent-1",
        "recent-2",
    ]


def test_a_first_sitting_not_checked_since_its_date_goes_before_the_window() -> None:
    first_date = date(2025, 3, 7)
    topic_rows = [
        _build_topic_row("window", _TODAY - timedelta(days=1)),
        _build_topic_row("other-sitting", date(2025, 3, 6)),
        _build_topic_row("first-checked-since", first_date),
        _build_topic_row("first-late", first_date),
        _build_topic_row("first-early", first_date),
        _build_topic_row("first-never", first_date),
    ]
    report_id_to_checked_at = {
        "other-sitting": _EARLY_CHECKED_AT,
        "first-checked-since": _get_singapore_run_at(0),
        "first-late": _get_singapore_run_at(1),
        "first-early": _EARLY_CHECKED_AT,
    }

    recheck_order = get_recheck_order(
        topic_rows, report_id_to_checked_at, {first_date: _TODAY}, _TODAY
    )

    assert _get_report_ids(recheck_order) == [
        "first-never",
        "first-early",
        "first-late",
        "window",
        "other-sitting",
        "first-checked-since",
    ]


def test_recheck_outcome_is_no_text_for_a_missing_or_empty_answer() -> None:
    assert get_recheck_outcome(_CONTENT, None) == ReportRecheckOutcome.NO_TEXT
    assert get_recheck_outcome(_CONTENT, "") == ReportRecheckOutcome.NO_TEXT


def test_recheck_outcome_compares_the_text() -> None:
    assert get_recheck_outcome(_CONTENT, _CONTENT) == ReportRecheckOutcome.SAME
    assert (
        get_recheck_outcome(_CONTENT, _CHANGED_CONTENT) == ReportRecheckOutcome.CHANGED
    )


def test_copy_check_is_due_for_a_change_and_for_a_same_after_a_change() -> None:
    assert is_copy_check_due(ReportRecheckOutcome.CHANGED, None)
    assert is_copy_check_due(ReportRecheckOutcome.CHANGED, ReportRecheckOutcome.SAME)
    assert is_copy_check_due(ReportRecheckOutcome.SAME, ReportRecheckOutcome.CHANGED)
    assert not is_copy_check_due(ReportRecheckOutcome.SAME, None)
    assert not is_copy_check_due(ReportRecheckOutcome.SAME, ReportRecheckOutcome.SAME)
    assert not is_copy_check_due(
        ReportRecheckOutcome.NO_TEXT, ReportRecheckOutcome.CHANGED
    )


def test_changed_report_alert_is_due_for_a_version_not_seen_last_time() -> None:
    changed_hash = get_content_hash(_CHANGED_CONTENT)

    assert is_changed_report_alert_due(changed_hash, None)
    assert is_changed_report_alert_due(changed_hash, get_content_hash(_CONTENT))
    assert is_changed_report_alert_due(
        changed_hash, get_content_hash("<p>Another version.</p>")
    )
    assert not is_changed_report_alert_due(changed_hash, changed_hash)


def test_no_text_alert_is_due_unless_the_last_check_had_no_text() -> None:
    assert is_no_text_alert_due(None)
    assert is_no_text_alert_due(ReportRecheckOutcome.SAME)
    assert is_no_text_alert_due(ReportRecheckOutcome.CHANGED)
    assert not is_no_text_alert_due(ReportRecheckOutcome.NO_TEXT)


def test_crawl_is_over_at_the_budget() -> None:
    assert not is_recheck_crawl_over(
        _DAYTIME_START, _DAYTIME_START + timedelta(seconds=_BUDGET_SECONDS - 1)
    )
    assert is_recheck_crawl_over(
        _DAYTIME_START, _DAYTIME_START + timedelta(seconds=_BUDGET_SECONDS)
    )
    assert not is_recheck_crawl_over(
        _DAYTIME_START, _DAYTIME_START + timedelta(seconds=1)
    )


def test_crawl_is_over_inside_the_nightly_quiet_window() -> None:
    quiet_start = datetime(2026, 12, 4, 3, 45, tzinfo=SINGAPORE_TIMEZONE)
    quiet_last_second = datetime(2026, 12, 4, 4, 44, 59, tzinfo=SINGAPORE_TIMEZONE)
    before_quiet = datetime(2026, 12, 4, 3, 44, 59, tzinfo=SINGAPORE_TIMEZONE)
    quiet_end = datetime(2026, 12, 4, 4, 45, tzinfo=SINGAPORE_TIMEZONE)
    one_second = timedelta(seconds=1)

    assert is_recheck_crawl_over(quiet_start - one_second, quiet_start)
    assert is_recheck_crawl_over(quiet_last_second - one_second, quiet_last_second)
    assert not is_recheck_crawl_over(before_quiet - one_second, before_quiet)
    assert not is_recheck_crawl_over(quiet_end - one_second, quiet_end)


def test_crawl_quiet_window_reads_the_singapore_clock_from_utc() -> None:
    quiet_start_utc = datetime(2026, 12, 3, 19, 45, tzinfo=timezone.utc)

    assert is_recheck_crawl_over(
        quiet_start_utc - timedelta(seconds=1), quiet_start_utc
    )


def test_no_text_streak_limit() -> None:
    assert not is_no_text_streak_over_limit(_NO_TEXT_STREAK_LIMIT - 1)
    assert is_no_text_streak_over_limit(_NO_TEXT_STREAK_LIMIT)


def test_changed_report_count_limit() -> None:
    assert not is_changed_report_count_over_limit(_CHANGED_REPORT_LIMIT)
    assert is_changed_report_count_over_limit(_CHANGED_REPORT_LIMIT + 1)


def test_recheck_halt_and_failure_messages_name_the_recheck_job() -> None:
    assert build_recheck_halt_message("Reason.") == "Hansard recheck halted. Reason."
    assert build_recheck_failure_message("Reason.") == "Hansard recheck failed. Reason."


def test_no_text_report_message() -> None:
    assert build_no_text_report_message(_REPORT_ID, _SITTING_DATE_TEXT) == (
        "Report oral-answer-1234 of 3-11-2026 has no text on SPRS any more. "
        "The stored text was kept."
    )


def test_answer_status_reason_names_the_status_and_both_headers() -> None:
    assert build_answer_status_reason(
        _REPORT_ID, _ACCEPTED_STATUS, "challenge", None
    ) == (
        "SPRS answered 202 for report oral-answer-1234 "
        "(x-amzn-waf-action: challenge, x-cache: None). The next run asks again."
    )


def test_no_text_streak_reason() -> None:
    assert build_no_text_streak_reason(_NO_TEXT_STREAK_LIMIT) == (
        "10 reports in a row came back with no text, so none of them was stored. "
        "SPRS may have changed its format."
    )


def test_many_changed_reports_reason() -> None:
    assert build_many_changed_reports_reason() == (
        "More than 5 reports changed in one run. "
        "SPRS may serve some reports in a form that differs from the stored text. "
        "The stored text was kept."
    )


def test_report_field_mapping_reason_names_the_report() -> None:
    assert build_report_field_mapping_reason(_REPORT_ID, [" htmlContent "]) == (
        "Report oral-answer-1234: 1 fields failed the field mapping check. "
        "First: htmlContent"
    )
