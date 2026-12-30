from dataclasses import replace
from datetime import datetime
from typing import Optional

from crud.bill_stage_line import BillStageLineRow
from crud.office_printed_range import OfficePrintedRangeRow
from crud.speech import SpeechOrdinalKindRow
from database.speaker import Speaker
from enums import (
    BillStage,
    MoveClass,
    PutForwardKind,
    PutForwardRole,
    PutForwardRule,
    SpeechKind,
)
from services.attendance import build_speaker_lookups
from services.office_holder import (
    build_office_holder_index,
    get_ministerial_speaker_ids,
    get_office_holder_speaker_ids,
)
from services.printed_member import ReportContext, SpeakerResolution, is_chair_label
from services.put_forward import (
    get_also_named_names,
    get_move_class,
    read_adjournment_matter_credit,
    read_first_reading_credits,
    read_motion_credits,
    read_second_reading_mover_credit,
)

_PARLIAMENT_NUMBER = 14
_SITTING_DATE = datetime(2020, 3, 6)
_ALEX_YAM_ID = 1
_YEO_GUAT_KWANG_ID = 2
_GAN_THIAM_POH_ID = 3
_LOUIS_NG_ID = 4
_MINISTER_FOR_LAW_ID = 5
_STAND_IN_ID = 6
_SPEAKER_ID = 7
_MINISTER_FOR_HEALTH_ID = 8
_HAZEL_POA_ID = 9
_SPEAKER_NAMES = {
    _ALEX_YAM_ID: "Alex Yam",
    _YEO_GUAT_KWANG_ID: "Yeo Guat Kwang",
    _GAN_THIAM_POH_ID: "Gan Thiam Poh",
    _LOUIS_NG_ID: "Louis Ng Kok Kwang",
    _MINISTER_FOR_LAW_ID: "Edwin Tong Chun Fai",
    _STAND_IN_ID: "Eric Chua",
    _SPEAKER_ID: "Tan Chuan-Jin",
    _MINISTER_FOR_HEALTH_ID: "Ong Ye Kung",
    _HAZEL_POA_ID: "Hazel Poa",
}


def _build_speaker_resolution() -> SpeakerResolution:
    speakers = [
        Speaker(
            id=speaker_id,
            name=name,
            party="",
            parliament_number=_PARLIAMENT_NUMBER,
            is_legislative_assembly=False,
        )
        for speaker_id, name in _SPEAKER_NAMES.items()
    ]
    office_printed_range_rows = [
        OfficePrintedRangeRow(
            1,
            _MINISTER_FOR_LAW_ID,
            "Minister for Law",
            1,
            datetime(2020, 1, 1),
            datetime(2021, 1, 1),
        ),
        OfficePrintedRangeRow(
            2,
            _MINISTER_FOR_HEALTH_ID,
            "Minister for Health",
            1,
            datetime(2020, 1, 1),
            datetime(2021, 1, 1),
        ),
    ]
    return SpeakerResolution(
        build_speaker_lookups(speakers, []),
        {
            (speaker.name, _PARLIAMENT_NUMBER): speaker_id
            for speaker_id, speaker in zip(_SPEAKER_NAMES, speakers, strict=True)
        },
        build_office_holder_index(
            office_printed_range_rows,
            {"Minister for Law": ["Law"], "Minister for Health": ["Health"]},
            ["Law", "Health"],
        ),
        {},
        {},
    )


def _build_context(title: str = "A TITLE") -> ReportContext:
    return ReportContext("report#", _PARLIAMENT_NUMBER, _SITTING_DATE, title)


def _build_row(
    ordinal: int,
    transcript: str,
    speaker: Optional[str] = None,
    speaker_id: Optional[int] = None,
    kind: SpeechKind = SpeechKind.SPEECH,
) -> SpeechOrdinalKindRow:
    return SpeechOrdinalKindRow(1, ordinal, kind, speaker, speaker_id, transcript)


def _build_stage_line(
    stage: BillStage, ordinal: int, printed_text: str
) -> BillStageLineRow:
    return BillStageLineRow(1, stage, printed_text, ordinal, "report#")


