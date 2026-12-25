from collections import Counter
from datetime import datetime
from typing import Optional

import pytest

from crud.bill_report import BillReadingRow
from crud.report import ReportSubtitleRow
from crud.speech import SpeechOrdinalKindRow
from enums import BudgetLineFlag, BudgetLineKind, BudgetReportKind, BudgetSide
from services.budget import (
    BudgetReportReading,
    PrintedLine,
    build_budget_readings,
    build_printed_lines,
    build_supply_bill_readings,
    classify_title,
    get_body_printed,
    get_named_head_codes,
    has_unread_list,
    is_unread_sum_line,
    join_head_codes_by_body,
    parse_block_lists,
    parse_head_vote,
    parse_total,
    parse_vote_tables,
)

_GOOD_LINE = (
    "The sum of $20,035,377,700 for Head O ordered to stand part of the Main Estimates."
)
_HEAD_O_TITLE = "Committee of Supply – Head O"
_TABLE_LINES = [PrintedLine(1, "03 $5,684,630"), PrintedLine(2, "04 $ 153,000")]
_REMAINING = "The remaining heads of expenditure in respect of which no amendments stand on the Order Paper"
_LIST_QUESTION = 'Question, "That the sums stated for those Heads stand part of the Estimates", put, and agreed to.'
_MAIN_VOTE = "The sum of $100 for Head O ordered to stand part of the Main Estimates."
_PRINTED_YEAR = 1975
_PERIOD_LINE = "The Estimates of Expenditure for the financial year 1st April, 2006 to 31st March, 2007 are before the House."


def _get_speech_rows(transcripts: list[str]) -> list[SpeechOrdinalKindRow]:
    return [
        SpeechOrdinalKindRow(1, ordinal, None, None, None, transcript)
        for ordinal, transcript in enumerate(transcripts, 1)
    ]


def _build_readings(
    reports: list[tuple[str, datetime, str, list[str]]],
    hand_kept_kinds: Optional[dict[str, Optional[BudgetReportKind]]] = None,
) -> list[BudgetReportReading]:
    report_rows = [
        ReportSubtitleRow(report_id, sprs_report_id, sitting_date, title, None)
        for report_id, (sprs_report_id, sitting_date, title, _) in enumerate(reports, 1)
    ]
    return build_budget_readings(
        report_rows,
        {
            report_id: _get_speech_rows(transcripts)
            for report_id, (_, _, _, transcripts) in enumerate(reports, 1)
        },
        hand_kept_kinds or {},
    ).reports


def _get_verdict(line: str) -> str:
    head_vote = parse_head_vote(PrintedLine(1, line))
    if head_vote is None:
        if is_unread_sum_line(PrintedLine(1, line)):
            return "wording not read"
        return "not a sum line"
    if head_vote.flag is not None:
        return head_vote.flag
    if head_vote.is_proposed:
        return "proposed"
    return "accept"


@pytest.mark.parametrize(
    ("line", "verdict"),
    [
        (_GOOD_LINE, "accept"),
        (
            _GOOD_LINE.replace("$20,035,377,700", "$"),
            BudgetLineFlag.NO_FIGURE_PRINTED,
        ),
        (
            _GOOD_LINE.replace("sum of $20,035,377,700", "sum of"),
            BudgetLineFlag.NO_FIGURE_PRINTED,
        ),
        (
            _GOOD_LINE.replace("20,035,377,700", "20,035,37,700"),
            BudgetLineFlag.FIGURE_MISPRINTED,
        ),
        (
            _GOOD_LINE.replace("20,035,377,700", "20,035.377,700"),
            BudgetLineFlag.FIGURE_MISPRINTED,
        ),
        (
            _GOOD_LINE.replace("20,035,377,700", "20,035,377,7OO"),
            BudgetLineFlag.FIGURE_MISPRINTED,
        ),
        (
            _GOOD_LINE.replace("20,035,377,700", "20,035,377,70l"),
            BudgetLineFlag.FIGURE_MISPRINTED,
        ),
        (_GOOD_LINE.replace("$", ""), BudgetLineFlag.NO_DOLLAR_SIGN),
        ('"That the sum of $5,000 for Head O stand part."', "proposed"),
        ("Sir, the sum of $5,000 for Head O is too small.", "not a sum line"),
        (_GOOD_LINE.replace("The sum of", "The slim of"), "accept"),
        (_GOOD_LINE.replace("The sum of", "The sum"), "accept"),
        (_GOOD_LINE.replace("for Head", "for' Head"), "accept"),
        (_GOOD_LINE.replace("Head O", "Hood O"), "accept"),
        (
            _GOOD_LINE.replace("Head O", "Head l00l"),
            BudgetLineFlag.HEAD_NUMBER_MISPRINTED,
        ),
        (_GOOD_LINE.replace("The sum of", "The sum ot"), "wording not read"),
        ("The sum for Head O ordered to stand part.", "wording not read"),
        (
            "That the sum to be allocated for Head O be reduced by $100.",
            "not a sum line",
        ),
        (
            _GOOD_LINE.replace("Head O", "Head I 303"),
            BudgetLineFlag.HEAD_NUMBER_MISPRINTED,
        ),
        (
            "That the sum of $5,000 for Head O ordered to stand part of the Main Estimates.",
            "accept",
        ),
        (
            "That the sum of $5,000 for Head O stand part of the Main Estimates.",
            "proposed",
        ),
        (
            'Question, "That the sum of $5,000 for Head O ordered to stand part of the Development Estimates."',
            "accept",
        ),
        (_GOOD_LINE.replace("$", "$$"), BudgetLineFlag.DOUBLED_DOLLAR_SIGN),
        (_GOOD_LINE.replace("Head O", "Head 0"), BudgetLineFlag.HEAD_NUMBER_MISPRINTED),
        (_GOOD_LINE.replace("Head O", "Head o"), BudgetLineFlag.HEAD_NUMBER_MISPRINTED),
    ],
)
def test_a_vote_line_is_read_refused_or_flagged(line: str, verdict: str) -> None:
    assert _get_verdict(line) == verdict


