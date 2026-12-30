from typing import Optional

import pytest

from crud.speech import SpeechOrdinalKindRow
from enums import AmendmentOutcome, MotionResultKind, PutForwardKind, SpeechKind
from services.amendment import read_bill_amendments, read_motion_amendments
from services.motion_result import (
    get_motion_title_key,
    get_single_motion_result,
    is_debate_adjourned,
    read_motion_results,
)
from services.unmoved_motion import read_unmoved_motion

_REPORT_ID = 7
_MEMBER_ID = 3
_MEMBER_LABEL = "Mr Louis Ng Kok Kwang"
_CHAIR_LABEL = "The Chairman"
_COMMITTEE_LINE = "Bill considered in Committee."
_MOVE_LINE = "Mr Chairman, I beg to move the amendment, as indicated in the Order Paper Supplement."
_CHANGE_LINE = 'In page 3, line 4: to leave out "may" and insert "must".'
_SECOND_CHANGE_LINE = "In page 5: to leave out line 8."
_STAND_PART_AS_AMENDED_LINE = "Clause 3, as amended, ordered to stand part of the Bill."


def _build_rows(
    lines: list[tuple[Optional[str], str]],
) -> list[SpeechOrdinalKindRow]:
    return [
        SpeechOrdinalKindRow(
            _REPORT_ID,
            ordinal,
            SpeechKind.PROCEDURAL if speaker is None else SpeechKind.SPEECH,
            speaker,
            _MEMBER_ID if speaker == _MEMBER_LABEL else None,
            transcript,
        )
        for ordinal, (speaker, transcript) in enumerate(lines, start=1)
    ]


@pytest.mark.parametrize(
    ("decision_line", "outcome"),
    [
        ("Amendment agreed to.", AmendmentOutcome.AGREED),
        ("Amendment negatived.", AmendmentOutcome.NEGATIVED),
        ("Amendment, by leave, withdrawn.", AmendmentOutcome.WITHDRAWN),
    ],
)
def test_a_bill_amendment_takes_the_outcome_printed_after_it(
    decision_line: str, outcome: AmendmentOutcome
) -> None:
    report = read_bill_amendments(
        _build_rows(
            [
                (None, _COMMITTEE_LINE),
                (_MEMBER_LABEL, _MOVE_LINE),
                (None, _CHANGE_LINE),
                (None, decision_line),
            ]
        )
    )

    [reading] = report.readings
    assert not report.is_unread
    assert reading.printed_text == _CHANGE_LINE
    assert reading.speaker_id == _MEMBER_ID
    assert (reading.outcome, reading.outcome_text, reading.outcome_ordinal) == (
        outcome,
        decision_line,
        4,
    )


def test_changes_moved_together_are_numbered_and_share_the_outcome() -> None:
    report = read_bill_amendments(
        _build_rows(
            [
                (None, _COMMITTEE_LINE),
                (_MEMBER_LABEL, _MOVE_LINE),
                (None, _CHANGE_LINE),
                (None, _SECOND_CHANGE_LINE),
                (None, "Amendments agreed to."),
            ]
        )
    )

    assert [
        (reading.change_number, reading.printed_text, reading.outcome)
        for reading in report.readings
    ] == [
        (1, _CHANGE_LINE, AmendmentOutcome.AGREED),
        (2, _SECOND_CHANGE_LINE, AmendmentOutcome.AGREED),
    ]


def test_an_as_amended_line_with_no_decision_implies_agreement() -> None:
    report = read_bill_amendments(
        _build_rows(
            [
                (None, _COMMITTEE_LINE),
                (_MEMBER_LABEL, _MOVE_LINE),
                (None, _CHANGE_LINE),
                (None, _STAND_PART_AS_AMENDED_LINE),
            ]
        )
    )

    [reading] = report.readings
    assert reading.outcome == AmendmentOutcome.NO_DECISION
    assert reading.outcome_text is None
    assert reading.implied_outcome == AmendmentOutcome.AGREED
    assert reading.implied_outcome_text == _STAND_PART_AS_AMENDED_LINE


def test_an_amendment_in_a_ministers_name_keeps_the_office() -> None:
    report = read_bill_amendments(
        _build_rows(
            [
                (None, _COMMITTEE_LINE),
                (
                    _MEMBER_LABEL,
                    "Sir, I beg to move the amendment standing in the name of the Minister for Law, as indicated in the Order Paper Supplement.",
                ),
                (None, _CHANGE_LINE),
                (None, "Amendment agreed to."),
            ]
        )
    )

    assert [reading.on_behalf_of for reading in report.readings] == [
        "the Minister for Law"
    ]


@pytest.mark.parametrize(
    "lines",
    [
        [
            (None, _COMMITTEE_LINE),
            (_MEMBER_LABEL, _MOVE_LINE),
            (None, _CHANGE_LINE),
        ],
        [
            (None, _COMMITTEE_LINE),
            (_CHAIR_LABEL, "Mr Ng, that amendment is out of order."),
        ],
        [
            (None, _COMMITTEE_LINE),
            (None, "Bill reported with amendments; read a Third time and passed."),
        ],
    ],
)
def test_a_bill_report_the_rule_cannot_settle_is_unread(
    lines: list[tuple[Optional[str], str]],
) -> None:
    assert read_bill_amendments(_build_rows(lines)).is_unread


