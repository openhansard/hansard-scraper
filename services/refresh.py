import hashlib
import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Callable, Optional, Union

from crud.hansard_website_response import TopicRow
from enums import ReportRecheckOutcome
from exceptions import HansardError
from schemas.hansard_report_response import (
    HansardReportNewResponse,
    HansardReportOldResponse,
)
from schemas.hansard_search_result import HansardSearchResult
from utils.sitting_dates import parse_sitting_date

RECHECK_WINDOW_DAYS = 14
_RECHECK_RECENT_DAYS = 120
_RECHECK_RECENT_INTERVAL_DAYS = 30
_ROTATION_REPORTS_PER_RECENT_REPORT = 3
_UNLINKED_HALT_SHARE = 0.05
SINGAPORE_TIMEZONE = timezone(timedelta(hours=8))
_MAX_ALERT_LABELS = 20
_MAX_ALERT_REPORT_IDS = 20
_MAX_TELEGRAM_MESSAGE_LENGTH = 4_000
_PERCENT = 100
_FIRST_ALERT_WINDOW_DAYS = 1
MAX_NEW_HITS_WITHOUT_TEXT = 5
_CHAIR_FORM_RE = re.compile(
    r"^(?:(?:the|mr|mdm|madam)\s+)*(?:deputy\s+)?(?:chairman|speaker)$",
    re.IGNORECASE,
)
_LINE_SEPARATOR = "\n"
_LIST_SEPARATOR = ", "
_CAPPED_LIST_SEPARATOR = "; "
_SENTENCE_SEPARATOR = " "
_SITTING_NOUN = "sitting"
_REPORT_NOUN = "report"
_ROW_NOUN = "row"
_RESULT_NOUN = "result"
_ALERT_DATE_FORMAT = "%d %B %Y"
_RECHECK_CRAWL_BUDGET_SECONDS = 1_320
_NIGHTLY_QUIET_START = time(3, 45)
_NIGHTLY_QUIET_END = time(4, 45)
_MAX_NO_TEXT_ANSWERS_IN_A_ROW = 10
_MAX_CHANGED_REPORTS_PER_RUN = 5
_MAX_UNSERVED_REPORTS_IN_A_ROW = 10
_HTTP_BAD_REQUEST = 400
_SLOW_RUN_SECONDS = 3_600
# NOTE: a copy of the refresh job's `timeout` in hansard's .do/app.yaml, for the alert text only
_JOB_TIME_LIMIT_MINUTES = 90
_SECONDS_PER_MINUTE = 60
_MAX_ALERT_STEPS = 3
_NEVER_CHECKED_AT = datetime.min.replace(tzinfo=timezone.utc)


def get_singapore_today(now: datetime) -> date:
    return now.astimezone(SINGAPORE_TIMEZONE).date()


def get_recheck_start_date(today: date) -> date:
    return today - timedelta(days=RECHECK_WINDOW_DAYS)


def get_probe_start_date(latest_stored_sitting_date: date, today: date) -> date:
    return min(
        latest_stored_sitting_date + timedelta(days=1), get_recheck_start_date(today)
    )


def get_dates_between(first_date: date, last_date: date) -> list[date]:
    return [
        first_date + timedelta(days=day_offset)
        for day_offset in range((last_date - first_date).days + 1)
    ]


def is_published_sitting_response(
    hansard_report_response: Union[HansardReportOldResponse, HansardReportNewResponse],
) -> bool:
    if hansard_report_response.error_code is not None:
        return False
    if isinstance(hansard_report_response, HansardReportNewResponse):
        if (
            hansard_report_response.metadata is not None
            and hansard_report_response.metadata.sitting_no is not None
        ):
            return True
        if hansard_report_response.attendance_list is None:
            return False
        return len(hansard_report_response.attendance_list) > 0
    if hansard_report_response.sitting_no is not None:
        return True
    return hansard_report_response.html_full_content is not None


def is_held_report_alert_due(sitting_date: date, today: date) -> bool:
    recheck_start_date = get_recheck_start_date(today)
    return (
        recheck_start_date <= sitting_date
        and sitting_date
        <= recheck_start_date + timedelta(days=_FIRST_ALERT_WINDOW_DAYS)
    )


def get_content_hash(content: str) -> str:
    return hashlib.sha256(content.encode(encoding="utf-8")).hexdigest()