@pytest.mark.parametrize(
    ("vote_head", "head_code", "flag"),
    [
        ("O", "O", None),
        ("K", "O", BudgetLineFlag.WRONG_HEAD),
    ],
)
def test_a_vote_for_another_head_than_the_title_is_flagged(
    vote_head: str, head_code: str, flag: Optional[BudgetLineFlag]
) -> None:
    [reading] = _build_readings(
        [
            (
                "budget-1#",
                datetime(2026, 3, 2),
                _HEAD_O_TITLE,
                [_GOOD_LINE.replace("Head O", f"Head {vote_head}")],
            )
        ]
    )

    [line] = reading.lines
    assert (line.head_printed, line.head_code, line.flag) == (
        vote_head,
        head_code,
        flag,
    )


def test_a_head_number_printed_with_l_for_one_takes_the_debates_own() -> None:
    reading = _build_one_reading(
        [
            "Head 1001 -",
            "The sum of $100 for Head l00l ordered to stand part of the Estimates",
        ]
    )

    assert [
        (line.head_printed, line.head_code, line.flag) for line in reading.lines
    ] == [("l00l", "1001", BudgetLineFlag.HEAD_NUMBER_MISPRINTED)]


@pytest.mark.parametrize(
    ("heading", "line"),
    [
        (
            "Head 61 -",
            "The sum of $1,014,610 ordered to stand part of the Development Estimates.",
        ),
        (
            "Head 1 -",
            "The sum of $392,230 for Head ordered Ito stand part of the Estimates.",
        ),
        (
            "Head 56 -",
            "The sum of $100,000 for Head ordered to stand part of the Development Estimates.",
        ),
    ],
)
def test_a_sum_with_no_head_printed_takes_the_one_head_debated(
    heading: str, line: str
) -> None:
    reading = _build_one_reading([heading, line])

    assert [
        (vote.head_printed, vote.head_code, vote.flag) for vote in reading.lines
    ] == [(None, heading.split()[1], None)]
    assert not reading.has_unread_line


@pytest.mark.parametrize(
    ("title", "other_rows"),
    [
        ("ESTIMATES OF EXPENDITURE", []),
        ("BUDGET, MINISTRY OF EDUCATION", []),
        (
            "BUDGET, MINISTRY OF EDUCATION",
            [
                "Head 61 -",
                "That the sum to be allocated for Head 62 be reduced by $100.",
            ],
        ),
    ],
)
def test_a_sum_with_no_head_printed_is_not_given_to_a_head_outside_its_debate(
    title: str, other_rows: list[str]
) -> None:
    reading = _build_one_reading(
        [
            *other_rows,
            "The sum of $1,014,610 ordered to stand part of the Development Estimates.",
        ],
        title=title,
    )

    assert reading.lines == []
    assert reading.has_unread_line


_PUT_MOTION = '"That the sum of $250,000 for Head D 42 stand part of the Schedule."'
_AGREED = "Question put, and agreed to."
_ORDERED_AFTER_MOTION = (
    "The sum of $250,000 for Head D 42 ordered to stand part of the Schedule."
)


def test_a_put_motion_shown_agreed_to_is_a_vote() -> None:
    reading = _build_one_reading(
        [
            "Head D 42 -",
            "Question proposed,",
            _PUT_MOTION,
            "Sir, I congratulate the Minister.",
            _AGREED,
            "Order, order.",
        ]
    )

    assert [
        (line.ordinal, line.head_code, line.amount_printed) for line in reading.lines
    ] == [(3, "42", "$250,000")]


def test_a_put_motion_that_is_also_printed_as_ordered_is_one_vote() -> None:
    reading = _build_one_reading(
        ["Head D 42 -", _PUT_MOTION, _AGREED, _ORDERED_AFTER_MOTION]
    )

    assert [line.ordinal for line in reading.lines] == [4]


@pytest.mark.parametrize(
    "rows_after_motion",
    [
        [],
        ["Question put, and negatived."],
        ["Motion, by leave, withdrawn.", _AGREED],
        ["Sir, I beg leave to withdraw.", _AGREED],
        ["Sir, I beg to move,", _AGREED],
        [
            "That the sum to be allotted for Head D 42 be reduced by $100.",
            _AGREED,
        ],
        [
            "Thereupon Mr Speaker left the Chair of the Committee.",
            "That this Assembly do now adjourn.",
            _AGREED,
        ],
    ],
)
def test_a_put_motion_not_shown_agreed_to_is_no_vote(
    rows_after_motion: list[str],
) -> None:
    reading = _build_one_reading(["Head D 42 -", _PUT_MOTION, *rows_after_motion])

    assert reading.lines == []