def test_a_chair_label_is_not_a_member() -> None:
    assert is_chair_label("Mr Speaker")
    assert is_chair_label("The Deputy Speaker")
    assert not is_chair_label("Mr Louis Ng Kok Kwang (Nee Soon)")
    assert not is_chair_label(None)


def test_a_motion_credits_the_member_who_moved_it() -> None:
    rows = [
        _build_row(
            1,
            "Mr Speaker, Sir, I beg to move, That this House urges the Government to review the matter.",
            "Mr Louis Ng Kok Kwang (Nee Soon)",
            _LOUIS_NG_ID,
        )
    ]

    credits = read_motion_credits(
        rows, _build_context("A MOTION"), _build_speaker_resolution(), False
    )

    assert [
        (credit.kind, credit.role, credit.rule, credit.speaker_id, credit.ordinal)
        for credit in credits
    ] == [
        (
            PutForwardKind.MOTION,
            PutForwardRole.MOVER,
            PutForwardRule.SPEECH_LINK,
            _LOUIS_NG_ID,
            1,
        )
    ]


def test_a_motion_whose_mover_has_no_label_still_credits_the_linked_speaker() -> None:
    rows = [
        _build_row(1, "Mr Speaker, Sir, I beg to move,", None, _ALEX_YAM_ID),
        _build_row(
            2,
            "'That the following Address in reply to the Speech of the President be agreed to:-",
            None,
            _ALEX_YAM_ID,
        ),
    ]

    credits = read_motion_credits(
        rows,
        _build_context("DEBATE ON PRESIDENT'S ADDRESS"),
        _build_speaker_resolution(),
        False,
    )

    assert [(credit.printed_name, credit.speaker_id) for credit in credits] == [
        ("", _ALEX_YAM_ID)
    ]


def test_a_motion_also_in_the_names_of_others_credits_them_but_not_the_mover_twice() -> (
    None
):
    rows = [
        _build_row(
            1,
            "Mr Speaker, Sir, I beg to move, That this House supports the work.",
            "Mr Alex Yam",
            _ALEX_YAM_ID,
        ),
        _build_row(
            2,
            "*_The Motion also stood in the names of Mr Alex Yam and Mr Gan Thiam Poh on the Order Paper._",
            None,
            None,
            SpeechKind.PROCEDURAL,
        ),
    ]

    credits = read_motion_credits(
        rows, _build_context("A MOTION"), _build_speaker_resolution(), False
    )

    assert [(credit.role, credit.speaker_id) for credit in credits] == [
        (PutForwardRole.MOVER, _ALEX_YAM_ID),
        (PutForwardRole.ALSO_NAMED, _GAN_THIAM_POH_ID),
    ]


def test_an_amendment_mover_is_not_credited() -> None:
    rows = [
        _build_row(
            1,
            'Sir, I beg to move, That the motion be amended by leaving out all the words after "That" and substituting the following.',
            "Mr Louis Ng Kok Kwang (Nee Soon)",
            _LOUIS_NG_ID,
        )
    ]

    assert (
        read_motion_credits(
            rows, _build_context("A MOTION"), _build_speaker_resolution(), False
        )
        == []
    )


def test_a_resumed_debate_is_not_credited() -> None:
    rows = [
        _build_row(1, "Debate resumed.", None, None, SpeechKind.PROCEDURAL),
        _build_row(
            2,
            "Sir, I beg to move, That this House urges the Government to review the matter.",
            "Mr Louis Ng Kok Kwang (Nee Soon)",
            _LOUIS_NG_ID,
        ),
    ]

    assert (
        read_motion_credits(
            rows, _build_context("A MOTION"), _build_speaker_resolution(), False
        )
        == []
    )


