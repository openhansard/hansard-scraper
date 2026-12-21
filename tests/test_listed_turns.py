from datetime import datetime
from typing import Optional

import pytest
from pydantic import ValidationError
from sqlmodel import Session, col, select

import populate.speaker_links as speaker_links_module
from crud.speech import SpeechKindRow
from database.report import Report
from database.speaker import Speaker
from database.speech import Speech
from enums import ReportType, ReportVersion, SpeechKind
from exceptions import HansardListedTurnError
from populate.speaker_links import link_speakers_by_report_ids_and_sitting_ids
from schemas.listed_turn import ListedTurn
from services.speaker_link import get_listed_turn_speaker_ids
from services.speech import get_speeches, get_start_of_speech_line
from utils.data_files import get_listed_turns, get_report_id_to_listed_turns

_SYNTHETIC_TITLE = "ADOPTION OF CHILDREN (AMENDMENT) BILL"
_MOVER_LINE = (
    "**The Minister for Home Affairs (Prof. S. Jayakumar):** Sir, I beg to move."
)
_LISTED_LINE = "Mr Jeyaretnam. Mr Deputy Speaker, Sir, I see in the Explanatory Statement that the Bill seeks to amend the Act."
_NEXT_LINE = "The Minister in his speech seemed to imply that there were a large number of these cases."
_REPLY_LINE = (
    "**The Minister for Home Affairs (Prof. S. Jayakumar):** I thank the Member."
)
_LABEL = "Mr Jeyaretnam"
_FIRST_WORDS = "Mr Jeyaretnam. Mr Deputy Speaker, Sir, I see in the Explanatory"
_AS_STORED_REPORT_IDS = frozenset(
    {
        "00069073-ZZ.00051187-ZZ_1#id007_19620628_S0002_T00021-bill#",
        "00069001-ZZ.00050165-ZZ_1#id006_19601208_S0004_T00042-budget#",
        "00069026-ZZ.00050590-ZZ_1#id014_19611120_S0003_T00101-motion#",
    }
)
_PARLIAMENT_NUMBER = 6
_SITTING_DATE = datetime(1985, 3, 29)
_MEMBER_NAME = "Lee Wei Ling"
_MISPRINTED_LABEL = "Mr Lee Wi Ling"
_MISPRINTED_LINE = "Mr Lee Wi Ling; Sir, I see in the Explanatory Statement that the Bill seeks to amend the Act."
_MISPRINTED_FIRST_WORDS = "Mr Lee Wi Ling; Sir, I see in the Explanatory Statement"


def _build_listed_turn(
    first_words: str = _FIRST_WORDS,
    printed_label: str = _LABEL,
    credited_speaker_name: Optional[str] = None,
) -> ListedTurn:
    return ListedTurn(
        report_id="bill-1#",
        first_words=first_words,
        printed_label=printed_label,
        credited_speaker_name=credited_speaker_name,
        reason="",
    )


def _parse_synthetic_report(
    paragraphs: list[str],
    listed_turns: list[ListedTurn],
    report_type: str = ReportType.BILL,
    report_version: str = ReportVersion.SPRS2,
) -> list[tuple[Optional[str], str]]:
    markdown = (
        "---  \n| Parliament No:| 6  \n---|---  \nSession No:| 1  \nVolume No:| 45  \n"
        "Sitting No:| 5  \nSitting Date:| 29-03-1985  \n"
        f"Section Name:| BILLS  \nTitle:| {_SYNTHETIC_TITLE}  \n"
        "MPs Speaking:| Mr Jeyaretnam;  \n  \n  \n****  \n  \n  \n  \n"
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
            markdown, start_of_speech_line, report_type, report_version, listed_turns
        )
    ]


def test_listed_line_starts_a_turn_with_its_printed_label_and_keeps_its_text() -> None:
    rows = _parse_synthetic_report(
        [_MOVER_LINE, _LISTED_LINE, _NEXT_LINE, _REPLY_LINE], [_build_listed_turn()]
    )

    assert [speaker for speaker, _ in rows] == [
        "The Minister for Home Affairs (Prof. S. Jayakumar)",
        _LABEL,
        _LABEL,
        "The Minister for Home Affairs (Prof. S. Jayakumar)",
    ]
    assert rows[1][1] == _LISTED_LINE


