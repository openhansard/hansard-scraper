from datetime import date, timedelta
from typing import Optional

from enums import RepeatKind, RepeatRule, ReportType
from schemas.hand_kept_question_repeat import HandKeptQuestionRepeat
from services.report_asker_repeat import (
    WINDOW_DAYS,
    RepeatMark,
    RepeatQuestion,
    RepeatReport,
    get_repeat_marks,
    get_unmatched_hand_kept_repeats,
)

_PERSON_ID = 69
_OTHER_PERSON_ID = 70
_TEXT = "minister for health whether wait for polyclinic appointment has changed"
_OTHER_TEXT = "minister for finance what is revenue from stamp duty this year"
_SITTING_DATE = date(1962, 3, 19)
_TITLE = "POLYCLINIC WAITING TIMES"
_OTHER_TITLE = "STAMP DUTY REVENUE"


def _build_report(
    report_id: int,
    sitting_date: date = _SITTING_DATE,
    title: str = _TITLE,
    report_type: ReportType = ReportType.ORAL_ANSWER,
    cited_date: Optional[date] = None,
    is_cross_reference: bool = False,
) -> RepeatReport:
    return RepeatReport(
        report_id,
        f"sprs-{report_id}",
        report_type,
        sitting_date,
        title,
        cited_date,
        is_cross_reference,
    )


def _build_question(
    report_asker_id: int,
    report_id: int,
    person_id: int = _PERSON_ID,
    position: int = 1,
    cleaned_text: str = _TEXT,
    is_matchable: bool = True,
    is_asked_line: bool = False,
    is_answered: bool = False,
) -> RepeatQuestion:
    return RepeatQuestion(
        report_asker_id,
        person_id,
        report_id,
        position,
        cleaned_text,
        is_matchable,
        is_asked_line,
        is_answered,
    )


def _get_marks(
    reports: list[RepeatReport],
    questions: list[RepeatQuestion],
    hand_kept_repeats: Optional[list[HandKeptQuestionRepeat]] = None,
) -> list[RepeatMark]:
    return get_repeat_marks(reports, questions, hand_kept_repeats or [])


def _build_hand_kept_repeat(
    first_report_id: str, second_report_id: str
) -> HandKeptQuestionRepeat:
    return HandKeptQuestionRepeat(
        person_id=_PERSON_ID,
        first_report_id=first_report_id,
        first_question_position=1,
        second_report_id=second_report_id,
        second_question_position=1,
        reason="the second print has a different wording",
        source="Official Report, 19 March 1962",
    )


def test_the_same_text_in_two_reports_marks_the_earlier_credit_and_keeps_the_answered_one() -> (
    None
):
    reports = [
        _build_report(1),
        _build_report(2, _SITTING_DATE + timedelta(days=7)),
    ]
    questions = [
        _build_question(10, 1, is_asked_line=True),
        _build_question(20, 2, is_answered=True),
    ]

    assert _get_marks(reports, questions) == [
        RepeatMark(10, 2, RepeatRule.SAME_TEXT, RepeatKind.DEFERRED)
    ]


def test_two_reports_exactly_the_window_apart_are_joined() -> None:
    reports = [
        _build_report(1),
        _build_report(2, _SITTING_DATE + timedelta(days=WINDOW_DAYS)),
    ]
    questions = [_build_question(10, 1), _build_question(20, 2, is_answered=True)]

    assert len(_get_marks(reports, questions)) == 1


def test_two_reports_one_day_past_the_window_are_not_joined() -> None:
    reports = [
        _build_report(1),
        _build_report(2, _SITTING_DATE + timedelta(days=WINDOW_DAYS + 1)),
    ]
    questions = [_build_question(10, 1), _build_question(20, 2, is_answered=True)]

    assert _get_marks(reports, questions) == []


def test_the_same_text_by_two_members_is_not_a_repeat() -> None:
    reports = [_build_report(1), _build_report(2)]
    questions = [
        _build_question(10, 1),
        _build_question(20, 2, person_id=_OTHER_PERSON_ID),
    ]

    assert _get_marks(reports, questions) == []


def test_a_text_that_is_not_matchable_is_not_a_repeat() -> None:
    reports = [_build_report(1), _build_report(2)]
    questions = [
        _build_question(10, 1, is_matchable=False),
        _build_question(20, 2, is_matchable=False),
    ]

    assert _get_marks(reports, questions) == []


def test_two_questions_in_one_report_are_not_a_repeat() -> None:
    reports = [_build_report(1)]
    questions = [_build_question(10, 1), _build_question(10, 1, position=2)]

    assert _get_marks(reports, questions) == []