def _is_first_report_due(
    checked_at: Optional[datetime], recheck_from: Optional[date]
) -> bool:
    if recheck_from is None:
        return False
    if checked_at is None:
        return True
    return get_singapore_today(checked_at) < recheck_from


def _is_recent_report_due(
    checked_at: Optional[datetime], recent_due_date: date
) -> bool:
    if checked_at is None:
        return True
    return get_singapore_today(checked_at) <= recent_due_date


def _get_interleaved_topic_rows(
    recent_topic_rows: list[TopicRow], rotation_topic_rows: list[TopicRow]
) -> list[TopicRow]:
    interleaved_topic_rows = []
    rotation_index = 0
    for recent_topic_row in recent_topic_rows:
        interleaved_topic_rows.append(recent_topic_row)
        interleaved_topic_rows += rotation_topic_rows[
            rotation_index : rotation_index + _ROTATION_REPORTS_PER_RECENT_REPORT
        ]
        rotation_index += _ROTATION_REPORTS_PER_RECENT_REPORT
    return interleaved_topic_rows + rotation_topic_rows[rotation_index:]


def get_recheck_order(
    topic_rows: list[TopicRow],
    report_id_to_checked_at: dict[str, datetime],
    sitting_date_to_recheck_from: dict[date, date],
    today: date,
) -> list[TopicRow]:
    recheck_start_date = get_recheck_start_date(today)
    recent_start_date = today - timedelta(days=_RECHECK_RECENT_DAYS)
    recent_due_date = today - timedelta(days=_RECHECK_RECENT_INTERVAL_DAYS)
    first_topic_rows = []
    window_topic_rows = []
    recent_topic_rows = []
    never_checked_topic_rows = []
    checked_topic_rows = []
    report_id_to_sitting_date = {}
    for topic_row in topic_rows:
        sitting_date = parse_sitting_date(topic_row.sitting_date).date()
        checked_at = report_id_to_checked_at.get(topic_row.report_id)
        if _is_first_report_due(
            checked_at, sitting_date_to_recheck_from.get(sitting_date)
        ):
            first_topic_rows.append(topic_row)
            continue
        if sitting_date >= recheck_start_date:
            window_topic_rows.append(topic_row)
            continue
        if sitting_date >= recent_start_date and _is_recent_report_due(
            checked_at, recent_due_date
        ):
            recent_topic_rows.append(topic_row)
            continue
        if checked_at is None:
            report_id_to_sitting_date[topic_row.report_id] = sitting_date
            never_checked_topic_rows.append(topic_row)
            continue
        checked_topic_rows.append(topic_row)
    first_topic_rows.sort(
        key=lambda topic_row: (
            report_id_to_checked_at.get(topic_row.report_id, _NEVER_CHECKED_AT),
            topic_row.report_id,
        )
    )
    window_topic_rows.sort(
        key=lambda topic_row: (
            report_id_to_checked_at.get(topic_row.report_id, _NEVER_CHECKED_AT),
            topic_row.report_id,
        )
    )
    recent_topic_rows.sort(
        key=lambda topic_row: (
            report_id_to_checked_at.get(topic_row.report_id, _NEVER_CHECKED_AT),
            topic_row.report_id,
        )
    )
    never_checked_topic_rows.sort(
        key=lambda topic_row: (
            -report_id_to_sitting_date[topic_row.report_id].toordinal(),
            topic_row.report_id,
        )
    )
    checked_topic_rows.sort(
        key=lambda topic_row: (
            report_id_to_checked_at[topic_row.report_id],
            topic_row.report_id,
        )
    )
    return (
        first_topic_rows
        + window_topic_rows
        + _get_interleaved_topic_rows(
            recent_topic_rows, never_checked_topic_rows + checked_topic_rows
        )
    )


def get_recheck_outcome(
    stored_content: str, fetched_content: Optional[str]
) -> ReportRecheckOutcome:
    if fetched_content is None or fetched_content == "":
        return ReportRecheckOutcome.NO_TEXT
    if get_content_hash(stored_content) == get_content_hash(fetched_content):
        return ReportRecheckOutcome.SAME
    return ReportRecheckOutcome.CHANGED


# NOTE: a SAME after a CHANGED makes the revisions write return the report to its first fetch, so it needs a sure read too
def is_copy_check_due(
    outcome: ReportRecheckOutcome, latest_outcome: Optional[ReportRecheckOutcome]
) -> bool:
    if outcome == ReportRecheckOutcome.CHANGED:
        return True
    return (
        outcome == ReportRecheckOutcome.SAME
        and latest_outcome == ReportRecheckOutcome.CHANGED
    )