def test_unlisted_line_with_the_same_words_stays_with_the_member_who_holds_the_turn() -> (
    None
):
    rows = _parse_synthetic_report([_MOVER_LINE, _LISTED_LINE, _NEXT_LINE], [])

    assert {speaker for speaker, _ in rows} == {
        "The Minister for Home Affairs (Prof. S. Jayakumar)"
    }


def test_listed_turn_ends_where_any_other_turn_ends() -> None:
    rows = _parse_synthetic_report(
        [
            _MOVER_LINE,
            _LISTED_LINE,
            "Question put, and agreed to.",
            _NEXT_LINE,
        ],
        [_build_listed_turn()],
    )

    assert [speaker for speaker, _ in rows] == [
        "The Minister for Home Affairs (Prof. S. Jayakumar)",
        _LABEL,
        None,
        None,
    ]


def test_listed_line_opens_a_turn_when_none_is_open() -> None:
    rows = _parse_synthetic_report([_LISTED_LINE, _NEXT_LINE], [_build_listed_turn()])

    assert [speaker for speaker, _ in rows] == [_LABEL, _LABEL]


def test_listed_line_is_read_in_a_newer_system_report() -> None:
    rows = _parse_synthetic_report(
        [_MOVER_LINE, _LISTED_LINE],
        [_build_listed_turn()],
        report_version=ReportVersion.SPRS3,
    )

    assert rows[-1] == (_LABEL, _LISTED_LINE)


def test_listed_line_that_is_gone_from_the_report_raises() -> None:
    with pytest.raises(HansardListedTurnError, match="no line starts with"):
        _parse_synthetic_report([_MOVER_LINE, _NEXT_LINE], [_build_listed_turn()])


def test_listed_words_that_open_two_lines_raise() -> None:
    with pytest.raises(HansardListedTurnError, match="2 lines start with"):
        _parse_synthetic_report(
            [_MOVER_LINE, _LISTED_LINE, _NEXT_LINE, _LISTED_LINE],
            [_build_listed_turn()],
        )


def test_listed_line_the_source_now_prints_with_a_bold_label_counts_as_done() -> None:
    rows = _parse_synthetic_report(
        [
            _MOVER_LINE,
            "**Mr Jeyaretnam:** Mr Deputy Speaker, Sir, I see in the Explanatory Statement that the Bill seeks to amend the Act.",
            _NEXT_LINE,
        ],
        [_build_listed_turn()],
    )

    assert [speaker for speaker, _ in rows] == [
        "The Minister for Home Affairs (Prof. S. Jayakumar)",
        _LABEL,
        _LABEL,
    ]


def test_listed_turn_needs_first_words_that_open_with_its_label() -> None:
    with pytest.raises(ValidationError, match="do not open with the label"):
        _build_listed_turn(first_words="Mr Lee. Mr Deputy Speaker, Sir")


def test_listed_turn_needs_first_words_beyond_its_label() -> None:
    with pytest.raises(ValidationError, match="stop at the label"):
        _build_listed_turn(first_words="Mr Jeyaretnam. ")


def test_listed_turn_refuses_a_field_it_does_not_know() -> None:
    with pytest.raises(ValidationError):
        ListedTurn.model_validate(
            {
                "report_id": "bill-1#",
                "first_words": _FIRST_WORDS,
                "printed_label": _LABEL,
                "credited_speaker_name": None,
                "reason": "",
                "ordinal": 12,
            }
        )


def test_the_data_file_names_each_line_once_per_report() -> None:
    listed_turns = get_listed_turns()

    assert listed_turns
    assert len({(turn.report_id, turn.first_words) for turn in listed_turns}) == len(
        listed_turns
    )


def test_the_data_file_lists_no_line_of_the_four_rows_ruled_as_stored() -> None:
    assert not get_report_id_to_listed_turns().keys() & _AS_STORED_REPORT_IDS


def _build_speech_kind_row(
    speech_id: int,
    speaker: Optional[str],
    transcript: str,
    kind: SpeechKind = SpeechKind.SPEECH,
    speaker_id: Optional[int] = None,
) -> SpeechKindRow:
    return SpeechKindRow(
        id=speech_id,
        speaker=speaker,
        transcript=transcript,
        kind=kind,
        speaker_id=speaker_id,
    )


