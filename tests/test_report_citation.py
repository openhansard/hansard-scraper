from dataclasses import dataclass
from datetime import date
from typing import Optional

import pytest

from crud.speech import SpeechCitationRow
from services.report_citation import (
    get_column_citations,
    get_printed_citations,
    get_resumption_heading,
)
from utils.printed_citation import PrintedCitation, ResumptionHeading

_REPORT_ID = 7
_ORDINAL = 3
_SITTING_DAY = date(2026, 10, 7)
_TAIL_A = "Official Report, 3 March 2020, Volume 94, Issue No 12"
_TAIL_B = "Official Report, 4 March 2020, Volume 94, Issue No 13"


def _build_speech_citation_row(transcript: str) -> SpeechCitationRow:
    return SpeechCitationRow(
        report_id=_REPORT_ID, ordinal=_ORDINAL, transcript=transcript
    )


def _build_citation(
    transcript: str,
    printed_citation: str,
    printed_title: Optional[str],
    printed_date: Optional[date],
) -> PrintedCitation:
    return PrintedCitation(
        report_id=_REPORT_ID,
        ordinal=_ORDINAL,
        printed_citation=printed_citation,
        printed_title=printed_title,
        printed_date=printed_date,
        paragraph=transcript,
    )


def _build_heading(
    transcript: str, printed_citation: str, printed_date: Optional[date]
) -> ResumptionHeading:
    return ResumptionHeading(
        report_id=_REPORT_ID,
        ordinal=_ORDINAL,
        printed_citation=printed_citation,
        printed_date=printed_date,
        paragraph=transcript,
    )


def test_plain_form_keeps_its_section() -> None:
    transcript = f'[Please refer to "Title A", {_TAIL_A}, Written Answers section]'

    assert get_printed_citations(_build_speech_citation_row(transcript)) == [
        _build_citation(
            transcript,
            f'"Title A", {_TAIL_A}, Written Answers section',
            "Title A",
            date(2020, 3, 3),
        )
    ]


def test_volume_and_issue_no_forms_both_read() -> None:
    transcript = (
        '[Please refer to "Title A", Official Report, 3rd March, 2020, Vol. 94, No. 12]'
    )

    assert get_printed_citations(_build_speech_citation_row(transcript)) == [
        _build_citation(
            transcript,
            '"Title A", Official Report, 3rd March, 2020, Vol. 94, No. 12',
            "Title A",
            date(2020, 3, 3),
        )
    ]


def test_plain_vol_and_issue_forms_read() -> None:
    tail = "Official Report, 3 February 2026, Vol 96, Issue 27"
    transcript = f'[Please refer to "Title A", {tail}]'

    assert get_printed_citations(_build_speech_citation_row(transcript)) == [
        _build_citation(transcript, f'"Title A", {tail}', "Title A", date(2026, 2, 3))
    ]


def test_no_section_stops_at_the_tail() -> None:
    transcript = f'[Please refer to "Title A", {_TAIL_A}.]'

    assert get_printed_citations(_build_speech_citation_row(transcript)) == [
        _build_citation(
            transcript, f'"Title A", {_TAIL_A}', "Title A", date(2020, 3, 3)
        )
    ]


def test_curly_quotes_stay_in_the_printed_citation() -> None:
    transcript = f"[Please refer to “Title A”, {_TAIL_A}]"

    assert get_printed_citations(_build_speech_citation_row(transcript)) == [
        _build_citation(
            transcript,
            f"“Title A”, {_TAIL_A}",
            "Title A",
            date(2020, 3, 3),
        )
    ]


def test_parser_marks_are_removed_and_leave_no_stray_spaces_beside_quotes() -> None:
    transcript = f'[Please refer to "__Title_ _", {_TAIL_A}​]'

    assert get_printed_citations(_build_speech_citation_row(transcript)) == [
        _build_citation(transcript, f'"Title", {_TAIL_A}', "Title", date(2020, 3, 3))
    ]


