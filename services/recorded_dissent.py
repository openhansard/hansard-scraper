import re
from dataclasses import dataclass
from typing import Optional

from enums import RecordedDissentChoice

# NOTE: the SQL filter for these lines must match every line this rule reads, so it is looser: the opening words, with a title or a choice word after them
LINE_FILTER_PATTERN = r"^\s*(\[_)?\s*hon\.?\s+members?\s+((mr|ms|mdm|mrs|miss|dr|assoc|prof)\.?\s|.*(dissent|abstention|abstain))"
_MARKUP_PATTERN = re.compile(r"^\[_\s*(?P<text>.*?)\s*_\]$", re.DOTALL)
_LINE_PATTERN = re.compile(
    r"^Hon\.?\s+Members?\s+(?:(?P<names>.+?)\s+)?(?P<action>(?:rose|stood|raised|indicated)\b.*)$",
    re.DOTALL,
)
_DISSENT_PATTERN = re.compile(r"\bdissent(?:ing)?\b", re.IGNORECASE)
_ABSTENTION_PATTERN = re.compile(r"\babst(?:entions?|ain(?:ed|ing)?)\b", re.IGNORECASE)
_OBJECTION_PATTERN = re.compile(r"\bobjections?\b", re.IGNORECASE)
_NAME_SEPARATOR_PATTERN = re.compile(r"\s*,\s*(?:and\s+)?|\s+and\s+")
_NAME_TRIM_CHARACTERS = " .,;"
_MAX_ROWS_BEFORE_LINE_FOR_REQUEST = 3


@dataclass(frozen=True)
class RecordedDissentLine:
    # NOTE: None when the line names who rose but not why ("raised their hands"); the Chair's request just above it then gives the choice
    choice: Optional[RecordedDissentChoice]
    printed_names: list[str]


def _get_choice(
    text: str, is_objection_dissent: bool
) -> tuple[bool, Optional[RecordedDissentChoice]]:
    is_dissent = _DISSENT_PATTERN.search(text) is not None or (
        is_objection_dissent and _OBJECTION_PATTERN.search(text) is not None
    )
    is_abstention = _ABSTENTION_PATTERN.search(text) is not None
    if is_dissent and is_abstention:
        return True, None
    if is_dissent:
        return True, RecordedDissentChoice.DISSENT
    if is_abstention:
        return True, RecordedDissentChoice.ABSTENTION
    return False, None


def _get_unmarked_text(transcript: str) -> str:
    text = transcript.strip()
    markup_match = _MARKUP_PATTERN.match(text)
    return text if markup_match is None else markup_match["text"]


# NOTE: the line names only the Members who rose; a Member it leaves out may have been away, so the line says nothing of anyone else. A line with no names ("Hon Members indicated dissent.") is the House on the voices, not a recorded dissent
def get_recorded_dissent_line(transcript: str) -> Optional[RecordedDissentLine]:
    line_match = _LINE_PATTERN.match(_get_unmarked_text(transcript))
    if line_match is None or line_match["names"] is None:
        return None
    is_choice_printed, choice = _get_choice(line_match["action"], False)
    if is_choice_printed and choice is None:
        return None
    printed_names = [
        printed_name.strip(_NAME_TRIM_CHARACTERS)
        for printed_name in _NAME_SEPARATOR_PATTERN.split(line_match["names"])
        if printed_name.strip(_NAME_TRIM_CHARACTERS) != ""
    ]
    if not printed_names:
        return None
    return RecordedDissentLine(choice, printed_names)


# NOTE: reads the nearest of the rows just above a line that names a choice ("who wants to have their dissent recorded", "who is abstaining", "their objection to clause 5 recorded")
def get_requested_choice(
    transcripts_before_line: list[str],
) -> Optional[RecordedDissentChoice]:
    for transcript in reversed(
        transcripts_before_line[-_MAX_ROWS_BEFORE_LINE_FOR_REQUEST:]
    ):
        is_choice_printed, choice = _get_choice(transcript, True)
        if is_choice_printed:
            return choice
    return None