def test_a_report_that_continues_a_debate_is_not_credited_for_a_late_move() -> None:
    long_speech = "x" * 200
    rows = [
        _build_row(1, long_speech, "Mr Alex Yam", _ALEX_YAM_ID),
        _build_row(2, long_speech, "Mr Gan Thiam Poh", _GAN_THIAM_POH_ID),
        _build_row(3, long_speech, "Mr Yeo Guat Kwang", _YEO_GUAT_KWANG_ID),
        _build_row(
            4,
            "Sir, I beg to move the Motion.",
            "Mr Louis Ng Kok Kwang (Nee Soon)",
            _LOUIS_NG_ID,
        ),
    ]

    assert (
        read_motion_credits(
            rows, _build_context("A MOTION"), _build_speaker_resolution(), False
        )
        == []
    )


def test_a_move_after_the_movers_own_long_speech_is_still_the_opening_move() -> None:
    long_speech = "x" * 200
    rows = [
        _build_row(1, long_speech, "Mr Louis Ng Kok Kwang (Nee Soon)", _LOUIS_NG_ID),
        _build_row(2, long_speech, "Mr Louis Ng Kok Kwang", _LOUIS_NG_ID),
        _build_row(3, long_speech, "Mr Louis Ng", _LOUIS_NG_ID),
        _build_row(4, "Sir, I beg to move the Motion.", "Mr Louis Ng", _LOUIS_NG_ID),
    ]

    credits = read_motion_credits(
        rows, _build_context("A MOTION"), _build_speaker_resolution(), False
    )

    assert [credit.speaker_id for credit in credits] == [_LOUIS_NG_ID]


def test_a_motion_opened_with_i_rise_to_move_credits_the_mover() -> None:
    rows = [
        _build_row(
            1,
            "Mr Speaker, Sir, I rise to move the motion standing in my name, namely, That this House approves the draft order.",
            "Mr Louis Ng Kok Kwang (Nee Soon)",
            _LOUIS_NG_ID,
        )
    ]

    credits = read_motion_credits(
        rows, _build_context("A MOTION"), _build_speaker_resolution(), False
    )

    assert [(credit.role, credit.speaker_id) for credit in credits] == [
        (PutForwardRole.MOVER, _LOUIS_NG_ID)
    ]


def test_a_cut_to_a_head_of_the_estimates_is_an_amendment_and_credits_no_motion() -> (
    None
):
    rows = [
        _build_row(
            1,
            "Mr Chairman, I beg to move, That the total sum to be allocated for Head X of the Estimates be reduced by $100.",
            "Mr Louis Ng Kok Kwang (Nee Soon)",
            _LOUIS_NG_ID,
        )
    ]

    assert (
        get_move_class(
            "That the total sum to be allocated for Head X of the Estimates be reduced by $100.",
            "Committee of Supply",
        )
        == MoveClass.AMENDMENT
    )
    assert (
        read_motion_credits(
            rows, _build_context("A MOTION"), _build_speaker_resolution(), False
        )
        == []
    )


def test_a_debate_on_a_committee_of_privileges_report_is_a_motion_for_debate() -> None:
    assert (
        get_move_class(
            'the First Motion standing in my name on today\'s Order Paper titled "Committee of Privileges Report (Recommendations in respect of Ms Raeesah Khan)".',
            "Committee of Privileges Report",
        )
        == MoveClass.MOTION_FOR_DEBATE
    )


def test_a_motion_that_refers_a_complaint_to_the_committee_of_privileges_is_house_business() -> (
    None
):
    assert (
        get_move_class(
            "That the complaint made by the Member be referred to the Committee of Privileges.",
            "Complaint of Breach of Privilege",
        )
        == MoveClass.HOUSE_BUSINESS
    )


def test_a_motion_under_a_standing_order_after_a_statement_is_not_a_continuation() -> (
    None
):
    long_speech = "x" * 200
    rows = [
        _build_row(1, long_speech, "Mr Alex Yam", _ALEX_YAM_ID),
        _build_row(2, long_speech, "Mr Alex Yam", _ALEX_YAM_ID),
        _build_row(3, long_speech, "Mr Alex Yam", _ALEX_YAM_ID),
        _build_row(
            4,
            "Pursuant to Standing Order No. 44, I beg to move,",
            "Mr Louis Ng Kok Kwang (Nee Soon)",
            _LOUIS_NG_ID,
        ),
        _build_row(
            5,
            "That the Proposal be considered by Parliament.",
            "Mr Louis Ng Kok Kwang (Nee Soon)",
            _LOUIS_NG_ID,
        ),
    ]

    credits = read_motion_credits(
        rows, _build_context("A STATEMENT"), _build_speaker_resolution(), False
    )

    assert [(credit.role, credit.speaker_id) for credit in credits] == [
        (PutForwardRole.MOVER, _LOUIS_NG_ID)
    ]


