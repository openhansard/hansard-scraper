from datetime import date
from typing import Optional

from crud.speech import SpeechAskerRow
from enums import SpeechKind
from services.question_reading import (
    get_cited_date,
    get_cleaned_question_text,
    get_question_blocks,
    has_cross_reference,
    is_question_answered,
)

_REPORT_ID = 1
_ASKER_SPEAKER_ID = 11
_ASKER_PERSON_ID = 5
_MINISTER_SPEAKER_ID = 12
_MINISTER_PERSON_ID = 6
_SPEAKER_ID_TO_PERSON_ID = {
    _ASKER_SPEAKER_ID: _ASKER_PERSON_ID,
    _MINISTER_SPEAKER_ID: _MINISTER_PERSON_ID,
}
_ASKER_LABEL = "Mr Louis Chua"
_MINISTER_LABEL = "The Minister for Health"
_CHAIR_LABEL = "Mr Speaker"
_QUESTION = (
    "asked the Minister for Health whether the wait for a polyclinic appointment "
    "has changed since the last review of the appointment system."
)
_LONG_ANSWER = " ".join(["word"] * 40)
_THIRTY_ONE_DAYS_LATER = date(2026, 2, 1)
_SITTING_DATE = date(1962, 3, 19)


def _build_row(
    ordinal: int,
    speaker: Optional[str],
    speaker_id: Optional[int],
    transcript: str,
) -> SpeechAskerRow:
    return SpeechAskerRow(
        id=ordinal,
        report_id=_REPORT_ID,
        ordinal=ordinal,
        speaker=speaker,
        transcript=transcript,
        kind=SpeechKind.SPEECH,
        speaker_id=speaker_id,
    )


def _build_asker_row(ordinal: int, transcript: str) -> SpeechAskerRow:
    return _build_row(ordinal, _ASKER_LABEL, _ASKER_SPEAKER_ID, transcript)


def _build_minister_row(ordinal: int, transcript: str) -> SpeechAskerRow:
    return _build_row(ordinal, _MINISTER_LABEL, _MINISTER_SPEAKER_ID, transcript)


def _is_answered(rows: list[SpeechAskerRow], is_not_asked_aloud: bool = False) -> bool:
    return is_question_answered(
        rows, 0, _ASKER_PERSON_ID, _SPEAKER_ID_TO_PERSON_ID, is_not_asked_aloud
    )


def test_cleaned_text_drops_what_precedes_the_ask_articles_and_the_question_number() -> (
    None
):
    cleaned_text = get_cleaned_question_text(
        "12. Mr Louis Chua asked the Minister for Health: “What is the wait?”"
    )

    assert cleaned_text == "minister for health what is wait"


def test_cleaned_text_straightens_curly_apostrophes() -> None:
    assert get_cleaned_question_text("To ask about Singapore’s ports") == (
        "about singapore's ports"
    )


def test_a_member_label_and_an_asked_line_open_a_block_with_its_sub_parts() -> None:
    rows = [
        _build_asker_row(1, _QUESTION),
        _build_asker_row(2, "(a) how many clinics opened;"),
        _build_asker_row(3, "(b) how many closed."),
        _build_minister_row(4, "Sir, the wait has not changed."),
    ]

    blocks = get_question_blocks(
        rows, _ASKER_PERSON_ID, "Mr Louis Chua", _SPEAKER_ID_TO_PERSON_ID
    )

    assert len(blocks) == 1
    assert blocks[0].row_index == 0
    assert blocks[0].cleaned_text.endswith("how many clinics opened b how many closed")
    assert blocks[0].is_matchable


def test_a_short_question_is_a_block_that_is_not_matchable() -> None:
    rows = [_build_asker_row(1, "asked the Minister for Health about polyclinics.")]

    blocks = get_question_blocks(
        rows, _ASKER_PERSON_ID, "Mr Louis Chua", _SPEAKER_ID_TO_PERSON_ID
    )

    assert [block.is_matchable for block in blocks] == [False]