def test_a_proposed_cut_that_is_agreed_to_is_no_sum_voted() -> None:
    reading = _build_one_reading(
        [
            "Head D 42 -",
            "That the sum to be allocated for Head D 42 be reduced by $100.",
            _AGREED,
        ]
    )

    assert reading.lines == []


def test_head_d_is_a_letter_and_not_a_development_head_number() -> None:
    head_vote = parse_head_vote(PrintedLine(1, _GOOD_LINE.replace("Head O", "Head D")))

    assert head_vote is not None
    assert (head_vote.head_printed, head_vote.side, head_vote.flag) == (
        "D",
        BudgetSide.MAIN,
        None,
    )


def test_a_misprinted_total_is_flagged_and_kept_as_printed() -> None:
    total = parse_total(
        PrintedLine(
            1,
            "That the sum of $158,962,52,000 shall be supplied to the Government under the Main Estimates.",
        )
    )

    assert total is not None
    assert (total.amount_printed, total.side, total.flag) == (
        "$158,962,52,000",
        BudgetSide.MAIN,
        BudgetLineFlag.FIGURE_MISPRINTED,
    )


def test_a_total_keeps_the_paper_and_period_as_printed() -> None:
    total = parse_total(
        PrintedLine(
            1,
            "That the sum of $49,014,559,600 shall be supplied to the Government under the heads of expenditure shown in the Development Estimates for the financial year 1 April 2026 to 31 March 2027, contained in Paper Cmd 4 of 2026.",
        )
    )

    assert total is not None
    assert (total.side, total.paper_printed, total.period_printed) == (
        BudgetSide.DEVELOPMENT,
        "Cmd 4 of 2026",
        "1 April 2026 to 31 March 2027",
    )


def test_a_total_that_names_its_year_as_fy_keeps_the_two_years() -> None:
    total = parse_total(
        PrintedLine(
            1,
            'Question, "That the sum of $10,216,278,100 shall be supplied to the Government under the heads of expenditure shown in the Development Estimates for FY 1994/1995 contained in Paper Cmd. 2 of 1994," put and agreed to.',
        )
    )

    assert total is not None
    assert total.period_printed == "1994/1995"


@pytest.mark.parametrize(
    "title, transcripts, expected_period_printed",
    [
        (
            "Estimates",
            ["I move the estimates.", _PERIOD_LINE],
            "1st April, 2006 to 31st March, 2007",
        ),
        ("Annual Budget Statement", [_PERIOD_LINE], None),
        ("Debate on Annual Budget Statement", [_PERIOD_LINE], None),
        (_HEAD_O_TITLE, [_PERIOD_LINE], None),
        ("Estimates", [_PERIOD_LINE, _MAIN_VOTE], None),
    ],
)
def test_only_an_estimates_report_keeps_the_period_it_prints(
    title: str, transcripts: list[str], expected_period_printed: Optional[str]
) -> None:
    [reading] = _build_readings(
        [("budget-1#", datetime(2006, 3, 8), title, transcripts)]
    )

    assert reading.period_printed == expected_period_printed


def test_a_sum_line_cut_over_two_rows_reads_as_one() -> None:
    lines = build_printed_lines(
        _get_speech_rows(
            [
                "The sum of $100 for Head N ordered to",
                "stand part of the Main Estimates.",
            ]
        )
    )

    [line] = lines
    head_vote = parse_head_vote(line)
    assert head_vote is not None
    assert (line.ordinal, head_vote.side) == (1, BudgetSide.MAIN)


def test_a_table_of_heads_is_read_only_ahead_of_the_question_that_votes_it() -> None:
    question = PrintedLine(
        3,
        'Question, "That the sums stated for those heads of expenditure stand part of the Development Estimates," put.',
    )
    speech = PrintedLine(3, "Sir, those are last year's figures.")

    assert [
        (entry.ordinal, entry.head_printed, entry.amount_printed, entry.side)
        for entry in parse_vote_tables([*_TABLE_LINES, question])
    ] == [
        (1, "03", "$5,684,630", BudgetSide.DEVELOPMENT),
        (2, "04", "$ 153,000", BudgetSide.DEVELOPMENT),
    ]
    assert parse_vote_tables([*_TABLE_LINES, speech]) == []


@pytest.mark.parametrize(
    ("line", "head_codes"),
    [
        (
            "In respect of the Main Estimates, they are Heads C, D. E and F. I shall now put the question.",
            ["C", "D", "E", "F"],
        ),
        ("I am not moving Head 14 and Head 18.", []),
    ],
)
def test_a_block_list_is_read_and_a_speech_is_not(
    line: str, head_codes: list[str]
) -> None:
    assert [
        entry.head_printed for entry in parse_block_lists([PrintedLine(1, line)], 0)
    ] == head_codes


def test_a_block_list_with_no_side_takes_the_side_of_the_question_after_it() -> None:
    [reading] = _build_readings(
        [
            (
                "budget-1#",
                datetime(1966, 12, 19),
                "BUDGET, MINISTRY OF FINANCE",
                [
                    "The remaining heads of expenditure in respect of which no amendment stands on the Order Paper are Heads 03 and 04.",
                    'Question, "That the sums stated for those heads of expenditure stand part of the Development Estimates," put.',
                ],
            )
        ]
    )

    assert [(line.head_code, line.side) for line in reading.lines] == [
        ("03", BudgetSide.DEVELOPMENT),
        ("04", BudgetSide.DEVELOPMENT),
    ]