def test_and_chain_gives_two_rows_with_their_own_tails() -> None:
    transcript = f'[Please refer to "A", {_TAIL_A}; and "B", {_TAIL_B}]'

    assert get_printed_citations(_build_speech_citation_row(transcript)) == [
        _build_citation(transcript, f'"A", {_TAIL_A}', "A", date(2020, 3, 3)),
        _build_citation(transcript, f'"B", {_TAIL_B}', "B", date(2020, 3, 4)),
    ]


def test_lettered_chain_gives_two_rows_with_their_own_tails() -> None:
    transcript = f'[Please refer to (a) "A", {_TAIL_A}; and (b) "B", {_TAIL_B}]'

    assert get_printed_citations(_build_speech_citation_row(transcript)) == [
        _build_citation(transcript, f'"A", {_TAIL_A}', "A", date(2020, 3, 3)),
        _build_citation(transcript, f'"B", {_TAIL_B}', "B", date(2020, 3, 4)),
    ]


def test_two_titles_sharing_one_tail_each_hold_the_whole_group() -> None:
    transcript = f'[Please refer to "A"; and "B", {_TAIL_A}]'

    assert get_printed_citations(_build_speech_citation_row(transcript)) == [
        _build_citation(transcript, f'"A"; and "B", {_TAIL_A}', "A", date(2020, 3, 3)),
        _build_citation(transcript, f'"A"; and "B", {_TAIL_A}', "B", date(2020, 3, 3)),
    ]


def test_two_titles_joined_by_and_share_one_tail() -> None:
    transcript = f'[Please refer to "A" and "B", {_TAIL_A}]'

    assert get_printed_citations(_build_speech_citation_row(transcript)) == [
        _build_citation(transcript, f'"A" and "B", {_TAIL_A}', "A", date(2020, 3, 3)),
        _build_citation(transcript, f'"A" and "B", {_TAIL_A}', "B", date(2020, 3, 3)),
    ]


def test_a_title_with_inner_quotes_stays_whole() -> None:
    transcript = f'[Please refer to "Re "Gold" Standard", {_TAIL_A}]'

    assert get_printed_citations(_build_speech_citation_row(transcript)) == [
        _build_citation(
            transcript,
            f'"Re "Gold" Standard", {_TAIL_A}',
            'Re "Gold" Standard',
            date(2020, 3, 3),
        )
    ]


def test_a_missing_opening_quote_before_the_second_title_gives_each_its_own_tail() -> (
    None
):
    transcript = f'[Please refer to "A", {_TAIL_A}; and B", {_TAIL_B}]'

    assert get_printed_citations(_build_speech_citation_row(transcript)) == [
        _build_citation(transcript, f'"A", {_TAIL_A}', "A", date(2020, 3, 3)),
        _build_citation(transcript, f'B", {_TAIL_B}', "B", date(2020, 3, 4)),
    ]


def test_a_note_with_no_official_report_gives_nothing() -> None:
    assert (
        get_printed_citations(
            _build_speech_citation_row("[Please refer to the Annex.]")
        )
        == []
    )


def test_a_month_only_date_gives_one_citation_with_no_title_and_no_date() -> None:
    transcript = (
        '[Please refer to "A", Official Report, March 2020, Volume 94, Issue No 12]'
    )

    assert get_printed_citations(_build_speech_citation_row(transcript)) == [
        _build_citation(
            transcript,
            '"A", Official Report, March 2020, Volume 94, Issue No 12',
            None,
            None,
        )
    ]


def test_a_tail_with_no_volume_gives_one_citation_with_no_title_and_no_date() -> None:
    transcript = '[Please refer to "A", Official Report, 3 March 2020]'

    assert get_printed_citations(_build_speech_citation_row(transcript)) == [
        _build_citation(transcript, '"A", Official Report, 3 March 2020', None, None)
    ]


def test_a_readable_tail_followed_by_an_unreadable_one_gives_one_citation_each() -> (
    None
):
    transcript = (
        f'[Please refer to "A", {_TAIL_A}; and "B", Official Report, March 2020]'
    )

    assert get_printed_citations(_build_speech_citation_row(transcript)) == [
        _build_citation(transcript, f'"A", {_TAIL_A}', "A", date(2020, 3, 3)),
        _build_citation(transcript, '"B", Official Report, March 2020', None, None),
    ]