def test_a_closing_move_that_the_chair_restates_under_a_standing_order_is_not_a_second_motion() -> (
    None
):
    rows = [
        _build_row(
            1, "Mr Deputy Speaker, Sir, I beg to move.", None, _MINISTER_FOR_HEALTH_ID
        ),
        _build_row(
            2,
            'The Question is, "That Parliament approves the financial policy of the Government." In accordance with paragraph (1) of Standing Order No. 84, the debate now stands adjourned.',
            "Mr Deputy Speaker",
            _SPEAKER_ID,
        ),
    ]

    assert (
        read_motion_credits(
            rows, _build_context("A BUDGET"), _build_speaker_resolution(), False
        )
        == []
    )


def test_a_motion_moved_in_the_name_of_a_minister_credits_the_minister_and_stores_the_stand_in() -> (
    None
):
    rows = [
        _build_row(
            1,
            "Sir, I rise to move Motion No. 3 on the Order Paper in the name of the Minister for Law, namely,",
            "The Minister of State for Law (Prof. S. Jayakumar)",
            _STAND_IN_ID,
        )
    ]

    credits = read_motion_credits(
        rows, _build_context("A MOTION"), _build_speaker_resolution(), False
    )

    assert [(credit.role, credit.speaker_id) for credit in credits] == [
        (PutForwardRole.MOVER, _MINISTER_FOR_LAW_ID),
        (PutForwardRole.STAND_IN, _STAND_IN_ID),
    ]


def test_a_footnote_that_says_the_motion_also_stood_in_the_names_of_others_is_not_an_on_behalf_of() -> (
    None
):
    rows = [
        _build_row(
            1,
            "Sir, I beg to move, That this House approves the draft order. The motion also stood in the name of Mr Alex Yam.",
            "Mr Louis Ng Kok Kwang (Nee Soon)",
            _LOUIS_NG_ID,
        )
    ]

    credits = read_motion_credits(
        rows, _build_context("A MOTION"), _build_speaker_resolution(), False
    )

    assert [(credit.role, credit.on_behalf_of) for credit in credits] == [
        (PutForwardRole.MOVER, None)
    ]


def test_a_bare_move_after_the_same_members_house_business_move_is_not_a_motion() -> (
    None
):
    rows = [
        _build_row(
            1,
            "Mr Speaker, I beg to move the motion standing in my name. That Standing Orders be amended as recommended.",
            "Mr Louis Ng Kok Kwang (Nee Soon)",
            _LOUIS_NG_ID,
        ),
        _build_row(
            2, "Sir, I beg to move.", "Mr Louis Ng Kok Kwang (Nee Soon)", _LOUIS_NG_ID
        ),
        _build_row(3, "Question proposed.", None, None, SpeechKind.PROCEDURAL),
    ]

    assert (
        read_motion_credits(
            rows, _build_context("A MOTION"), _build_speaker_resolution(), False
        )
        == []
    )


def test_a_report_that_opens_with_an_amendment_credits_no_later_move() -> None:
    rows = [
        _build_row(
            1,
            "Sir, I beg to move, That the sum to be allocated for Head 4 be reduced by $10.",
            "Mr Louis Ng Kok Kwang (Nee Soon)",
            _LOUIS_NG_ID,
        ),
        _build_row(
            2, "Sir, I beg to move, That the Committee do now report.", "Mr Alex Yam"
        ),
    ]

    assert (
        read_motion_credits(
            rows, _build_context("A MOTION"), _build_speaker_resolution(), False
        )
        == []
    )