def is_changed_report_alert_due(
    fetched_content_hash: str, latest_fetched_content_hash: Optional[str]
) -> bool:
    return fetched_content_hash != latest_fetched_content_hash


def is_no_text_alert_due(latest_outcome: Optional[ReportRecheckOutcome]) -> bool:
    return latest_outcome != ReportRecheckOutcome.NO_TEXT


def is_recheck_crawl_over(crawl_started_at: datetime, now: datetime) -> bool:
    if now - crawl_started_at >= timedelta(seconds=_RECHECK_CRAWL_BUDGET_SECONDS):
        return True
    return is_nightly_quiet_time(now)


def is_nightly_quiet_time(now: datetime) -> bool:
    singapore_time = now.astimezone(SINGAPORE_TIMEZONE).time()
    return (
        _NIGHTLY_QUIET_START <= singapore_time and singapore_time < _NIGHTLY_QUIET_END
    )


def is_no_text_streak_over_limit(no_text_count: int) -> bool:
    return no_text_count >= _MAX_NO_TEXT_ANSWERS_IN_A_ROW


def is_changed_report_count_over_limit(changed_count: int) -> bool:
    return changed_count > _MAX_CHANGED_REPORTS_PER_RUN


def is_unserved_report_answer(status_code: int, waf_action: Optional[str]) -> bool:
    return status_code == _HTTP_BAD_REQUEST and waf_action is None


def is_unserved_streak_over_limit(unserved_count: int) -> bool:
    return unserved_count >= _MAX_UNSERVED_REPORTS_IN_A_ROW


def get_unlinked_share(
    linked_row_count: int, named_unlinked_row_count: int
) -> Optional[float]:
    named_row_count = linked_row_count + named_unlinked_row_count
    try:
        return named_unlinked_row_count / named_row_count
    except ZeroDivisionError:
        return None


def is_unlinked_share_over_limit(unlinked_share: float) -> bool:
    return unlinked_share > _UNLINKED_HALT_SHARE


def get_unexpected_parliament_numbers(
    parliament_numbers: set[int],
    stored_max_parliament_number: Optional[int],
    allowed_parliament_number: Optional[int],
) -> list[int]:
    return sorted(
        parliament_number
        for parliament_number in parliament_numbers
        if (
            stored_max_parliament_number is None
            or parliament_number > stored_max_parliament_number
        )
        and parliament_number != allowed_parliament_number
    )


def build_halt_message(reason: str) -> str:
    return f"Hansard refresh halted. {reason}"


def build_failure_message(reason: str) -> str:
    return f"Hansard refresh failed. {reason}"


def is_slow_run_alert_due(run_seconds: float) -> bool:
    return run_seconds > _SLOW_RUN_SECONDS


def build_slow_run_message(run_seconds: float, step_to_seconds: dict[str, int]) -> str:
    longest_steps = sorted(
        step_to_seconds.items(), key=lambda step_item: step_item[1], reverse=True
    )[:_MAX_ALERT_STEPS]
    step_list_text = _LIST_SEPARATOR.join(
        f"{step} {seconds // _SECONDS_PER_MINUTE} min"
        for step, seconds in longest_steps
    )
    return (
        f"Hansard refresh has taken {int(run_seconds) // _SECONDS_PER_MINUTE} minutes so far. DigitalOcean stops it at {_JOB_TIME_LIMIT_MINUTES}. "
        f"Longest steps: {step_list_text}."
    )


def get_alert_error_text(error: Exception) -> str:
    if isinstance(error, HansardError):
        return f"{type(error).__name__}: {error}"
    return type(error).__name__


def build_new_parliament_reason(parliament_numbers: list[int]) -> str:
    parliament_numbers_text = _LIST_SEPARATOR.join(
        str(parliament_number) for parliament_number in parliament_numbers
    )
    return (
        f"New Parliament number {parliament_numbers_text} in the fetched responses. "
        "Load its members, then run refresh.py --allow-parliament N."
    )


def build_field_mapping_reason(field_losses: list[str]) -> str:
    return f"{len(field_losses)} fields failed the field mapping check. First: {field_losses[0].strip()}"


