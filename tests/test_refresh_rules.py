from datetime import date, datetime, timedelta, timezone

from exceptions import HansardGatewayError
from schemas.hansard_report_response import (
    HansardReportNewResponse,
    HansardReportOldResponse,
)
from services.refresh import (
    MAX_NEW_HITS_WITHOUT_TEXT,
    RECHECK_WINDOW_DAYS,
    build_attached_file_list_reason,
    build_budget_failure_message,
    build_changed_report_message,
    build_failure_message,
    build_field_mapping_reason,
    build_halt_message,
    build_held_report_message,
    build_minutes_not_fetched_message,
    build_minutes_run_failure_message,
    build_minutes_to_review_message,
    build_new_parliament_reason,
    build_slow_run_message,
    build_stale_report_links_message,
    build_summary_message,
    build_unlinked_labels_message,
    build_unlinked_reason,
    build_unread_amendments_message,
    build_unread_budget_lines_message,
    build_unread_division_openings_message,
    get_alert_error_text,
    get_content_hash,
    get_dates_between,
    get_probe_start_date,
    get_recheck_start_date,
    get_singapore_today,
    get_telegram_text,
    get_unexpected_parliament_numbers,
    get_unlinked_share,
    is_every_topic_an_error_body,
    is_held_report_alert_due,
    is_published_sitting_response,
    is_slow_run_alert_due,
    is_unlinked_share_over_limit,
)
from utils.sitting_dates import (
    MonthWindow,
    get_decade_label,
    get_month_windows,
    get_sitting_date_key,
)

_TODAY = date(2025, 4, 20)
_SLOW_RUN_LIMIT_SECONDS = 3_600
_RECENT_STORED_DAYS_AGO = 10
_OLD_STORED_DAYS_AGO = 30
_SITTING_DATE = date(2025, 4, 8)
_SITTING_DATE_KEY = "8-4-2025"
_ATTENDANCE_ENTRY = {"mpName": "Mr Speaker", "attendance": True}
_FIRST_DATE = date(2025, 4, 1)
_LAST_DATE = date(2025, 4, 3)
_CONTENT = "<p>The Minister replied.</p>"
_CHANGED_CONTENT = "<p>The Minister replies.</p>"
_STORED_MAX_PARLIAMENT_NUMBER = 14
_NEW_PARLIAMENT_NUMBER = 15
_LATER_PARLIAMENT_NUMBER = 16
_LINKED_ROW_COUNT = 95
_UNLINKED_ROW_COUNT_AT_LIMIT = 5
_SHARE_AT_LIMIT = 0.05
_SHARE_OVER_LIMIT = 0.0501
_SUMMARY = "2 sittings, 14 reports, 1,203 rows, 98.9% linked"
_SINGULAR_SUMMARY = "1 sitting, 1 report, 1 row, 100.0% linked"
_SUMMARY_COUNTS = (2, 14, 1_203)
_SUMMARY_LINKED_SHARE = 0.989
_LABEL_CAP = 20
_LABEL_COUNT_OVER_CAP = 21
_REPORT_ID_CAP = 20
_REPORT_ID_COUNT_OVER_CAP = 25
_UNLINKED_SHARE = 0.06
_UNLINKED_LABEL = "Mr Nobody"
_UNLINKED_LABEL_ROW_COUNT = 3
_REPORT_ID = "debate-1"
_MAX_TELEGRAM_LENGTH = 4_000
_FORBIDDEN_WORDS = ("—", "please")
_FIELD_LOSS = "  FAIL  raw['title']='x'  →  .title=None"


def test_singapore_today_is_the_local_calendar_date() -> None:
    assert get_singapore_today(
        datetime(2025, 4, 19, 20, 0, tzinfo=timezone.utc)
    ) == date(2025, 4, 20)


def test_probe_starts_at_the_window_when_the_last_sitting_is_recent() -> None:
    latest_stored_sitting_date = _TODAY - timedelta(days=_RECENT_STORED_DAYS_AGO)

    assert get_probe_start_date(
        latest_stored_sitting_date, _TODAY
    ) == _TODAY - timedelta(days=RECHECK_WINDOW_DAYS)


def test_probe_starts_after_the_last_sitting_when_it_is_old() -> None:
    latest_stored_sitting_date = _TODAY - timedelta(days=_OLD_STORED_DAYS_AGO)

    assert get_probe_start_date(
        latest_stored_sitting_date, _TODAY
    ) == latest_stored_sitting_date + timedelta(days=1)


def test_recheck_starts_fourteen_days_back() -> None:
    assert get_recheck_start_date(_TODAY) == date(2025, 4, 6)


