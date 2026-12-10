import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from itertools import combinations
from typing import Optional

from enums import RepeatKind, RepeatRule, ReportType
from schemas.hand_kept_question_repeat import HandKeptQuestionRepeat

WINDOW_DAYS = 30
_ADDENDUM_TITLE_PREFIX = "addendum"
_NOT_LETTER_PATTERN = r"[^a-z]"
_RULES_BY_PRIORITY = (RepeatRule.SAME_TEXT, RepeatRule.CITATION, RepeatRule.HAND_KEPT)
_WRITTEN_REPORT_TYPES = frozenset(
    {ReportType.WRITTEN_ANSWER, ReportType.WRITTEN_ANSWER_NOT_AVAILABLE}
)


@dataclass(frozen=True)
class RepeatReport:
    id: int
    sprs_report_id: str
    report_type: ReportType
    sitting_date: date
    title: str
    cited_date: Optional[date]
    is_cross_reference: bool


@dataclass(frozen=True)
class RepeatQuestion:
    report_asker_id: int
    person_id: int
    report_id: int
    position: int
    cleaned_text: str
    is_matchable: bool
    is_asked_line: bool
    is_answered: bool


@dataclass(frozen=True)
class RepeatMark:
    report_asker_id: int
    kept_report_id: int
    rule: RepeatRule
    kind: RepeatKind


@dataclass(frozen=True)
class _Edge:
    first: RepeatQuestion
    second: RepeatQuestion
    rule: RepeatRule


@dataclass(frozen=True)
class _HandKeptPair:
    hand_kept_repeat: HandKeptQuestionRepeat
    first_question: Optional[RepeatQuestion]
    second_question: Optional[RepeatQuestion]


def _get_title_key(title: str) -> str:
    unaddended_title = title.lower().removeprefix(_ADDENDUM_TITLE_PREFIX)
    return re.sub(_NOT_LETTER_PATTERN, "", unaddended_title)


def _is_addendum(report: RepeatReport) -> bool:
    return report.title.lower().startswith(_ADDENDUM_TITLE_PREFIX)


def _is_blocked_by_guard(
    first_question: RepeatQuestion,
    first_report: RepeatReport,
    second_question: RepeatQuestion,
    second_report: RepeatReport,
) -> bool:
    if not (first_question.is_answered and second_question.is_answered):
        return False
    if first_report.is_cross_reference or second_report.is_cross_reference:
        return False
    return _get_title_key(first_report.title) != _get_title_key(second_report.title)


def _get_text_edges(
    questions: list[RepeatQuestion], report_id_to_report: dict[int, RepeatReport]
) -> list[_Edge]:
    person_and_text_to_questions: defaultdict[tuple[int, str], list[RepeatQuestion]] = (
        defaultdict(list)
    )
    for question in questions:
        if question.is_matchable:
            person_and_text_to_questions[
                (question.person_id, question.cleaned_text)
            ].append(question)
    edges: list[_Edge] = []
    for same_text_questions in person_and_text_to_questions.values():
        for first_question, second_question in combinations(same_text_questions, 2):
            first_report = report_id_to_report[first_question.report_id]
            second_report = report_id_to_report[second_question.report_id]
            if first_report.id == second_report.id:
                continue
            if (
                abs((first_report.sitting_date - second_report.sitting_date).days)
                > WINDOW_DAYS
            ):
                continue
            if _is_blocked_by_guard(
                first_question, first_report, second_question, second_report
            ):
                continue
            edges.append(_Edge(first_question, second_question, RepeatRule.SAME_TEXT))
    return edges


def _get_cited_report_id(
    citing_report: RepeatReport,
    cited_report_ids: list[int],
    report_id_to_report: dict[int, RepeatReport],
) -> Optional[int]:
    same_title_report_ids = [
        cited_report_id
        for cited_report_id in cited_report_ids
        if _get_title_key(report_id_to_report[cited_report_id].title)
        == _get_title_key(citing_report.title)
    ]
    if len(same_title_report_ids) == 1:
        return same_title_report_ids[0]
    if len(cited_report_ids) == 1:
        return cited_report_ids[0]
    return None


