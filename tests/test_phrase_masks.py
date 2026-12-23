from datetime import datetime

import pytest
from sqlalchemy import text
from sqlmodel import Session

from crud.report_search import REPORT_SEARCH_VIEW_NAMES, CRUDReportSearch
from enums import ReportType
from populate import report_search_masks
from populate.report_search_masks import populate_report_search_masks
from services.report_search_mask import get_lexeme_to_report_mask
from tests.bill_seed import seed_bill_report
from utils.phrase_masks import get_gram_mask, get_signed_half

_SITTING_DATE = datetime(2025, 3, 5)


# NOTE: the same values are asserted in hansard api/tests/test_phrase_masks.py, because the API must set the same two bits as the build
@pytest.mark.parametrize(
    ("gram", "low_half", "high_half"),
    [
        ("is the minister", 2199023255552, 32768),
        ("the minister", 137438953472, 274877906944),
        ("minister is", 16777216, 524288),
        ("a passing", 8796093022209, 0),
    ],
)
def test_a_gram_sets_the_two_bits_the_api_expects(
    gram: str, low_half: int, high_half: int
) -> None:
    gram_mask = get_gram_mask(gram)

    assert get_signed_half(gram_mask & ((1 << 64) - 1)) == low_half
    assert get_signed_half(gram_mask >> 64) == high_half


def test_a_half_with_its_top_bit_set_is_stored_as_a_negative_number() -> None:
    assert get_signed_half(1 << 63) == -(1 << 63)
    assert get_signed_half((1 << 63) - 1) == (1 << 63) - 1


def test_a_gram_does_not_cross_a_segment() -> None:
    lexeme_to_report_mask = get_lexeme_to_report_mask(
        [["the", "minister"], ["said", "minister"]], {"minister": "minist"}, {}
    )

    assert lexeme_to_report_mask["minist"].left == (
        get_gram_mask("the minister") | get_gram_mask("said minister")
    )
    assert lexeme_to_report_mask["minist"].right == 0


def test_a_lexeme_gets_the_bits_of_the_words_beside_it_on_both_sides() -> None:
    lexeme_to_report_mask = get_lexeme_to_report_mask(
        [["is", "the", "minister", "here"]], {"minister": "minist"}, {}
    )

    assert lexeme_to_report_mask["minist"].left == (
        get_gram_mask("the minister") | get_gram_mask("is the minister")
    )
    assert lexeme_to_report_mask["minist"].right == get_gram_mask("minister here")


def _seed_two_reports(session: Session) -> dict[str, int]:
    report_ids = {
        "titled": seed_bill_report(
            session, "bill-1#", ReportType.BILL, _SITTING_DATE, "The Minister", []
        ),
        "spoken": seed_bill_report(
            session,
            "bill-2#",
            ReportType.BILL,
            _SITTING_DATE,
            "Rent",
            ["Is the minister here? Rent is high."],
        ),
    }
    CRUDReportSearch(session).refresh_views(REPORT_SEARCH_VIEW_NAMES)
    session.commit()
    return report_ids


def test_the_build_holds_the_title_and_the_paragraphs_of_each_report(
    scratch_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(report_search_masks, "_MIN_REPORT_COUNT", 1)
    report_ids = _seed_two_reports(scratch_session)

    lexeme_count = populate_report_search_masks(scratch_session)
    scratch_session.commit()

    assert lexeme_count > 0
    rows = scratch_session.execute(
        text(
            "SELECT report_ids, left_low, left_high FROM report_search_word_mask "
            "WHERE lexeme = 'minist'"
        )
    ).one()
    assert sorted(rows.report_ids) == sorted(report_ids.values())
    report_id_to_left = {
        report_id: (low, high)
        for report_id, low, high in zip(rows.report_ids, rows.left_low, rows.left_high)
    }
    title_mask = get_gram_mask("the minister")
    assert report_id_to_left[report_ids["titled"]] == (
        get_signed_half(title_mask & ((1 << 64) - 1)),
        get_signed_half(title_mask >> 64),
    )
    spoken_mask = title_mask | get_gram_mask("is the minister")
    assert report_id_to_left[report_ids["spoken"]] == (
        get_signed_half(spoken_mask & ((1 << 64) - 1)),
        get_signed_half(spoken_mask >> 64),
    )


def test_a_lexeme_below_the_floor_gets_no_row(scratch_session: Session) -> None:
    _seed_two_reports(scratch_session)

    populate_report_search_masks(scratch_session)
    scratch_session.commit()

    assert (
        scratch_session.execute(
            text("SELECT count(*) FROM report_search_word_mask")
        ).scalar_one()
        == 0
    )


def test_a_rebuild_replaces_the_rows_of_the_last_build(
    scratch_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(report_search_masks, "_MIN_REPORT_COUNT", 1)
    _seed_two_reports(scratch_session)
    populate_report_search_masks(scratch_session)
    scratch_session.commit()
    first_count = scratch_session.execute(
        text("SELECT count(*) FROM report_search_word_mask")
    ).scalar_one()

    populate_report_search_masks(scratch_session)
    scratch_session.commit()

    assert (
        scratch_session.execute(
            text("SELECT count(*) FROM report_search_word_mask")
        ).scalar_one()
        == first_count
    )


def test_an_edited_paragraph_is_found_after_the_rebuild(
    scratch_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(report_search_masks, "_MIN_REPORT_COUNT", 1)
    report_ids = _seed_two_reports(scratch_session)
    populate_report_search_masks(scratch_session)
    scratch_session.commit()
    scratch_session.execute(
        text(
            "UPDATE speech SET transcript = 'That a passing minister was here.' "
            "WHERE report_id = :report_id"
        ),
        {"report_id": report_ids["spoken"]},
    )
    scratch_session.commit()
    CRUDReportSearch(scratch_session).refresh_views(REPORT_SEARCH_VIEW_NAMES)
    scratch_session.commit()

    populate_report_search_masks(scratch_session)
    scratch_session.commit()

    left_low = scratch_session.execute(
        text(
            "SELECT left_low[array_position(report_ids, :report_id)] "
            "FROM report_search_word_mask WHERE lexeme = 'minist'"
        ),
        {"report_id": report_ids["spoken"]},
    ).scalar_one()
    expected = get_gram_mask("passing minister") | get_gram_mask("a passing minister")
    assert left_low == get_signed_half(expected & ((1 << 64) - 1))


def test_a_lexeme_that_falls_below_the_floor_keeps_a_row_with_no_reports(
    scratch_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(report_search_masks, "_MIN_REPORT_COUNT", 1)
    _seed_two_reports(scratch_session)
    populate_report_search_masks(scratch_session)
    scratch_session.commit()
    monkeypatch.setattr(report_search_masks, "_MIN_REPORT_COUNT", 3)

    populate_report_search_masks(scratch_session)
    scratch_session.commit()

    assert (
        scratch_session.execute(
            text(
                "SELECT count(*) FROM report_search_word_mask "
                "WHERE cardinality(report_ids) > 0"
            )
        ).scalar_one()
        == 0
    )