def build_report_field_mapping_reason(report_id: str, field_losses: list[str]) -> str:
    return f"Report {report_id}: {build_field_mapping_reason(field_losses)}"


def build_attached_file_list_reason(sitting_date_key: str, error_text: str) -> str:
    return f"Sitting {sitting_date_key}: {error_text}"


def _get_label_list_text(label_to_row_count: dict[str, int]) -> str:
    labels = sorted(
        label_to_row_count, key=lambda label: (-label_to_row_count[label], label)
    )
    label_list_text = _CAPPED_LIST_SEPARATOR.join(
        f"{label} ({label_to_row_count[label]} rows)"
        for label in labels[:_MAX_ALERT_LABELS]
    )
    if len(labels) > _MAX_ALERT_LABELS:
        return f"{label_list_text} and {len(labels) - _MAX_ALERT_LABELS} more"
    return label_list_text


def _get_capped_list_text(values: list[str]) -> str:
    capped_list_text = _CAPPED_LIST_SEPARATOR.join(values[:_MAX_ALERT_LABELS])
    if len(values) > _MAX_ALERT_LABELS:
        return f"{capped_list_text} and {len(values) - _MAX_ALERT_LABELS} more"
    return capped_list_text


def build_unlinked_reason(
    unlinked_share: float, label_to_row_count: dict[str, int]
) -> str:
    return (
        f"{unlinked_share * _PERCENT:.1f}% of new speech rows have a speaker label with no registry link, "
        f"above the {_UNLINKED_HALT_SHARE * _PERCENT:.0f}% limit. Labels: {_get_label_list_text(label_to_row_count)}."
    )


def _get_count_text(count: int, noun: str) -> str:
    if count == 1:
        return f"{count:,} {noun}"
    return f"{count:,} {noun}s"


def build_summary_message(
    sittings_added: int,
    reports_added: int,
    speeches_added: int,
    linked_share: Optional[float],
) -> str:
    message_parts = [
        _get_count_text(sittings_added, _SITTING_NOUN),
        _get_count_text(reports_added, _REPORT_NOUN),
        _get_count_text(speeches_added, _ROW_NOUN),
    ]
    if linked_share is not None:
        message_parts.append(f"{linked_share * _PERCENT:.1f}% linked")
    return _LIST_SEPARATOR.join(message_parts)


def is_every_topic_an_error_body(topic_count: int, error_body_count: int) -> bool:
    return topic_count > MAX_NEW_HITS_WITHOUT_TEXT and error_body_count == topic_count


def build_error_bodies_reason(topic_count: int) -> str:
    return f"All {topic_count} topic answers in the run were error bodies with no text. SPRS may have changed its format."


def build_search_check_reason(sitting_date: date, result_count: int) -> str:
    return (
        f"Could not check for new reports. Search for the stored sitting of {sitting_date} "
        f"held {_get_count_text(result_count, _RESULT_NOUN)} and none of its stored reports."
    )


def is_held_report_count_over_limit(held_report_count: int) -> bool:
    return held_report_count > MAX_NEW_HITS_WITHOUT_TEXT


def build_many_held_reports_message(held_report_count: int) -> str:
    return (
        f"{held_report_count} new reports came back with no text, above the limit of {MAX_NEW_HITS_WITHOUT_TEXT}. "
        "SPRS may have changed its format."
    )


def parse_listed_report_count(
    hansard_search_results: list[HansardSearchResult],
) -> Optional[int]:
    try:
        max_result = hansard_search_results[0].max_result
    except IndexError:
        return None
    if max_result is None:
        return None
    try:
        return int(max_result)
    except ValueError:
        return None


def build_report_count_status_reason(
    status_code: int, waf_action: Optional[str], cache_status: Optional[str]
) -> str:
    return f"SPRS answered {status_code} for the report count (x-amzn-waf-action: {waf_action}, x-cache: {cache_status}). The next run asks again."


def build_no_report_count_reason() -> str:
    return "SPRS answered the report count search with no total. SPRS may have changed its format."


def build_more_reports_listed_message(
    listed_report_count: int,
    stored_report_count: int,
    first_sitting_date: date,
    last_sitting_date: date,
) -> str:
    return (
        f"SPRS lists {listed_report_count:,} reports from {first_sitting_date:{_ALERT_DATE_FORMAT}} "
        f"to {last_sitting_date:{_ALERT_DATE_FORMAT}} and {stored_report_count:,} are stored: "
        f"{listed_report_count - stored_report_count:,} more on SPRS."
    )


