import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from os.path import commonprefix

_PRIME_MINISTERS_OFFICE = "Prime Minister's Office"
_PRIME_MINISTER = "Prime Minister"
_DEPUTY = "Deputy"
_DEPUTY_PRIME_MINISTER = "Deputy Prime Minister"
_SENIOR_MINISTER = "Senior Minister"
_CHIEF_MINISTER = "Chief Minister"
_PARLIAMENTARY_SECRETARY = "Parliamentary Secretary"
_MINISTER = "Minister"
_MINISTERS = "Ministers"
_MINISTER_OF_STATE = "Minister of State"
_MINISTRY = "Ministry"
_SENIOR = "Senior"
_HOUSE_OFFICES = ("Leader of the House", "Government Whip")
_MISPRINT_RANK_WORDS = (_MINISTER, _SENIOR, _DEPUTY)
_PARLIAMENTARY_SECRETARY_MISPRINT_RATIO = 0.8
_MINISTRY_MISPRINT_COVERAGE = 0.5
_MINISTRY_MISPRINT_MIN_RUN = 3
_SMALL_WORDS = ("of", "the", "and", "for", "in", "to")
_ROLE = re.compile(
    r"((?:Acting |Second |First |Coordinating |Assistant )?"
    r"(?:Deputy Prime Minister|Prime Minister|Senior Minister of State|Minister of State|"
    r"Senior Parliamentary Secretary|Parliamentary Secretary|Senior Minister|Chief Minister|Minister Mentor|"
    r"Minister-in-charge|(?<!Chief )Minister))"
    r"(?![\w'-]|(?<=\bMinister) (?!For\b)[A-Z])"
)
_DEPUTY_PRIME_MINISTER_CLAUSE = re.compile(
    r"\b(first |second )?deputy\.? prime\b", re.IGNORECASE
)
_SUBORDINATE_CLAUSE = re.compile(r"[\s.]*to ?the\b")
_HOUSE_OFFICE_CLAUSE = re.compile(
    r"\b(acting |deputy )?(leader of the house|government ?whip)\b", re.IGNORECASE
)
_TRAILING_SUBORDINATE_CLAUSE = re.compile(r"\bto ?the\s*$")
_COVERING = re.compile(r"\(covering\)", re.IGNORECASE)
_WORD = re.compile(r"[A-Za-z]+")
_JOINED_RANK_WORD = re.compile(r"\b(Prime|Senior|Deputy)(?=[A-Z])")
_PARLIAMENTARY_SECRETARY_HEAD = re.compile(r"^(.*?)(\S+ \S+)(?=[\s.]*to ?the\b)")
_HYPHEN_LINE_BREAK = re.compile(r"(?<=[a-z]-) (?=[a-z])")
_MINISTER_STATE_MISPRINT = re.compile(r"\bMinister State\b")
_MINISTRY_AFTER_MINISTER_OF_STATE = re.compile(
    r"(?<=Minister of State, )Minister(?= of\b)"
)
_TITLE_PUNCTUATION = re.compile(r"[.,;]")
_HONORIFIC = re.compile(r"^(The Honourable\s+)?(Mr|Mdm)\s+", re.IGNORECASE)


@dataclass(frozen=True)
class OfficeLane:
    name: str
    role: str


@dataclass(frozen=True)
class _RoleClause:
    role: str
    text: str


def _is_rank_word_misprint(word: str, rank_word: str) -> bool:
    if word == rank_word or word == _MINISTERS:
        return False
    shared_prefix_length = len(commonprefix((word, rank_word)))
    return (
        word[shared_prefix_length + 1 :] == rank_word[shared_prefix_length + 1 :]
        or word[shared_prefix_length:] == rank_word[shared_prefix_length + 1 :]
        or word[shared_prefix_length + 1 :] == rank_word[shared_prefix_length:]
    )


def _get_rank_word(word_match: re.Match[str]) -> str:
    word = word_match.group(0)
    return next(
        (
            rank_word
            for rank_word in _MISPRINT_RANK_WORDS
            if _is_rank_word_misprint(word, rank_word)
        ),
        word,
    )


def _get_parliamentary_secretary_head(head_match: re.Match[str]) -> str:
    rank_prefix, rank_words = head_match.groups()
    if (
        SequenceMatcher(
            None, rank_words.lower(), _PARLIAMENTARY_SECRETARY.lower(), autojunk=False
        ).ratio()
        < _PARLIAMENTARY_SECRETARY_MISPRINT_RATIO
    ):
        return head_match.group(0)
    return _TITLE_PUNCTUATION.sub("", rank_prefix) + _PARLIAMENTARY_SECRETARY


def _get_rank_text(office_printed: str) -> str:
    rank_text = _JOINED_RANK_WORD.sub(r"\1 ", office_printed)
    rank_text = _WORD.sub(_get_rank_word, rank_text)
    rank_text = _PARLIAMENTARY_SECRETARY_HEAD.sub(
        _get_parliamentary_secretary_head, rank_text
    )
    rank_text = _HYPHEN_LINE_BREAK.sub("", rank_text)
    rank_text = _MINISTER_STATE_MISPRINT.sub(_MINISTER_OF_STATE, rank_text)
    return _MINISTRY_AFTER_MINISTER_OF_STATE.sub(_MINISTRY, rank_text)


def _get_no_ministry_lane_name(rank_text: str) -> str:
    words = (
        _HONORIFIC.sub("", _TITLE_PUNCTUATION.sub("", rank_text.strip()))
        .lower()
        .split()
    )
    return " ".join(
        word if index > 0 and word in _SMALL_WORDS else word.capitalize()
        for index, word in enumerate(words)
    )


