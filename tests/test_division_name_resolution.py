from typing import Optional

from database.speaker import Speaker
from enums import DivisionVoteNameRule
from services.attendance import (
    build_inverted_name_to_canonical,
    build_speaker_lookups,
)
from services.speaker_link import VoteSpeakerMatch, resolve_vote_speaker
from utils.division_vote_name import get_name_to_resolve
from utils.speaker_resolution import resolve_canonical_name

_PARLIAMENT_NUMBER = 14
_COLONIAL_PARLIAMENT_NUMBER = 0
_PARTY = "People's Action Party"
_HAND_LIST_PRINTED_NAME = "Masagos Zulkifli B M M"
_HAND_LIST_CANONICAL_NAME = "Masagos Zulkifli Bin Masagos Mohamad"


def _build_speaker(
    speaker_id: int,
    name: str,
    parliament_number: int,
    person_id: Optional[int] = None,
) -> Speaker:
    return Speaker(
        id=speaker_id,
        name=name,
        party=_PARTY,
        is_legislative_assembly=False,
        parliament_number=parliament_number,
        person_id=person_id,
    )


def _resolve(
    name: str, parliament_number: int, speakers: list[Speaker]
) -> Optional[VoteSpeakerMatch]:
    return resolve_vote_speaker(
        name,
        parliament_number,
        build_speaker_lookups(speakers, []),
        build_inverted_name_to_canonical(speakers, []),
        {
            (speaker.name, speaker.parliament_number): speaker.id
            for speaker in speakers
            if speaker.id is not None
        },
        {
            speaker.id: speaker.person_id
            for speaker in speakers
            if speaker.id is not None
        },
    )


def test_exact_name_links_with_rule_exact() -> None:
    speakers = [_build_speaker(1, "Eugene Tan Kheng Boon", _PARLIAMENT_NUMBER)]

    assert _resolve("Eugene Tan Kheng Boon", _PARLIAMENT_NUMBER, speakers) == (
        VoteSpeakerMatch(1, DivisionVoteNameRule.EXACT)
    )


def test_printed_surname_first_form_links_with_rule_inverted() -> None:
    speakers = [_build_speaker(1, "Louis Chua Kheng Wee", _PARLIAMENT_NUMBER)]

    assert _resolve("Chua Kheng Wee, Louis", _PARLIAMENT_NUMBER, speakers) == (
        VoteSpeakerMatch(1, DivisionVoteNameRule.INVERTED)
    )


def test_bin_free_form_links_with_rule_bin_free() -> None:
    speakers = [_build_speaker(1, "Abdul Samad Bin Abdullah", _PARLIAMENT_NUMBER)]

    assert _resolve("Abdul Samad Abdullah", _PARLIAMENT_NUMBER, speakers) == (
        VoteSpeakerMatch(1, DivisionVoteNameRule.BIN_FREE)
    )


def test_same_words_in_another_order_links_with_rule_same_words() -> None:
    speakers = [_build_speaker(1, "Tan Wei Ming", _PARLIAMENT_NUMBER)]

    assert _resolve("Ming Tan Wei", _PARLIAMENT_NUMBER, speakers) == (
        VoteSpeakerMatch(1, DivisionVoteNameRule.SAME_WORDS)
    )


def test_hand_list_misprint_links_with_rule_hand_list() -> None:
    speakers = [
        _build_speaker(1, _HAND_LIST_CANONICAL_NAME, _PARLIAMENT_NUMBER),
    ]

    assert _resolve(_HAND_LIST_PRINTED_NAME, _PARLIAMENT_NUMBER, speakers) == (
        VoteSpeakerMatch(1, DivisionVoteNameRule.HAND_LIST)
    )


def test_hand_list_shortened_given_name_links_with_rule_hand_list() -> None:
    speakers = [_build_speaker(1, "Mohamad Maliki Bin Osman", 11)]

    assert _resolve("Mohd Maliki Bin Osman", 11, speakers) == (
        VoteSpeakerMatch(1, DivisionVoteNameRule.HAND_LIST)
    )


def test_hand_list_surname_first_short_name_links_with_rule_hand_list() -> None:
    speakers = [_build_speaker(1, "Irene Quay Siew Ching", 13)]

    assert _resolve("Quay, Irene", 13, speakers) == (
        VoteSpeakerMatch(1, DivisionVoteNameRule.HAND_LIST)
    )


def test_subset_name_does_not_link() -> None:
    speakers = [_build_speaker(1, "Eugene Tan K Boon", _PARLIAMENT_NUMBER)]

    assert _resolve("Eugene Tan Boon", _PARLIAMENT_NUMBER, speakers) is None


