import re
from dataclasses import dataclass
from typing import Optional

from bs4 import BeautifulSoup
from bs4.element import Tag

from exceptions import HansardSsoListingError

_PDF_SIZE_PATTERN = re.compile(r"\((.+)\)")
_HTML_PARSER = "html.parser"
_TITLE_ANCHOR_SELECTOR = "a.non-ajax"
_PDF_ANCHOR_SELECTOR = "a.file-download"
_NUMBER_CELL_SELECTOR = "td.col-no"
_LISTING_ROW_SELECTOR = "tr[data-toggle=popover]"
_HREF_ATTRIBUTE = "href"
_PDF_SIZE_ATTRIBUTE = "data-size"


@dataclass(frozen=True)
class ListingRow:
    printed_title: str
    printed_number: str
    link: str
    pdf_link: Optional[str]
    pdf_size: Optional[str]


@dataclass(frozen=True)
class ActListingRow:
    printed_title: str
    link: str
    printed_chapter: Optional[str]


@dataclass(frozen=True)
class _TitleLink:
    printed_title: str
    link: str


def _build_title_link(table_row: Tag) -> _TitleLink:
    title_anchor = table_row.select_one(_TITLE_ANCHOR_SELECTOR)
    if title_anchor is None:
        raise HansardSsoListingError("A listing row holds no title link")
    link = title_anchor.get(_HREF_ATTRIBUTE)
    if not isinstance(link, str):
        raise HansardSsoListingError("A listing row's title link has no href")
    return _TitleLink(printed_title=title_anchor.get_text().strip(), link=link)


def _build_listing_row(table_row: Tag) -> ListingRow:
    title_link = _build_title_link(table_row)
    link = title_link.link
    number_cell = table_row.select_one(_NUMBER_CELL_SELECTOR)
    if number_cell is None:
        raise HansardSsoListingError(f"The listing row of {link} has no number")
    pdf_anchor = table_row.select_one(_PDF_ANCHOR_SELECTOR)
    if pdf_anchor is None:
        return ListingRow(
            printed_title=title_link.printed_title,
            printed_number=number_cell.get_text().strip(),
            link=link,
            pdf_link=None,
            pdf_size=None,
        )
    pdf_link = pdf_anchor.get(_HREF_ATTRIBUTE)
    if not isinstance(pdf_link, str):
        raise HansardSsoListingError(f"The PDF link of {link} has no href")
    pdf_size_match = _PDF_SIZE_PATTERN.search(
        str(pdf_anchor.get(_PDF_SIZE_ATTRIBUTE, ""))
    )
    if pdf_size_match is None:
        raise HansardSsoListingError(f"The PDF link of {link} has no size")
    return ListingRow(
        printed_title=title_link.printed_title,
        printed_number=number_cell.get_text().strip(),
        link=link,
        pdf_link=pdf_link,
        pdf_size=pdf_size_match.group(1),
    )


def parse_sso_listing_rows(html: str) -> list[ListingRow]:
    soup = BeautifulSoup(html, _HTML_PARSER)
    return [
        _build_listing_row(table_row)
        for table_row in soup.select(_LISTING_ROW_SELECTOR)
    ]


def _build_act_listing_row(table_row: Tag) -> ActListingRow:
    title_link = _build_title_link(table_row)
    chapter_cell = table_row.select_one(_NUMBER_CELL_SELECTOR)
    return ActListingRow(
        printed_title=title_link.printed_title,
        link=title_link.link,
        printed_chapter=None
        if chapter_cell is None
        else chapter_cell.get_text().strip(),
    )


def parse_sso_act_listing_rows(html: str) -> list[ActListingRow]:
    soup = BeautifulSoup(html, _HTML_PARSER)
    return [
        _build_act_listing_row(table_row)
        for table_row in soup.select(_LISTING_ROW_SELECTOR)
    ]
