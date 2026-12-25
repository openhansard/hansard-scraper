import re
from dataclasses import dataclass
from datetime import date
from typing import Optional, Sequence, Union

from crud.report import ReportLinkReportRow
from crud.speech import SpeechCitationRow
from enums import (
    ReportLinkRule,
    ReportLinkType,
    ReportLinkUnplacedReason,
    ReportType,
    ReportVersion,
)
from exceptions import HansardHandKeptEntryError
from schemas.hand_kept_report_pair import HandKeptReportPair
from schemas.report_link_title_correction import ReportLinkTitleCorrection
from schemas.resumption_heading_misprint import ResumptionHeadingMisprint
from utils.printed_citation import (
    ColumnCitation,
    PrintedCitation,
    ResumptionHeading,
)
from utils.title_key import get_title_key

SHIPPED_REPORT_LINK_RULES = (
    ReportLinkRule.PRINTED_TITLE_ON_PRINTED_DATE,
    ReportLinkRule.SAME_TITLE_ON_PRINTED_DATE,
    ReportLinkRule.LAST_PART_ON_PRINTED_DATE,
    ReportLinkRule.TITLE_KEY_ON_PRINTED_DATE,
    ReportLinkRule.HAND_KEPT_TITLE_ON_PRINTED_DATE,
    ReportLinkRule.PERSONAL_EXPLANATION_TITLE_ON_PRINTED_DATE,
    ReportLinkRule.ANNUAL_BUDGET_STATEMENT_ON_PRINTED_DATE,
    ReportLinkRule.PRINTED_COLUMN_ON_PRINTED_DATE,
    ReportLinkRule.PRINTED_COLUMN_ON_PARAGRAPH_DATE,
    ReportLinkRule.HAND_KEPT_PAIR,
)
_NEWER_SYSTEM_PART_NUMBER_RE = re.compile(r"(\d+)#?$")
_OLDER_SYSTEM_PART_NUMBER_RE = re.compile(r"^(\d+)")
_SPACE = " "
_BUDGET_DEBATE_TITLE_KEY = get_title_key("Debate on Annual Budget Statement")
_BUDGET_STATEMENT_TITLE_KEY = get_title_key("Annual Budget Statement")


@dataclass(frozen=True)
class PlannedReportLink:
    link_type: ReportLinkType
    rule: ReportLinkRule
    printed_citation: str
    source_report_id: str
    target_report_id: str
    ordinal: int
    paragraph: str


@dataclass(frozen=True)
class UnplacedCitation:
    source_report_id: str
    ordinal: int
    printed_citation: str
    printed_title: Optional[str]
    printed_date: Optional[date]
    reason: ReportLinkUnplacedReason
    paragraph: str


@dataclass(frozen=True)
class ReportLinkPlan:
    planned_links: list[PlannedReportLink]
    unplaced_citations: list[UnplacedCitation]


@dataclass(frozen=True)
class _RuleMatch:
    target: ReportLinkReportRow
    rule: ReportLinkRule


@dataclass(frozen=True)
class _CitationLink:
    link_type: ReportLinkType
    rule: ReportLinkRule


def _is_correction_report(report_type: str) -> bool:
    return (
        report_type == ReportType.CLARIFICATION
        or report_type == ReportType.WRITTEN_STATEMENT
    )


def _is_answer_report(report_type: str) -> bool:
    return (
        report_type == ReportType.ORAL_ANSWER
        or report_type == ReportType.WRITTEN_ANSWER
        or report_type == ReportType.WRITTEN_ANSWER_NOT_AVAILABLE
    )


def _get_collapsed_title(title: str) -> str:
    return _SPACE.join(title.split())


def get_part_number(report_row: ReportLinkReportRow) -> Optional[int]:
    if report_row.report_version == ReportVersion.SPRS3:
        part_match = _NEWER_SYSTEM_PART_NUMBER_RE.search(report_row.report_id)
    else:
        part_match = _OLDER_SYSTEM_PART_NUMBER_RE.match(report_row.html_file_name or "")
    return None if part_match is None else int(part_match.group(1))