def test_a_to_ask_row_after_a_stood_line_that_names_the_member_is_a_block() -> None:
    rows = [
        _build_row(
            1,
            None,
            None,
            "The following Question stood in the name of Mr Louis Chua:",
        ),
        _build_row(2, None, None, "To ask the Minister for Health " + _LONG_ANSWER),
    ]

    blocks = get_question_blocks(
        rows, _ASKER_PERSON_ID, "Mr Louis Chua", _SPEAKER_ID_TO_PERSON_ID
    )

    assert [block.row_index for block in blocks] == [1]


def test_a_question_of_another_member_is_not_a_block() -> None:
    rows = [_build_minister_row(1, _QUESTION)]

    blocks = get_question_blocks(
        rows, _ASKER_PERSON_ID, "Mr Louis Chua", _SPEAKER_ID_TO_PERSON_ID
    )

    assert blocks == []


def test_an_unlabelled_row_that_names_the_member_is_a_block() -> None:
    rows = [_build_row(1, None, None, "Mr Louis Chua " + _QUESTION)]

    blocks = get_question_blocks(
        rows, _ASKER_PERSON_ID, "Mr Louis Chua", _SPEAKER_ID_TO_PERSON_ID
    )

    assert [block.row_index for block in blocks] == [0]


def test_a_long_answer_from_the_minister_answers_the_question() -> None:
    rows = [_build_asker_row(1, _QUESTION), _build_minister_row(2, _LONG_ANSWER)]

    assert _is_answered(rows)


def test_the_words_of_the_chair_do_not_answer_the_question() -> None:
    rows = [
        _build_asker_row(1, _QUESTION),
        _build_row(2, _CHAIR_LABEL, None, _LONG_ANSWER),
    ]

    assert not _is_answered(rows)


def test_the_words_of_the_asker_do_not_answer_the_question() -> None:
    rows = [_build_asker_row(1, _QUESTION), _build_asker_row(2, _LONG_ANSWER)]

    assert not _is_answered(rows)


def test_the_words_of_the_asker_count_after_a_supplied_line_in_the_question_rows() -> (
    None
):
    rows = [
        _build_asker_row(1, _QUESTION),
        _build_asker_row(
            2, "(d) the present investments. supplied the following information:"
        ),
        _build_asker_row(3, _LONG_ANSWER),
    ]

    assert _is_answered(rows)


def test_a_supplied_line_by_the_minister_answers_the_question() -> None:
    rows = [
        _build_asker_row(1, _QUESTION),
        _build_minister_row(2, "supplied the following information:"),
    ]

    assert _is_answered(rows)


def test_a_deferral_in_a_short_row_means_no_answer() -> None:
    rows = [
        _build_asker_row(1, _QUESTION),
        _build_minister_row(2, "Sir, I ask that this question be deferred."),
        _build_minister_row(3, _LONG_ANSWER),
    ]

    assert not _is_answered(rows)


def test_a_holding_reply_is_no_answer() -> None:
    rows = [
        _build_asker_row(1, _QUESTION),
        _build_minister_row(
            2,
            "It is regretted that the information is not ready. "
            "The answer will be tabled at the next meeting of the Assembly. "
            + _LONG_ANSWER,
        ),
    ]

    assert not _is_answered(rows)


def test_a_question_not_asked_aloud_is_unanswered_without_a_supplied_line() -> None:
    rows = [_build_asker_row(1, _QUESTION), _build_minister_row(2, _LONG_ANSWER)]

    assert not _is_answered(rows, is_not_asked_aloud=True)


def test_a_supplied_line_answers_a_question_not_asked_aloud() -> None:
    rows = [
        _build_asker_row(1, _QUESTION),
        _build_minister_row(2, "supplied the following answer:"),
    ]

    assert _is_answered(rows, is_not_asked_aloud=True)


