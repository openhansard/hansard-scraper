import json
from pathlib import Path
from typing import Optional

import pytest

from database.speaker import Speaker
from enums import ReportType, ReportVersion, SpeechKind
from services.attendance import build_speaker_lookups
from services.speaker_link import resolve_speech_speaker_id
from services.speech import ParsedSpeech, get_speeches, get_start_of_speech_line
from utils.markdown_parser import get_cleaned_report_markdown

_FIXTURE_DIRECTORY = Path(__file__).parent / "fixtures"
_DAVID_SPEAKER_ID = 1405
_COLONIAL_PARLIAMENT_NUMBER = 0
_FIRST_PARLIAMENT_NUMBER = 1
_SPEAKERS = (
    Speaker(
        id=_DAVID_SPEAKER_ID,
        name="David, E.B.",
        party="Colonial Government",
        is_legislative_assembly=True,
        parliament_number=_COLONIAL_PARLIAMENT_NUMBER,
    ),
    Speaker(
        id=1369,
        name="Jumabhoy, J.M.",
        party="Labour Front",
        is_legislative_assembly=True,
        parliament_number=_COLONIAL_PARLIAMENT_NUMBER,
    ),
    Speaker(
        id=1370,
        name="Jumabhoy, R.",
        party="Independent",
        is_legislative_assembly=True,
        parliament_number=_COLONIAL_PARLIAMENT_NUMBER,
    ),
    Speaker(
        id=1354,
        name="Chew Swee Kee",
        party="Labour Front",
        is_legislative_assembly=True,
        parliament_number=_COLONIAL_PARLIAMENT_NUMBER,
    ),
    Speaker(
        id=64,
        name="Yong Nyuk Lin",
        party="People's Action Party",
        is_legislative_assembly=True,
        parliament_number=_FIRST_PARLIAMENT_NUMBER,
    ),
)
_LOOKUPS = build_speaker_lookups(list(_SPEAKERS), [])
_NAME_AND_PARLIAMENT_TO_SPEAKER_ID = {
    (speaker.name, speaker.parliament_number): speaker.id
    for speaker in _SPEAKERS
    if speaker.id is not None
}


def _read_fixture(fixture_name: str) -> dict[str, object]:
    return json.loads(
        (_FIXTURE_DIRECTORY / f"{fixture_name}.json").read_text(encoding="utf-8")
    )


def _parse_fixture(
    fixture_name: str,
    html_replacements: tuple[tuple[str, str], ...] = (),
    report_type: Optional[str] = None,
    report_version: Optional[str] = None,
) -> list[ParsedSpeech]:
    fixture = _read_fixture(fixture_name)
    html = str(fixture["html"])
    for old_text, new_text in html_replacements:
        assert old_text in html
        html = html.replace(old_text, new_text)
    parsed_report_version = report_version or str(fixture["report_version"])
    markdown = get_cleaned_report_markdown(html, parsed_report_version)
    start_of_speech_line = get_start_of_speech_line(
        markdown,
        str(fixture["title"]),
        None,
        str(fixture["original_title"]),
        str(fixture["report_type"]),
        parsed_report_version,
    )
    assert start_of_speech_line is not None
    return get_speeches(
        markdown,
        start_of_speech_line,
        report_type or str(fixture["report_type"]),
        parsed_report_version,
        [],
    )


def _resolve_label(label: str) -> Optional[int]:
    return resolve_speech_speaker_id(
        label,
        _COLONIAL_PARLIAMENT_NUMBER,
        None,
        _LOOKUPS,
        _NAME_AND_PARLIAMENT_TO_SPEAKER_ID,
    )


def test_report_40360_header_label_links_to_the_chief_secretary() -> None:
    assert _resolve_label("Mr E. B. David (Chief Secretary)") == _DAVID_SPEAKER_ID