def _get_ministry_coverage(ministry_name: str, clause: str) -> float:
    matching_blocks = SequenceMatcher(
        None, ministry_name.lower(), clause.lower(), autojunk=False
    ).get_matching_blocks()
    return sum(
        block.size
        for block in matching_blocks
        if block.size >= _MINISTRY_MISPRINT_MIN_RUN
    ) / len(ministry_name)


def _get_prime_minister_role(role_clauses: list[_RoleClause]) -> str:
    return next(
        (
            role_clause.role
            for role_clause in role_clauses
            if role_clause.role.endswith(_PRIME_MINISTER)
            and _DEPUTY not in role_clause.role
        ),
        "",
    )


def _get_closest_clause_role(
    role_clauses: list[_RoleClause], ministry_name: str
) -> str:
    closest_role_clause = max(
        role_clauses,
        key=lambda role_clause: _get_ministry_coverage(ministry_name, role_clause.text),
    )
    if (
        _get_ministry_coverage(ministry_name, closest_role_clause.text)
        < _MINISTRY_MISPRINT_COVERAGE
    ):
        return ""
    return closest_role_clause.role


def _is_subordinate_title(rank_text: str, role_matches: list[re.Match[str]]) -> bool:
    if not role_matches:
        return False
    return (
        _PARLIAMENTARY_SECRETARY in role_matches[0].group(1)
        or _SUBORDINATE_CLAUSE.match(rank_text, role_matches[0].end()) is not None
    )


def _get_role_clause(
    rank_text: str, role_match: re.Match[str], clause_end: int
) -> _RoleClause:
    clause_text = rank_text[role_match.end() : clause_end]
    covering_match = _COVERING.search(clause_text)
    if covering_match is None:
        return _RoleClause(role=role_match.group(1), text=clause_text)
    return _RoleClause(
        role=f"{role_match.group(1)} {covering_match.group(0)}", text=clause_text
    )


def _get_ministry_role(
    rank_text: str, role_matches: list[re.Match[str]], ministry_name: str
) -> str:
    if not role_matches:
        return ""
    if _is_subordinate_title(rank_text, role_matches):
        return role_matches[0].group(1)
    clause_ends = [role_match.start() for role_match in role_matches[1:]] + [
        len(rank_text)
    ]
    role_clauses = [
        _get_role_clause(rank_text, role_match, clause_end)
        for role_match, clause_end in zip(role_matches, clause_ends)
    ]
    printed_clause_role = next(
        (
            role_clause.role
            for role_clause in role_clauses
            if ministry_name in role_clause.text
        ),
        "",
    )
    if printed_clause_role:
        return printed_clause_role
    prime_minister_role = _get_prime_minister_role(role_clauses)
    if ministry_name == _PRIME_MINISTERS_OFFICE and prime_minister_role:
        return prime_minister_role
    if len(role_clauses) == 1:
        return role_clauses[0].role
    return _get_closest_clause_role(role_clauses, ministry_name)


def _get_deputy_prime_minister_lanes(rank_text: str) -> list[OfficeLane]:
    deputy_prime_minister_match = _DEPUTY_PRIME_MINISTER_CLAUSE.search(rank_text)
    if deputy_prime_minister_match is None:
        return []
    return [
        OfficeLane(
            name=_PRIME_MINISTERS_OFFICE,
            role=(deputy_prime_minister_match.group(1) or "").capitalize()
            + _DEPUTY_PRIME_MINISTER,
        )
    ]


def _get_house_office_name(house_office_match: re.Match[str]) -> str:
    rank_prefix, printed_office = house_office_match.groups()
    house_office = next(
        office
        for office in _HOUSE_OFFICES
        if office.replace(" ", "").lower() == printed_office.replace(" ", "").lower()
    )
    return f"{(rank_prefix or '').capitalize()}{house_office}"


def _get_house_office_lanes(rank_text: str) -> list[OfficeLane]:
    return [
        OfficeLane(name=_get_house_office_name(house_office_match), role="")
        for house_office_match in _HOUSE_OFFICE_CLAUSE.finditer(rank_text)
        if _TRAILING_SUBORDINATE_CLAUSE.search(rank_text, 0, house_office_match.start())
        is None
    ]


def _get_office_clause_lanes(
    rank_text: str, role_matches: list[re.Match[str]]
) -> list[OfficeLane]:
    roles = [role_match.group(1) for role_match in role_matches]
    return _get_deputy_prime_minister_lanes(rank_text) + [
        office_lane
        for role, office_lane in (
            (
                _SENIOR_MINISTER,
                OfficeLane(name=_PRIME_MINISTERS_OFFICE, role=_SENIOR_MINISTER),
            ),
            (_CHIEF_MINISTER, OfficeLane(name=_CHIEF_MINISTER, role="")),
        )
        if role in roles
    ]


def get_office_lanes(
    office_printed: str, ministry_names: list[str]
) -> list[OfficeLane]:
    rank_text = _get_rank_text(office_printed)
    role_matches = list(_ROLE.finditer(rank_text))
    lanes = (
        [
            OfficeLane(
                name=ministry_name,
                role=_get_ministry_role(rank_text, role_matches, ministry_name),
            )
            for ministry_name in ministry_names
        ]
        + (
            []
            if _is_subordinate_title(rank_text, role_matches)
            else _get_office_clause_lanes(rank_text, role_matches)
        )
        + _get_house_office_lanes(rank_text)
    )
    if lanes:
        return list(dict.fromkeys(lanes))
    return [
        OfficeLane(
            name=role_matches[0].group(1)
            if role_matches
            else _get_no_ministry_lane_name(rank_text),
            role="",
        )
    ]
