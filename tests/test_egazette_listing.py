import pytest

from enums import EgazetteSupplementKind
from exceptions import HansardEgazetteSupplementError
from services.egazette_listing import EgazetteListingItem, get_egazette_listing_items

_LISTING_HTML = (
    '{\\"referenceLinkHref\\":\\"/2026/Legislative Supplements/Bills Supplement/26bills15.pdf\\",'
    '\\"itemTitle\\":\\"Civil Defence Shelter and Fire Safety (Miscellaneous Amendments) Bill\\"}'
    '{\\"referenceLinkHref\\":\\"/2026/Legislative Supplements/Acts Supplement/26acts20.pdf\\"}'
    '{\\"referenceLinkHref\\":\\"/2026/Legislative Supplements/Subsidiary Legislation Supplement/26sls523.pdf\\"}'
    '{\\"referenceLinkHref\\":\\"/2026/Advertisements/26adv6837a.pdf\\"}'
    '{\\"referenceLinkHref\\":\\"/2026/Legislative Supplements/Bills Supplement/26bills15.pdf\\"}'
)


def test_get_egazette_listing_items_reads_bills_and_acts_paths_once() -> None:
    assert get_egazette_listing_items(_LISTING_HTML) == [
        EgazetteListingItem(
            "/2026/Legislative Supplements/Bills Supplement/26bills15.pdf",
            2026,
            EgazetteSupplementKind.BILLS,
            15,
        ),
        EgazetteListingItem(
            "/2026/Legislative Supplements/Acts Supplement/26acts20.pdf",
            2026,
            EgazetteSupplementKind.ACTS,
            20,
        ),
    ]


def test_get_egazette_listing_items_reads_an_old_style_name() -> None:
    listing_html = (
        '"referenceLinkHref":"/2026/Legislative Supplements/Bills Supplement/14.pdf"'
    )

    assert get_egazette_listing_items(listing_html) == [
        EgazetteListingItem(
            "/2026/Legislative Supplements/Bills Supplement/14.pdf",
            2026,
            EgazetteSupplementKind.BILLS,
            14,
        )
    ]


def test_get_egazette_listing_items_raises_on_a_name_with_no_number() -> None:
    listing_html = '"referenceLinkHref":"/2026/Legislative Supplements/Bills Supplement/26bills15a.pdf"'

    with pytest.raises(HansardEgazetteSupplementError, match="no supplement number"):
        get_egazette_listing_items(listing_html)