def _get_part_match(
    parts: list[ReportLinkReportRow], rule: ReportLinkRule
) -> Union[_RuleMatch, ReportLinkUnplacedReason]:
    if len(parts) == 1:
        return _RuleMatch(parts[0], rule)
    if (
        parts[0].report_version == ReportVersion.SPRS3
        and len({part.report_type for part in parts}) > 1
    ):
        return ReportLinkUnplacedReason.MIXED_REPORT_TYPES_IN_PARTS
    part_numbers = [get_part_number(part) for part in parts]
    known_part_numbers = [
        part_number for part_number in part_numbers if part_number is not None
    ]
    if len(known_part_numbers) != len(parts):
        return ReportLinkUnplacedReason.NO_PART_NUMBER
    highest_part_number = max(known_part_numbers)
    if known_part_numbers.count(highest_part_number) > 1:
        return ReportLinkUnplacedReason.TIED_PART_NUMBER
    return _RuleMatch(parts[known_part_numbers.index(highest_part_number)], rule)


def _get_citation_match(
    printed_citation: PrintedCitation,
    source: ReportLinkReportRow,
    sitting_day_to_report_rows: dict[date, list[ReportLinkReportRow]],
    report_title_to_corrected_title: dict[tuple[str, str], str],
    shipped_rules: Sequence[ReportLinkRule],
) -> Union[_RuleMatch, ReportLinkUnplacedReason]:
    printed_title = printed_citation.printed_title
    if printed_title is None:
        return ReportLinkUnplacedReason.NO_TITLE_OR_DATE
    if printed_citation.printed_date is None:
        return ReportLinkUnplacedReason.NO_TITLE_OR_DATE
    day_report_rows = sitting_day_to_report_rows.get(printed_citation.printed_date)
    if day_report_rows is None:
        return ReportLinkUnplacedReason.NO_SITTING_ON_PRINTED_DATE
    candidates = [
        report_row for report_row in day_report_rows if report_row.id != source.id
    ]
    exact_candidates = [
        report_row
        for report_row in candidates
        if _get_collapsed_title(report_row.original_title) == printed_title
    ]
    if (
        len(exact_candidates) == 1
        and ReportLinkRule.PRINTED_TITLE_ON_PRINTED_DATE in shipped_rules
    ):
        return _RuleMatch(
            exact_candidates[0], ReportLinkRule.PRINTED_TITLE_ON_PRINTED_DATE
        )
    key_candidates = [
        report_row
        for report_row in candidates
        if get_title_key(report_row.original_title) == get_title_key(printed_title)
    ]
    if (
        not exact_candidates
        and len(key_candidates) == 1
        and ReportLinkRule.TITLE_KEY_ON_PRINTED_DATE in shipped_rules
    ):
        return _RuleMatch(key_candidates[0], ReportLinkRule.TITLE_KEY_ON_PRINTED_DATE)
    corrected_title = report_title_to_corrected_title.get(
        (source.report_id, printed_title)
    )
    if (
        corrected_title is not None
        and ReportLinkRule.HAND_KEPT_TITLE_ON_PRINTED_DATE in shipped_rules
    ):
        corrected_candidates = [
            report_row
            for report_row in candidates
            if _get_collapsed_title(report_row.original_title)
            == _get_collapsed_title(corrected_title)
        ]
        if len(corrected_candidates) == 1:
            return _RuleMatch(
                corrected_candidates[0], ReportLinkRule.HAND_KEPT_TITLE_ON_PRINTED_DATE
            )
    if len(exact_candidates) > 1:
        return ReportLinkUnplacedReason.SEVERAL_REPORTS_WITH_TITLE
    if (
        len(key_candidates) > 1
        and ReportLinkRule.TITLE_KEY_ON_PRINTED_DATE in shipped_rules
    ):
        return ReportLinkUnplacedReason.SEVERAL_REPORTS_WITH_TITLE
    return ReportLinkUnplacedReason.NO_REPORT_WITH_TITLE


