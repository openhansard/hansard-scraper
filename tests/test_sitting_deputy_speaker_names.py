import json

from crud.speech import SpeechRow
from services.speaker_link import (
    build_sitting_text_from_markdown,
    build_sitting_text_from_sections,
    get_sitting_deputy_speaker_names,
)

_REPORT_ID = 1
_REPORT_TITLE = "Employment (Amendment) Bill"
_BRACKET = "**[Deputy Speaker (Mr Lim Biow Chuan) in the Chair]**"
_MEMBER_SPEECH = "**Mr Gan Thiam Poh (Ang Mo Kio)** : I rise in support of the Bill before the House today."
_CALL = "**Mr Deputy Speaker** : Mr Leon Perera, please proceed with your speech."
_SPEECH_ROWS = [
    SpeechRow(
        1,
        1,
        "Mr Gan Thiam Poh (Ang Mo Kio)",
        "I rise in support of the Bill before the House today.",
        _REPORT_ID,
        10,
    ),
    SpeechRow(
        2,
        2,
        "Mr Deputy Speaker",
        "Mr Leon Perera, please proceed with your speech.",
        _REPORT_ID,
        None,
    ),
]


def _get_speech_id_to_deputy_name(markdown: str) -> dict[int, str]:
    return get_sitting_deputy_speaker_names(
        build_sitting_text_from_markdown(markdown), _REPORT_TITLE, _SPEECH_ROWS
    )


def test_bare_deputy_row_takes_the_deputy_named_by_the_last_bracket() -> None:
    speech_id_to_deputy_name = _get_speech_id_to_deputy_name(
        "\n\n".join((_BRACKET, _MEMBER_SPEECH, _CALL))
    )

    assert speech_id_to_deputy_name == {2: "Mr Lim Biow Chuan"}


def test_bare_deputy_row_with_no_bracket_before_it_gets_no_name() -> None:
    speech_id_to_deputy_name = _get_speech_id_to_deputy_name(
        "\n\n".join((_MEMBER_SPEECH, _CALL, _BRACKET))
    )

    assert speech_id_to_deputy_name == {}


def test_speaker_chair_label_after_the_bracket_voids_it() -> None:
    speech_id_to_deputy_name = _get_speech_id_to_deputy_name(
        "\n\n".join(
            (_BRACKET, "**Mr Speaker** : Mr Gan Thiam Poh.", _MEMBER_SPEECH, _CALL)
        )
    )

    assert speech_id_to_deputy_name == {}


def test_unnamed_chair_change_after_the_bracket_voids_it() -> None:
    speech_id_to_deputy_name = _get_speech_id_to_deputy_name(
        "\n\n".join(
            (
                _BRACKET,
                "Thereupon Mr Deputy Speaker left the Chair.",
                _MEMBER_SPEECH,
                _CALL,
            )
        )
    )

    assert speech_id_to_deputy_name == {}


def test_suspension_after_the_bracket_voids_it() -> None:
    speech_id_to_deputy_name = _get_speech_id_to_deputy_name(
        "\n\n".join(
            (
                _BRACKET,
                "Sitting suspended at 1.30 pm until 2.30 pm.",
                _MEMBER_SPEECH,
                _CALL,
            )
        )
    )

    assert speech_id_to_deputy_name == {}


def test_deputy_speaking_as_a_member_after_the_bracket_voids_it() -> None:
    speech_id_to_deputy_name = _get_speech_id_to_deputy_name(
        "\n\n".join(
            (
                _BRACKET,
                "**Mr Lim Biow Chuan (Mountbatten)** : I have a short question for the Minister.",
                _MEMBER_SPEECH,
                _CALL,
            )
        )
    )

    assert speech_id_to_deputy_name == {}


def test_next_bracket_naming_the_same_deputy_voids_it() -> None:
    speech_id_to_deputy_name = _get_speech_id_to_deputy_name(
        "\n\n".join((_BRACKET, _MEMBER_SPEECH, _CALL, _BRACKET))
    )

    assert speech_id_to_deputy_name == {}


def test_bracket_in_an_earlier_section_carries_into_the_report() -> None:
    sections = json.dumps(
        [
            {
                "title": "Public Sector (Governance) Bill",
                "content": "<p><strong>[Deputy Speaker (Mr Lim Biow Chuan) in the Chair]</strong></p><p><strong>Mr Ong Ye Kung</strong>: I beg to move.</p>",
            },
            {
                "title": _REPORT_TITLE,
                "content": "<p><strong>Mr Gan Thiam Poh (Ang Mo Kio)</strong>: I rise in support of the Bill before the House today.</p><p><strong>Mr Deputy Speaker</strong>: Mr Leon Perera, please proceed with your speech.</p>",
            },
        ]
    )

    speech_id_to_deputy_name = get_sitting_deputy_speaker_names(
        build_sitting_text_from_sections(sections), _REPORT_TITLE, _SPEECH_ROWS
    )

    assert speech_id_to_deputy_name == {2: "Mr Lim Biow Chuan"}


_PERERA_SPEECH = (
    "Thank you, Mr Deputy Speaker. I have three points to make on the Bill."
)
_TWO_READING_SPEECH_ROWS = [
    *_SPEECH_ROWS,
    SpeechRow(3, 3, "Mr Leon Perera", _PERERA_SPEECH, _REPORT_ID, 11),
]
_BRACKET_HTML = (
    "<p><strong>[Deputy Speaker (Mr Lim Biow Chuan) in the Chair]</strong></p>"
)
_GAN_AND_CALL_HTML = "<p><strong>Mr Gan Thiam Poh (Ang Mo Kio)</strong>: I rise in support of the Bill before the House today.</p><p><strong>Mr Deputy Speaker</strong>: Mr Leon Perera, please proceed with your speech.</p>"
_REPORT_SECTION = (
    f"{_GAN_AND_CALL_HTML}<p><strong>Mr Leon Perera</strong>: {_PERERA_SPEECH}</p>"
)


def _get_two_reading_speech_id_to_deputy_name(
    first_reading_content: str, second_reading_content: str
) -> dict[int, str]:
    sections = json.dumps(
        [
            {"title": _REPORT_TITLE, "content": first_reading_content},
            {
                "title": "Extension of a Sitting",
                "content": "<p><strong>[Deputy Speaker (Mr Charles Chong) in the Chair]</strong></p>",
            },
            {"title": _REPORT_TITLE, "content": second_reading_content},
        ]
    )
    return get_sitting_deputy_speaker_names(
        build_sitting_text_from_sections(sections),
        _REPORT_TITLE,
        _TWO_READING_SPEECH_ROWS,
    )


def test_report_is_aligned_in_the_same_titled_section_that_holds_its_rows() -> None:
    speech_id_to_deputy_name = _get_two_reading_speech_id_to_deputy_name(
        _BRACKET_HTML + _GAN_AND_CALL_HTML, _REPORT_SECTION
    )

    assert speech_id_to_deputy_name == {2: "Mr Charles Chong"}


def test_report_whose_rows_fit_two_same_titled_sections_gets_no_name() -> None:
    speech_id_to_deputy_name = _get_two_reading_speech_id_to_deputy_name(
        _BRACKET_HTML + _REPORT_SECTION, _REPORT_SECTION
    )

    assert speech_id_to_deputy_name == {}