def test_the_answer_stops_at_the_next_question() -> None:
    rows = [
        _build_asker_row(1, _QUESTION),
        _build_minister_row(2, "Sir, I ask that this question be deferred."),
        _build_asker_row(3, "To ask the Minister for Health about clinics."),
        _build_minister_row(4, _LONG_ANSWER),
    ]

    assert not _is_answered(rows)


def test_a_please_refer_to_line_is_a_cross_reference() -> None:
    rows = [_build_minister_row(1, "Please refer to the reply to Question No 3.")]

    assert has_cross_reference(rows)
    assert not has_cross_reference([_build_minister_row(1, _LONG_ANSWER)])


def test_the_date_a_reprint_cites_is_read_with_an_l_for_the_digit_one() -> None:
    rows = [
        _build_row(
            1,
            None,
            None,
            "The following Question for Oral Answer stood on the Order Paper of 29th January, l958:-",
        )
    ]

    assert get_cited_date(rows, date(1958, 3, 19)) == date(1958, 1, 29)


def test_a_pursuant_to_his_reply_citation_gives_the_date_after_it() -> None:
    rows = [
        _build_row(
            1,
            "Dr Goh Keng Swee",
            None,
            "pursuant to his written answer to the following question on 18th November, 1964 (Official Report, 18th November, 1964, Vol. 23)",
        )
    ]

    assert get_cited_date(rows, date(1965, 6, 16)) == date(1964, 11, 18)


def test_a_citation_on_the_sitting_date_or_later_is_not_a_citation() -> None:
    rows = [
        _build_row(
            1,
            None,
            None,
            "The following Question for Oral Answer stood on the Order Paper of 19th March, 1962:-",
        )
    ]

    assert get_cited_date(rows, _SITTING_DATE) is None


def test_a_date_with_no_citing_words_is_not_a_citation() -> None:
    rows = [
        _build_minister_row(
            1, "Operation Ferret was launched on 1st April, 1977, as announced."
        ),
        _build_minister_row(
            2,
            "Questions 1 and 2 will be taken pursuant to the resolution of 4 March 1985.",
        ),
    ]

    assert get_cited_date(rows, date(1977, 11, 9)) is None


def test_a_citation_that_names_no_real_day_is_not_a_citation() -> None:
    rows = [
        _build_row(
            1,
            None,
            None,
            "stood on the Order Paper of 31st February, 1962:-",
        )
    ]

    assert get_cited_date(rows, _SITTING_DATE) is None


def test_only_the_first_three_rows_are_read_for_a_citation() -> None:
    rows = [
        _build_minister_row(1, "First."),
        _build_minister_row(2, "Second."),
        _build_minister_row(3, "Third."),
        _build_row(
            4,
            None,
            None,
            "stood on the Order Paper of 29th January, 1962:-",
        ),
    ]

    assert get_cited_date(rows, _SITTING_DATE) is None


def test_a_surname_inside_another_word_does_not_claim_a_stood_question() -> None:
    rows = [
        _build_row(
            1,
            None,
            None,
            "The following Question stood in the name of Mr Ong Chang Sam:",
        ),
        _build_row(2, None, None, "To ask the Minister for Health " + _LONG_ANSWER),
    ]

    blocks = get_question_blocks(
        rows, _ASKER_PERSON_ID, "Mr Chan Sun Wing", _SPEAKER_ID_TO_PERSON_ID
    )

    assert blocks == []


def test_a_surname_inside_another_word_does_not_claim_an_unlabelled_row() -> None:
    rows = [
        _build_row(
            1,
            None,
            None,
            "Mr Ong Chang Sam asked the Minister for Health the following: "
            + _LONG_ANSWER,
        )
    ]

    blocks = get_question_blocks(
        rows, _ASKER_PERSON_ID, "Mr Chan Sun Wing", _SPEAKER_ID_TO_PERSON_ID
    )

    assert blocks == []