def test_a_minister_adjourning_the_debate_is_not_a_mover() -> None:
    rows = [
        _build_row(
            1,
            "Mr Speaker, Sir, I beg to move, That the debate be now adjourned.",
            "The Minister for Health (Mr Ong Ye Kung)",
            _MINISTER_FOR_HEALTH_ID,
        )
    ]

    assert (
        read_motion_credits(
            rows, _build_context("A MOTION"), _build_speaker_resolution(), False
        )
        == []
    )


def test_a_move_to_adjourn_the_house_is_house_business() -> None:
    rows = [
        _build_row(
            1,
            "Mr Speaker, Sir, I beg to move, That Parliament do now adjourn.",
            "The Leader of the House (Mr Edwin Tong Chun Fai)",
            _MINISTER_FOR_LAW_ID,
        )
    ]

    assert (
        read_motion_credits(
            rows, _build_context("ADJOURNMENT"), _build_speaker_resolution(), False
        )
        == []
    )


def test_a_beg_to_move_inside_a_quotation_is_not_a_move() -> None:
    rows = [
        _build_row(
            1,
            'The Minister said, "I beg to move, That this House urges the Government to act." That was in 1965.',
            "Mr Louis Ng Kok Kwang (Nee Soon)",
            _LOUIS_NG_ID,
        )
    ]

    assert (
        read_motion_credits(
            rows, _build_context("A MOTION"), _build_speaker_resolution(), False
        )
        == []
    )


def test_a_motion_moved_for_a_minister_credits_the_minister_and_stores_the_stand_in() -> (
    None
):
    rows = [
        _build_row(
            1,
            "Mr Speaker, Sir, I beg to move, on behalf of the Minister for Law, That this House approves the draft order.",
            "The Minister of State for Law (Prof. S. Jayakumar)",
            _STAND_IN_ID,
        )
    ]

    credits = read_motion_credits(
        rows, _build_context("A MOTION"), _build_speaker_resolution(), False
    )

    assert [
        (credit.role, credit.rule, credit.speaker_id, credit.on_behalf_of)
        for credit in credits
    ] == [
        (
            PutForwardRole.MOVER,
            PutForwardRule.OFFICE_ON_DATE,
            _MINISTER_FOR_LAW_ID,
            None,
        ),
        (
            PutForwardRole.STAND_IN,
            PutForwardRule.SPEECH_LINK,
            _STAND_IN_ID,
            "the Minister for Law",
        ),
    ]


def test_a_motion_moved_for_a_committee_keeps_the_mover_and_records_the_words() -> None:
    rows = [
        _build_row(
            1,
            "Mr Speaker, Sir, I beg to move, on behalf of the Government Parliamentary Committee for Health, That this House notes the report.",
            "Mr Louis Ng Kok Kwang (Nee Soon)",
            _LOUIS_NG_ID,
        )
    ]

    credits = read_motion_credits(
        rows, _build_context("A MOTION"), _build_speaker_resolution(), False
    )

    assert [
        (credit.role, credit.speaker_id, credit.on_behalf_of) for credit in credits
    ] == [
        (
            PutForwardRole.MOVER,
            _LOUIS_NG_ID,
            "the Government Parliamentary Committee for Health",
        )
    ]


def test_a_leave_motion_is_stored_only_when_no_first_reading_line_exists() -> None:
    rows = [
        _build_row(
            1,
            "Mr Speaker, Sir, I beg to move, That leave be given to introduce a Bill intituled An Act to amend the Parliamentary Elections Act.",
            "Ms Hazel Poa (Non-Constituency Member)",
            _HAZEL_POA_ID,
        )
    ]
    speaker_resolution = _build_speaker_resolution()

    without_first_reading = read_motion_credits(
        rows, _build_context(), speaker_resolution, False
    )
    with_first_reading = read_motion_credits(
        rows, _build_context(), speaker_resolution, True
    )

    assert [(credit.kind, credit.speaker_id) for credit in without_first_reading] == [
        (PutForwardKind.LEAVE_MOTION, _HAZEL_POA_ID)
    ]
    assert with_first_reading == []