@pytest.mark.parametrize(
    ("fixture_name", "body_name", "answerer_speaker_id"),
    [
        (
            "addendum_supplied_information_credits_the_header_minister",
            "Mr Chew Swee Kee",
            1354,
        ),
        (
            "addendum_supplied_line_glued_to_the_question_keeps_the_row",
            "Mr. J. M. Jumabhoy",
            1369,
        ),
        (
            "supplied_additional_answer_after_an_unlabelled_preface_credits_the_header_minister",
            "Mr Yong Nyuk Lin",
            64,
        ),
    ],
)
def test_addendum_header_entry_and_body_name_link_to_the_same_member(
    fixture_name: str, body_name: str, answerer_speaker_id: int
) -> None:
    speeches = _parse_fixture(fixture_name)
    answerer_label = speeches[-1].speaker

    assert answerer_label is not None
    assert _resolve_label(body_name) == answerer_speaker_id
    assert _resolve_label(answerer_label) == answerer_speaker_id


def test_supplied_answer_in_a_report_type_the_rule_does_not_read_keeps_the_asker() -> (
    None
):
    speeches = _parse_fixture(
        "supplied_answer_line_credits_the_header_minister",
        report_type=ReportType.MOTION,
    )

    assert [speech.speaker for speech in speeches] == [
        None,
        "Mr Lee Kuan Yew",
        "Mr Lee Kuan Yew",
        "Mr Lee Kuan Yew",
    ]


def test_supplied_answer_in_a_newer_system_report_keeps_the_asker() -> None:
    speeches = _parse_fixture(
        "supplied_answer_line_credits_the_header_minister",
        report_version=ReportVersion.SPRS3,
    )

    assert [speech.speaker for speech in speeches] == [
        None,
        None,
        "Mr Lee Kuan Yew",
        "Mr Lee Kuan Yew",
        "Mr Lee Kuan Yew",
    ]


@pytest.mark.parametrize(
    "header_replacement",
    [
        "",
        "Mr Yong Nyuk Lin (Minister for Education); Mr Ong Pang Boon (Minister for Health);",
    ],
    ids=["no other header entry", "two other header entries"],
)
def test_supplied_line_with_no_office_and_no_one_other_header_entry_credits_no_one(
    header_replacement: str,
) -> None:
    speeches = _parse_fixture(
        "supplied_additional_answer_after_an_unlabelled_preface_credits_the_header_minister",
        html_replacements=(
            ("Mr Yong Nyuk Lin (Minister for Education);", header_replacement),
        ),
    )

    assert [speech.kind for speech in speeches].count(SpeechKind.EDITORIAL_NOTE) == 0
    assert {speech.speaker for speech in speeches[3:]} == {
        "Inche Ahmad Jabri Bin Mohammad Akib (Southern Islands)"
    }


_SYNTHETIC_TITLE = "STREET LIGHTS AT WOODLANDS ROAD"
_SYNTHETIC_ORAL_SECTION = "ORAL ANSWERS TO QUESTIONS"


def _parse_synthetic_report(
    header: str, paragraphs: list[str], report_type: ReportType
) -> list[ParsedSpeech]:
    markdown = (
        "---  \n| Parliament No:| 1  \n---|---  \nSession No:| 1  \nVolume No:| 24  \n"
        "Sitting No:| 5  \nSitting Date:| 17-12-1965  \n"
        f"Section Name:| {_SYNTHETIC_ORAL_SECTION}  \nTitle:| {_SYNTHETIC_TITLE}  \n"
        f"MPs Speaking:| {header}  \n  \n  \n****  \n  \n  \n  \n"
        f"**{_SYNTHETIC_TITLE}**\n  \n  \n" + "  \n  \n".join(paragraphs) + "\n"
    )
    start_of_speech_line = get_start_of_speech_line(
        markdown,
        _SYNTHETIC_TITLE,
        None,
        _SYNTHETIC_TITLE,
        report_type,
        ReportVersion.SPRS2,
    )
    assert start_of_speech_line is not None
    return get_speeches(
        markdown, start_of_speech_line, report_type, ReportVersion.SPRS2, []
    )


