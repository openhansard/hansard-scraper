from utils.division_vote_name import get_name_to_resolve


def test_a_trailing_title_and_period_are_stripped() -> None:
    assert get_name_to_resolve("Chan Choy Siong. Madam") == "Chan Choy Siong"
    assert get_name_to_resolve("Fung Yin Ching. Miss.") == "Fung Yin Ching"


def test_an_initial_keeps_its_period() -> None:
    assert get_name_to_resolve("Koh, C.") == "Koh, C."
    assert get_name_to_resolve("Bani, S.T.") == "Bani, S.T."


def test_a_plain_name_is_unchanged() -> None:
    assert get_name_to_resolve("Chiam See Tong") == "Chiam See Tong"
    assert get_name_to_resolve("  Buang bin Omar Junid.  ") == "Buang bin Omar Junid"


def test_a_trailing_title_after_a_comma_takes_the_comma_with_it() -> None:
    assert get_name_to_resolve("Hoe Puay Choo, Madam.") == "Hoe Puay Choo"
    assert get_name_to_resolve("Fung Yin Ching, Miss.") == "Fung Yin Ching"
    assert get_name_to_resolve("Seow Peck Leng, Mrs") == "Seow Peck Leng"


def test_a_bracketed_note_after_the_name_is_dropped() -> None:
    assert get_name_to_resolve("Byrne, K. M. (Absent).") == "Byrne, K. M."
    assert get_name_to_resolve("Chan Choy Siong, Madam. (absent).") == "Chan Choy Siong"
    assert (
        get_name_to_resolve("Lee Kuan Yew (paired with Mr A. P. Rajah).")
        == "Lee Kuan Yew"
    )