def test_the_footnote_names_are_split_and_the_order_paper_words_are_dropped() -> None:
    rows = [
        _build_row(1, "Sir, I beg to move, That this House notes the report."),
        _build_row(
            2,
            "*_The Motion also stood in the names of Mr Edward Chia Bing Hui, Mr Jackson Lam, Ms Poh Li San and Ms Yeo Wan Ling on the Order Paper_.",
            None,
            None,
            SpeechKind.PROCEDURAL,
        ),
    ]

    assert get_also_named_names(rows, 0) == [
        "Mr Edward Chia Bing Hui",
        "Mr Jackson Lam",
        "Ms Poh Li San",
        "Ms Yeo Wan Ling",
    ]


def test_an_adjournment_matter_credits_the_member_who_raised_it_not_the_minister() -> (
    None
):
    rows = [
        _build_row(
            1,
            "Mr Speaker, Sir, I beg to move, That Parliament do now adjourn.",
            "The Minister for Health (Mr Ong Ye Kung)",
            _MINISTER_FOR_HEALTH_ID,
        ),
        _build_row(
            2,
            "Mr Louis Ng Kok Kwang (Nee Soon): Mr Speaker, I would like to declare my interest.",
            "Mr Louis Ng Kok Kwang (Nee Soon)",
            _LOUIS_NG_ID,
        ),
        _build_row(
            3,
            "The Minister replies.",
            "The Minister for Health (Mr Ong Ye Kung)",
            _MINISTER_FOR_HEALTH_ID,
        ),
    ]
    speaker_resolution = _build_speaker_resolution()

    credits = read_adjournment_matter_credit(
        rows,
        _build_context("A MATTER"),
        speaker_resolution,
        get_ministerial_speaker_ids(
            _SITTING_DATE, speaker_resolution.office_holder_index
        ),
    )

    assert [(credit.kind, credit.speaker_id, credit.ordinal) for credit in credits] == [
        (PutForwardKind.ADJOURNMENT_MATTER, _LOUIS_NG_ID, 2)
    ]


def test_a_first_reading_credits_the_printed_presenter() -> None:
    rows = [_build_row(1, "x", None, None, SpeechKind.PROCEDURAL)]
    stage_line = _build_stage_line(
        BillStage.FIRST_READING,
        1,
        '"to amend the Penal Code", presented by Mr Louis Ng Kok Kwang (Nee Soon); read the First time, to be read a Second time on the next available Sitting of Parliament, and to be printed.',
    )

    credits = read_first_reading_credits(
        stage_line, rows, _build_context(), _build_speaker_resolution()
    )

    assert [
        (credit.kind, credit.role, credit.rule, credit.speaker_id) for credit in credits
    ] == [
        (
            PutForwardKind.BILL,
            PutForwardRole.MOVER,
            PutForwardRule.PRINTED_NAME,
            _LOUIS_NG_ID,
        )
    ]


def test_a_bill_presented_for_a_minister_credits_the_minister_and_stores_the_stand_in() -> (
    None
):
    rows = [_build_row(1, "x", None, None, SpeechKind.PROCEDURAL)]
    stage_line = _build_stage_line(
        BillStage.FIRST_READING,
        1,
        '"to provide for the regulation of social residential homes", presented by Mr Eric Chua on behalf of the Minister for Law, read the First time; to be read a Second time on the next available Sitting of Parliament, and to be printed.',
    )

    credits = read_first_reading_credits(
        stage_line, rows, _build_context(), _build_speaker_resolution()
    )

    assert [
        (credit.role, credit.rule, credit.speaker_id, credit.on_behalf_of)
        for credit in credits
    ] == [
        (
            PutForwardRole.MOVER,
            PutForwardRule.OFFICE_ON_DATE,
            _MINISTER_FOR_LAW_ID,
            None,
        ),
        (
            PutForwardRole.STAND_IN,
            PutForwardRule.PRINTED_NAME,
            _STAND_IN_ID,
            "the Minister for Law",
        ),
    ]