def test_dates_between_are_inclusive_and_ascending() -> None:
    assert get_dates_between(_FIRST_DATE, _LAST_DATE) == [
        date(2025, 4, 1),
        date(2025, 4, 2),
        date(2025, 4, 3),
    ]


def test_month_windows_inside_one_month_is_one_window() -> None:
    assert get_month_windows(_FIRST_DATE, _LAST_DATE) == [
        MonthWindow(_FIRST_DATE, _LAST_DATE)
    ]


def test_month_windows_split_at_each_month_end() -> None:
    assert get_month_windows(date(2025, 11, 20), date(2026, 1, 5)) == [
        MonthWindow(date(2025, 11, 20), date(2025, 11, 30)),
        MonthWindow(date(2025, 12, 1), date(2025, 12, 31)),
        MonthWindow(date(2026, 1, 1), date(2026, 1, 5)),
    ]


def test_month_windows_from_a_month_end_start_with_one_day() -> None:
    assert get_month_windows(date(2024, 8, 31), date(2024, 9, 12)) == [
        MonthWindow(date(2024, 8, 31), date(2024, 8, 31)),
        MonthWindow(date(2024, 9, 1), date(2024, 9, 12)),
    ]


def test_decade_label_names_the_decade_of_the_year() -> None:
    assert get_decade_label(date(1959, 12, 31)) == "1950s"
    assert get_decade_label(date(1960, 1, 1)) == "1960s"
    assert get_decade_label(date(2021, 10, 4)) == "2020s"


def test_sitting_date_key_is_unpadded() -> None:
    assert get_sitting_date_key(_SITTING_DATE) == _SITTING_DATE_KEY


def test_published_sitting_responses() -> None:
    assert not is_published_sitting_response(
        HansardReportNewResponse.model_validate(
            {"errorCode": "404", "metadata": {"sittingNO": 1}}
        )
    )
    assert is_published_sitting_response(
        HansardReportNewResponse.model_validate({"metadata": {"sittingNO": 1}})
    )
    assert is_published_sitting_response(
        HansardReportNewResponse.model_validate(
            {"metadata": {}, "attendanceList": [_ATTENDANCE_ENTRY]}
        )
    )
    assert not is_published_sitting_response(
        HansardReportNewResponse.model_validate({"metadata": {}, "attendanceList": []})
    )
    assert is_published_sitting_response(
        HansardReportOldResponse.model_validate({"sittingNo": 1})
    )
    assert not is_published_sitting_response(
        HansardReportOldResponse.model_validate({})
    )


def test_held_report_alert_is_due_on_the_window_first_two_days_only() -> None:
    recheck_start_date = get_recheck_start_date(_TODAY)

    assert is_held_report_alert_due(recheck_start_date, _TODAY)
    assert is_held_report_alert_due(recheck_start_date + timedelta(days=1), _TODAY)
    assert not is_held_report_alert_due(recheck_start_date + timedelta(days=2), _TODAY)
    assert not is_held_report_alert_due(recheck_start_date - timedelta(days=1), _TODAY)


def test_content_hash_is_stable_and_changes_on_one_character() -> None:
    assert get_content_hash(_CONTENT) == get_content_hash(_CONTENT)
    assert get_content_hash(_CONTENT) != get_content_hash(_CHANGED_CONTENT)


def test_unlinked_share_is_none_with_no_named_rows() -> None:
    assert get_unlinked_share(0, 0) is None
    assert (
        get_unlinked_share(_LINKED_ROW_COUNT, _UNLINKED_ROW_COUNT_AT_LIMIT)
        == _SHARE_AT_LIMIT
    )


def test_unlinked_share_halts_only_above_five_percent() -> None:
    assert not is_unlinked_share_over_limit(_SHARE_AT_LIMIT)
    assert is_unlinked_share_over_limit(_SHARE_OVER_LIMIT)


def test_run_fails_on_error_bodies_only_above_five_topics() -> None:
    assert not is_every_topic_an_error_body(
        MAX_NEW_HITS_WITHOUT_TEXT, MAX_NEW_HITS_WITHOUT_TEXT
    )
    assert is_every_topic_an_error_body(
        MAX_NEW_HITS_WITHOUT_TEXT + 1, MAX_NEW_HITS_WITHOUT_TEXT + 1
    )
    assert not is_every_topic_an_error_body(
        MAX_NEW_HITS_WITHOUT_TEXT + 1, MAX_NEW_HITS_WITHOUT_TEXT
    )