def test_the_older_form_outside_a_note_gives_nothing() -> None:
    transcript = "(Official Report, 3rd August, 1960, Volume 13, No. 2, Column 42)"

    assert get_printed_citations(_build_speech_citation_row(transcript)) == []


def test_a_bad_date_gives_no_printed_date() -> None:
    transcript = '[Please refer to "A", Official Report, 31 February 2020, Volume 94, Issue No 12]'

    assert get_printed_citations(_build_speech_citation_row(transcript)) == [
        _build_citation(
            transcript,
            '"A", Official Report, 31 February 2020, Volume 94, Issue No 12',
            "A",
            None,
        )
    ]


def test_a_tail_with_no_title_gives_no_printed_title() -> None:
    transcript = f"[Please refer to {_TAIL_A}]"

    assert get_printed_citations(_build_speech_citation_row(transcript)) == [
        _build_citation(transcript, _TAIL_A, None, date(2020, 3, 3))
    ]


def test_a_repeat_call_gives_equal_output() -> None:
    speech_citation_row = _build_speech_citation_row(
        f'[Please refer to "A", {_TAIL_A}]'
    )

    assert get_printed_citations(speech_citation_row) == get_printed_citations(
        speech_citation_row
    )


def test_heading_with_order_read_for() -> None:
    transcript = "Order read for Resumption of Debate on Question [6 October 2026]"

    assert get_resumption_heading(
        _build_speech_citation_row(transcript), _SITTING_DAY
    ) == _build_heading(transcript, transcript, date(2026, 10, 6))


def test_heading_with_parenthesised_date() -> None:
    transcript = "Resumption of Debate on Question (25th February, 2000)"

    assert get_resumption_heading(
        _build_speech_citation_row(transcript), _SITTING_DAY
    ) == _build_heading(transcript, transcript, date(2000, 2, 25))


def test_heading_with_two_dates_reads_the_first() -> None:
    transcript = "Resumption of Debate on Amendments [28th March, 1979] to Question [27th March, 1979]"

    assert get_resumption_heading(
        _build_speech_citation_row(transcript), _SITTING_DAY
    ) == _build_heading(
        transcript,
        "Resumption of Debate on Amendments [28th March, 1979]",
        date(1979, 3, 28),
    )


def test_heading_on_the_prime_ministers_statement() -> None:
    transcript = "Resumption of Debate on the Prime Minister's Statement [3 March 2020]"

    assert get_resumption_heading(
        _build_speech_citation_row(transcript), _SITTING_DAY
    ) == _build_heading(transcript, transcript, date(2020, 3, 3))


def test_a_resumption_line_with_no_date_gives_none() -> None:
    assert (
        get_resumption_heading(
            _build_speech_citation_row("Resumption of debate, what day?"), _SITTING_DAY
        )
        is None
    )


def test_a_date_beyond_the_longest_gap_gives_none() -> None:
    transcript = f"Resumption of Debate on {'x' * 121}[3 March 2020]"

    assert (
        get_resumption_heading(_build_speech_citation_row(transcript), _SITTING_DAY)
        is None
    )


