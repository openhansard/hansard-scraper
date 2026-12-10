from datetime import datetime

import pytest
from sqlmodel import Session, col, select

from database.report import Report
from database.speech import Speech
from enums import ReportType, ReportVersion, SpeechKind
from exceptions import HansardUnlabelledSpeechError
from populate.speeches import populate_speeches
from schemas.unlabelled_speech import UnlabelledSpeechRange
from services.speech import ParsedSpeech, apply_unlabelled_speech_range
from utils.data_files import get_unlabelled_speech_ranges
from utils.markdown_parser import get_cleaned_report_markdown

_CHAIR = "Mr Speaker"
_MINISTER = "The Minister for Manpower (Dr Tan See Leng)"
_CREDITED_NAME = "Tan See Leng"
_OPENING_SPEECH_REPORT_ID = "00075533-WA.00070593-ZZ_1##"
_OPENING_SPEECH_CREDITED_NAME = "Gan Kim Yong"
_QUOTATION_REPORT_ID = "00069521-ZZ.00060158-ZZ_1#id006_19860801_S0004_T00051-motion#"
_QUOTATION_CREDITED_NAME = "J B Jeyaretnam"
_QUOTED_LABEL = "The Prime Minister"
_QUOTING_MEMBER = "Mr Jeyaretnam"
_NOTICE_OF_MOTION_REPORT_ID = (
    "00069100-ZZ.00051635-ZZ_1#id009_19630729_S0003_T00051-motion#"
)
_FORMER_RANGE_KEY_ROW_ID = 280
_UNLISTED_REPORT_ID = "written-answer-1#"
_WRITTEN_ANSWER_HTML = (
    f"<p><strong>{_MINISTER}</strong>:&nbsp;The Ministry has no figures.</p>"
    "<p>It will publish them next year.</p>"
)


def _build_chair_resumption() -> list[ParsedSpeech]:
    return [
        ParsedSpeech(
            speaker=_MINISTER,
            transcript="May I display some slides on the LED screens?",
            kind=SpeechKind.SPEECH,
        ),
        ParsedSpeech(speaker=_CHAIR, transcript="Yes, please.", kind=SpeechKind.SPEECH),
        ParsedSpeech(
            speaker=None,
            transcript="[_Slides were shown to hon Members._]",
            kind=SpeechKind.CHAMBER_EVENT,
        ),
        ParsedSpeech(
            speaker=_CHAIR,
            transcript="First, look at the local PMET employment.",
            kind=SpeechKind.SPEECH,
        ),
        ParsedSpeech(
            speaker=None, transcript="[_Applause._]", kind=SpeechKind.CHAMBER_EVENT
        ),
        ParsedSpeech(
            speaker=_CHAIR,
            transcript="The Motion acknowledges our anxieties.",
            kind=SpeechKind.SPEECH,
        ),
        ParsedSpeech(
            speaker=_CHAIR, transcript="Mr Leong Mun Wai.", kind=SpeechKind.SPEECH
        ),
    ]


def test_rows_in_the_range_lose_the_wrong_label() -> None:
    speech_range = UnlabelledSpeechRange(
        report_id="motion-1751#",
        speaker=_CHAIR,
        credited_speaker_name=_CREDITED_NAME,
        first_transcript_start="First, look",
        last_transcript_start="The Motion",
        reason="",
    )

    parsed_speeches = apply_unlabelled_speech_range(
        _build_chair_resumption(), speech_range
    )

    assert [
        [parsed_speech.speaker, parsed_speech.kind] for parsed_speech in parsed_speeches
    ] == [
        [_MINISTER, SpeechKind.SPEECH],
        [_CHAIR, SpeechKind.SPEECH],
        [None, SpeechKind.CHAMBER_EVENT],
        [None, SpeechKind.SPEECH],
        [None, SpeechKind.CHAMBER_EVENT],
        [None, SpeechKind.SPEECH],
        [_CHAIR, SpeechKind.SPEECH],
    ]


def test_unclassified_rows_before_the_first_speaker_become_speech() -> None:
    speeches = [
        ParsedSpeech(
            speaker=None,
            transcript="Mr Speaker, Sir, I beg to move,",
            kind=SpeechKind.UNCLASSIFIED,
        ),
        ParsedSpeech(
            speaker=None, transcript="Sir, I beg to move.", kind=SpeechKind.UNCLASSIFIED
        ),
        ParsedSpeech(
            speaker=None, transcript="Question proposed.", kind=SpeechKind.PROCEDURAL
        ),
    ]
    speech_range = UnlabelledSpeechRange(
        report_id="00075533-WA.00070593-ZZ_1##",
        speaker=None,
        credited_speaker_name=_CREDITED_NAME,
        first_transcript_start="Mr Speaker, Sir",
        last_transcript_start="Sir, I beg",
        reason="",
    )

    parsed_speeches = apply_unlabelled_speech_range(speeches, speech_range)

    assert [
        [parsed_speech.speaker, parsed_speech.kind] for parsed_speech in parsed_speeches
    ] == [
        [None, SpeechKind.SPEECH],
        [None, SpeechKind.SPEECH],
        [None, SpeechKind.PROCEDURAL],
    ]