def test_prefix_name_does_not_link() -> None:
    speakers = [_build_speaker(1, "Eugene Tan Kheng Boon", _PARLIAMENT_NUMBER)]

    assert _resolve("Eugene Tan", _PARLIAMENT_NUMBER, speakers) is None


def test_surname_only_name_does_not_link() -> None:
    speakers = [_build_speaker(1, "Louis Chua Kheng Wee", _PARLIAMENT_NUMBER)]

    assert _resolve("Wee", _PARLIAMENT_NUMBER, speakers) is None


def test_spelling_variant_name_does_not_link() -> None:
    speakers = [_build_speaker(1, "Abdul-Rahim Hassan", _PARLIAMENT_NUMBER)]

    assert _resolve("Abdul Rahim Hassan", _PARLIAMENT_NUMBER, speakers) is None


def test_name_with_a_haji_inserted_does_not_link() -> None:
    speakers = [_build_speaker(1, "Ali Hassan", _PARLIAMENT_NUMBER)]

    assert _resolve("Ali Haji Hassan", _PARLIAMENT_NUMBER, speakers) is None


def test_glued_capital_name_links_once_split() -> None:
    speakers = [_build_speaker(1, "Wong Kan Seng", 11)]

    assert _resolve("WongKan Seng", 11, speakers) == (
        VoteSpeakerMatch(1, DivisionVoteNameRule.EXACT)
    )


def test_name_two_members_fit_does_not_link() -> None:
    same_name_speakers = [
        _build_speaker(1, "Tan Wei Ming", _PARLIAMENT_NUMBER),
        _build_speaker(2, "Tan Wei Ming", _PARLIAMENT_NUMBER),
    ]
    tier_conflict_speakers = [
        _build_speaker(1, "Tan Wei Ming", _PARLIAMENT_NUMBER),
        _build_speaker(2, "Ming Wei Tan", _PARLIAMENT_NUMBER),
    ]

    assert _resolve("Tan Wei Ming", _PARLIAMENT_NUMBER, same_name_speakers) is None
    assert _resolve("Tan Wei Ming", _PARLIAMENT_NUMBER, tier_conflict_speakers) is None


def test_colonial_name_matching_one_membership_links() -> None:
    speakers = [_build_speaker(1, "Lim Yew Hock", 1)]

    assert _resolve("Lim Yew Hock", _COLONIAL_PARLIAMENT_NUMBER, speakers) == (
        VoteSpeakerMatch(1, DivisionVoteNameRule.EXACT)
    )


def test_colonial_name_of_one_person_in_three_parliaments_links_to_the_first() -> None:
    speakers = [
        _build_speaker(30, "Lee Kuan Yew", 1, person_id=29),
        _build_speaker(91, "Lee Kuan Yew", 2, person_id=29),
        _build_speaker(158, "Lee Kuan Yew", 3, person_id=29),
    ]

    assert _resolve(
        get_name_to_resolve("Lee Kuan Yew."), _COLONIAL_PARLIAMENT_NUMBER, speakers
    ) == VoteSpeakerMatch(30, DivisionVoteNameRule.EXACT)


def test_colonial_name_takes_the_name_rule_of_the_first_parliament_row() -> None:
    speakers = [
        _build_speaker(1, "Abdul Hamid Bin Jumat", 1, person_id=7),
        _build_speaker(2, "Abdul Hamid Jumat", 2, person_id=7),
    ]

    assert _resolve(
        "Abdul Hamid Jumat", _COLONIAL_PARLIAMENT_NUMBER, speakers
    ) == VoteSpeakerMatch(1, DivisionVoteNameRule.BIN_FREE)


def test_colonial_name_of_two_persons_in_two_parliaments_does_not_link() -> None:
    speakers = [
        _build_speaker(1, "Lim Yew Hock", 1, person_id=7),
        _build_speaker(2, "Lim Yew Hock", 2, person_id=8),
    ]

    assert _resolve("Lim Yew Hock", _COLONIAL_PARLIAMENT_NUMBER, speakers) is None


def test_colonial_name_matching_a_row_with_no_person_does_not_link() -> None:
    speakers = [
        _build_speaker(1, "Lim Yew Hock", 1),
        _build_speaker(2, "Lim Yew Hock", 2, person_id=7),
    ]

    assert _resolve("Lim Yew Hock", _COLONIAL_PARLIAMENT_NUMBER, speakers) is None