def test_heads_named_twice_in_a_report_are_listed_once() -> None:
    [reading] = _build_readings(
        [
            (
                "budget-1#",
                datetime(2026, 3, 6),
                "Committee of Supply – Heads taken en bloc",
                [
                    "In respect of the Main Estimates, they are Heads B and Z.",
                    'Question, "That the sums stated for Heads B and Z stand part of the Main Estimates," put and agreed to.',
                ],
            )
        ]
    )

    assert [(line.kind, line.ordinal, line.head_code) for line in reading.lines] == [
        (BudgetLineKind.HEAD_IN_BLOCK, 1, "B"),
        (BudgetLineKind.HEAD_IN_BLOCK, 1, "Z"),
    ]


def test_a_head_number_printed_with_a_letter_for_a_figure_is_not_named() -> None:
    assert get_named_head_codes([PrintedLine(1, "Head I 303 -")]) == {"I 303"}
    [reading] = _build_readings(
        [("budget-1#", datetime(1968, 12, 19), "BUDGET, POLICE", ["Head I 303 -"])]
    )
    assert reading.head_code is None


@pytest.mark.parametrize(
    ("title", "kind"),
    [
        ("ANNUAL BUDGET STATEMENT", BudgetReportKind.STATEMENT),
        ("DEBATE ON ANNUAL BUDGET STATEMENT", BudgetReportKind.STATEMENT_DEBATE),
        (_HEAD_O_TITLE, BudgetReportKind.HEAD_DEBATE),
        ("Committee of Supply – Heads B and C", BudgetReportKind.HEADS_TOGETHER),
        ("ESTIMATES OF EXPENDITURE", BudgetReportKind.ESTIMATES),
        ("SUPPLEMENTARY ESTIMATES OF EXPENDITURE", None),
        ("APPENDIX - ESTIMATES OF EXPENDITURE", None),
        ("Committee of Supply – Reporting Progress", None),
        ("ADJOURNMENT", None),
    ],
)
def test_the_title_gives_the_kind(title: str, kind: Optional[BudgetReportKind]) -> None:
    assert classify_title(title) == kind


def test_a_vote_on_account_taken_a_year_early_is_for_that_later_year() -> None:
    on_account_total = 'Question, "That the sum of $194,106,820 shall be supplied to the Government on account under the heads of expenditure," put, and agreed to.'
    readings = _build_readings(
        [
            (
                "budget-1#",
                datetime(1961, 12, 18),
                "BUDGET, YANG DI-PERTUAN NEGARA",
                [
                    "Estimates containing a Vote on Account for expenditure for part of the year 1963."
                ],
            ),
            (
                "budget-2#",
                datetime(1961, 12, 18),
                "BUDGET, MINISTRY OF EDUCATION",
                [
                    "The sum of $100 for Head 56 ordered to stand part of the Estimates.",
                    on_account_total,
                ],
            ),
            (
                "budget-3#",
                datetime(1962, 1, 19),
                "DEVELOPMENT ESTIMATES FOR 1963",
                [],
            ),
            (
                "budget-4#",
                datetime(1962, 1, 19),
                "BUDGET, MINISTRY OF FINANCE",
                [],
            ),
        ]
    )

    assert [
        (reading.financial_year, reading.is_on_account) for reading in readings
    ] == [(1963, True), (1963, True), (1963, False), (1963, False)]
    assert [
        (line.kind, line.amount_printed, line.wording_printed)
        for line in readings[1].lines
    ] == [(BudgetLineKind.TOTAL, "$194,106,820", "on account")]
    assert readings[1].head_code is None


def test_an_on_account_days_development_debate_keeps_its_head_but_no_vote() -> None:
    sitting_date = datetime(1961, 12, 19)

    readings = _build_readings(
        [
            (
                "budget-1#",
                sitting_date,
                "ESTIMATES CONTAINING VOTE ON ACCOUNT FOR PART OF YEAR 1963",
                [],
            ),
            ("budget-2#", sitting_date, "BUDGET, CIVIL AVIATION", ["Head D13 -"]),
            (
                "budget-3#",
                sitting_date,
                "BUDGET, LAND OFFICE",
                [
                    "Order read for resumed consideration in Committee of Supply.",
                    "Head D8 -",
                    "The sum of $100 for Head D8 ordered to stand part of the Development Estimates.",
                ],
            ),
            (
                "budget-4#",
                sitting_date,
                "BUDGET, MINISTRY OF EDUCATION",
                [
                    "Head 57 -",
                    "The sum of $100 for Head 57 ordered to stand part of the Estimates.",
                ],
            ),
        ]
    )

    assert [
        (
            reading.is_on_account,
            reading.head_code,
            [line.head_code for line in reading.lines],
        )
        for reading in readings
    ] == [(True, None, []), (False, "13", []), (False, "8", []), (True, None, [])]


