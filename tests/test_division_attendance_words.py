from typing import Optional

from enums import DivisionVoteChoice, DivisionVoteNameRule
from services.speaker_link import (
    ResolvedVoteName,
    VoteSpeakerMatch,
    resolve_by_attendance_words,
)
from utils.division_vote_name import ParsedVoteName, get_name_words

_SPEAKER_ID_TO_NAME = {
    1: "Jessica Tan Soon Neo",
    2: "Grace Fu Hai Yien",
    3: "Zulkifli Bin Mohamed",
    4: "Mohamed Maidin BPM",
    5: "Masagos Zulkifli Bin Masagos Mohamad",
    6: "Tan Soo Khoon",
    7: "Wong Kan Seng",
    8: "Sahorah Binte Ahmat",
    9: "Desmond Lee",
    10: "Desmond Tan",
    11: "Saidi Shariff",
    12: "Ahmad Jabri Bin Mohammad Akib",
    13: "Yaacob Bin Mohamed",
    14: "Abdul Hamid Bin Haji Jumat",
    15: "Mohammad Ali",
    16: "Muhammad Ali Bin Yusof",
    17: "Wan Hussin Zoohri",
    18: "Chiam See Tong",
    19: "Tan Kia Gan",
    20: "Mohd Ali Bin Alwi",
}


def _resolve(
    printed_names: list[str],
    attendee_speaker_ids: set[int],
    strict_speaker_ids: Optional[dict[str, int]] = None,
) -> list[Optional[VoteSpeakerMatch]]:
    strict_speaker_ids = strict_speaker_ids or {}
    resolved_names = [
        ResolvedVoteName(
            name=ParsedVoteName(ordinal, printed_name, DivisionVoteChoice.AYE),
            name_to_resolve=printed_name,
            vote_speaker_match=(
                VoteSpeakerMatch(
                    strict_speaker_ids[printed_name], DivisionVoteNameRule.EXACT
                )
                if printed_name in strict_speaker_ids
                else None
            ),
        )
        for ordinal, printed_name in enumerate(printed_names, start=1)
    ]
    return [
        resolved_name.vote_speaker_match
        for resolved_name in resolve_by_attendance_words(
            resolved_names,
            frozenset(attendee_speaker_ids),
            {
                speaker_id: get_name_words(name)
                for speaker_id, name in _SPEAKER_ID_TO_NAME.items()
            },
        )
    ]


def _attendance_match(speaker_id: int) -> VoteSpeakerMatch:
    return VoteSpeakerMatch(speaker_id, DivisionVoteNameRule.ATTENDANCE_WORDS)


def test_surname_first_short_name_links_to_the_one_attendee_holding_its_words() -> None:
    assert _resolve(["Tan, Jessica"], {1, 6}) == [_attendance_match(1)]


def test_short_name_links_to_the_one_attendee_holding_its_words() -> None:
    assert _resolve(["Grace Fu", "Masagos Zulkifli"], {2, 5, 7}) == [
        _attendance_match(2),
        _attendance_match(5),
    ]


def test_mohammed_mohamad_and_mohd_fold_to_one_spelling() -> None:
    assert _resolve(["Zulkifli bin Mohammed"], {3, 7}) == [_attendance_match(3)]


def test_mohammad_muhammad_and_muhamad_fold_with_the_other_spellings() -> None:
    assert _resolve(["Ahmad Jabri bin Mohammed Akib."], {12, 7}) == [
        _attendance_match(12)
    ]
    assert _resolve(["Zulkifli bin Muhamad"], {3, 7}) == [_attendance_match(3)]


def test_haji_hj_and_al_haj_are_left_out_before_the_words_are_compared() -> None:
    assert _resolve(["Saidi Haji Shariff"], {11, 7}) == [_attendance_match(11)]
    assert _resolve(["Yaacob bin Mohammed Al-Haj."], {13, 7}) == [_attendance_match(13)]
    assert _resolve(["Saidi Hj. Shariff"], {11, 7}) == [_attendance_match(11)]


