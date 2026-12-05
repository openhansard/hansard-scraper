import re
from dataclasses import dataclass

from enums import DivisionVoteChoice


@dataclass(frozen=True)
class ParsedVoteName:
    ordinal: int
    printed_name: str
    vote_choice: DivisionVoteChoice


_TRAILING_TITLES = frozenset({"madam", "miss", "mrs", "mr", "dr"})
_TRAILING_NOTE_PATTERN = re.compile(r"\s+\([^()]*\)[.,]?$")
_PERIOD = "."
_COMMA = ","


def _strip_final_period(name: str) -> str:
    last_word = name.split()[-1]
    if not last_word.endswith(_PERIOD):
        return name
    last_word_without_period = last_word[:-1]
    if _PERIOD in last_word_without_period or len(last_word_without_period) == 1:
        return name
    return name[:-1]


def get_name_to_resolve(printed_name: str) -> str:
    name = _strip_final_period(_TRAILING_NOTE_PATTERN.sub("", printed_name.strip()))
    words = name.split()
    if len(words) > 1 and words[-1].rstrip(_PERIOD).lower() in _TRAILING_TITLES:
        name = _strip_final_period(name[: -len(words[-1])].strip().rstrip(_COMMA))
    return name