def test_unexpected_parliament_numbers() -> None:
    parliament_numbers = {
        _STORED_MAX_PARLIAMENT_NUMBER,
        _NEW_PARLIAMENT_NUMBER,
        _LATER_PARLIAMENT_NUMBER,
    }

    assert get_unexpected_parliament_numbers(
        parliament_numbers, _STORED_MAX_PARLIAMENT_NUMBER, None
    ) == [
        _NEW_PARLIAMENT_NUMBER,
        _LATER_PARLIAMENT_NUMBER,
    ]
    assert get_unexpected_parliament_numbers(
        parliament_numbers, _STORED_MAX_PARLIAMENT_NUMBER, _NEW_PARLIAMENT_NUMBER
    ) == [
        _LATER_PARLIAMENT_NUMBER,
    ]
    assert get_unexpected_parliament_numbers(parliament_numbers, None, None) == [
        _STORED_MAX_PARLIAMENT_NUMBER,
        _NEW_PARLIAMENT_NUMBER,
        _LATER_PARLIAMENT_NUMBER,
    ]


def test_summary_message() -> None:
    assert build_summary_message(*_SUMMARY_COUNTS, _SUMMARY_LINKED_SHARE) == _SUMMARY
    assert build_summary_message(1, 1, 1, 1.0) == _SINGULAR_SUMMARY


def test_summary_message_omits_the_share_when_unknown() -> None:
    assert build_summary_message(1, 0, 0, None) == "1 sitting, 0 reports, 0 rows"


def test_stale_report_links_message_names_the_count_and_the_rewrite() -> None:
    assert build_stale_report_links_message(1_234) == (
        "1,234 report links differ from the record. "
        "Rewrite them with python -m scripts.apply_report_links --commit."
    )


def test_labels_message_caps_the_label_list() -> None:
    label_to_row_count = {
        f"Mr Member {member_number:02d}": 1
        for member_number in range(_LABEL_COUNT_OVER_CAP)
    }

    message = build_unlinked_labels_message(label_to_row_count)

    assert message.count(" rows)") == _LABEL_CAP
    assert "and 1 more" in message
    assert "Mr Member 20" not in message


def test_labels_sort_by_row_count_then_label() -> None:
    message = build_unlinked_labels_message({"Mr B": 1, "Mr A": 1, "Mr C": 2})

    assert "Mr C (2 rows); Mr A (1 rows); Mr B (1 rows)" in message


def test_labels_message_without_a_whole_name_label_keeps_the_registry_advice() -> None:
    assert build_unlinked_labels_message({"Mr Nobody": 2}) == (
        "Speaker labels with no registry match: Mr Nobody (2 rows). "
        "Add the members to the registry, then link them with scripts/apply_speaker_links.py."
    )


def test_labels_message_puts_a_whole_name_label_first_and_chair_forms_on_their_own_line() -> (
    None
):
    jasmin_lau_label = "The Acting Minister for Manpower (Jasmin Lau)"

    message = build_unlinked_labels_message(
        {
            "The Chairman": 235,
            "Mr Deputy Speaker": 6,
            jasmin_lau_label: 1,
            "Mr Nobody": 2,
        },
        frozenset({jasmin_lau_label}),
    )

    whole_name_line, other_line, chair_line = message.split("\n")
    assert whole_name_line.startswith(
        f"Speaker labels that hold the whole name of a member in the registry: {jasmin_lau_label} (1 rows)."
    )
    assert "already in the registry" in whole_name_line
    assert "Add the members" not in whole_name_line
    assert other_line.startswith(
        "Speaker labels with no registry match: Mr Nobody (2 rows)."
    )
    assert "Add the members to the registry" in other_line
    assert "The Chairman (235 rows); Mr Deputy Speaker (6 rows)" in chair_line
    assert "Add the members" not in chair_line
    assert message.count(jasmin_lau_label) == 1
    assert message.count("The Chairman") == 1


def test_labels_message_with_chair_forms_only_has_one_line_and_no_advice() -> None:
    message = build_unlinked_labels_message({"The Chairman": 3, "Mr Chairman": 1})

    assert (
        message
        == "Chair forms, left unlinked on purpose: The Chairman (3 rows); Mr Chairman (1 rows)."
    )


def test_the_budget_messages_name_the_reports_and_the_failures_once() -> None:
    unread_message = build_unread_budget_lines_message([101, 102])
    failure_message = build_budget_failure_message(["ValueError", "ValueError"])

    assert "report ids 101; 102" in unread_message
    assert "failed (ValueError)" in failure_message


def test_the_unread_amendments_message_names_the_reports() -> None:
    assert "report ids 101; 102" in build_unread_amendments_message([101, 102])


def test_unread_division_openings_message_lists_the_ids_up_to_the_limit() -> None:
    short_message = build_unread_division_openings_message([101, 102])
    long_message = build_unread_division_openings_message(
        list(range(1, _REPORT_ID_COUNT_OVER_CAP + 1))
    )

    assert short_message.startswith("2 new reports hold a division opening")
    assert "report ids 101, 102)" in short_message
    assert long_message.startswith(f"{_REPORT_ID_COUNT_OVER_CAP} new reports hold")
    assert (
        f"report ids {', '.join(str(report_id) for report_id in range(1, _REPORT_ID_CAP + 1))} and 5 more"
        in long_message
    )
    assert "21," not in long_message


