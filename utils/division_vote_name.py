import re
from dataclasses import dataclass

from enums import DivisionVoteChoice
from utils.names import period_normalize


@dataclass(frozen=True)
class ParsedVoteName:
    ordinal: int
    printed_name: str
    vote_choice: DivisionVoteChoice


_TRAILING_TITLES = frozenset({"madam", "miss", "mrs", "mr", "dr"})
_TRAILING_NOTE_PATTERN = re.compile(r"\s+\([^()]*\)[.,]?$")
_PERIOD = "."
_COMMA = ","
_ABSENT_NOTE_PATTERN = re.compile(r"\(absent\)\.?", re.IGNORECASE)
_TRAILING_PUNCTUATION_PATTERN = re.compile(r"[,.'\"\s]+$")
_SURNAME_PERIOD_BEFORE_INITIAL_PATTERN = re.compile(
    r"^([A-Z][A-Za-z'-]+)\. (?=[A-Z]\b)"
)
_COMMA_WITHOUT_SPACE_PATTERN = re.compile(r",(?=\S)")
_WORD_PERIOD_PATTERN = re.compile(r"\b([A-Za-z]{2,})\.(?=\s|$)")
_GLUED_CAPITAL_PATTERN = re.compile(r"([a-z])([A-Z])")
_TRAILING_TITLE_PATTERN = re.compile(r",?\s+(?:Madam|Miss|Mdm|Mrs)$")
_SINGLE_LETTER_RUN_PATTERN = re.compile(r"\b[A-Z](?:\s+[A-Z])+\b")
_WHITESPACE_PATTERN = re.compile(r"\s+")
_MOHAMED_SPELLINGS = frozenset(
    {"mohammed", "mohamad", "mohd", "mohammad", "muhammad", "muhamad"}
)
_LEFT_OUT_WORDS = frozenset({"haji", "hj", "al-haj", "mr", "madam", "dato", "bin"})
_GLUED_PERIOD_PATTERN = re.compile(r"(?<=[a-z]{2})\.(?=[a-z])")
_MOHAMED = "mohamed"
_SPACE = " "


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


def _clean_lookup_key(name: str) -> str:
    key = _ABSENT_NOTE_PATTERN.sub("", name).strip()
    key = _TRAILING_PUNCTUATION_PATTERN.sub("", key)
    key = _SURNAME_PERIOD_BEFORE_INITIAL_PATTERN.sub(r"\1, ", key)
    key = _COMMA_WITHOUT_SPACE_PATTERN.sub(", ", key)
    key = _WORD_PERIOD_PATTERN.sub(r"\1", key)
    key = _GLUED_CAPITAL_PATTERN.sub(r"\1 \2", key)
    key = _TRAILING_TITLE_PATTERN.sub("", key)
    return key.strip()


def _join_single_letters(key: str) -> str:
    return _SINGLE_LETTER_RUN_PATTERN.sub(
        lambda letter_run: _WHITESPACE_PATTERN.sub("", letter_run.group(0)), key
    )


# NOTE: these keys only look a name up; printed_name keeps what the record prints. The joined key is a second key, so "Lingam, S V" still reaches "Lingam, S.V.".
def get_vote_lookup_keys(name: str) -> list[str]:
    key = _clean_lookup_key(name)
    return list(dict.fromkeys((key, _join_single_letters(key))))


def get_name_words(name: str) -> frozenset[str]:
    return frozenset(
        _MOHAMED if word in _MOHAMED_SPELLINGS else word
        for word in _GLUED_PERIOD_PATTERN.sub(_SPACE, period_normalize(name))
        .replace(_COMMA, _SPACE)
        .split()
        if word not in _LEFT_OUT_WORDS
    )