def test_two_answered_questions_under_different_titles_are_not_joined() -> None:
    reports = [_build_report(1), _build_report(2, title=_OTHER_TITLE)]
    questions = [
        _build_question(10, 1, is_answered=True),
        _build_question(20, 2, is_answered=True),
    ]

    assert _get_marks(reports, questions) == []


def test_two_answered_questions_under_the_same_title_apart_from_an_addendum_are_joined() -> (
    None
):
    reports = [_build_report(1), _build_report(2, title="ADDENDUM " + _TITLE)]
    questions = [
        _build_question(10, 1, is_answered=True),
        _build_question(20, 2, is_answered=True),
    ]

    assert len(_get_marks(reports, questions)) == 1


def test_a_cross_reference_report_lifts_the_guard() -> None:
    reports = [
        _build_report(1),
        _build_report(2, title=_OTHER_TITLE, is_cross_reference=True),
    ]
    questions = [
        _build_question(10, 1, is_answered=True),
        _build_question(20, 2, is_answered=True),
    ]

    assert len(_get_marks(reports, questions)) == 1


def test_the_guard_does_not_apply_when_one_question_is_unanswered() -> None:
    reports = [_build_report(1), _build_report(2, title=_OTHER_TITLE)]
    questions = [_build_question(10, 1), _build_question(20, 2, is_answered=True)]

    assert len(_get_marks(reports, questions)) == 1


def test_a_report_that_is_not_an_addendum_beats_an_addendum_with_an_answer() -> None:
    reports = [
        _build_report(1, title="ADDENDUM " + _TITLE),
        _build_report(2),
    ]
    questions = [
        _build_question(10, 1, is_answered=True),
        _build_question(20, 2),
    ]

    assert _get_marks(reports, questions) == [
        RepeatMark(10, 2, RepeatRule.SAME_TEXT, RepeatKind.FURTHER_INFORMATION)
    ]


def test_the_asked_line_breaks_a_tie_between_two_answered_reports() -> None:
    reports = [_build_report(1), _build_report(2)]
    questions = [
        _build_question(10, 1, is_answered=True),
        _build_question(20, 2, is_asked_line=True, is_answered=True),
    ]

    assert _get_marks(reports, questions) == [
        RepeatMark(10, 2, RepeatRule.SAME_TEXT, RepeatKind.CONTINUED)
    ]


def test_the_latest_sitting_then_the_highest_report_id_breaks_a_tie() -> None:
    reports = [
        _build_report(5, _SITTING_DATE),
        _build_report(3, _SITTING_DATE + timedelta(days=1)),
        _build_report(4, _SITTING_DATE + timedelta(days=1)),
    ]
    questions = [
        _build_question(10, 5, is_answered=True),
        _build_question(20, 3, is_answered=True),
        _build_question(30, 4, is_answered=True),
    ]

    marks = _get_marks(reports, questions)

    assert sorted((mark.report_asker_id, mark.kept_report_id) for mark in marks) == [
        (10, 4),
        (20, 4),
    ]


def test_the_latest_report_keeps_the_count_when_none_holds_an_answer() -> None:
    reports = [_build_report(1), _build_report(2, _SITTING_DATE + timedelta(days=3))]
    questions = [_build_question(10, 1), _build_question(20, 2)]

    assert _get_marks(reports, questions) == [
        RepeatMark(10, 2, RepeatRule.SAME_TEXT, RepeatKind.TAKEN_IN_STATEMENT)
    ]


def test_an_oral_and_a_written_copy_on_one_day_is_a_written_copy() -> None:
    reports = [
        _build_report(1, report_type=ReportType.WRITTEN_ANSWER),
        _build_report(2),
    ]
    questions = [
        _build_question(10, 1, is_answered=True),
        _build_question(20, 2, is_asked_line=True, is_answered=True),
    ]

    assert _get_marks(reports, questions)[0].kind == RepeatKind.WRITTEN_COPY


def test_a_credit_is_marked_only_when_every_question_in_it_is_a_repeat() -> None:
    reports = [_build_report(1), _build_report(2)]
    questions = [
        _build_question(10, 1),
        _build_question(10, 1, position=2, cleaned_text=_OTHER_TEXT),
        _build_question(20, 2, is_answered=True),
    ]

    assert _get_marks(reports, questions) == []


def test_a_credit_whose_questions_are_kept_in_two_reports_gets_a_mark_for_each() -> (
    None
):
    reports = [_build_report(1), _build_report(2), _build_report(3)]
    questions = [
        _build_question(10, 1),
        _build_question(10, 1, position=2, cleaned_text=_OTHER_TEXT),
        _build_question(20, 2, is_answered=True),
        _build_question(30, 3, cleaned_text=_OTHER_TEXT, is_answered=True),
    ]

    marks = _get_marks(reports, questions)

    assert sorted((mark.report_asker_id, mark.kept_report_id) for mark in marks) == [
        (10, 2),
        (10, 3),
    ]