def test_resolve_canonical_name_still_links_a_subset_name() -> None:
    speakers = [_build_speaker(1, "Eugene Tan K Boon", _PARLIAMENT_NUMBER)]

    assert (
        resolve_canonical_name(
            "Eugene Tan Boon", _PARLIAMENT_NUMBER, build_speaker_lookups(speakers, [])
        )
        == "Eugene Tan K Boon"
    )


def test_full_stop_after_a_word_is_dropped_from_the_lookup_key() -> None:
    speakers = [_build_speaker(1, "Mohd Ali Bin Alwi", _COLONIAL_PARLIAMENT_NUMBER)]

    assert _resolve(
        get_name_to_resolve("Mohd. Ali bin Alwi."),
        _COLONIAL_PARLIAMENT_NUMBER,
        speakers,
    ) == VoteSpeakerMatch(1, DivisionVoteNameRule.EXACT)


def test_hand_listed_name_links_from_the_surname_first_form() -> None:
    speakers = [_build_speaker(1, "David Marshall", _COLONIAL_PARLIAMENT_NUMBER)]

    assert _resolve(
        get_name_to_resolve("Marshall, D. S."), _COLONIAL_PARLIAMENT_NUMBER, speakers
    ) == VoteSpeakerMatch(1, DivisionVoteNameRule.HAND_LIST)


def test_full_stop_after_a_surname_is_read_as_a_comma() -> None:
    speakers = [_build_speaker(1, "Jumabhoy, J.M.", _COLONIAL_PARLIAMENT_NUMBER)]

    assert _resolve(
        get_name_to_resolve("Jumabhoy. J. M."), _COLONIAL_PARLIAMENT_NUMBER, speakers
    ) == VoteSpeakerMatch(1, DivisionVoteNameRule.EXACT)


def test_missing_space_after_a_comma_is_added() -> None:
    speakers = [_build_speaker(1, "Jumabhoy, R.", _COLONIAL_PARLIAMENT_NUMBER)]

    assert _resolve(
        get_name_to_resolve("Jumabhoy,R."), _COLONIAL_PARLIAMENT_NUMBER, speakers
    ) == VoteSpeakerMatch(1, DivisionVoteNameRule.EXACT)


def test_trailing_title_and_absent_note_are_dropped_from_the_lookup_key() -> None:
    speakers = [
        _build_speaker(1, "Sahorah Binte Ahmat", _COLONIAL_PARLIAMENT_NUMBER),
        _build_speaker(2, "Chan Choy Siong", _COLONIAL_PARLIAMENT_NUMBER),
        _build_speaker(3, "Hoe Puay Choo", _COLONIAL_PARLIAMENT_NUMBER),
    ]

    assert _resolve(
        "Sahorah binte Ahmat,Madam.", _COLONIAL_PARLIAMENT_NUMBER, speakers
    ) == VoteSpeakerMatch(1, DivisionVoteNameRule.EXACT)
    assert _resolve(
        "Chan Choy Siong, Madam. (absent).", _COLONIAL_PARLIAMENT_NUMBER, speakers
    ) == VoteSpeakerMatch(2, DivisionVoteNameRule.EXACT)
    assert _resolve(
        "Hoe Puay Choo Mdm", _COLONIAL_PARLIAMENT_NUMBER, speakers
    ) == VoteSpeakerMatch(3, DivisionVoteNameRule.EXACT)


def test_trailing_quote_is_dropped_from_the_lookup_key() -> None:
    speakers = [_build_speaker(1, "Goh Keng Swee", 1)]

    assert _resolve("Goh Keng Swee'", 1, speakers) == VoteSpeakerMatch(
        1, DivisionVoteNameRule.EXACT
    )


def test_run_of_single_letters_is_joined() -> None:
    speakers = [_build_speaker(1, "Mohamad Maidin BPM", 8)]

    assert _resolve("Mohamad Maidin B P M", 8, speakers) == VoteSpeakerMatch(
        1, DivisionVoteNameRule.EXACT
    )


def test_misspelt_name_stays_unlinked_after_the_clean_up() -> None:
    speakers = [_build_speaker(1, "Sahorah Binte Ahmat", _COLONIAL_PARLIAMENT_NUMBER)]

    assert (
        _resolve("Sohorah binte Ahmat, Madam", _COLONIAL_PARLIAMENT_NUMBER, speakers)
        is None
    )


def test_clean_key_matching_a_second_member_links_nobody() -> None:
    speakers = [
        _build_speaker(1, "Tan Wei Ming.", _PARLIAMENT_NUMBER),
        _build_speaker(2, "Tan Wei Ming", _PARLIAMENT_NUMBER),
    ]

    assert _resolve("Tan Wei Ming.", _PARLIAMENT_NUMBER, speakers) is None
