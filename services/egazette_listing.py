import re
from dataclasses import dataclass

from enums import EgazetteSupplementKind
from exceptions import HansardEgazetteSupplementError

_SUPPLEMENT_PATH_RE = re.compile(
    r'referenceLinkHref\\?":\\?"(/\d{4}/Legislative Supplements/(?:Bills|Acts) Supplement/[^"\\]+)\\?"'
)
_SUPPLEMENT_FILE_RE = re.compile(
    r"/(\d{4})/Legislative Supplements/(Bills|Acts) Supplement/(?:\d{2}(?:bills|acts))?(\d+)\.pdf"
)
_PRINTED_KIND_TO_SUPPLEMENT_KIND = {
    "Bills": EgazetteSupplementKind.BILLS,
    "Acts": EgazetteSupplementKind.ACTS,
}


@dataclass(frozen=True)
class EgazetteListingItem:
    path: str
    year: int
    supplement_kind: EgazetteSupplementKind
    number: int


def _build_listing_item(path: str) -> EgazetteListingItem:
    match = _SUPPLEMENT_FILE_RE.fullmatch(path)
    if match is None:
        raise HansardEgazetteSupplementError(
            f"The eGazette listing path {path} holds no supplement number"
        )
    return EgazetteListingItem(
        path,
        int(match.group(1)),
        _PRINTED_KIND_TO_SUPPLEMENT_KIND[match.group(2)],
        int(match.group(3)),
    )


def get_egazette_listing_items(listing_html: str) -> list[EgazetteListingItem]:
    return [
        _build_listing_item(path)
        for path in dict.fromkeys(_SUPPLEMENT_PATH_RE.findall(listing_html))
    ]