def test_two_members_amendments_moved_together_take_no_outcome_from_each_other() -> (
    None
):
    report = read_bill_amendments(
        _build_rows(
            [
                (None, _COMMITTEE_LINE),
                (_MEMBER_LABEL, "Sir, I beg to move the two amendments in my name."),
                ("Mr K Shanmugam", _MOVE_LINE),
                (None, _CHANGE_LINE),
                (None, "Question put, and amendments negatived."),
                (None, "Question put, and agreed to."),
            ]
        )
    )

    assert report.is_unread
    assert [(reading.printed_name, reading.outcome) for reading in report.readings] == [
        (_MEMBER_LABEL, None),
        ("Mr K Shanmugam", None),
    ]


def test_a_second_reading_with_no_amendment_reads_as_none() -> None:
    report = read_bill_amendments(
        _build_rows(
            [
                (_MEMBER_LABEL, 'Sir, I beg to move, "That the Bill be read."'),
                (None, "Question put, and agreed to."),
                (None, _COMMITTEE_LINE),
                (None, "Bill reported without amendment; read a Third time."),
            ]
        )
    )

    assert report.readings == []
    assert not report.is_unread


def test_an_amendment_to_a_motion_takes_its_own_question() -> None:
    change_line = 'In line 1, to leave out "urges" and insert "asks".'
    report = read_motion_amendments(
        _build_rows(
            [
                (_MEMBER_LABEL, "Sir, I beg to move the following amendment:"),
                (_MEMBER_LABEL, change_line),
                (None, "Question on the amendment put, and negatived."),
                (None, "Amendment negatived."),
                (None, "Original Question put, and agreed to."),
            ]
        )
    )

    [reading] = report.readings
    assert reading.printed_text == change_line
    assert reading.outcome == AmendmentOutcome.NEGATIVED
    assert not report.is_unread


@pytest.mark.parametrize(
    ("closing_line", "result"),
    [
        ("Question put, and agreed to.", MotionResultKind.AGREED),
        (
            "Original Question, as amended, put and agreed to.",
            MotionResultKind.AGREED_AS_AMENDED,
        ),
        ("Question put, and negatived.", MotionResultKind.NEGATIVED),
        ("Motion, by leave, withdrawn.", MotionResultKind.WITHDRAWN),
        ("Resolved,", MotionResultKind.RESOLVED),
    ],
)
def test_a_motion_result_is_read_from_its_closing_line(
    closing_line: str, result: MotionResultKind
) -> None:
    [reading] = read_motion_results(
        _build_rows([(_MEMBER_LABEL, "I beg to move."), (None, closing_line)])
    )

    assert (reading.result, reading.result_text, reading.ordinal) == (
        result,
        closing_line,
        2,
    )


def test_an_agreed_adjournment_is_not_the_motions_result() -> None:
    rows = _build_rows(
        [
            (_MEMBER_LABEL, "I beg to move."),
            (_CHAIR_LABEL, "The Question is that the debate be now adjourned."),
            (None, "Question put, and agreed to."),
            (None, "Debate to be resumed on 5 November."),
        ]
    )

    assert read_motion_results(rows) == []
    assert is_debate_adjourned(rows)


@pytest.mark.parametrize(
    "second_line", ["Question put, and negatived.", "Question put, and agreed to."]
)
def test_two_results_are_left_to_a_person(second_line: str) -> None:
    readings = read_motion_results(
        _build_rows([(None, "Question put, and agreed to."), (None, second_line)])
    )

    assert get_single_motion_result(readings) is None


def test_the_title_key_of_a_resumed_debate_matches_the_first_day() -> None:
    assert get_motion_title_key(
        "Resumption of Debate on the Audit of the Town Council"
    ) == get_motion_title_key("Audit of Town Council")


def test_a_motion_that_stood_in_a_name_and_lapsed_is_an_unmoved_motion() -> None:
    unmoved_motion = read_unmoved_motion(
        _build_rows(
            [
                (
                    None,
                    "The following motion stood in the name of Mr Louis Ng Kok Kwang:",
                ),
                (None, "That this House notes the matter."),
                (_CHAIR_LABEL, "Mr Ng is not here. The motion lapses."),
            ]
        )
    )

    assert unmoved_motion is not None
    assert unmoved_motion.kind == PutForwardKind.MOTION
    assert unmoved_motion.names == [_MEMBER_LABEL]
    assert (unmoved_motion.ordinal, unmoved_motion.result_ordinal) == (1, 3)


def test_a_motion_that_was_moved_is_not_an_unmoved_motion() -> None:
    assert (
        read_unmoved_motion(
            _build_rows(
                [
                    (_MEMBER_LABEL, "I beg to move, That this House notes."),
                    (None, "Question put, and agreed to."),
                ]
            )
        )
        is None
    )