def build_changed_report_message(report_id: str, sitting_date: str) -> str:
    return f"Report {report_id} of {sitting_date} changed on SPRS since it was stored. The stored text was kept."


def build_recheck_halt_message(reason: str) -> str:
    return f"Hansard recheck halted. {reason}"


def build_recheck_failure_message(reason: str) -> str:
    return f"Hansard recheck failed. {reason}"


def build_no_text_report_message(report_id: str, sitting_date: str) -> str:
    return f"Report {report_id} of {sitting_date} has no text on SPRS any more. The stored text was kept."


def build_answer_status_reason(
    report_id: str,
    status_code: int,
    waf_action: Optional[str],
    cache_status: Optional[str],
) -> str:
    return f"SPRS answered {status_code} for report {report_id} (x-amzn-waf-action: {waf_action}, x-cache: {cache_status}). The next run asks again."


def build_no_current_copy_reason(session_count: int) -> str:
    return f"None of {session_count} sessions reached the current copy of SPRS, so no report was checked against it. The next run asks again."


def build_unserved_streak_reason(unserved_count: int) -> str:
    return f"SPRS answered {_HTTP_BAD_REQUEST} for {unserved_count} reports in a row after every retry. SPRS may have changed how it serves reports."


def build_no_text_streak_reason(no_text_count: int) -> str:
    return f"{no_text_count} reports in a row came back with no text, so none of them was stored. SPRS may have changed its format."


def build_many_changed_reports_reason() -> str:
    return f"More than {_MAX_CHANGED_REPORTS_PER_RUN} reports changed in one run. SPRS may serve some reports in a form that differs from the stored text. The stored text was kept."


def _split_labels(
    label_to_row_count: dict[str, int], is_in_first_group: Callable[[str], bool]
) -> tuple[dict[str, int], dict[str, int]]:
    first_group = {
        label: row_count
        for label, row_count in label_to_row_count.items()
        if is_in_first_group(label)
    }
    rest = {
        label: row_count
        for label, row_count in label_to_row_count.items()
        if label not in first_group
    }
    return first_group, rest


def build_unlinked_labels_message(
    label_to_row_count: dict[str, int],
    whole_name_labels: frozenset[str] = frozenset(),
) -> str:
    whole_name_label_to_row_count, rest = _split_labels(
        label_to_row_count, lambda label: label in whole_name_labels
    )
    chair_label_to_row_count, other_label_to_row_count = _split_labels(
        rest, lambda label: _CHAIR_FORM_RE.match(label) is not None
    )
    lines = []
    if whole_name_label_to_row_count:
        lines.append(
            f"Speaker labels that hold the whole name of a member in the registry: {_get_label_list_text(whole_name_label_to_row_count)}. "
            "The resolver missed a member who is already in the registry. Fix the rule in services/speaker_link.py and do not add the member again."
        )
    if other_label_to_row_count:
        lines.append(
            f"Speaker labels with no registry match: {_get_label_list_text(other_label_to_row_count)}. "
            "Add the members to the registry, then link them with scripts/apply_speaker_links.py."
        )
    if chair_label_to_row_count:
        lines.append(
            f"Chair forms, left unlinked on purpose: {_get_label_list_text(chair_label_to_row_count)}."
        )
    return _LINE_SEPARATOR.join(lines)


def build_late_sittings_message(late_sitting_dates: list[str]) -> str:
    return (
        f"Sittings arrived after a later sitting: {_get_capped_list_text(late_sitting_dates)}. "
        "Their office rows are stored and the ranges of their months were left alone. "
        "Run python -m scripts.apply_attendance_offices --commit."
    )


def build_unplaced_office_titles_message(office_titles: list[str]) -> str:
    return (
        f"Printed office titles with no ministry: {_get_capped_list_text(sorted(set(office_titles)))}. "
        "Add them to data/office_title_ministries.json, then run python -m scripts.apply_ministries --commit."
    )


def build_stale_report_links_message(stale_count: int) -> str:
    return f"{stale_count:,} report links differ from the record. Rewrite them with python -m scripts.apply_report_links --commit."