def _get_continuation_match(
    heading: ResumptionHeading,
    source: ReportLinkReportRow,
    sitting_day_to_report_rows: dict[date, list[ReportLinkReportRow]],
    report_title_to_corrected_title: dict[tuple[str, str], str],
    shipped_rules: Sequence[ReportLinkRule],
) -> Union[_RuleMatch, ReportLinkUnplacedReason]:
    if heading.printed_date is None:
        return ReportLinkUnplacedReason.NO_TITLE_OR_DATE
    if heading.printed_date >= source.sitting_date.date():
        return ReportLinkUnplacedReason.PRINTED_DATE_NOT_BEFORE_SOURCE
    day_report_rows = sitting_day_to_report_rows.get(heading.printed_date)
    if day_report_rows is None:
        return ReportLinkUnplacedReason.NO_SITTING_ON_PRINTED_DATE
    same_title = [
        report_row for report_row in day_report_rows if report_row.title == source.title
    ]
    key_titled = [
        report_row
        for report_row in day_report_rows
        if get_title_key(report_row.title) == get_title_key(source.title)
    ]
    is_title_varied = len(key_titled) > len(same_title)
    if (
        not is_title_varied
        and len(same_title) == 1
        and ReportLinkRule.SAME_TITLE_ON_PRINTED_DATE in shipped_rules
    ):
        return _RuleMatch(same_title[0], ReportLinkRule.SAME_TITLE_ON_PRINTED_DATE)
    if (
        not is_title_varied
        and len(same_title) > 1
        and ReportLinkRule.LAST_PART_ON_PRINTED_DATE in shipped_rules
    ):
        return _get_part_match(same_title, ReportLinkRule.LAST_PART_ON_PRINTED_DATE)
    if is_title_varied and ReportLinkRule.TITLE_KEY_ON_PRINTED_DATE in shipped_rules:
        return _get_part_match(key_titled, ReportLinkRule.TITLE_KEY_ON_PRINTED_DATE)
    corrected_title = report_title_to_corrected_title.get(
        (source.report_id, source.title)
    )
    if (
        corrected_title is not None
        and ReportLinkRule.HAND_KEPT_TITLE_ON_PRINTED_DATE in shipped_rules
    ):
        corrected_titled = [
            report_row
            for report_row in day_report_rows
            if _get_collapsed_title(report_row.title)
            == _get_collapsed_title(corrected_title)
        ]
        if len(corrected_titled) == 1:
            return _RuleMatch(
                corrected_titled[0], ReportLinkRule.HAND_KEPT_TITLE_ON_PRINTED_DATE
            )
    if (
        not key_titled
        and get_title_key(source.title) == _BUDGET_DEBATE_TITLE_KEY
        and ReportLinkRule.ANNUAL_BUDGET_STATEMENT_ON_PRINTED_DATE in shipped_rules
    ):
        budget_statements = [
            report_row
            for report_row in day_report_rows
            if get_title_key(report_row.title) == _BUDGET_STATEMENT_TITLE_KEY
        ]
        if len(budget_statements) == 1:
            return _RuleMatch(
                budget_statements[0],
                ReportLinkRule.ANNUAL_BUDGET_STATEMENT_ON_PRINTED_DATE,
            )
    if len(key_titled) > 1:
        return ReportLinkUnplacedReason.SEVERAL_REPORTS_WITH_TITLE
    return ReportLinkUnplacedReason.NO_REPORT_WITH_TITLE


def _is_holding_columns(
    report_row: ReportLinkReportRow, column_citation: ColumnCitation
) -> bool:
    if report_row.column_start is None:
        return False
    if report_row.column_end is None:
        return False
    return (
        report_row.column_start <= column_citation.column_start
        and column_citation.column_end <= report_row.column_end
    )