@pytest.mark.parametrize(
    ("transcript", "printed_citation", "printed_date"),
    (
        (
            "Order read for resuming adjourned debate on Question [21st November, 1961]",
            "Order read for resuming adjourned debate on Question [21st November, 1961]",
            date(1961, 11, 21),
        ),
        (
            "Order read for resumption of adjourned debate on Question [3rd August, 1960],",
            "Order read for resumption of adjourned debate on Question [3rd August, 1960]",
            date(1960, 8, 3),
        ),
        (
            "Order read for resuming adjourned debate [21st September, 1955] on Question,",
            "Order read for resuming adjourned debate [21st September, 1955]",
            date(1955, 9, 21),
        ),
        (
            "Order read for resuming adjourned consideration of Amendment [6th June, 1956]",
            "Order read for resuming adjourned consideration of Amendment [6th June, 1956]",
            date(1956, 6, 6),
        ),
        (
            "Order read for resumption of discussion on motion [5th December, 1956]",
            "Order read for resumption of discussion on motion [5th December, 1956]",
            date(1956, 12, 5),
        ),
        (
            "Order read for Resumption of Motion [30th August, 1985]",
            "Order read for Resumption of Motion [30th August, 1985]",
            date(1985, 8, 30),
        ),
        (
            "Order read for resumption of proceedings [8th February, 1956]",
            "Order read for resumption of proceedings [8th February, 1956]",
            date(1956, 2, 8),
        ),
        (
            "Order read for resuming adjourned debate on Amendment [21st November, 1961] to Question [20th November, 1961]",
            "Order read for resuming adjourned debate on Amendment [21st November, 1961]",
            date(1961, 11, 21),
        ),
        (
            "Order read for resumption of debate on Question (3rd Day) [19th December, 1961]",
            "Order read for resumption of debate on Question (3rd Day) [19th December, 1961]",
            date(1961, 12, 19),
        ),
    ),
)
def test_heading_in_an_older_wording(
    transcript: str, printed_citation: str, printed_date: date
) -> None:
    assert get_resumption_heading(
        _build_speech_citation_row(transcript), _SITTING_DAY
    ) == _build_heading(transcript, printed_citation, printed_date)


@pytest.mark.parametrize(
    ("printed_day", "sitting_day", "printed_date"),
    (
        ("4th April", date(1956, 4, 5), date(1956, 4, 4)),
        ("30th December", date(1957, 1, 5), date(1956, 12, 30)),
        ("5th April", date(1956, 4, 5), None),
        ("6th April", date(1956, 4, 5), None),
        ("5th April", date(1956, 6, 4), date(1956, 4, 5)),
        ("4th April", date(1956, 6, 4), None),
        ("4th April, 1955", date(1956, 4, 5), date(1955, 4, 4)),
        ("31st February", date(1957, 3, 1), None),
    ),
    ids=(
        "same_year",
        "across_new_year",
        "the_sitting_day_itself",
        "the_day_after_the_sitting",
        "sixty_days_before",
        "sixty_one_days_before",
        "a_printed_year_wins",
        "no_such_day",
    ),
)
def test_a_date_with_no_year_is_that_day_in_the_sixty_days_before_the_sitting(
    printed_day: str, sitting_day: date, printed_date: Optional[date]
) -> None:
    transcript = f"Order read for resuming adjourned debate on Question [{printed_day}]"

    assert get_resumption_heading(
        _build_speech_citation_row(transcript), sitting_day
    ) == _build_heading(transcript, transcript, printed_date)


@pytest.mark.parametrize(
    "transcript",
    (
        "I said on resuming adjourned debate on [4th April] that the talks had failed.",
        "Resuming the debate on the Bill [4th April, 1956], I shall be brief.",
        "Resuming adjourned debate on Question [4th April, 1956]",
        "Debate resumed.",
        "Order read for resuming adjourned debate.",
        "Order read for resumption of debate on motion.",
        "Order read for resumption of adjourned debate on Question [5th August, l960],",
        "Order read for resumption of debate on Question [8th March, 19851.",
        "Order read for resumed consideration in Committee of Supply [2nd Allotted Day]:",
        "Order read for resumption of debate on Question [3rd Day].",
        f"Order read for resuming adjourned debate {'x' * 120}[3rd March, 1960]",
    ),
    ids=(
        "words_in_mid_speech",
        "words_opening_a_speech",
        "older_wording_with_no_order_read",
        "debate_resumed",
        "no_date",
        "no_date_in_mid_report",
        "letter_in_the_year",
        "bracket_read_as_a_digit",
        "allotted_day",
        "day_of_the_debate",
        "date_beyond_the_longest_gap",
    ),
)
def test_a_line_that_names_no_resumed_day_gives_none(transcript: str) -> None:
    assert (
        get_resumption_heading(_build_speech_citation_row(transcript), _SITTING_DAY)
        is None
    )