def test_a_range_the_parse_no_longer_holds_raises() -> None:
    speech_range = UnlabelledSpeechRange(
        report_id="motion-1751#",
        speaker=_CHAIR,
        credited_speaker_name=_CREDITED_NAME,
        first_transcript_start="Second, look",
        last_transcript_start="The Motion",
        reason="",
    )

    with pytest.raises(HansardUnlabelledSpeechError):
        apply_unlabelled_speech_range(_build_chair_resumption(), speech_range)


def test_the_data_file_holds_one_range_per_report() -> None:
    speech_ranges = get_unlabelled_speech_ranges()

    assert len({speech_range.report_id for speech_range in speech_ranges}) == len(
        speech_ranges
    )


def test_the_data_file_credits_the_opening_speech_of_24248_and_leaves_42017_out() -> (
    None
):
    report_id_to_credited_name = {
        speech_range.report_id: speech_range.credited_speaker_name
        for speech_range in get_unlabelled_speech_ranges()
    }

    assert (
        report_id_to_credited_name[_OPENING_SPEECH_REPORT_ID]
        == _OPENING_SPEECH_CREDITED_NAME
    )
    assert _NOTICE_OF_MOTION_REPORT_ID not in report_id_to_credited_name


def test_the_data_file_credits_the_quoted_label_rows_of_31718_to_the_quoting_member() -> (
    None
):
    speech_range = next(
        speech_range
        for speech_range in get_unlabelled_speech_ranges()
        if speech_range.report_id == _QUOTATION_REPORT_ID
    )
    speeches = [
        ParsedSpeech(
            speaker=_QUOTING_MEMBER,
            transcript="Judges in the Subordinate Courts.",
            kind=SpeechKind.SPEECH,
        ),
        ParsedSpeech(
            speaker=_QUOTED_LABEL,
            transcript=speech_range.first_transcript_start,
            kind=SpeechKind.SPEECH,
        ),
        ParsedSpeech(
            speaker=_QUOTED_LABEL,
            transcript=speech_range.last_transcript_start,
            kind=SpeechKind.SPEECH,
        ),
        ParsedSpeech(
            speaker=_CHAIR,
            transcript="Mr Jeyaretnam, you may continue.",
            kind=SpeechKind.SPEECH,
        ),
    ]

    parsed_speeches = apply_unlabelled_speech_range(speeches, speech_range)

    assert speech_range.speaker == _QUOTED_LABEL
    assert speech_range.credited_speaker_name == _QUOTATION_CREDITED_NAME
    assert [parsed_speech.speaker for parsed_speech in parsed_speeches] == [
        _QUOTING_MEMBER,
        None,
        None,
        _CHAIR,
    ]


def test_a_report_whose_row_id_was_a_range_key_parses_without_a_range(
    scratch_session: Session,
) -> None:
    scratch_session.add(
        Report(
            id=_FORMER_RANGE_KEY_ROW_ID,
            volumeNo=10,
            parlNo=10,
            sittingNo=None,
            sittingDate=datetime(2005, 1, 17),
            sno=1,
            original_title="report",
            title="report",
            reportId=_UNLISTED_REPORT_ID,
            reportType=ReportType.WRITTEN_ANSWER,
            content=_WRITTEN_ANSWER_HTML,
            htmlFileName=None,
            reportVersion=ReportVersion.SPRS3,
            markdown_content=get_cleaned_report_markdown(
                _WRITTEN_ANSWER_HTML, ReportVersion.SPRS3
            ),
        )
    )
    scratch_session.commit()

    populate_speeches(scratch_session)

    assert [
        [speech.speaker, speech.transcript, speech.kind]
        for speech in scratch_session.exec(
            select(Speech)
            .where(Speech.report_id == _FORMER_RANGE_KEY_ROW_ID)
            .order_by(col(Speech.ordinal))
        ).all()
    ] == [
        [_MINISTER, "The Ministry has no figures.", SpeechKind.SPEECH],
        [_MINISTER, "It will publish them next year.", SpeechKind.SPEECH],
    ]