def test_unlinked_reason_names_the_share_and_labels() -> None:
    reason = build_unlinked_reason(
        _UNLINKED_SHARE, {_UNLINKED_LABEL: _UNLINKED_LABEL_ROW_COUNT}
    )

    assert "6.0%" in reason
    assert "Mr Nobody (3 rows)" in reason


def test_new_parliament_reason_names_the_numbers() -> None:
    assert "New Parliament number 15, 16" in build_new_parliament_reason(
        [_NEW_PARLIAMENT_NUMBER, _LATER_PARLIAMENT_NUMBER]
    )


def test_field_mapping_reason_names_the_first_loss() -> None:
    assert build_field_mapping_reason([_FIELD_LOSS, _FIELD_LOSS]).startswith(
        "2 fields failed the field mapping check. First: FAIL"
    )


def test_attached_file_list_reason_names_the_sitting_and_the_error() -> None:
    assert (
        build_attached_file_list_reason(
            _SITTING_DATE_KEY, "annexureList could not be read: Field required"
        )
        == "Sitting 8-4-2025: annexureList could not be read: Field required"
    )


def test_telegram_text_is_cut_to_the_cap() -> None:
    assert (
        len(get_telegram_text("x" * (_MAX_TELEGRAM_LENGTH + 1))) == _MAX_TELEGRAM_LENGTH
    )


def test_no_message_carries_an_em_dash_or_please() -> None:
    messages = (
        build_halt_message("Reason."),
        build_failure_message("Reason."),
        build_minutes_run_failure_message("Reason."),
        build_new_parliament_reason([_NEW_PARLIAMENT_NUMBER]),
        build_field_mapping_reason([_FIELD_LOSS]),
        build_unlinked_reason(
            _UNLINKED_SHARE, {_UNLINKED_LABEL: _UNLINKED_LABEL_ROW_COUNT}
        ),
        build_summary_message(*_SUMMARY_COUNTS, _SUMMARY_LINKED_SHARE),
        build_changed_report_message(_REPORT_ID, _SITTING_DATE_KEY),
        build_unlinked_labels_message({_UNLINKED_LABEL: _UNLINKED_LABEL_ROW_COUNT}),
        build_held_report_message(_REPORT_ID, _SITTING_DATE_KEY),
    )

    for message in messages:
        for forbidden_word in _FORBIDDEN_WORDS:
            assert forbidden_word not in message.lower()


def test_minutes_not_fetched_message_names_each_date_and_reason() -> None:
    assert build_minutes_not_fetched_message(
        {
            date(2018, 1, 11): "the file answered 404",
            date(2018, 1, 12): "the request failed",
        }
    ) == (
        "Minutes files listed but not fetched: "
        "11 January 2018 (the file answered 404); 12 January 2018 (the request failed). "
        "Each stays LISTED and the next run tries it again."
    )


def test_minutes_to_review_message_names_the_date_and_the_note() -> None:
    assert build_minutes_to_review_message(
        date(2018, 1, 11), "The file is a scan."
    ) == ("Minutes of 11 January 2018 need review: The file is a scan.")


def test_alert_error_text_names_type_and_message_for_a_hansard_error() -> None:
    assert (
        get_alert_error_text(HansardGatewayError("index down"))
        == "HansardGatewayError: index down"
    )


def test_alert_error_text_names_only_the_type_for_any_other_error() -> None:
    assert get_alert_error_text(ValueError("host db.example.test")) == "ValueError"


def test_minutes_run_failure_message_names_the_reason() -> None:
    assert (
        build_minutes_run_failure_message("RuntimeError")
        == "Hansard minutes run failed. RuntimeError"
    )


def test_slow_run_alert_is_due_only_past_the_hour() -> None:
    assert not is_slow_run_alert_due(_SLOW_RUN_LIMIT_SECONDS)
    assert is_slow_run_alert_due(_SLOW_RUN_LIMIT_SECONDS + 1)


def test_slow_run_message_names_the_three_longest_steps() -> None:
    message = build_slow_run_message(
        3_900.4,
        {"FETCH": 900, "WRITE": 30, "SEARCH_VIEWS": 1_500, "WILDCARD_VIEW": 960},
    )

    assert message == (
        "Hansard refresh has taken 65 minutes so far. DigitalOcean stops it at 90. "
        "Longest steps: SEARCH_VIEWS 25 min, WILDCARD_VIEW 16 min, FETCH 15 min."
    )