def test_a_repeat_heading_call_gives_equal_output() -> None:
    speech_citation_row = _build_speech_citation_row(
        "Resumption of Debate on Question [6 October 2026]"
    )

    assert get_resumption_heading(
        speech_citation_row, _SITTING_DAY
    ) == get_resumption_heading(speech_citation_row, _SITTING_DAY)


@dataclass(frozen=True)
class _ReadColumn:
    printed_citation: str
    printed_date: Optional[date]
    is_date_in_citation: bool
    column_start: int
    column_end: int


def _get_read_columns(transcript: str) -> list[_ReadColumn]:
    return [
        _ReadColumn(
            column_citation.printed_citation,
            column_citation.printed_date,
            column_citation.is_date_in_citation,
            column_citation.column_start,
            column_citation.column_end,
        )
        for column_citation in get_column_citations(
            _build_speech_citation_row(transcript)
        )
    ]


@pytest.mark.parametrize(
    ("transcript", "expected"),
    (
        (
            "the speech [Hansard, 20th July, 1960, col. 22]:",
            _ReadColumn(
                "Hansard, 20th July, 1960, col. 22", date(1960, 7, 20), True, 22, 22
            ),
        ),
        (
            "I quote from column 241, Hansard of 16th May, 1955. This",
            _ReadColumn(
                "column 241, Hansard of 16th May, 1955",
                date(1955, 5, 16),
                True,
                241,
                241,
            ),
        ),
        (
            "the corrigenda (Appendix II, Hansard, 14.3.79, cols. 657-8.) to",
            _ReadColumn(
                "Hansard, 14.3.79, cols. 657-8", date(1979, 3, 14), True, 657, 658
            ),
        ),
        (
            "contained in Hansard, Volume 30, No. I, col. 8, dated 7th May, 1970, and",
            _ReadColumn(
                "Hansard, Volume 30, No. I, col. 8, dated 7th May, 1970",
                date(1970, 5, 7),
                True,
                8,
                8,
            ),
        ),
        (
            "said on 4th March, 1974, [col. 76] that",
            _ReadColumn("4th March, 1974, [col. 76", date(1974, 3, 4), True, 76, 76),
        ),
        (
            "*Col. 1418, 27th August 2007.",
            _ReadColumn(
                "Col. 1418, 27th August 2007", date(2007, 8, 27), True, 1418, 1418
            ),
        ),
        (
            "Back on 22nd March 1976 the Minister said [Hansard, Vol. 35, cols. 765-6]:",
            _ReadColumn(
                "Hansard, Vol. 35, cols. 765-6", date(1976, 3, 22), False, 765, 766
            ),
        ),
    ),
)
def test_a_column_citation_is_read_with_its_date(
    transcript: str, expected: _ReadColumn
) -> None:
    assert _get_read_columns(transcript) == [expected]


@pytest.mark.parametrize(
    "transcript",
    (
        "I refer to the Straits Times dated 28th May, 1959, page 7, column 8:",
        "DETAILED LEVELS OF RESERVOIRS AS ON 3RD DECEMBER, 1961 (Cols 1739-1740)",
        "the report has two columns 2 metres wide",
    ),
)
def test_a_column_of_something_else_is_not_a_citation(transcript: str) -> None:
    assert _get_read_columns(transcript) == []


@pytest.mark.parametrize(
    "transcript",
    (
        "He spoke on 4th May 1960 and 5th May 1960. See Hansard, col. 12.",
        "I am reading from Hansard, Vol. 1, column 1134.",
    ),
)
def test_a_column_citation_without_one_date_has_none(transcript: str) -> None:
    assert [read.printed_date for read in _get_read_columns(transcript)] == [None]


def test_a_column_citation_of_another_body_is_marked() -> None:
    column_citations = get_column_citations(
        _build_speech_citation_row(
            "In the House of Commons, Hansard of 18th May, 1956, col. 2381, he said"
        )
    )

    assert [citation.is_other_body_named for citation in column_citations] == [True]