def _is_shared_column_beside_unnumbered_report(
    target: ReportLinkReportRow,
    column_citation: ColumnCitation,
    day_report_rows: list[ReportLinkReportRow],
) -> bool:
    # NOTE: only a report's first and last columns can hold another report's text too
    if (
        target.column_start != column_citation.column_start
        and target.column_end != column_citation.column_end
    ):
        return False
    return any(report_row.column_start is None for report_row in day_report_rows)


def _get_column_match(
    column_citation: ColumnCitation,
    rule: ReportLinkRule,
    source: ReportLinkReportRow,
    sitting_day_to_report_rows: dict[date, list[ReportLinkReportRow]],
) -> Union[_RuleMatch, ReportLinkUnplacedReason]:
    if column_citation.is_other_body_named:
        return ReportLinkUnplacedReason.OTHER_BODY_NAMED
    if column_citation.printed_date is None:
        return ReportLinkUnplacedReason.NO_SINGLE_PRINTED_DATE
    if column_citation.printed_date > source.sitting_date.date():
        return ReportLinkUnplacedReason.PRINTED_DATE_AFTER_SOURCE
    day_report_rows = sitting_day_to_report_rows.get(column_citation.printed_date)
    if day_report_rows is None:
        return ReportLinkUnplacedReason.NO_SITTING_ON_PRINTED_DATE
    holding_report_rows = [
        report_row
        for report_row in day_report_rows
        if _is_holding_columns(report_row, column_citation)
    ]
    if not holding_report_rows:
        return ReportLinkUnplacedReason.NO_REPORT_AT_COLUMN
    if len(holding_report_rows) > 1:
        return ReportLinkUnplacedReason.SEVERAL_REPORTS_AT_COLUMN
    target = holding_report_rows[0]
    if target.id == source.id:
        return ReportLinkUnplacedReason.CITES_ITSELF
    if _is_shared_column_beside_unnumbered_report(
        target, column_citation, day_report_rows
    ):
        return ReportLinkUnplacedReason.SHARED_COLUMN_BESIDE_UNNUMBERED_REPORT
    return _RuleMatch(target, rule)


def _get_column_rule(column_citation: ColumnCitation) -> ReportLinkRule:
    if column_citation.is_date_in_citation:
        return ReportLinkRule.PRINTED_COLUMN_ON_PRINTED_DATE
    return ReportLinkRule.PRINTED_COLUMN_ON_PARAGRAPH_DATE


def _get_dated_citation_first_key(column_citation: ColumnCitation) -> bool:
    return not column_citation.is_date_in_citation


def _get_citation_link_type(
    source: ReportLinkReportRow, target: ReportLinkReportRow
) -> Optional[ReportLinkType]:
    is_source_correction = _is_correction_report(source.report_type)
    if is_source_correction and source.sitting_date >= target.sitting_date:
        return ReportLinkType.CORRECTION
    if (
        not is_source_correction
        and _is_correction_report(target.report_type)
        and target.sitting_date >= source.sitting_date
    ):
        return ReportLinkType.CORRECTION
    if _is_answer_report(source.report_type):
        return ReportLinkType.REPLY
    return None


def _is_personal_explanation_correction(
    source: ReportLinkReportRow, target: ReportLinkReportRow
) -> bool:
    if (
        source.report_type == ReportType.PERSONAL_EXPLANATION
        and source.sitting_date >= target.sitting_date
    ):
        return True
    return (
        target.report_type == ReportType.PERSONAL_EXPLANATION
        and target.sitting_date >= source.sitting_date
    )


