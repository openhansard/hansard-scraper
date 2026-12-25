from collections import Counter

from sqlmodel import Session

from crud.report import CRUDReport, ReportLinkReportRow
from crud.report_link import CRUDReportLink, ReportLinkRow
from crud.speech import CRUDSpeech, SpeechCitationRow
from database.report_link import ReportLink
from enums import ReportLinkType
from exceptions import HansardWriteCheckError
from logs import logger
from services.report_citation import (
    ResumptionHeading,
    get_column_citations,
    get_printed_citations,
    get_resumption_heading,
)
from services.report_link import (
    SHIPPED_REPORT_LINK_RULES,
    PlannedReportLink,
    ReportLinkPlan,
    build_report_link_plan,
    get_hand_kept_pair_links,
    get_misprinted_resumption_headings,
)
from utils.data_files import (
    get_hand_kept_report_pairs,
    get_report_link_title_corrections,
    get_resumption_heading_misprints,
)

_REPORT_LINK_TRANSCRIPT_PATTERNS = (
    "%please refer to%",
    "%resumption of debate on%",
    "%order read for resum%",
)
# NOTE: Postgres syntax, where \m marks the start of a word
_COLUMN_TRANSCRIPT_PATTERN = r"\m(cols?|columns?)\.?\s*[0-9]"


def _get_hand_kept_pair_links(
    session: Session, report_rows: list[ReportLinkReportRow]
) -> list[PlannedReportLink]:
    hand_kept_report_pairs = get_hand_kept_report_pairs()
    report_id_to_row = {report_row.report_id: report_row for report_row in report_rows}
    source_ids = [
        report_id_to_row[hand_kept_pair.source_report_id].id
        for hand_kept_pair in hand_kept_report_pairs
        if hand_kept_pair.source_report_id in report_id_to_row
    ]
    id_to_citation_rows: dict[int, list[SpeechCitationRow]] = {}
    for citation_row in CRUDSpeech(session).get_citation_rows_by_report_ids(source_ids):
        id_to_citation_rows.setdefault(citation_row.report_id, []).append(citation_row)
    return get_hand_kept_pair_links(
        hand_kept_report_pairs, report_id_to_row, id_to_citation_rows
    )


def _get_misprinted_resumption_headings(
    session: Session,
    report_rows: list[ReportLinkReportRow],
    resumption_headings: list[ResumptionHeading],
) -> list[ResumptionHeading]:
    resumption_heading_misprints = get_resumption_heading_misprints()
    report_id_to_row = {report_row.report_id: report_row for report_row in report_rows}
    source_ids = [
        report_id_to_row[misprint.report_id].id
        for misprint in resumption_heading_misprints
        if misprint.report_id in report_id_to_row
    ]
    return get_misprinted_resumption_headings(
        resumption_heading_misprints,
        report_id_to_row,
        CRUDSpeech(session).get_citation_rows_by_report_ids(source_ids),
        resumption_headings,
    )


def get_report_link_plan(session: Session) -> ReportLinkPlan:
    citation_rows = CRUDSpeech(session).get_citation_rows_by_transcript_ilike_patterns(
        _REPORT_LINK_TRANSCRIPT_PATTERNS
    )
    report_rows = CRUDReport(session).get_link_report_rows()
    id_to_sitting_day = {
        report_row.id: report_row.sitting_date.date() for report_row in report_rows
    }
    resumption_headings = [
        resumption_heading
        for resumption_heading in (
            get_resumption_heading(
                citation_row, id_to_sitting_day[citation_row.report_id]
            )
            for citation_row in citation_rows
        )
        if resumption_heading is not None
    ]
    resumption_headings += _get_misprinted_resumption_headings(
        session, report_rows, resumption_headings
    )
    return build_report_link_plan(
        [
            printed_citation
            for citation_row in citation_rows
            for printed_citation in get_printed_citations(citation_row)
        ],
        resumption_headings,
        [
            column_citation
            for citation_row in CRUDSpeech(
                session
            ).get_citation_rows_by_transcript_regex(_COLUMN_TRANSCRIPT_PATTERN)
            for column_citation in get_column_citations(citation_row)
        ],
        report_rows,
        get_report_link_title_corrections(),
        _get_hand_kept_pair_links(session, report_rows),
        SHIPPED_REPORT_LINK_RULES,
    )


def _build_report_links(planned_links: list[PlannedReportLink]) -> list[ReportLink]:
    return [
        ReportLink(
            link_type=planned_link.link_type,
            rule=planned_link.rule,
            printed_citation=planned_link.printed_citation,
            source_report_id=planned_link.source_report_id,
            target_report_id=planned_link.target_report_id,
        )
        for planned_link in planned_links
    ]


def _validate_can_commit_report_links(session: Session, plan: ReportLinkPlan) -> None:
    stored_link_type_rule_to_count = Counter(
        (report_link_row.link_type, report_link_row.rule)
        for report_link_row in CRUDReportLink(session).get_rows()
    )
    planned_link_type_rule_to_count = Counter(
        (planned_link.link_type, planned_link.rule)
        for planned_link in plan.planned_links
    )
    if stored_link_type_rule_to_count != planned_link_type_rule_to_count:
        raise HansardWriteCheckError(
            f"Stored report links by type and rule {dict(stored_link_type_rule_to_count)}, the plan has {dict(planned_link_type_rule_to_count)}"
        )


def write_report_link_plan(session: Session, plan: ReportLinkPlan) -> None:
    stored_count = len(CRUDReportLink(session).get_rows())
    deleted_count = CRUDReportLink(session).delete_all()
    if deleted_count != stored_count:
        raise HansardWriteCheckError(
            f"Deleted {deleted_count} report links, read {stored_count}"
        )
    CRUDReportLink(session).add_many(_build_report_links(plan.planned_links))
    _validate_can_commit_report_links(session, plan)


def _is_report_link_row_stale(
    report_link_row: ReportLinkRow,
    key_to_planned_link: dict[tuple[str, str, ReportLinkType], PlannedReportLink],
) -> bool:
    planned_link = key_to_planned_link.get(
        (
            report_link_row.source_report_id,
            report_link_row.target_report_id,
            report_link_row.link_type,
        )
    )
    if planned_link is None:
        return True
    return (
        planned_link.rule != report_link_row.rule
        or planned_link.printed_citation != report_link_row.printed_citation
    )


# NOTE: inserts only, because the refresh role has no DELETE grant and Postgres checks it per statement
def populate_report_links(session: Session) -> int:
    plan = get_report_link_plan(session)
    key_to_planned_link = {
        (
            planned_link.source_report_id,
            planned_link.target_report_id,
            planned_link.link_type,
        ): planned_link
        for planned_link in plan.planned_links
    }
    report_link_rows = CRUDReportLink(session).get_rows()
    stored_keys = {
        (
            report_link_row.source_report_id,
            report_link_row.target_report_id,
            report_link_row.link_type,
        )
        for report_link_row in report_link_rows
    }
    planned_links_to_insert = [
        planned_link
        for key, planned_link in key_to_planned_link.items()
        if key not in stored_keys
    ]
    CRUDReportLink(session).add_many(_build_report_links(planned_links_to_insert))
    stale_count = sum(
        _is_report_link_row_stale(report_link_row, key_to_planned_link)
        for report_link_row in report_link_rows
    )
    logger.info(
        f"Report links: added {len(planned_links_to_insert)} rows, {stale_count} stored rows differ from the plan"
    )
    return stale_count
