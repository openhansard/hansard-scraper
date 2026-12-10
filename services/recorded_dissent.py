import re
from dataclasses import dataclass
from typing import Optional

from enums import RecordedDissentChoice

# NOTE: the SQL filter for these lines must match every line this rule reads, so it is looser: the opening words and either choice word
LINE_FILTER_PATTERN = r"^\s*hon\.?\s+members?\s.*(dissent|abstention|abstain)"
_LINE_PATTERN = re.compile(
    r"^Hon\.?\s+Members?\s+(?:(?P<names>.+?)\s+)?(?P<action>(?:rose|stood|raised|indicated)\b.*)$",
    re.DOTALL,
)
_DISSENT_PATTERN = re.compile(r"\bdissent\b", re.IGNORECASE)
_ABSTENTION_PATTERN = re.compile(r"\babst(?:entions?|ain(?:ed|ing)?)\b", re.IGNORECASE)
_NAME_SEPARATOR_PATTERN = re.compile(r"\s*,\s*(?:and\s+)?|\s+and\s+")
_NAME_TRIM_CHARACTERS = " .,;"


@dataclass(frozen=True)
class RecordedDissentLine:
    choice: RecordedDissentChoice
    printed_names: list[str]


def _get_choice(action: str) -> Optional[RecordedDissentChoice]:
    is_dissent = _DISSENT_PATTERN.search(action) is not None
    is_abstention = _ABSTENTION_PATTERN.search(action) is not None
    if is_dissent == is_abstention:
        return None
    if is_dissent:
        return RecordedDissentChoice.DISSENT
    return RecordedDissentChoice.ABSTENTION


# NOTE: the line names only the Members who rose; a Member it leaves out may have been away, so the line says nothing of anyone else
def get_recorded_dissent_line(transcript: str) -> Optional[RecordedDissentLine]:
    line_match = _LINE_PATTERN.match(transcript.strip())
    if line_match is None:
        return None
    choice = _get_choice(line_match["action"])
    if choice is None:
        return None
    names = line_match["names"]
    if names is None:
        return RecordedDissentLine(choice, [])
    return RecordedDissentLine(
        choice,
        [
            printed_name.strip(_NAME_TRIM_CHARACTERS)
            for printed_name in _NAME_SEPARATOR_PATTERN.split(names)
            if printed_name.strip(_NAME_TRIM_CHARACTERS) != ""
        ],
    )