def test_supplied_line_by_a_header_member_with_no_office_credits_no_one_else() -> None:
    speeches = _parse_synthetic_report(
        "Mr T. M. Hart; Mr R. Jumabhoy;",
        [
            "**Mr R. Jumabhoy:** asked the Financial Secretary if he will state the hard currency earnings.",
            "**Mr T. M. Hart:** pursuant to his reply supplied the following information:",
            "Official records indicate exports of M$792.1 million.",
            "There is no fixed allowance for such imports.",
        ],
        ReportType.WRITTEN_ANSWER,
    )

    assert [speech.speaker for speech in speeches] == [
        "Mr R. Jumabhoy",
        "Mr T. M. Hart",
        "Mr T. M. Hart",
        "Mr T. M. Hart",
    ]


def test_second_question_by_the_same_asker_stays_with_the_asker() -> None:
    lead_in = (
        "Pursuant to Standing Order No. 20 (2), the Minister for Law and National"
        " Development supplied the following answer:-"
    )
    speeches = _parse_synthetic_report(
        "Mr E. W. Barker (Minister for Law and National Development); Mr Ong Lian Teng;",
        [
            "**Mr Ong Lian Teng:** To ask the Minister for Law and National Development when street lights will be installed.",
            lead_in,
            '"Street lights will be installed next year."',
            "To ask the Minister for Law and National Development what sum was spent on rural roads.",
            lead_in,
            '"$207,456."',
        ],
        ReportType.WRITTEN_ANSWER,
    )
    barker = "Mr E. W. Barker (Minister for Law and National Development)"

    assert [speech.speaker for speech in speeches] == [
        "Mr Ong Lian Teng",
        None,
        barker,
        "Mr Ong Lian Teng",
        None,
        barker,
    ]


def test_member_quoting_supplied_information_keeps_the_next_paragraph() -> None:
    speeches = _parse_synthetic_report(
        "Mr Ong Pang Boon (Minister for Education); Mr Koo Young;",
        [
            "**Mr Koo Young:** To ask the Minister for Education how many schools were built in 1965.",
            "**Mr Ong Pang Boon:** Twelve, Sir.",
            "**Mr Koo Young:** Sir, last year the Ministry of Education supplied the following information:",
            "that only eight schools would be built. Why has the Minister changed his mind?",
            "**Mr Ong Pang Boon:** Plans change, Sir.",
        ],
        ReportType.ORAL_ANSWER,
    )

    assert [speech.speaker for speech in speeches] == [
        "Mr Koo Young",
        "Mr Ong Pang Boon",
        "Mr Koo Young",
        "Mr Koo Young",
        "Mr Ong Pang Boon",
    ]


def test_member_row_opening_with_the_ministry_supplied_keeps_the_speaker() -> None:
    speeches = _parse_synthetic_report(
        "Mr Ong Pang Boon (Minister for Education); Mr Koo Young;",
        [
            "**Mr Koo Young:** To ask the Minister for Education how many schools were built in 1965.",
            "**Mr Ong Pang Boon:** Twelve, Sir.",
            "**Mr Koo Young:** The Ministry has not yet supplied the following information which I asked for in March.",
            "Will the Minister now give it to the House?",
            "**Mr Ong Pang Boon:** I will, Sir.",
        ],
        ReportType.ORAL_ANSWER,
    )

    assert [(speech.speaker, speech.kind) for speech in speeches] == [
        ("Mr Koo Young", SpeechKind.SPEECH),
        ("Mr Ong Pang Boon", SpeechKind.SPEECH),
        ("Mr Koo Young", SpeechKind.SPEECH),
        ("Mr Koo Young", SpeechKind.SPEECH),
        ("Mr Ong Pang Boon", SpeechKind.SPEECH),
    ]