def test_haji_in_the_roster_name_is_left_out_too() -> None:
    assert _resolve(["Abdul Hamid bin Haji Jumat"], {14, 7}) == [_attendance_match(14)]
    assert _resolve(["Abdul Hamid bin Jumat"], {14, 7}) == [_attendance_match(14)]


def test_bin_is_left_out_on_both_sides() -> None:
    assert _resolve(["Wan Hussin bin Haji Zoohri"], {17, 7}) == [_attendance_match(17)]
    assert _resolve(["Mohd Ali Alwi"], {20, 7}) == [_attendance_match(20)]


def test_mr_madam_and_dato_are_left_out_before_the_words_are_compared() -> None:
    assert _resolve(["Mr Chiam See Tong"], {18, 7}) == [_attendance_match(18)]
    assert _resolve(["Madam. Tan Kia Gan."], {19, 6}) == [_attendance_match(19)]
    assert _resolve(["Dato Abdul Hamid bin Haji Jumat"], {14, 7}) == [
        _attendance_match(14)
    ]


def test_full_stop_between_two_words_reads_as_a_space() -> None:
    assert _resolve(["Mohd.Ali bin Alwi"], {20, 7}) == [_attendance_match(20)]


def test_name_left_with_one_word_after_the_title_goes_links_nobody() -> None:
    assert _resolve(["Haji Saidi"], {11, 7}) == [None]
    assert _resolve(["Mr Chiam"], {18, 7}) == [None]
    assert _resolve(["Bin Zoohri"], {17, 7}) == [None]


def test_name_two_attendees_hold_once_the_spellings_fold_links_nobody() -> None:
    assert _resolve(["Mohamed Ali"], {15, 16}) == [None]


def test_run_of_single_letters_is_joined_before_the_words_are_compared() -> None:
    assert _resolve(["Mohamad Maidin B P M"], {4, 7}) == [_attendance_match(4)]


def test_name_whose_member_is_not_on_the_attendance_list_links_nobody() -> None:
    assert _resolve(["Tan, Jessica"], {6, 7}) == [None]


def test_misspelt_name_of_a_member_missing_from_the_attendance_list_links_nobody() -> (
    None
):
    assert _resolve(["Sohorah binte Ahmat, Madam"], {2, 6, 7}) == [None]


def test_name_two_attendees_hold_links_nobody() -> None:
    assert _resolve(["Desmond"], {9, 10}) == [None]
    assert _resolve(["Tan, Desmond"], {9, 10}) == [_attendance_match(10)]
    assert _resolve(["Desmond Lee Tan"], {9, 10}) == [None]


def test_one_word_name_links_nobody() -> None:
    assert _resolve(["Jessica"], {1, 6}) == [None]


def test_attendee_already_linked_in_the_list_is_not_a_candidate() -> None:
    assert _resolve(
        ["Tan Soo Khoon", "Tan, Jessica"], {1, 6}, {"Tan Soo Khoon": 6}
    ) == [VoteSpeakerMatch(6, DivisionVoteNameRule.EXACT), _attendance_match(1)]
    assert _resolve(
        ["Jessica Tan Soon Neo", "Tan, Jessica"], {1, 6}, {"Jessica Tan Soon Neo": 1}
    ) == [VoteSpeakerMatch(1, DivisionVoteNameRule.EXACT), None]


def test_two_names_that_would_take_the_same_attendee_link_nobody() -> None:
    assert _resolve(["Tan, Jessica", "Jessica Tan"], {1, 6}) == [None, None]


def test_word_rule_is_not_tried_when_a_strict_tier_links() -> None:
    assert _resolve(["Wong Kan Seng"], {7}, {"Wong Kan Seng": 7}) == [
        VoteSpeakerMatch(7, DivisionVoteNameRule.EXACT)
    ]