@pytest.mark.parametrize(
    ("sitting_date", "title", "named_head", "voted_head"),
    [
        (datetime(1958, 12, 15), "BUDGET, BROADCASTING", "9", "29"),
        (datetime(1961, 12, 14), "BUDGET, CHEMISTRY", "D28", "D23"),
    ],
)
def test_the_heading_gives_the_head_number_before_the_vote_line(
    sitting_date: datetime, title: str, named_head: str, voted_head: str
) -> None:
    [reading] = _build_readings(
        [
            (
                "budget-1#",
                sitting_date,
                title,
                [
                    f"Head {named_head}-",
                    f"The sum of $3,238,490 for Head {voted_head} ordered to stand part of the Schedule.",
                ],
            )
        ]
    )

    head_code = named_head.removeprefix("D")
    assert reading.head_code == head_code
    assert [
        (line.head_printed, line.head_code, line.flag) for line in reading.lines
    ] == [(voted_head, head_code, BudgetLineFlag.WRONG_HEAD)]


def test_a_second_head_voted_with_the_debates_own_is_not_a_misprint() -> None:
    [reading] = _build_readings(
        [
            (
                "budget-1#",
                datetime(2011, 3, 7),
                "Head M - Ministry of Finance",
                [
                    "The sum of $100 for Head M ordered to stand part of the Main Estimates.",
                    "The sum of $200 for Head K ordered to stand part of the Main Estimates.",
                ],
            )
        ]
    )

    assert [(line.head_code, line.flag) for line in reading.lines] == [
        ("M", None),
        ("K", None),
    ]


def test_the_five_hand_kept_reports_take_their_kind_from_the_list() -> None:
    supplementary_vote = (
        "The sum of $100 for Head 25 ordered to stand part of the Schedule."
    )
    head_vote = "The sum of $100 for Head 1303 ordered to stand part of the Estimates."

    readings = _build_readings(
        [
            (
                "speech#",
                datetime(1988, 3, 4),
                "THE PATH TO ECONOMIC RECOVERY",
                [],
            ),
            (
                "supplementary-1958#",
                datetime(1958, 12, 18),
                "BUDGET, CONTRIBUTIONS AND CHARITABLE ALLOWANCES",
                [supplementary_vote],
            ),
            ("supplementary-1964#", datetime(1964, 11, 2), "BUDGET", []),
            (
                "head-1961#",
                datetime(1960, 12, 15),
                "PUBLIC WORKS, NON-RECURRENT (GENERAL)",
                [],
            ),
            (
                "head-1972#",
                datetime(1972, 3, 21),
                "CONTRIBUTIONS AND CHARITABLE ALLOWANCES",
                [head_vote],
            ),
        ],
        {
            "speech#": BudgetReportKind.STATEMENT,
            "supplementary-1958#": None,
            "supplementary-1964#": None,
            "head-1961#": BudgetReportKind.HEAD_DEBATE,
            "head-1972#": BudgetReportKind.HEAD_DEBATE,
        },
    )

    assert [
        (reading.sprs_report_id, reading.kind, reading.body_printed, reading.head_code)
        for reading in readings
    ] == [
        ("speech#", BudgetReportKind.STATEMENT, None, None),
        (
            "head-1961#",
            BudgetReportKind.HEAD_DEBATE,
            "PUBLIC WORKS, NON-RECURRENT (GENERAL)",
            None,
        ),
        (
            "head-1972#",
            BudgetReportKind.HEAD_DEBATE,
            "CONTRIBUTIONS AND CHARITABLE ALLOWANCES",
            "1303",
        ),
    ]


@pytest.mark.parametrize(
    ("rows", "kind", "head_code"),
    [
        (
            [
                _MAIN_VOTE,
                "The sum of $200 for Head O ordered to stand part of the Development Estimates.",
            ],
            BudgetReportKind.HEAD_DEBATE,
            "O",
        ),
        (
            [_MAIN_VOTE, _MAIN_VOTE.replace("Head O", "Head K")],
            BudgetReportKind.ESTIMATES,
            None,
        ),
        (
            [_MAIN_VOTE, _MAIN_VOTE.replace("Head O", "Head 0")],
            BudgetReportKind.ESTIMATES,
            None,
        ),
        (
            [
                _MAIN_VOTE,
                "That the sum of $100 shall be supplied to the Government under the Main Estimates.",
            ],
            BudgetReportKind.ESTIMATES,
            None,
        ),
        (
            [f"{_REMAINING} are Heads W.", _LIST_QUESTION],
            BudgetReportKind.ESTIMATES,
            None,
        ),
    ],
)
def test_an_estimates_report_that_votes_one_head_alone_is_that_heads_debate(
    rows: list[str], kind: BudgetReportKind, head_code: Optional[str]
) -> None:
    reading = _build_one_reading(rows, title="ESTIMATES OF EXPENDITURE")

    assert (reading.kind, reading.head_code) == (kind, head_code)


@pytest.mark.parametrize(
    ("other_head_names", "head_code"),
    [(["Head 56 -"], "56"), (["Head 56 -", "Head 57 -"], None), ([], None)],
)
def test_a_debate_with_no_number_joins_the_one_head_of_its_body(
    other_head_names: list[str], head_code: Optional[str]
) -> None:
    readings = _build_readings(
        [
            ("budget-1#", datetime(1971, 3, 8), "BUDGET, MINISTRY OF EDUCATION", []),
            *(
                (
                    f"budget-{report_number}#",
                    datetime(1971, 3, 8),
                    "Budget, Ministry of Education.",
                    [head_name],
                )
                for report_number, head_name in enumerate(other_head_names, 2)
            ),
        ]
    )

    assert join_head_codes_by_body(readings)[0].head_code == head_code


