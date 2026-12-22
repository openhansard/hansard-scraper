from datetime import datetime

import pytest

from enums import ReportType, SpeechKind
from services.speech import ParsedSpeech, drop_repeated_question_headers

# NOTE: the rows are trimmed from the live rows of reports 38102, 39956 and 35019, whose source HTML is not in the repo
_PIONEER_ROWS = [
    "WRITTEN ANSWER TO QUESTION",
    "_Wednesday, 16th June, 1965_",
    "ADDENDUM PIONEER INDUSTRIES (Particulars)",
    "Dr Goh Keng Swee, pursuant to his written answer to the following question on 18th November, 1964 (Official Report, 18th November, 1964, Vol. 23, No. 9, Column 765):",
    "APPENDIX TO WRITTEN ANSWER(Pages 1 - 12)",
]
_DUKE_ROWS = [
    "WRITTEN ANSWER TO QUESTION",
    "_Wednesday, 4th March, 1959_",
    "The following question for oral answer stood on the Order Paper of 4th March, 1959:-",
    "VISIT OF DUKE OF EDINBURGH (Use of Students to Line Route)",
    '"Inche AHMAD BIN IBRAHIM: To ask the Minister for Education how many',
]
_RADIO_ROWS = [
    "WRITTEN ANSWERS TO QUESTIONS",
    "RADIO AND TELEVISION PROGRAMMES (Cols 1293 - 1303)",
]


def _drop(
    transcripts: list[str],
    title: str,
    subtitle: str | None,
    sitting_date: datetime,
    report_type: ReportType = ReportType.WRITTEN_ANSWER,
) -> list[str]:
    return [
        speech.transcript
        for speech in drop_repeated_question_headers(
            [
                ParsedSpeech(
                    speaker=None, transcript=transcript, kind=SpeechKind.DOCUMENT_TEXT
                )
                for transcript in transcripts
            ],
            report_type,
            title,
            subtitle,
            sitting_date,
        )
    ]


def test_section_line_date_and_title_with_subtitle_are_dropped() -> None:
    assert (
        _drop(
            _PIONEER_ROWS,
            "ADDENDUM PIONEER INDUSTRIES",
            "(Particulars)",
            datetime(1965, 6, 16),
        )
        == _PIONEER_ROWS[3:]
    )


def test_dropping_stops_at_the_first_row_that_repeats_nothing() -> None:
    assert (
        _drop(
            _DUKE_ROWS,
            "VISIT OF DUKE OF EDINBURGH",
            "(Use of Students to Line Route)",
            datetime(1959, 3, 4),
        )
        == _DUKE_ROWS[2:]
    )


def test_title_row_with_a_column_range_stays() -> None:
    assert (
        _drop(
            _RADIO_ROWS, "RADIO AND TELEVISION PROGRAMMES", "", datetime(1975, 11, 11)
        )
        == _RADIO_ROWS[1:]
    )


def test_a_date_other_than_the_sitting_date_stays() -> None:
    assert (
        _drop(
            _PIONEER_ROWS,
            "ADDENDUM PIONEER INDUSTRIES",
            "(Particulars)",
            datetime(1965, 6, 17),
        )
        == _PIONEER_ROWS[1:]
    )


def test_rows_stay_when_every_row_would_go() -> None:
    assert (
        _drop(
            _RADIO_ROWS[:1],
            "RADIO AND TELEVISION PROGRAMMES",
            "",
            datetime(1975, 11, 11),
        )
        == _RADIO_ROWS[:1]
    )


@pytest.mark.parametrize("report_type", [ReportType.BILL, ReportType.MOTION])
def test_reports_other_than_questions_keep_their_rows(report_type: ReportType) -> None:
    assert (
        _drop(
            _PIONEER_ROWS,
            "ADDENDUM PIONEER INDUSTRIES",
            "(Particulars)",
            datetime(1965, 6, 16),
            report_type,
        )
        == _PIONEER_ROWS
    )


def test_a_report_with_a_speaker_keeps_its_rows() -> None:
    speeches = [
        ParsedSpeech(
            speaker=None,
            transcript="WRITTEN ANSWERS TO QUESTIONS",
            kind=SpeechKind.DOCUMENT_TEXT,
        ),
        ParsedSpeech(
            speaker="Dr Goh Keng Swee",
            transcript="The particulars are as follows.",
            kind=SpeechKind.SPEECH,
        ),
    ]

    assert (
        drop_repeated_question_headers(
            speeches,
            ReportType.WRITTEN_ANSWER,
            "ADDENDUM PIONEER INDUSTRIES",
            None,
            datetime(1965, 6, 16),
        )
        == speeches
    )
