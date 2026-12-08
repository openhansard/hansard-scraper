import re
from dataclasses import dataclass

from utils.title_key import get_bill_title_key

_CONTROL_CHARACTER = re.compile(r"[\x00-\x1f\x7f]")
_PRIVATE_USE_CHARACTER = re.compile(r"[\uf000-\uf0ff]")
_PAGE_HEADER = re.compile(r"No\.\s?\d+\s+\d{1,2}\s+[A-Z]{3,9}\s+\d{4}\s+\d+")
_BILL_HEADING = re.compile(
    r"(?:(?:^|\s)\d{1,3}\.?\s|^|[.;:\]]\s)"
    r"(?P<printed_title>[A-Z](?:No\.\s?\d|[^.;:–\"“”\[\]]){1,250}?(?<!\bthe )Bill)"
    r"(?:\s*\[\s*Bill\s+No\.?[^\]]{0,20}\])?\s*,?\s*(?:[–−—\-(]|read\b)"
)
_NON_LETTER = re.compile(r"[^a-z]")
_FIRST_READING = re.compile(r"readthefirsttime")
_THIRD_READING = re.compile(r"(?<!benow)reada(?:second(?:time)?and)?thirdtime")
_DASH = "–"
_SPACE = " "


@dataclass(frozen=True)
class MinutesBillReading:
    printed_title: str
    title_key: str
    is_first_reading: bool
    is_third_reading: bool


def _get_minutes_line(extracted_text: str) -> str:
    without_control = _CONTROL_CHARACTER.sub(_SPACE, extracted_text)
    with_dashes = _PRIVATE_USE_CHARACTER.sub(_DASH, without_control)
    return _PAGE_HEADER.sub(_SPACE, _SPACE.join(with_dashes.split()))


def get_minutes_bill_readings(extracted_text: str) -> list[MinutesBillReading]:
    minutes_line = _get_minutes_line(extracted_text)
    headings = list(_BILL_HEADING.finditer(minutes_line))
    bill_readings: list[MinutesBillReading] = []
    for i, heading in enumerate(headings):
        item_end = headings[i + 1].start() if i + 1 < len(headings) else None
        item_letters = _NON_LETTER.sub(
            "", minutes_line[heading.end() : item_end].lower()
        )
        bill_readings.append(
            MinutesBillReading(
                printed_title=heading["printed_title"],
                title_key=get_bill_title_key(heading["printed_title"]),
                is_first_reading=_FIRST_READING.search(item_letters) is not None,
                is_third_reading=_THIRD_READING.search(item_letters) is not None,
            )
        )
    return bill_readings
