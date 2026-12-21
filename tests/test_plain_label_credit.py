import pytest

from enums import ReportType, ReportVersion
from services.speech import get_speeches, get_start_of_speech_line

_SYNTHETIC_TITLE = "STREET LIGHTS AT WOODLANDS ROAD"
_ORAL_SECTION = "ORAL ANSWERS TO QUESTIONS"
_ASKER_LINE = "**Mr S. V. Lingam** asked the Minister for Home Affairs when street lights will be installed."
_PLAIN_LABEL_LINE = "Dr Toh Chin Chye : Street lights will be installed next year."
_PLAIN_LABEL_ROWS = [
    "Mr S. V. Lingam",
    "Dr Toh Chin Chye",
    "Dr Toh Chin Chye",
]


def _parse_synthetic_report(
    paragraphs: list[str],
    report_type: ReportType = ReportType.ORAL_ANSWER,
    report_version: ReportVersion = ReportVersion.SPRS2,
) -> list[tuple[str | None, str]]:
    markdown = (
        "---  \n| Parliament No:| 1  \n---|---  \nSession No:| 1  \nVolume No:| 24  \n"
        "Sitting No:| 5  \nSitting Date:| 17-12-1965  \n"
        f"Section Name:| {_ORAL_SECTION}  \nTitle:| {_SYNTHETIC_TITLE}  \n"
        "MPs Speaking:| Dr Toh Chin Chye; Mr S. V. Lingam;  \n  \n  \n****  \n  \n  \n  \n"
        f"**{_SYNTHETIC_TITLE}**\n  \n  \n" + "  \n  \n".join(paragraphs) + "\n"
    )
    start_of_speech_line = get_start_of_speech_line(
        markdown,
        _SYNTHETIC_TITLE,
        None,
        _SYNTHETIC_TITLE,
        report_type,
        report_version,
    )
    assert start_of_speech_line is not None
    return [
        (speech.speaker, speech.transcript)
        for speech in get_speeches(
            markdown, start_of_speech_line, report_type, report_version, []
        )
    ]


def test_plain_label_gives_its_row_and_the_next_to_the_named_member() -> None:
    rows = _parse_synthetic_report(
        [_ASKER_LINE, _PLAIN_LABEL_LINE, "The lights cost $5,000 each."]
    )

    assert [speaker for speaker, _ in rows] == _PLAIN_LABEL_ROWS
    assert rows[1][1] == _PLAIN_LABEL_LINE


def test_plain_label_is_read_in_a_written_answer_that_was_not_available() -> None:
    rows = _parse_synthetic_report(
        [_ASKER_LINE, _PLAIN_LABEL_LINE],
        report_type=ReportType.WRITTEN_ANSWER_NOT_AVAILABLE,
    )

    assert [speaker for speaker, _ in rows] == _PLAIN_LABEL_ROWS[:2]


@pytest.mark.parametrize(
    ("report_type", "report_version"),
    [
        (ReportType.MOTION, ReportVersion.SPRS2),
        (ReportType.ORAL_ANSWER, ReportVersion.SPRS3),
    ],
    ids=["a report type the rule does not read", "a newer-system report"],
)
def test_plain_label_is_not_read_outside_older_system_question_reports(
    report_type: ReportType, report_version: ReportVersion
) -> None:
    rows = _parse_synthetic_report(
        [_ASKER_LINE, _PLAIN_LABEL_LINE],
        report_type=report_type,
        report_version=report_version,
    )

    assert "Dr Toh Chin Chye" not in {speaker for speaker, _ in rows}


def test_plain_label_naming_the_member_who_holds_the_turn_keeps_the_printed_label() -> (
    None
):
    rows = _parse_synthetic_report(
        [
            "**Mr S. V. Lingam (Jalan Besar)** asked the Minister for Home Affairs when street lights will be installed.",
            "Mr Lingam: Is the Minister aware that the road is dark?",
        ]
    )

    assert {speaker for speaker, _ in rows} == {"Mr S. V. Lingam (Jalan Besar)"}


def test_plain_label_printed_before_any_turn_is_open_gives_no_speaker() -> None:
    rows = _parse_synthetic_report(
        [_PLAIN_LABEL_LINE, _ASKER_LINE, "**Dr Toh Chin Chye:** Next year."]
    )

    assert rows[0] == (None, _PLAIN_LABEL_LINE)
    assert [speaker for speaker, _ in rows[1:]] == [
        "Mr S. V. Lingam",
        "Dr Toh Chin Chye",
    ]


def test_plain_label_after_a_turn_ending_line_gives_no_speaker() -> None:
    rows = _parse_synthetic_report(
        [
            _ASKER_LINE,
            "Question put, and agreed to.",
            _PLAIN_LABEL_LINE,
        ]
    )

    assert rows[-1] == (None, _PLAIN_LABEL_LINE)


@pytest.mark.parametrize(
    "line",
    [
        "Dr Toh Chin Chye: To ask the Minister for Home Affairs when street lights will be installed.",
        "Mr Low Thia Khiang also echoes some of these sentiments: whether or not lights are needed.",
        "Mr Tan, the Minister for Finance: Street lights will be installed next year.",
        "The Member for the Constituency of Tanjong Pagar in the Legislative Assembly Now Present (Mr Tan Cheng Bock): Next year.",
        "The Chief Minister, Mr. Lim Yew Hock: 5,201 00",
    ],
    ids=[
        "question text under a member's name",
        "a sentence with a lowercase verb before the colon",
        "a comma outside the brackets",
        "an office of more than twelve words",
        "a table heading with a comma",
    ],
)
def test_line_that_is_not_a_label_keeps_the_member_who_holds_the_turn(
    line: str,
) -> None:
    rows = _parse_synthetic_report([_ASKER_LINE, line])

    assert rows[-1] == ("Mr S. V. Lingam", line)