def _get_citation_link(
    source: ReportLinkReportRow,
    citation_match: _RuleMatch,
    shipped_rules: Sequence[ReportLinkRule],
) -> Optional[_CitationLink]:
    link_type = _get_citation_link_type(source, citation_match.target)
    if link_type == ReportLinkType.CORRECTION:
        return _CitationLink(link_type, citation_match.rule)
    if (
        citation_match.rule == ReportLinkRule.PRINTED_TITLE_ON_PRINTED_DATE
        and ReportLinkRule.PERSONAL_EXPLANATION_TITLE_ON_PRINTED_DATE in shipped_rules
        and _is_personal_explanation_correction(source, citation_match.target)
    ):
        return _CitationLink(
            ReportLinkType.CORRECTION,
            ReportLinkRule.PERSONAL_EXPLANATION_TITLE_ON_PRINTED_DATE,
        )
    if link_type is None:
        return None
    return _CitationLink(link_type, citation_match.rule)


def _get_validated_report_title_to_corrected_title(
    title_corrections: list[ReportLinkTitleCorrection],
    printed_citations: list[PrintedCitation],
    resumption_headings: list[ResumptionHeading],
    id_to_report_row: dict[int, ReportLinkReportRow],
) -> dict[tuple[str, str], str]:
    printed_titles = {
        (
            id_to_report_row[printed_citation.report_id].report_id,
            printed_citation.printed_title,
        )
        for printed_citation in printed_citations
        if printed_citation.printed_title is not None
    }
    printed_titles |= {
        (
            id_to_report_row[resumption_heading.report_id].report_id,
            id_to_report_row[resumption_heading.report_id].title,
        )
        for resumption_heading in resumption_headings
    }
    for title_correction in title_corrections:
        if (
            title_correction.report_id,
            title_correction.printed_title,
        ) not in printed_titles:
            raise HansardHandKeptEntryError(
                f"report_link_title_corrections.json: report {title_correction.report_id} "
                f"does not print {title_correction.printed_title!r}"
            )
    return {
        (title_correction.report_id, title_correction.printed_title): (
            title_correction.corrected_title
        )
        for title_correction in title_corrections
    }


def _build_unplaced_citation(
    source: ReportLinkReportRow,
    printed_citation: PrintedCitation,
    reason: ReportLinkUnplacedReason,
) -> UnplacedCitation:
    return UnplacedCitation(
        source.report_id,
        printed_citation.ordinal,
        printed_citation.printed_citation,
        printed_citation.printed_title,
        printed_citation.printed_date,
        reason,
        printed_citation.paragraph,
    )


def get_misprinted_resumption_headings(
    resumption_heading_misprints: list[ResumptionHeadingMisprint],
    report_id_to_row: dict[str, ReportLinkReportRow],
    citation_rows: list[SpeechCitationRow],
    resumption_headings: list[ResumptionHeading],
) -> list[ResumptionHeading]:
    read_report_ids = {
        resumption_heading.report_id
        for resumption_heading in resumption_headings
        if resumption_heading.printed_date is not None
    }
    misprinted_headings: list[ResumptionHeading] = []
    for misprint in resumption_heading_misprints:
        label = f"resumption_heading_misprints.json: report {misprint.report_id}"
        source = report_id_to_row.get(misprint.report_id)
        if source is None:
            raise HansardHandKeptEntryError(f"{label} is not stored")
        if source.id in read_report_ids:
            raise HansardHandKeptEntryError(
                f"{label} has a heading that reads without the entry"
            )
        citation_row = next(
            (
                citation_row
                for citation_row in citation_rows
                if citation_row.report_id == source.id
                and misprint.printed_heading in citation_row.transcript
            ),
            None,
        )
        if citation_row is None:
            raise HansardHandKeptEntryError(
                f"{label} does not print {misprint.printed_heading!r}"
            )
        misprinted_headings.append(
            ResumptionHeading(
                report_id=source.id,
                ordinal=citation_row.ordinal,
                printed_citation=misprint.printed_heading,
                printed_date=misprint.corrected_date,
                paragraph=citation_row.transcript,
            )
        )
    return misprinted_headings