def test_stage_eight_credits_the_rows_of_the_turn_and_stops_at_the_next_turn() -> None:
    listed_turn = _build_listed_turn()
    speech_rows = [
        _build_speech_kind_row(1, "Mr Speaker", "Order."),
        _build_speech_kind_row(2, _LABEL, _LISTED_LINE),
        _build_speech_kind_row(3, None, "[_Laughter._]", kind=SpeechKind.CHAMBER_EVENT),
        _build_speech_kind_row(4, _LABEL, _NEXT_LINE),
        _build_speech_kind_row(5, "Mr Speaker", "Order."),
        _build_speech_kind_row(6, _LABEL, "A later turn."),
    ]

    speech_id_to_speaker_id = get_listed_turn_speaker_ids(listed_turn, speech_rows, 9)

    assert speech_id_to_speaker_id == {2: 9, 4: 9}


def test_stage_eight_keeps_a_row_that_is_already_linked() -> None:
    speech_rows = [
        _build_speech_kind_row(1, _LABEL, _LISTED_LINE, speaker_id=4),
        _build_speech_kind_row(2, _LABEL, _NEXT_LINE),
    ]

    assert get_listed_turn_speaker_ids(_build_listed_turn(), speech_rows, 9) == {2: 9}


def test_stage_eight_credits_nothing_when_no_row_opens_with_the_listed_words() -> None:
    speech_rows = [_build_speech_kind_row(1, _LABEL, _NEXT_LINE)]

    assert get_listed_turn_speaker_ids(_build_listed_turn(), speech_rows, 9) == {}


def _build_report() -> Report:
    return Report(
        volumeNo=45,
        parlNo=_PARLIAMENT_NUMBER,
        sittingNo=None,
        sittingDate=_SITTING_DATE,
        sno=1,
        original_title="report",
        title="report",
        reportId="bill-1#",
        reportType=ReportType.BILL,
        content=None,
        htmlFileName=None,
        reportVersion=ReportVersion.SPRS2,
        markdown_content=None,
    )


def _store_turn(scratch_session: Session, report: Report) -> None:
    assert report.id is not None
    for ordinal, speaker, transcript in (
        (1, _MISPRINTED_LABEL, _MISPRINTED_LINE),
        (2, _MISPRINTED_LABEL, _NEXT_LINE),
        (3, "Mr Speaker", "Order."),
    ):
        scratch_session.add(
            Speech(
                ordinal=ordinal,
                speaker=speaker,
                transcript=transcript,
                kind=SpeechKind.SPEECH,
                sitting_date=_SITTING_DATE,
                report_type=report.report_type,
                report_id=report.id,
            )
        )
    scratch_session.commit()


def _get_speaker_ids(scratch_session: Session, report: Report) -> list[Optional[int]]:
    scratch_session.expire_all()
    return [
        speech.speaker_id
        for speech in scratch_session.exec(
            select(Speech)
            .where(Speech.report_id == report.id)
            .order_by(col(Speech.ordinal))
        ).all()
    ]


def test_the_credited_name_goes_through_the_ordinary_resolver(
    scratch_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    member = Speaker(
        name=_MEMBER_NAME,
        party="WP",
        is_legislative_assembly=False,
        parliament_number=_PARLIAMENT_NUMBER,
    )
    report = _build_report()
    scratch_session.add_all([member, report])
    scratch_session.flush()
    _store_turn(scratch_session, report)
    listed_turn = _build_listed_turn(
        first_words=_MISPRINTED_FIRST_WORDS,
        printed_label=_MISPRINTED_LABEL,
        credited_speaker_name=_MEMBER_NAME,
    )
    monkeypatch.setattr(
        speaker_links_module,
        "get_report_id_to_listed_turns",
        lambda: {report.report_id: [listed_turn]},
    )
    assert report.id is not None

    link_speakers_by_report_ids_and_sitting_ids(scratch_session, [report.id], [])

    assert _get_speaker_ids(scratch_session, report) == [member.id, member.id, None]


def test_a_credited_name_the_resolver_cannot_find_raises(
    scratch_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    report = _build_report()
    scratch_session.add(report)
    scratch_session.flush()
    _store_turn(scratch_session, report)
    listed_turn = _build_listed_turn(
        first_words=_MISPRINTED_FIRST_WORDS,
        printed_label=_MISPRINTED_LABEL,
        credited_speaker_name="Nobody Atall",
    )
    monkeypatch.setattr(
        speaker_links_module,
        "get_report_id_to_listed_turns",
        lambda: {report.report_id: [listed_turn]},
    )
    assert report.id is not None

    with pytest.raises(HansardListedTurnError, match="no speaker for"):
        link_speakers_by_report_ids_and_sitting_ids(scratch_session, [report.id], [])
