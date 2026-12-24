import re
from typing import Optional

# NOTE: longest first, so a shorter prefix never matches ahead of a longer one.
TITLE_PREFIXES = (
    "The Honourable Mr ",
    "The Honourable Mrs ",
    "The Honourable Dr ",
    "The Honourable Miss ",
    "The Honourable Ms ",
    "The Honourable Inche ",
    "The Honourable Encik ",
    "The Honourable ",
    "The Hon. Mr ",
    "The Hon. Mrs ",
    "The Hon. Dr ",
    "The Hon. Miss ",
    "The Hon. Ms ",
    "The Hon. Inche ",
    "The Hon. ",
    "Assoc. Prof. ",
    "Assoc Prof ",
    "Er Dr ",
    "Er ",
    "BG (NS) ",
    "BG [NS] ",
    "MG [NS] ",
    "MG (NS) ",
    "RAdm (NS) ",
    "RAdm ",
    "BG ",
    "MG ",
    "Prof. ",
    "Prof ",
    "Maj. ",
    "Maj ",
    "Dr. ",
    "Dr, ",
    "Mr. ",
    "Mr, ",
    "Mi. ",
    "mr ",
    "Dr ",
    "Mr ",
    "Mrs ",
    "Miss ",
    "Ms ",
    "Mdm ",
    "Madam ",
    "Inche ",
    "Encik ",
    "Sir ",
    "Dato ",
    "Tun Dato ",
    "Tun ",
    "Asst Prof ",
    "Asst. Prof. ",
    "Tuan Haji ",
    "Haji ",
    "Hj. ",
    "Hj ",
    "Cdre (Res) ",
    "Cdre ",
    "[NS] ",
    "(NS) ",
)

OPENING_PARENTHESIS = "("
CLOSING_PARENTHESIS = ")"
LABEL_COLON = ":"
MP_NAME_SEPARATOR = ";"
INVERTED_NAME_SEPARATOR = ", "

CHAIR_FORM_PATTERN = re.compile(
    r"^(?:Mr|Mdm|Madam)\s+(?:Deputy\s+)?(?:Speaker|Sppeaker|Speake)\b"
    r"|^(?:The\s+)?(?:Deputy\s+)?(?:Speaker|Chairman)\b",
    re.IGNORECASE,
)

_INVERTED_TITLE_SUFFIXES = frozenset(
    {"Dr", "Mdm", "Mr", "Mrs", "Ms", "Prof", "Assoc Prof", "RAdm", "BG"}
)

_MIN_INVERTED_TITLE_SUFFIX_PART_COUNT = 3

_SPACE_BETWEEN_PERIODED_INITIALS_PATTERN = r"(?<=[A-Z]\.) (?=[A-Z]\.)"
_MOHD_PERIOD_PATTERN = r"\bMohd\."
_MOHD = "Mohd"
_MOHAMED = "Mohamed"
_HYPHEN = "-"
_SPACE = " "
_PERIOD_BETWEEN_INITIALS_PATTERN = r"(?<=[A-Z])\.(?=[A-Z])"
_INITIAL_PERIOD_PATTERN = r"([A-Z])\."
_WHITESPACE_RUN_PATTERN = r"\s+"
_BIN_PARTICLE_PATTERN = r"\s+bin(?:te)?\s+"
_MIDDLE_HAJI_PATTERN = r"\s+(?:[Tt]uan\s+)?(?:[Hh]aji|[Hh]j\.?)\s+"
_MOHAMED_SPELLING_RE = re.compile(
    r"\b(?:Mohamed|Mohd|Muhammad|Muhamad|Mohamad|Mohammed|Mohammad)\b", re.IGNORECASE
)
_SPACED_INITIALS_PATTERN = r"\b([A-Z])((?:\s+[A-Z])+)\b"


def normalize_name(name: str) -> str:
    # NOTE: a lone-initial period ("S. Iswaran") stays, because some Speaker.name values keep it ("A. Rahim Ishak") and others drop it.
    name = re.sub(_SPACE_BETWEEN_PERIODED_INITIALS_PATTERN, "", name)
    return re.sub(_MOHD_PERIOD_PATTERN, _MOHD, name)


def period_normalize(name: str) -> str:
    normalized = re.sub(_PERIOD_BETWEEN_INITIALS_PATTERN, _SPACE, name)
    normalized = re.sub(_INITIAL_PERIOD_PATTERN, r"\1", normalized)
    normalized = re.sub(_WHITESPACE_RUN_PATTERN, _SPACE, normalized)
    return normalized.strip().lower()


def strip_bin(name: str) -> str:
    return re.sub(_BIN_PARTICLE_PATTERN, _SPACE, name, flags=re.IGNORECASE).strip()


def strip_middle_haji(name: str) -> str:
    return re.sub(_MIDDLE_HAJI_PATTERN, _SPACE, name).strip()


def fold_mohamed(name: str) -> str:
    return _MOHAMED_SPELLING_RE.sub(_MOHAMED, name)


def is_holding_mohamed(name: str) -> bool:
    return _MOHAMED_SPELLING_RE.search(name) is not None


def spelling_normalize(name: str) -> str:
    normalized = name.replace(_HYPHEN, _SPACE)
    normalized = re.sub(
        _SPACED_INITIALS_PATTERN,
        lambda initials_match: initials_match.group(1)
        + initials_match.group(2).replace(_SPACE, ""),
        normalized,
    )
    return re.sub(_WHITESPACE_RUN_PATTERN, _SPACE, normalized).strip()


def strip_title(text: str) -> str:
    while True:
        for prefix in TITLE_PREFIXES:
            if text.startswith(prefix):
                text = text[len(prefix) :]
                break
        else:
            return text


def invert_to_natural(speaker_name: str) -> Optional[str]:
    if INVERTED_NAME_SEPARATOR not in speaker_name:
        return None
    parts = speaker_name.split(INVERTED_NAME_SEPARATOR)
    if (
        len(parts) >= _MIN_INVERTED_TITLE_SUFFIX_PART_COUNT
        and parts[-1] in _INVERTED_TITLE_SUFFIXES
    ):
        return strip_title(f"{_SPACE.join(parts[1:-1])} {parts[0]}").strip()
    return strip_title(f"{INVERTED_NAME_SEPARATOR.join(parts[1:])} {parts[0]}").strip()