def test_a_citation_joins_two_credits_whose_texts_differ() -> None:
    reports = [
        _build_report(1),
        _build_report(2, _SITTING_DATE + timedelta(days=90), cited_date=_SITTING_DATE),
    ]
    questions = [
        _build_question(10, 1, is_answered=True),
        _build_question(20, 2, cleaned_text=_OTHER_TEXT),
    ]

    assert _get_marks(reports, questions) == [
        RepeatMark(20, 1, RepeatRule.CITATION, RepeatKind.DEFERRED)
    ]


def test_a_citation_between_two_answered_questions_under_different_titles_is_blocked() -> (
    None
):
    reports = [
        _build_report(1, title=_OTHER_TITLE),
        _build_report(
            2,
            _SITTING_DATE + timedelta(days=90),
            cited_date=_SITTING_DATE,
        ),
    ]
    questions = [
        _build_question(10, 1, cleaned_text=_OTHER_TEXT, is_answered=True),
        _build_question(20, 2, is_answered=True),
    ]

    assert _get_marks(reports, questions) == []


def test_a_citation_picks_the_cited_report_with_the_same_title() -> None:
    reports = [
        _build_report(1, title=_OTHER_TITLE),
        _build_report(2),
        _build_report(3, _SITTING_DATE + timedelta(days=90), cited_date=_SITTING_DATE),
    ]
    questions = [
        _build_question(10, 1, cleaned_text=_OTHER_TEXT),
        _build_question(20, 2, is_answered=True),
        _build_question(30, 3, cleaned_text=_OTHER_TEXT + " again"),
    ]

    marks = _get_marks(reports, questions)

    assert [(mark.report_asker_id, mark.kept_report_id) for mark in marks] == [(30, 2)]


def test_a_citation_with_two_reports_on_the_cited_date_and_no_title_match_is_dropped() -> (
    None
):
    reports = [
        _build_report(1, title=_OTHER_TITLE),
        _build_report(2, title="HOUSING"),
        _build_report(3, _SITTING_DATE + timedelta(days=90), cited_date=_SITTING_DATE),
    ]
    questions = [
        _build_question(10, 1, cleaned_text=_OTHER_TEXT),
        _build_question(20, 2, cleaned_text="housing"),
        _build_question(30, 3),
    ]

    assert _get_marks(reports, questions) == []


def test_a_citation_is_dropped_when_a_credit_holds_two_questions() -> None:
    reports = [
        _build_report(1),
        _build_report(2, _SITTING_DATE + timedelta(days=90), cited_date=_SITTING_DATE),
    ]
    questions = [
        _build_question(10, 1, is_answered=True),
        _build_question(10, 1, position=2, cleaned_text=_OTHER_TEXT),
        _build_question(20, 2, cleaned_text="different words"),
    ]

    assert _get_marks(reports, questions) == []


def test_a_hand_kept_pair_joins_two_questions_outside_the_window_and_the_guard() -> (
    None
):
    reports = [
        _build_report(1),
        _build_report(2, _SITTING_DATE + timedelta(days=200), title=_OTHER_TITLE),
    ]
    questions = [
        _build_question(10, 1, cleaned_text=_TEXT, is_answered=True),
        _build_question(20, 2, cleaned_text=_OTHER_TEXT, is_answered=True),
    ]
    hand_kept_repeats = [_build_hand_kept_repeat("sprs-1", "sprs-2")]

    marks = _get_marks(reports, questions, hand_kept_repeats)

    assert [(mark.report_asker_id, mark.rule) for mark in marks] == [
        (10, RepeatRule.HAND_KEPT)
    ]


def test_a_credit_joined_by_two_rules_takes_the_most_hand_made_rule() -> None:
    reports = [
        _build_report(1),
        _build_report(2, _SITTING_DATE + timedelta(days=3)),
    ]
    questions = [_build_question(10, 1), _build_question(20, 2, is_answered=True)]
    hand_kept_repeats = [_build_hand_kept_repeat("sprs-1", "sprs-2")]

    marks = _get_marks(reports, questions, hand_kept_repeats)

    assert [mark.rule for mark in marks] == [RepeatRule.HAND_KEPT]


def test_a_hand_kept_pair_that_names_a_missing_report_is_reported_unmatched() -> None:
    reports = [_build_report(1), _build_report(2)]
    questions = [_build_question(10, 1), _build_question(20, 2)]
    matched = _build_hand_kept_repeat("sprs-1", "sprs-2")
    unmatched = _build_hand_kept_repeat("sprs-1", "sprs-404")

    assert get_unmatched_hand_kept_repeats(
        reports, questions, [matched, unmatched]
    ) == [unmatched]