def test_only_a_main_supply_bill_reading_gets_a_row_for_the_next_budget() -> None:
    readings = build_supply_bill_readings(
        [
            BillReadingRow("bill-1#", "APPROPRIATION BILL", datetime(1959, 12, 10), 1),
            BillReadingRow("bill-2#", "SUPPLY BILL", datetime(1997, 7, 11), 2),
            BillReadingRow(
                "bill-3#", "SUPPLEMENTARY SUPPLY BILL", datetime(1997, 7, 11), 3
            ),
            BillReadingRow(
                "bill-4#", "SUPPLY (NO. 2) (1960) BILL", datetime(1960, 3, 1), 4
            ),
        ],
        {},
    )

    assert [
        (reading.sprs_report_id, reading.financial_year, reading.kind)
        for reading in readings
    ] == [
        ("bill-1#", 1960, BudgetReportKind.SUPPLY_BILL),
        ("bill-2#", 1997, BudgetReportKind.SUPPLY_BILL),
    ]


def test_a_supply_bill_reading_gives_the_head_sum_it_prints_as_ordered() -> None:
    [reading] = build_supply_bill_readings(
        [BillReadingRow("bill-1#", "APPROPRIATION BILL", datetime(1956, 11, 22), 1)],
        {
            1: _get_speech_rows(
                [
                    '"That the sum of $100 for Head 49 stand part of the Schedule."',
                    "Question put, and agreed to.",
                    "The sum of $100 for Head 49 ordered to stand part of the Schedule.",
                    "That the sum of $500 shall be supplied to the Government.",
                ]
            )
        },
    )

    assert [
        (line.ordinal, line.kind, line.head_code, line.amount_printed)
        for line in reading.lines
    ] == [(3, BudgetLineKind.HEAD_VOTE, "49", "$100")]


def _build_one_reading(
    transcripts: list[str],
    title: str = "BUDGET, MINISTRY OF EDUCATION",
    sitting_date: datetime = datetime(1960, 3, 1),
) -> BudgetReportReading:
    [reading] = _build_readings([("budget-1#", sitting_date, title, transcripts)])
    return reading


@pytest.mark.parametrize(
    ("list_rows", "head_codes"),
    [
        (
            [f"{_REMAINING} are Heads 3, 6, 14 to 18 inclusive, 22 and 55."],
            ["3", "6", "14", "15", "16", "17", "18", "22", "55"],
        ),
        (
            [f"{_REMAINING} are, 3, 9 to 11 inclusive, 41 to 42 inclusively and 46."],
            ["3", "9", "10", "11", "41", "42", "46"],
        ),
        ([f"{_REMAINING} are: D8, D11 and D49."], ["8", "11", "49"]),
        (
            [f"{_REMAINING} are D14 and D54. D52 is not required, I take it?"],
            ["14", "54"],
        ),
        ([f"{_REMAINING} are -", "3, 6, 10 and 43."], ["3", "6", "10", "43"]),
        (
            [
                f"{_REMAINING} are D23 Public Works, D31 State Advocate-General's Chambers, D37 Customs and Excise, D51 Defence Services and D59 Colonial Development and Welfare Schemes."
            ],
            ["23", "31", "37", "51", "59"],
        ),
        (["The Heads are 3, 5. 6, 10 and 51."], ["3", "5", "6", "10", "51"]),
        (
            [
                "In respect of the Development Estimates, the remaining Heads are C and F."
            ],
            ["C", "F"],
        ),
        (
            [
                "In respect of the Main Estimates, they are Heads C, D. E. F, G, H and I."
            ],
            ["C", "D", "E", "F", "G", "H", "I"],
        ),
    ],
)
def test_every_wording_of_a_list_is_read_in_full(
    list_rows: list[str], head_codes: list[str]
) -> None:
    reading = _build_one_reading([*list_rows, _LIST_QUESTION])

    assert [line.head_code for line in reading.lines] == head_codes
    assert not reading.has_unread_line


def test_each_number_of_a_range_keeps_the_words_the_record_prints() -> None:
    reading = _build_one_reading(
        [
            f"{_REMAINING} are Heads 6, 14 to 16 inclusive, D41 to 42 inclusively and 46.",
            _LIST_QUESTION,
        ]
    )

    assert [
        (line.head_printed, line.head_code, line.position) for line in reading.lines
    ] == [
        ("6", "6", 0),
        ("14 to 16 inclusive", "14", 1),
        ("14 to 16 inclusive", "15", 2),
        ("14 to 16 inclusive", "16", 3),
        ("D41 to 42 inclusively", "41", 4),
        ("D41 to 42 inclusively", "42", 5),
        ("46", "46", 6),
    ]


def test_a_list_printed_in_the_next_row_is_stored_under_that_row() -> None:
    reading = _build_one_reading([f"{_REMAINING} are -", "3 and 6.", _LIST_QUESTION])

    assert [(line.ordinal, line.position) for line in reading.lines] == [(2, 0), (2, 1)]