def _get_citation_edges(
    questions: list[RepeatQuestion], report_id_to_report: dict[int, RepeatReport]
) -> list[_Edge]:
    person_and_report_to_questions: defaultdict[
        tuple[int, int], list[RepeatQuestion]
    ] = defaultdict(list)
    for question in questions:
        person_and_report_to_questions[(question.person_id, question.report_id)].append(
            question
        )
    person_and_date_to_report_ids: defaultdict[tuple[int, date], list[int]] = (
        defaultdict(list)
    )
    for person_id, report_id in person_and_report_to_questions:
        person_and_date_to_report_ids[
            (person_id, report_id_to_report[report_id].sitting_date)
        ].append(report_id)
    edges: list[_Edge] = []
    for (
        person_id,
        report_id,
    ), citing_questions in person_and_report_to_questions.items():
        citing_report = report_id_to_report[report_id]
        if citing_report.cited_date is None:
            continue
        cited_report_id = _get_cited_report_id(
            citing_report,
            person_and_date_to_report_ids[(person_id, citing_report.cited_date)],
            report_id_to_report,
        )
        if cited_report_id is None:
            continue
        cited_questions = person_and_report_to_questions[(person_id, cited_report_id)]
        if len(citing_questions) != 1 or len(cited_questions) != 1:
            continue
        if _is_blocked_by_guard(
            citing_questions[0],
            citing_report,
            cited_questions[0],
            report_id_to_report[cited_report_id],
        ):
            continue
        edges.append(
            _Edge(citing_questions[0], cited_questions[0], RepeatRule.CITATION)
        )
    return edges


def _get_hand_kept_pairs(
    questions: list[RepeatQuestion],
    report_id_to_report: dict[int, RepeatReport],
    hand_kept_repeats: list[HandKeptQuestionRepeat],
) -> list[_HandKeptPair]:
    key_to_question = {
        (
            question.person_id,
            report_id_to_report[question.report_id].sprs_report_id,
            question.position,
        ): question
        for question in questions
    }
    return [
        _HandKeptPair(
            hand_kept_repeat,
            key_to_question.get(
                (
                    hand_kept_repeat.person_id,
                    hand_kept_repeat.first_report_id,
                    hand_kept_repeat.first_question_position,
                )
            ),
            key_to_question.get(
                (
                    hand_kept_repeat.person_id,
                    hand_kept_repeat.second_report_id,
                    hand_kept_repeat.second_question_position,
                )
            ),
        )
        for hand_kept_repeat in hand_kept_repeats
    ]


def _get_hand_kept_edges(
    questions: list[RepeatQuestion],
    report_id_to_report: dict[int, RepeatReport],
    hand_kept_repeats: list[HandKeptQuestionRepeat],
) -> list[_Edge]:
    return [
        _Edge(
            hand_kept_pair.first_question,
            hand_kept_pair.second_question,
            RepeatRule.HAND_KEPT,
        )
        for hand_kept_pair in _get_hand_kept_pairs(
            questions, report_id_to_report, hand_kept_repeats
        )
        if hand_kept_pair.first_question is not None
        and hand_kept_pair.second_question is not None
    ]


def get_unmatched_hand_kept_repeats(
    reports: list[RepeatReport],
    questions: list[RepeatQuestion],
    hand_kept_repeats: list[HandKeptQuestionRepeat],
) -> list[HandKeptQuestionRepeat]:
    report_id_to_report = {report.id: report for report in reports}
    return [
        hand_kept_pair.hand_kept_repeat
        for hand_kept_pair in _get_hand_kept_pairs(
            questions, report_id_to_report, hand_kept_repeats
        )
        if hand_kept_pair.first_question is None
        or hand_kept_pair.second_question is None
    ]


def _find_root(
    question_to_parent: dict[RepeatQuestion, RepeatQuestion], question: RepeatQuestion
) -> RepeatQuestion:
    while question_to_parent.setdefault(question, question) != question:
        question_to_parent[question] = question_to_parent[question_to_parent[question]]
        question = question_to_parent[question]
    return question


