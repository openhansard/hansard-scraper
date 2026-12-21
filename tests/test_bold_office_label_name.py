import pytest

from enums import ReportType, ReportVersion
from services.speech import get_speeches, get_start_of_speech_line

_SYNTHETIC_TITLE = "HOSPITAL PRICES"
_MINISTER_OFFICE = "The Minister for Health"
_MINISTER_LABEL = "The Minister for Health (Mr Khaw Boon Wan)"
_ASKER_LINE = (
    "**Mr Siew Kum Hong** asked the Minister for Health how hospitals set prices."
)


def _parse_synthetic_report(
    paragraphs: list[str], report_version: ReportVersion = ReportVersion.SPRS2
) -> list[tuple[str | None, str]]:
    markdown = (
        "---  \n| Parliament No:| 11  \n---|---  \nSession No:| 1  \nVolume No:| 82  \n"
        "Sitting No:| 5  \nSitting Date:| 28-02-2007  \n"
        f"Section Name:| ORAL ANSWERS TO QUESTIONS  \nTitle:| {_SYNTHETIC_TITLE}  \n"
        "MPs Speaking:| Mr Khaw Boon Wan (Minister for Health); Mr Siew Kum Hong;  \n"
        f"  \n  \n****  \n  \n  \n  \n**{_SYNTHETIC_TITLE}**\n  \n  \n"
        + "  \n  \n".join(paragraphs)
        + "\n"
    )
    start_of_speech_line = get_start_of_speech_line(
        markdown,
        _SYNTHETIC_TITLE,
        None,
        _SYNTHETIC_TITLE,
        ReportType.ORAL_ANSWER,
        report_version,
    )
    assert start_of_speech_line is not None
    return [
        (speech.speaker, speech.transcript)
        for speech in get_speeches(
            markdown, start_of_speech_line, ReportType.ORAL_ANSWER, report_version, []
        )
    ]


def test_name_bracket_outside_the_bold_office_joins_the_label() -> None:
    rows = _parse_synthetic_report(
        [
            _ASKER_LINE,
            f"**{_MINISTER_OFFICE}** (**Mr Khaw Boon Wan**): Mr Speaker, Sir, prices follow cost.",
            "The subsidy policy sets the rest.",
        ]
    )

    assert rows[1:] == [
        (
            _MINISTER_LABEL,
            "(Mr Khaw Boon Wan): Mr Speaker, Sir, prices follow cost.",
        ),
        (_MINISTER_LABEL, "The subsidy policy sets the rest."),
    ]


def test_bold_office_label_that_holds_its_name_bracket_keeps_its_label() -> None:
    rows = _parse_synthetic_report(
        [
            _ASKER_LINE,
            f"**{_MINISTER_LABEL}:** Mr Speaker, Sir, prices follow cost.",
        ]
    )

    assert rows[1] == (_MINISTER_LABEL, "Mr Speaker, Sir, prices follow cost.")


@pytest.mark.parametrize(
    "text_after_label",
    [
        "(a) the prices follow cost.",
        "(Mr Khaw Boon Wan) Mr Speaker, Sir, prices follow cost.",
    ],
    ids=["a bracket that holds no name", "a name bracket with no colon"],
)
def test_bracket_after_a_bold_office_that_does_not_name_a_member_is_left_alone(
    text_after_label: str,
) -> None:
    rows = _parse_synthetic_report(
        [_ASKER_LINE, f"**{_MINISTER_OFFICE}:** {text_after_label}"]
    )

    assert rows[1] == (_MINISTER_OFFICE, text_after_label)


def test_name_bracket_outside_a_bold_office_is_left_alone_in_a_newer_report() -> None:
    rows = _parse_synthetic_report(
        [
            _ASKER_LINE,
            f"**{_MINISTER_OFFICE}** (**Mr Khaw Boon Wan**): Mr Speaker, Sir, prices follow cost.",
        ],
        report_version=ReportVersion.SPRS3,
    )

    assert _MINISTER_LABEL not in {speaker for speaker, _ in rows}