@pytest.mark.parametrize(
    "rows",
    [
        [f"{_REMAINING} are Heads 3, 6 to 10 and 22.", _LIST_QUESTION],
        [f"{_REMAINING} are as shown on page 7 of the Paper.", _LIST_QUESTION],
        [_LIST_QUESTION],
        [f"{_REMAINING} are Heads 3 and 6.", _LIST_QUESTION, _LIST_QUESTION],
    ],
)
def test_a_list_the_rule_cannot_read_in_full_is_reported(rows: list[str]) -> None:
    assert has_unread_list(build_printed_lines(_get_speech_rows(rows)))


@pytest.mark.parametrize(
    "list_row",
    [
        f"{_REMAINING} are D23 Public Works (General), D31 Judicature and D37 Customs.",
        f"{_REMAINING} are D23 Customs & Excise, D31 Judicature.",
        "In respect of the Main Estimates, they are Heads B; C; D and Z.",
        "In respect of the Main Estimates, they are Heads B to G inclusive and Z.",
        f"{_REMAINING} are Heads 0102, O103, 0104 and 0105.",
        f"{_REMAINING} are Heads 3, 9 to 6 inclusive and 22.",
        'Question, "That the sums stated for Heads B; C and D stand part of the Main Estimates," put and agreed to.',
        'Question, "That the sums stated for Heads B & C stand part of the Main Estimates," put and agreed to.',
    ],
)
def test_a_list_with_more_after_the_last_head_read_is_not_stored(list_row: str) -> None:
    reading = _build_one_reading([list_row, _LIST_QUESTION])

    assert (reading.lines, reading.has_unread_line) == ([], True)


def test_a_question_naming_its_heads_takes_a_comma_before_and() -> None:
    reading = _build_one_reading(
        [
            'Question, "That the sums stated for Heads B, C, D, E, G, and Z stand part of the Main Estimates," put and agreed to.'
        ]
    )

    assert [line.head_code for line in reading.lines] == ["B", "C", "D", "E", "G", "Z"]
    assert not reading.has_unread_line


def test_no_part_of_a_list_is_stored() -> None:
    reading = _build_one_reading(
        [f"{_REMAINING} are Heads 3, 6 to 10 and 22.", _LIST_QUESTION]
    )

    assert (reading.lines, reading.has_unread_line) == ([], True)


def test_a_question_on_a_schedule_in_a_paper_needs_no_list() -> None:
    question = 'Question, "That the sums stated for the heads of expenditure which appear in the Schedule stand part of the Main Estimates", put and agreed to.'

    assert not has_unread_list(build_printed_lines(_get_speech_rows([question])))


def test_a_sum_printed_beside_its_head_in_a_list_is_a_vote() -> None:
    reading = _build_one_reading(
        [
            "The remaining heads of expenditure in the Development Estimates are Head 0104 Judicature ($5,000,010), and Head 1110 Parks and Recreation ($5,000,000).",
            _LIST_QUESTION,
        ]
    )

    assert [
        (line.kind, line.side, line.head_code, line.amount_printed)
        for line in reading.lines
    ] == [
        (
            BudgetLineKind.HEAD_VOTE,
            BudgetSide.DEVELOPMENT,
            "0104",
            "$5,000,010",
        ),
        (
            BudgetLineKind.HEAD_VOTE,
            BudgetSide.DEVELOPMENT,
            "1110",
            "$5,000,000",
        ),
    ]


def test_two_heads_voted_by_one_question_get_a_line_each() -> None:
    reading = _build_one_reading(
        [
            'Question, "That the sum of $173,700 for Head H, and $2,200,000 for Head I stand part of the Development Estimates," put, and agreed to.'
        ]
    )

    assert [
        (line.head_code, line.side, line.amount_printed) for line in reading.lines
    ] == [
        ("H", BudgetSide.DEVELOPMENT, "$173,700"),
        ("I", BudgetSide.DEVELOPMENT, "$2,200,000"),
    ]


def test_a_total_with_a_word_broken_over_lines_keeps_its_side() -> None:
    total = parse_total(
        PrintedLine(
            1,
            "That the sum of $6,849,448,000 shall be supplied to the Government under the Develop- ment Estimates.",
        )
    )

    assert total is not None
    assert total.side == BudgetSide.DEVELOPMENT


def test_a_year_a_member_speaks_of_does_not_move_the_day() -> None:
    readings = _build_readings(
        [
            (
                "budget-1#",
                datetime(2027, 3, 2),
                _HEAD_O_TITLE,
                ["Sir, wages fell in the later part of the year 2026."],
            ),
            ("budget-2#", datetime(2027, 3, 2), _HEAD_O_TITLE, []),
        ]
    )

    assert [reading.financial_year for reading in readings] == [2027, 2027]


def test_a_head_number_followed_by_a_mark_is_not_named() -> None:
    lines = [PrintedLine(1, "That the sum to be allocated for Head 080! be reduced.")]

    assert get_named_head_codes(lines) == frozenset()


@pytest.mark.parametrize(
    ("headings", "head_code"),
    [(["Head U -"], "U"), (["Head U -", "Head V -"], None)],
)
def test_the_only_heading_of_a_debate_outranks_a_stray_cut_motion(
    headings: list[str], head_code: Optional[str]
) -> None:
    reading = _build_one_reading(
        [*headings, "That the sum to be allocated for Head LJ be reduced by $10."],
        title="BUDGET, PARKS AND RECREATION",
    )

    assert reading.head_code == head_code