def get_hand_kept_pair_links(
    hand_kept_report_pairs: list[HandKeptReportPair],
    report_id_to_row: dict[str, ReportLinkReportRow],
    id_to_citation_rows: dict[int, list[SpeechCitationRow]],
) -> list[PlannedReportLink]:
    planned_links: list[PlannedReportLink] = []
    seen_pairs: set[tuple[str, str]] = set()
    for entry_number, hand_kept_pair in enumerate(hand_kept_report_pairs, start=1):
        label = f"hand_kept_report_pairs.json: entry {entry_number}"
        source = report_id_to_row.get(hand_kept_pair.source_report_id)
        target = report_id_to_row.get(hand_kept_pair.target_report_id)
        if source is None or target is None:
            raise HansardHandKeptEntryError(
                f"{label} names a report that is not stored: "
                f"{hand_kept_pair.source_report_id if source is None else hand_kept_pair.target_report_id}"
            )
        if source.report_id == target.report_id:
            raise HansardHandKeptEntryError(
                f"{label} links report {source.report_id} to itself"
            )
        if not _is_answer_report(source.report_type):
            raise HansardHandKeptEntryError(
                f"{label} has a source that is a {source.report_type} report, not an answer"
            )
        if (source.report_id, target.report_id) in seen_pairs:
            raise HansardHandKeptEntryError(f"{label} repeats an earlier pair")
        seen_pairs.add((source.report_id, target.report_id))
        citation_row = next(
            (
                citation_row
                for citation_row in id_to_citation_rows.get(source.id, [])
                if hand_kept_pair.printed_citation in citation_row.transcript
            ),
            None,
        )
        if citation_row is None:
            raise HansardHandKeptEntryError(
                f"{label} has words that report {source.report_id} does not print: {hand_kept_pair.printed_citation!r}"
            )
        planned_links.append(
            PlannedReportLink(
                ReportLinkType.REPLY,
                ReportLinkRule.HAND_KEPT_PAIR,
                hand_kept_pair.printed_citation,
                source.report_id,
                target.report_id,
                citation_row.ordinal,
                citation_row.transcript,
            )
        )
    return planned_links