def test_a_bill_presented_by_the_minister_it_is_presented_for_stores_no_stand_in() -> (
    None
):
    rows = [_build_row(1, "x", None, None, SpeechKind.PROCEDURAL)]
    stage_line = _build_stage_line(
        BillStage.FIRST_READING,
        1,
        '"to provide for the regulation of social residential homes", presented by Mr Edwin Tong Chun Fai on behalf of the Minister for Law, read the First time; to be read a Second time on the next available Sitting of Parliament, and to be printed.',
    )

    credits = read_first_reading_credits(
        stage_line, rows, _build_context(), _build_speaker_resolution()
    )

    assert [(credit.role, credit.speaker_id) for credit in credits] == [
        (PutForwardRole.MOVER, _MINISTER_FOR_LAW_ID)
    ]


def test_a_private_members_bill_credits_the_mover_and_names_the_footnote_members() -> (
    None
):
    rows = [
        _build_row(
            1,
            "Mr Speaker, Sir, I beg to move, on behalf of the hon Member Mr Yeo Guat Kwang, That leave be given to introduce a Bill intituled An Act to amend the Charities Act.",
            "Mr Alex Yam (Chua Chu Kang)",
            _ALEX_YAM_ID,
        ),
        _build_row(
            2,
            "*_The Motion also stood in the names of Mr Alex Yam and Mr Gan Thiam Poh on the Order Paper._",
            None,
            None,
            SpeechKind.PROCEDURAL,
        ),
        _build_row(
            3,
            "Bill read the First time.",
            None,
            None,
            SpeechKind.PROCEDURAL,
        ),
    ]
    stage_line = _build_stage_line(BillStage.FIRST_READING, 3, rows[2].transcript)

    credits = read_first_reading_credits(
        stage_line, rows, _build_context(), _build_speaker_resolution()
    )

    assert [(credit.role, credit.speaker_id) for credit in credits] == [
        (PutForwardRole.MOVER, _ALEX_YAM_ID),
        (PutForwardRole.ALSO_NAMED, _GAN_THIAM_POH_ID),
    ]
    assert credits[0].on_behalf_of == "the hon Member Mr Yeo Guat Kwang"


def test_a_second_reading_credits_the_member_who_moved_it() -> None:
    rows = [
        _build_row(
            1, "Order for Second Reading read.", None, None, SpeechKind.PROCEDURAL
        ),
        _build_row(
            2,
            'Mr Speaker, Sir, I beg to move, "That the Bill be now read a Second time."',
            "The Minister for Law (Mr Edwin Tong Chun Fai)",
            _MINISTER_FOR_LAW_ID,
        ),
        _build_row(
            3,
            "This Bill amends the Act to discharge the following matters.",
            "The Minister for Law (Mr Edwin Tong Chun Fai)",
            _MINISTER_FOR_LAW_ID,
        ),
    ]

    credits = read_second_reading_mover_credit(
        rows, 1, _build_context(), _build_speaker_resolution()
    )

    assert [(credit.role, credit.speaker_id, credit.ordinal) for credit in credits] == [
        (PutForwardRole.SECOND_READING_MOVER, _MINISTER_FOR_LAW_ID, 2)
    ]


def test_a_second_reading_that_is_deferred_has_no_mover() -> None:
    rows = [
        _build_row(
            1, "Order for Second Reading read.", None, None, SpeechKind.PROCEDURAL
        ),
        _build_row(
            2,
            "The Member in charge of the Bill has informed me that he would like to defer the Second Reading.",
            "Mr Speaker",
            _SPEAKER_ID,
        ),
    ]

    assert (
        read_second_reading_mover_credit(
            rows, 1, _build_context(), _build_speaker_resolution()
        )
        == []
    )


def test_an_office_resolves_to_its_holder_on_the_date_and_to_none_outside_it() -> None:
    index = _build_speaker_resolution().office_holder_index

    assert get_office_holder_speaker_ids(
        "the Minister for Law", datetime(2020, 6, 1), index
    ) == frozenset({_MINISTER_FOR_LAW_ID})
    assert (
        get_office_holder_speaker_ids(
            "the Minister for Law", datetime(2019, 6, 1), index
        )
        == frozenset()
    )