@pytest.mark.parametrize("opening_heading", ["Head E -", "Head E"])
def test_a_debate_with_later_headings_takes_the_opening_head_only_if_it_is_voted_first(
    opening_heading: str,
) -> None:
    readings = _build_readings(
        [
            (
                "opening-head-voted-first",
                datetime(1989, 3, 15),
                "BUDGET, JUDICATURE",
                [
                    opening_heading,
                    "The sum of $100 for Head E ordered to stand part of the Main Estimates.",
                    "Head F -",
                    "The sum of $200 for Head F ordered to stand part of the Main Estimates.",
                ],
            ),
            (
                "opens-on-the-debate-before",
                datetime(1965, 12, 28),
                "BUDGET, MINISTRY OF CULTURE",
                [
                    "Head 0901 -",
                    "Head 1001 -",
                    "The sum of $300 for Head 1001 ordered to stand part of the Estimates.",
                ],
            ),
        ]
    )

    assert [reading.head_code for reading in readings] == ["E", "1001"]


def test_a_finished_sentence_is_not_joined_to_the_next_row() -> None:
    lines = build_printed_lines(
        _get_speech_rows(
            [
                "The sum of $100 for Head 1303 ordered to stand part of the Estimatds. The remaining heads follow.",
                "They are Heads 0102 and 0103.",
            ]
        )
    )

    assert [line.ordinal for line in lines] == [1, 2]


def test_a_development_head_number_gives_the_side() -> None:
    head_vote = parse_head_vote(
        PrintedLine(1, "The sum of $100 for Head D43 ordered to stand part.")
    )

    assert head_vote is not None
    assert head_vote.side == BudgetSide.DEVELOPMENT


@pytest.mark.parametrize(
    "left_out_row",
    [
        '"That the sum of $5,000 for Head O stand part of the Main Estimates."',
        "The sum of $100 for Head O ordered to stand part of the Supplementary Estimates.",
    ],
)
def test_a_line_that_votes_nothing_of_the_main_budget_is_not_stored(
    left_out_row: str,
) -> None:
    reading = _build_one_reading([_MAIN_VOTE, left_out_row], title=_HEAD_O_TITLE)

    assert [line.ordinal for line in reading.lines] == [1]


def test_a_supplementary_title_counts_toward_no_year() -> None:
    readings = build_budget_readings(
        [
            ReportSubtitleRow(
                1,
                "budget-1#",
                datetime(2026, 3, 2),
                "SUPPLEMENTARY ESTIMATES OF EXPENDITURE",
                None,
            )
        ],
        {},
        {},
    )

    assert readings.year_to_report_count == Counter()


def test_a_head_debate_that_votes_only_supplementary_sums_is_not_stored() -> None:
    readings = _build_readings(
        [
            (
                "budget-1#",
                datetime(2026, 3, 2),
                _HEAD_O_TITLE,
                [
                    "The sum of $100 for Head O ordered to stand part of the Supplementary Estimates."
                ],
            )
        ]
    )

    assert readings == []


def test_a_question_that_names_its_heads_is_a_list() -> None:
    reading = _build_one_reading(
        [
            'Question, "That the sums stated for Heads B and Z stand part of the Main Estimates," put and agreed to.'
        ]
    )

    assert [(line.head_code, line.side) for line in reading.lines] == [
        ("B", BudgetSide.MAIN),
        ("Z", BudgetSide.MAIN),
    ]


def test_a_table_in_a_report_is_stored_as_votes() -> None:
    reading = _build_one_reading(
        [
            "03 $5,684,630",
            'Question, "That the sums stated for those heads of expenditure stand part of the Development Estimates," put.',
        ]
    )

    assert [(line.head_code, line.amount_printed) for line in reading.lines] == [
        ("03", "$5,684,630")
    ]
    assert not reading.has_unread_line


def test_two_votes_in_one_row_are_both_read() -> None:
    reading = _build_one_reading(
        [f"{_MAIN_VOTE} The sum of $200 for Head K ordered to stand part."]
    )

    assert [(line.head_code, line.position) for line in reading.lines] == [
        ("O", 0),
        ("K", 1),
    ]


def test_the_year_a_vote_line_prints_outranks_the_sitting_date() -> None:
    reading = _build_one_reading(
        [
            "The sum of $100 for Head O ordered to stand part of the Estimates of Expenditure for 1975."
        ],
        sitting_date=datetime(1976, 3, 1),
    )

    assert reading.financial_year == _PRINTED_YEAR


@pytest.mark.parametrize(
    ("title", "subtitle", "body_printed"),
    [
        ("BUDGET (MINISTRY OF LAW)", None, "MINISTRY OF LAW"),
        ("Committee of Supply – Head O", "(Ministry of Health)", "Ministry of Health"),
    ],
)
def test_the_body_is_read_from_brackets_and_from_a_subtitle(
    title: str, subtitle: Optional[str], body_printed: str
) -> None:
    assert get_body_printed(title, subtitle) == body_printed


@pytest.mark.parametrize(
    ("sitting_date", "financial_year"),
    [(datetime(2025, 9, 30), 2025), (datetime(2025, 10, 1), 2026)],
)
def test_a_budget_debated_from_october_is_for_the_next_year(
    sitting_date: datetime, financial_year: int
) -> None:
    [reading] = build_supply_bill_readings(
        [BillReadingRow("bill-1#", "SUPPLY BILL", sitting_date, 1)], {}
    )

    assert reading.financial_year == financial_year