def _get_groups(edges: list[_Edge]) -> list[list[RepeatQuestion]]:
    question_to_parent: dict[RepeatQuestion, RepeatQuestion] = {}
    for edge in edges:
        question_to_parent[_find_root(question_to_parent, edge.first)] = _find_root(
            question_to_parent, edge.second
        )
    root_to_members: defaultdict[RepeatQuestion, list[RepeatQuestion]] = defaultdict(
        list
    )
    for question in list(question_to_parent):
        root_to_members[_find_root(question_to_parent, question)].append(question)
    return list(root_to_members.values())


def _get_keeper(
    group: list[RepeatQuestion], report_id_to_report: dict[int, RepeatReport]
) -> RepeatQuestion:
    is_group_answered = any(question.is_answered for question in group)
    return max(
        group,
        key=lambda question: (
            not _is_addendum(report_id_to_report[question.report_id]),
            question.is_answered,
            question.is_asked_line and is_group_answered,
            report_id_to_report[question.report_id].sitting_date,
            question.report_id,
        ),
    )


def _get_kind(
    dropped_question: RepeatQuestion,
    dropped_report: RepeatReport,
    kept_question: RepeatQuestion,
    kept_report: RepeatReport,
    is_group_answered: bool,
) -> RepeatKind:
    if not is_group_answered:
        return RepeatKind.TAKEN_IN_STATEMENT
    if _is_addendum(dropped_report) or _is_addendum(kept_report):
        return RepeatKind.FURTHER_INFORMATION
    if dropped_report.sitting_date == kept_report.sitting_date and (
        (dropped_report.report_type in _WRITTEN_REPORT_TYPES)
        != (kept_report.report_type in _WRITTEN_REPORT_TYPES)
    ):
        return RepeatKind.WRITTEN_COPY
    if dropped_question.is_answered and kept_question.is_answered:
        return RepeatKind.CONTINUED
    return RepeatKind.DEFERRED


def _get_question_to_rule(edges: list[_Edge]) -> dict[RepeatQuestion, RepeatRule]:
    question_to_rule: dict[RepeatQuestion, RepeatRule] = {}
    for edge in edges:
        for question in (edge.first, edge.second):
            question_to_rule[question] = max(
                edge.rule,
                question_to_rule.get(question, edge.rule),
                key=_RULES_BY_PRIORITY.index,
            )
    return question_to_rule


def get_repeat_marks(
    reports: list[RepeatReport],
    questions: list[RepeatQuestion],
    hand_kept_repeats: list[HandKeptQuestionRepeat],
) -> list[RepeatMark]:
    report_id_to_report = {report.id: report for report in reports}
    edges = [
        *_get_text_edges(questions, report_id_to_report),
        *_get_citation_edges(questions, report_id_to_report),
        *_get_hand_kept_edges(questions, report_id_to_report, hand_kept_repeats),
    ]
    question_to_rule = _get_question_to_rule(edges)
    question_to_keeper: dict[RepeatQuestion, RepeatQuestion] = {}
    question_to_is_group_answered: dict[RepeatQuestion, bool] = {}
    for group in _get_groups(edges):
        keeper = _get_keeper(group, report_id_to_report)
        is_group_answered = any(question.is_answered for question in group)
        for question in group:
            if question.report_id != keeper.report_id:
                question_to_keeper[question] = keeper
                question_to_is_group_answered[question] = is_group_answered
    report_asker_id_to_questions: defaultdict[int, list[RepeatQuestion]] = defaultdict(
        list
    )
    for question in questions:
        report_asker_id_to_questions[question.report_asker_id].append(question)
    marks: list[RepeatMark] = []
    for report_asker_id, credit_questions in sorted(
        report_asker_id_to_questions.items()
    ):
        if any(question not in question_to_keeper for question in credit_questions):
            continue
        kept_report_ids: set[int] = set()
        for question in credit_questions:
            keeper = question_to_keeper[question]
            if keeper.report_id in kept_report_ids:
                continue
            kept_report_ids.add(keeper.report_id)
            marks.append(
                RepeatMark(
                    report_asker_id,
                    keeper.report_id,
                    question_to_rule[question],
                    _get_kind(
                        question,
                        report_id_to_report[question.report_id],
                        keeper,
                        report_id_to_report[keeper.report_id],
                        question_to_is_group_answered[question],
                    ),
                )
            )
    return marks