def build_report_link_plan(
    printed_citations: list[PrintedCitation],
    resumption_headings: list[ResumptionHeading],
    column_citations: list[ColumnCitation],
    report_rows: list[ReportLinkReportRow],
    title_corrections: list[ReportLinkTitleCorrection],
    hand_kept_pair_links: list[PlannedReportLink],
    shipped_rules: Sequence[ReportLinkRule],
) -> ReportLinkPlan:
    id_to_report_row = {report_row.id: report_row for report_row in report_rows}
    sitting_day_to_report_rows: dict[date, list[ReportLinkReportRow]] = {}
    for report_row in report_rows:
        sitting_day_to_report_rows.setdefault(
            report_row.sitting_date.date(), []
        ).append(report_row)
    report_title_to_corrected_title = _get_validated_report_title_to_corrected_title(
        title_corrections, printed_citations, resumption_headings, id_to_report_row
    )
    key_to_planned_link: dict[tuple[str, str, ReportLinkType], PlannedReportLink] = {}
    unplaced_citations: list[UnplacedCitation] = []
    for printed_citation in printed_citations:
        source = id_to_report_row[printed_citation.report_id]
        citation_match = _get_citation_match(
            printed_citation,
            source,
            sitting_day_to_report_rows,
            report_title_to_corrected_title,
            shipped_rules,
        )
        if isinstance(citation_match, ReportLinkUnplacedReason):
            unplaced_citations.append(
                _build_unplaced_citation(source, printed_citation, citation_match)
            )
            continue
        citation_link = _get_citation_link(source, citation_match, shipped_rules)
        if citation_link is None:
            unplaced_citations.append(
                _build_unplaced_citation(
                    source,
                    printed_citation,
                    ReportLinkUnplacedReason.SOURCE_NOT_AN_ANSWER,
                )
            )
            continue
        key_to_planned_link.setdefault(
            (
                source.report_id,
                citation_match.target.report_id,
                citation_link.link_type,
            ),
            PlannedReportLink(
                citation_link.link_type,
                citation_link.rule,
                printed_citation.printed_citation,
                source.report_id,
                citation_match.target.report_id,
                printed_citation.ordinal,
                printed_citation.paragraph,
            ),
        )
    for resumption_heading in resumption_headings:
        source = id_to_report_row[resumption_heading.report_id]
        heading_match = _get_continuation_match(
            resumption_heading,
            source,
            sitting_day_to_report_rows,
            report_title_to_corrected_title,
            shipped_rules,
        )
        if isinstance(heading_match, ReportLinkUnplacedReason):
            unplaced_citations.append(
                UnplacedCitation(
                    source.report_id,
                    resumption_heading.ordinal,
                    resumption_heading.printed_citation,
                    source.title,
                    resumption_heading.printed_date,
                    heading_match,
                    resumption_heading.paragraph,
                )
            )
            continue
        key_to_planned_link.setdefault(
            (
                source.report_id,
                heading_match.target.report_id,
                ReportLinkType.CONTINUATION,
            ),
            PlannedReportLink(
                ReportLinkType.CONTINUATION,
                heading_match.rule,
                resumption_heading.printed_citation,
                source.report_id,
                heading_match.target.report_id,
                resumption_heading.ordinal,
                resumption_heading.paragraph,
            ),
        )
    linked_report_id_pairs = {
        (planned_link.source_report_id, planned_link.target_report_id)
        for planned_link in key_to_planned_link.values()
    }
    # NOTE: a pair two column rules find keeps the one whose citation prints the date
    for column_citation in sorted(column_citations, key=_get_dated_citation_first_key):
        column_rule = _get_column_rule(column_citation)
        if column_rule not in shipped_rules:
            continue
        source = id_to_report_row[column_citation.report_id]
        column_match = _get_column_match(
            column_citation, column_rule, source, sitting_day_to_report_rows
        )
        if isinstance(column_match, ReportLinkUnplacedReason):
            unplaced_citations.append(
                UnplacedCitation(
                    source.report_id,
                    column_citation.ordinal,
                    column_citation.printed_citation,
                    None,
                    column_citation.printed_date,
                    column_match,
                    column_citation.paragraph,
                )
            )
            continue
        target_report_id = column_match.target.report_id
        if (source.report_id, target_report_id) in linked_report_id_pairs:
            continue
        linked_report_id_pairs.add((source.report_id, target_report_id))
        key_to_planned_link[
            (source.report_id, target_report_id, ReportLinkType.REPLY)
        ] = PlannedReportLink(
            ReportLinkType.REPLY,
            column_match.rule,
            column_citation.printed_citation,
            source.report_id,
            target_report_id,
            column_citation.ordinal,
            column_citation.paragraph,
        )
    # NOTE: a hand-kept pair goes last, so a pair a rule finds keeps the rule's row and its full citation
    if ReportLinkRule.HAND_KEPT_PAIR in shipped_rules:
        for hand_kept_pair_link in hand_kept_pair_links:
            if (
                hand_kept_pair_link.source_report_id,
                hand_kept_pair_link.target_report_id,
            ) in linked_report_id_pairs:
                continue
            linked_report_id_pairs.add(
                (
                    hand_kept_pair_link.source_report_id,
                    hand_kept_pair_link.target_report_id,
                )
            )
            key_to_planned_link[
                (
                    hand_kept_pair_link.source_report_id,
                    hand_kept_pair_link.target_report_id,
                    hand_kept_pair_link.link_type,
                )
            ] = hand_kept_pair_link
    return ReportLinkPlan(
        sorted(
            key_to_planned_link.values(),
            key=lambda planned_link: (
                planned_link.source_report_id,
                planned_link.target_report_id,
                planned_link.link_type,
            ),
        ),
        unplaced_citations,
    )