def build_unread_division_openings_message(report_ids: list[int]) -> str:
    report_id_list_text = _LIST_SEPARATOR.join(
        str(report_id) for report_id in report_ids[:_MAX_ALERT_REPORT_IDS]
    )
    if len(report_ids) > _MAX_ALERT_REPORT_IDS:
        report_id_list_text = (
            f"{report_id_list_text} and {len(report_ids) - _MAX_ALERT_REPORT_IDS} more"
        )
    return (
        f"{len(report_ids)} new reports hold a division opening the parser could not read (report ids {report_id_list_text}). "
        "A new wording may have appeared; list them with scripts/apply_divisions.py."
    )


def build_unread_budget_lines_message(report_ids: list[int]) -> str:
    return (
        f"{len(report_ids)} new reports hold a sum line or list of heads the Budget rule could not read (report ids {_get_capped_list_text([str(report_id) for report_id in report_ids])}). "
        "Compare each with the wordings in services/budget.py."
    )


def build_unread_amendments_message(report_ids: list[int]) -> str:
    return (
        f"{len(report_ids)} new reports hold an amendment or a motion's result the rules could not read (report ids {_get_capped_list_text([str(report_id) for report_id in report_ids])}). "
        "Compare each with the wordings in services/amendment.py and services/motion_result.py."
    )


def build_budget_failure_message(failure_names: list[str]) -> str:
    return (
        f"The Budget step failed ({_get_capped_list_text(sorted(set(failure_names)))}) and added nothing for those reports. The run did not fail. "
        "Read the run log, then run python -m scripts.apply_budget_reports --commit."
    )


def build_minutes_index_skipped_message(reason: str) -> str:
    return f"Minutes index page not read: {reason}. The run did not fail, and the next run reads the page again."


def build_minutes_not_fetched_message(sitting_date_to_reason: dict[date, str]) -> str:
    not_fetched_texts = [
        f"{sitting_date:{_ALERT_DATE_FORMAT}} ({reason})"
        for sitting_date, reason in sitting_date_to_reason.items()
    ]
    return (
        f"Minutes files listed but not fetched: {_get_capped_list_text(not_fetched_texts)}. "
        "Each stays LISTED and the next run tries it again."
    )


def build_minutes_to_review_message(sitting_date: date, status_note: str) -> str:
    return f"Minutes of {sitting_date:{_ALERT_DATE_FORMAT}} need review: {status_note}"


def build_minutes_file_fault_message(
    sitting_date: date, file_url: str, reason: str
) -> str:
    return f"The stored minutes file of {sitting_date:{_ALERT_DATE_FORMAT}} did not open as stored: {reason}. {file_url}"


def build_minutes_index_differences_message(
    sitting_date_to_difference: dict[date, str],
) -> str:
    difference_texts = [
        f"{sitting_date:{_ALERT_DATE_FORMAT}} ({difference})"
        for sitting_date, difference in sitting_date_to_difference.items()
    ]
    return (
        f"Parliament's minutes index differs from the stored files on {len(difference_texts):,} sitting dates: "
        f"{_get_capped_list_text(difference_texts)}. Nothing was changed."
    )


def build_minutes_index_not_compared_message(reason: str) -> str:
    return f"Minutes index not compared: {reason}. Run python refresh_minutes.py --check-index to try again."


def build_minutes_run_failure_message(reason: str) -> str:
    return f"Hansard minutes run failed. {reason}"


def build_select_committee_list_skipped_message(reason: str) -> str:
    return f"Select Committee list not read: {reason}. The run did not fail, and the next run reads the list again."


def build_select_committee_changes_message(
    link_texts: list[str], unlinked_report_texts: list[str]
) -> str:
    sentences = []
    if link_texts:
        sentences.append(
            f"Select Committee reports linked: {_get_capped_list_text(link_texts)}."
        )
    if unlinked_report_texts:
        sentences.append(
            f"Select Committee reports stored with no Bill: {_get_capped_list_text(unlinked_report_texts)}. "
            "Add each to data/hand_kept_select_committee_reports.json if it belongs to a Bill."
        )
    return _SENTENCE_SEPARATOR.join(sentences)


def build_select_committee_run_failure_message(reason: str) -> str:
    return f"Select Committee report run failed. {reason}"


def build_held_report_message(report_id: str, sitting_date: str) -> str:
    return f"Report {report_id} of {sitting_date} still has no text after {RECHECK_WINDOW_DAYS} days and will not be fetched again."


def get_telegram_text(text: str) -> str:
    return text[:_MAX_TELEGRAM_MESSAGE_LENGTH]