def test_an_office_with_no_range_holder_resolves_by_the_exact_title_on_the_attendance_list() -> (
    None
):
    speaker_resolution = replace(
        _build_speaker_resolution(),
        date_title_to_speaker_ids={
            (_SITTING_DATE, "chief secretary"): frozenset({_STAND_IN_ID})
        },
    )
    rows = [_build_row(1, "x", None, None, SpeechKind.PROCEDURAL)]
    stage_line = _build_stage_line(
        BillStage.FIRST_READING,
        1,
        '"to amend the Penal Code", presented by the Chief Secretary; read the First time, and to be printed.',
    )

    credits = read_first_reading_credits(
        stage_line, rows, _build_context(), speaker_resolution
    )

    assert [(credit.rule, credit.speaker_id) for credit in credits] == [
        (PutForwardRule.PRINTED_NAME, _STAND_IN_ID)
    ]


def test_an_office_with_two_attendance_holders_stays_unlinked() -> None:
    speaker_resolution = replace(
        _build_speaker_resolution(),
        date_title_to_speaker_ids={
            (_SITTING_DATE, "chief secretary"): frozenset({_STAND_IN_ID, _ALEX_YAM_ID})
        },
    )
    rows = [_build_row(1, "x", None, None, SpeechKind.PROCEDURAL)]
    stage_line = _build_stage_line(
        BillStage.FIRST_READING,
        1,
        '"to amend the Penal Code", presented by the Chief Secretary; read the First time, and to be printed.',
    )

    credits = read_first_reading_credits(
        stage_line, rows, _build_context(), speaker_resolution
    )

    assert [credit.speaker_id for credit in credits] == [None]


def test_a_name_printed_after_the_office_without_brackets_is_resolved() -> None:
    rows = [_build_row(1, "x", None, None, SpeechKind.PROCEDURAL)]
    stage_line = _build_stage_line(
        BillStage.FIRST_READING,
        1,
        '"to amend the Penal Code", presented by the Minister for Health Mr Louis Ng Kok Kwang; read the First time, and to be printed.',
    )

    credits = read_first_reading_credits(
        stage_line, rows, _build_context(), _build_speaker_resolution()
    )

    assert [credit.speaker_id for credit in credits] == [_LOUIS_NG_ID]


def test_an_also_stood_in_entry_that_prints_only_an_office_resolves_to_its_holder() -> (
    None
):
    rows = [
        _build_row(
            1,
            "Mr Speaker, Sir, I beg to move, That this House notes the report.",
            "Mr Alex Yam",
            _ALEX_YAM_ID,
        ),
        _build_row(
            2,
            "*The motion also stood in the names of the Minister for Health.",
            None,
            None,
            SpeechKind.PROCEDURAL,
        ),
    ]

    credits = read_motion_credits(
        rows, _build_context("A MOTION"), _build_speaker_resolution(), False
    )

    assert [(credit.role, credit.speaker_id) for credit in credits] == [
        (PutForwardRole.MOVER, _ALEX_YAM_ID),
        (PutForwardRole.ALSO_NAMED, _MINISTER_FOR_HEALTH_ID),
    ]


def test_a_motion_moved_for_my_minister_credits_the_ministry_the_mover_serves() -> None:
    rows = [
        _build_row(
            1,
            "Mr Speaker, Sir, I beg to move, on behalf of my Minister, That this House approves the draft order.",
            "The Parliamentary Secretary to the Minister for Law (Mr Eric Chua)",
            _STAND_IN_ID,
        )
    ]

    credits = read_motion_credits(
        rows, _build_context("A MOTION"), _build_speaker_resolution(), False
    )

    assert [
        (credit.role, credit.printed_name, credit.speaker_id) for credit in credits
    ] == [
        (PutForwardRole.MOVER, "my Minister", _MINISTER_FOR_LAW_ID),
        (
            PutForwardRole.STAND_IN,
            "The Parliamentary Secretary to the Minister for Law (Mr Eric Chua)",
            _STAND_IN_ID,
        ),
    ]
