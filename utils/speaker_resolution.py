import re
from dataclasses import dataclass
from typing import Optional

from enums import DivisionVoteNameRule
from utils.division_vote_name import get_vote_lookup_keys
from utils.names import (
    fold_mohamed,
    invert_to_natural,
    normalize_name,
    period_normalize,
    spelling_normalize,
    strip_bin,
    strip_middle_haji,
    strip_title,
)
from utils.near_miss_name import NearMissRoster
from utils.speaker_resolution_constants import (
    COLONIAL_PARLIAMENT_FALLBACKS,
    COLONIAL_PARLIAMENT_NUMBER,
)

_OCR_FORM_TO_CORRECTED_NAME: dict[str, str] = {
    "yong nyuk lm": "Yong Nyuk Lin",
    "gob keng swee": "Goh Keng Swee",
    "yaacoh bin mohamed": "Yaacob Bin Mohamed",
    "ng kah tins": "Ng Kah Ting",
    "lob miaw gong": "Loh Miaw Gong",
    "urn cheng lock": "Lim Cheng Lock",
    "tan kb gan": "Tan Kia Gan",
    "rahmat bin kenap a1-haj": "Rahmat Bin Kenap",
    "haii rahmat bin kenap": "Rahmat Bin Kenap",
    "s rajaratnarn": "S. Rajaratnam",
    "s rajaratam": "S. Rajaratnam",
    "yaacob bin mohamed al-haj": "Yaacob Bin Mohamed",
    "inche. ahmad jabri bin mohammad akib": "Ahmad Jabri Bin Mohammad Akib",
    "lim kim san. d u t": "Lim Kim San",
    "ho see beng. b b m": "Ho See Beng",
    "lim yew hock. s m n": "Lim Yew Hock",
    "thio chan bee, j p": "Thio Chan Bee",
    "r jumabhoy. c b e": "Jumabhoy, R.",
    "abdul hamid bin haji jumat. p m n": "Abdul Hamid Bin Haji Jumat",
    "ong piah teng. o b e": "Ong Piah Teng",
    "tan eng liang. b b m": "Tan Eng Liang",
    "p govindasamy": "P. Govindaswamy",  # parl 1-4
    "wong kwei cheong, p bm.": "Wong Kwei Cheong",
    "tay eng soon, p bm.": "Tay Eng Soon",
    "lnche ahmad jabri bin mohammad akib": "Ahmad Jabri Bin Mohammad Akib",
    "inche, ahmad jabri bin mohammad akib": "Ahmad Jabri Bin Mohammad Akib",
    "oon khye kiang. financial secretary": "Oon Khye Kiang",
    "t m hart, c m g financial secretary": "T.M. Hart",
    "ho see beng, b bm.": "Ho See Beng",
    "r jumabhoy)": "Jumabhoy, R.",  # parl 1
    "yeoh ghim seng. b b m": "Yeoh Ghim Seng",
    "yeoh ghim seng, b b m, .j p": "Yeoh Ghim Seng",
    "yeoh ghim seng, b b m,. j p": "Yeoh Ghim Seng",
    "mold. ariff bin suradi": "Mohd Ariff Bin Suradi, Haji",
    "saidi haii shariff": "Saidi Haji Shariff",
    "jek yeun thong minister for culture": "Jek Yeun Thong",
    "goh keng swee minister of defence": "Goh Keng Swee",
    "ahmad bin ibrahim (sembawang. minister for labour": "Ahmad Bin Ibrahim",
    "lee kuan yew (tanjong pagan. prime minister": "Lee Kuan Yew",
    "george oehlers. o b e": "George Oehlers",
    "george oehlers, (o b e": "George Oehlers",
    "w a c goode. c m g": "W.A.C. Goode",
    "hon sui sen. d u b c": "Hon Sui Sen",
    "chau sik ting, p bm.": "Chau Sik Ting",
    "ho see beng, a.bm.": "Ho See Beng",
    "inche. buang bin omar junid": "Buang Bin Omar Junid",
    "ong piah teng, o b e": "Ong Piah Teng",
    "yaacob bin mohamed ai-haj": "Yaacob Bin Mohamed",
    "mr tan soo khoon": "Tan Soo Khoon",  # parl 6, vol 50
    "lee tee long": "Lee Tee Tong",  # parl 0 to 1, vol 23
    "ang kok peng, b bm.": "Ang Kok Peng",  # parl 5, vol 44
    "ang kok peng. b b m": "Ang Kok Peng",  # parl 3, vol 36
    "seah mui kok, b bm.": "Seah Mui Kok",  # parl 5, vol 43
    "seah mui kok, e.bm.": "Seah Mui Kok",  # parl 5, vol 43
    "seah mui kok, ba.m.": "Seah Mui Kok",  # parl 5, vol 44
    "thio chan bee, j p tanglin)": "Thio Chan Bee",  # parl 1, vol 15
    "e p shanks, q c attorney-general": "E.P. Shanks",  # parl 1, vol 6
    "goh keng swee kreta ayer) minister for finance": "Goh Keng Swee",  # parl 0 to 1, vol 23
    "lim kim san cairnhill), minister for national development": "Lim Kim San",  # parl 0 to 1, vol 23
    "chor yeok eng bukit timah), parliamentary secretary to the minister for health": "Chor Yeok Eng",  # parl 3, vol 31
    "ngeow pack hua aboon lay)": "Ngeow Pack Hua",  # parl 4, vol 38
    "ya'acob bin mohamed kampong ubi), minister of state, prime minister's office": "Yaacob Bin Mohamed",  # parl 2, vol 27
    "s v lingam.": "S.V. Lingam",  # parl 1, vol 11
    "urn kim san": "Lim Kim San",  # parl 2, vol 30
    "punch coomaraswamy, deputy speaker": "P. Coomaraswamy",  # parl 1, vol 25
    "p coomaraswamy, deputy speaker": "P. Coomaraswamy",  # parl 1, vol 25
    "p coomaraswam": "P. Coomaraswamy",  # 1968 header, parl 2
    "fang kim heng": "Fong Kim Heng",  # 1964 bracket, parl 0
    "wan hussin bin hj zoohri": "Wan Hussin Zoohri",
    "rahmat bin kenap al-haj": "Rahmat Bin Kenap",
    "yaacob bin ibrahim": "Yaacob Bin Mohamed",
    "mohdsidik bin haji abdul hamid": "Mohamed Sidik Bin Haji Abdul Hamid",
    "the assistant minister for education inche mohamed sidik bin haji abdul hamid": "Mohamed Sidik Bin Haji Abdul Hamid",
    "baharuddin": "Baharuddin Bin Mohamed Ariff",
    "mansor haii sukaimi": "Mansor Haji Sukaimi",
    "ho see bong": "Ho See Beng",
    "yu-fu yee shoon": "Yu-Foo Yee Shoon",
    "chiam seng tong": "Chiam See Tong",
    "seng han tong": "Seng Han Thong",
    "chan chee song": "Chan Chee Seng",
    "ang kok pong": "Ang Kok Peng",
    "tan eng hang": "Tan Eng Liang",
    "ellen lee geck hoon": "Ellen Lee",
    "phek hoong": "Irene Ng Phek Hoong",  # parl 12, vol 88
    "the hounourable mr a j braga": "Braga, A.J.",  # parl 0, vol 9
    "ong teng choong": "Ong Teng Cheong",
    "chiam see chiam": "Chiam See Tong",
    "jeyaretenam": "J B Jeyaretnam",  # report 31735
}

NAME_PARLIAMENT_TO_CANONICAL_SPEAKER: dict[tuple[str, int], str] = {
    ("d s marshall", 0): "David Marshall",
    # Mrs Devan Nair, not C. V. Devan Nair
    ("c v devan nair", 1): "Devan Nair, Mrs",
    ("william goode, k c m g", 0): "William Goode",
    ("g e n oehlers", 0): "George Oehlers",
    ("rahamat", 1): "Rahmat Bin Kenap",
    # NOTE: report 38239 prints "Inche Othman" for Othman Bin Wok; no other Othman sat in the Legislative Assembly
    ("othman", 1): "Othman Bin Wok",
    # Wikipedia: Andrew Fong Sip Chee, Stamford from 1963
    ("andrew fong", 1): "Fong Sip Chee",
    # NOTE: report 41741 prints the initials H. A. for Haji Abdul
    ("mohamed sidik bin h a hamid", 0): "Mohamed Sidik Bin Haji Abdul Hamid",
    ("hart", 0): "Hart, T.M.",
    ("goode", 0): "Goode, W.A.C.",
    ("butterfield", 0): "Butterfield, C.H.",
    ("shanks", 0): "Shanks, E.P.",
    ("david", 0): "David, E.B.",
    ("sutherland", 0): "Sutherland, G.A.P.",
    ("stewart", 0): "Stewart, S.T.",
    ("davies", 0): "Davies, E.J.",
    ("higham", 0): "Higham, J.D.",
    ("masagos zulkifli b m m", 11): "Masagos Zulkifli Bin Masagos Mohamad",
    ("masagos zulkifli b m m", 12): "Masagos Zulkifli Bin Masagos Mohamad",
    ("masagos zulkifli b m m", 13): "Masagos Zulkifli Bin Masagos Mohamad",
    ("masagos zulkifli b m m", 14): "Masagos Zulkifli Bin Masagos Mohamad",
    ("masagos zulkifli b m m", 15): "Masagos Zulkifli Bin Masagos Mohamad",
    ("mohd maliki bin osman", 11): "Mohamad Maliki Bin Osman",
    ("quay, irene", 13): "Irene Quay Siew Ching",
    ("kenneth tiong boon kiat", 15): "Kenneth Tiong",
    ("lim chun leng, michael", 8): "Lim Chun Leng, Michael, Dr",
    ("lim chun leng, michael", 9): "Lim Chun Leng, Michael, Dr",
    ("lim chun leng, michael", 10): "Lim Chun Leng, Michael, Dr",
    ("jeyaretnam", 5): "J B Jeyaretnam",
    ("jeyaretnam", 6): "J B Jeyaretnam",
    ("jeyaretnam", 9): "J B Jeyaretnam",
    ("jayakumar", 5): "S Jayakumar",
    ("jayakumar", 6): "S Jayakumar",
    ("jayakumar", 7): "S Jayakumar",
    ("jayakumar", 8): "S Jayakumar",
    ("jayakumar", 9): "S Jayakumar",
    ("jayakumar", 10): "S Jayakumar",
    ("jayakumar", 11): "S Jayakumar",
    ("dhanabalan", 4): "S. Dhanabalan",
    ("dhanabalan", 5): "S. Dhanabalan",
    ("dhanabalan", 6): "S. Dhanabalan",
    ("dhanabalan", 7): "S. Dhanabalan",
    ("dhanabalan", 8): "S. Dhanabalan",
    ("barker", 1): "Barker, E.W.",
    ("barker", 2): "Barker, E.W.",
    ("barker", 3): "Barker, E.W.",
    ("barker", 4): "Barker, E.W.",
    ("barker", 5): "Barker, E.W.",
    ("barker", 6): "Barker, E.W.",
    ("bani", 1): "Bani, S.T.",
    ("joshua benjamin jeyaretnam", 5): "J B Jeyaretnam",
    ("joshua benjamin jeyaretnam", 6): "J B Jeyaretnam",
    ("ya'acob bin mohamed", 1): "Yaacob Bin Mohamed",
    # NOTE: the prefix lookup drops these as ambiguous.
    ("mohd ariff", 1): "Mohd Ariff Bin Suradi, Haji",
    ("mohd ariff", 2): "Mohd Ariff Bin Suradi, Haji",
    ("yaacob", 1): "Yaacob Bin Mohamed",
    ("s rajaratnam", 1): "Rajaratnam, S",
    ("s rajaratnam", 2): "Rajaratnam, S",
    ("s rajaratnam", 3): "Rajaratnam, S",
    ("s rajaratnam", 4): "Rajaratnam, S",
    ("s rajaratnam", 5): "Rajaratnam, S",
    ("s rajaratnam", 6): "Rajaratnam, S",
    ("mohd ariff", 3): "Mohd Ariff Bin Suradi, Haji",
    ("gerald ee", 9): "Ee, Gerard",
    ("yaacob bin yaacob", 1): "Yaacob Bin Mohamed",
    ("ya'acob", 2): "Yaacob Bin Mohamed",
    ("kenneth chen khoon lap", 9): "Chen Koon Lap, Kenneth",
    ("r sinnakarupan", 9): "Sinnakaruppan, R",
}


_LONE_INITIAL_PERIOD_RE = re.compile(r"^([A-Z])\. (?=[A-Z])")
_CAMEL_CASE_BOUNDARY_RE = re.compile(r"([a-z\.])([A-Z])")


def normalize_for_lookup(name: str) -> str:
    normalized = normalize_name(name)
    # NOTE: only this lookup key loses the lone-initial period, so "S. Rajaratnam" finds "Rajaratnam, S"; stored names keep it.
    normalized = _LONE_INITIAL_PERIOD_RE.sub(r"\1 ", normalized)
    return normalized.lower()


@dataclass(frozen=True)
class NameLookups:
    inverted: dict[tuple[str, int], str]
    direct: dict[tuple[str, int], str]
    bin_free: dict[tuple[str, int], str]
    wordset: dict[tuple[frozenset, int, int], str]
    wordset_subset: dict[tuple[frozenset, int], str]
    prefix: dict[tuple[str, int], str]
    surname_fallback: dict[tuple[str, int], str]


@dataclass(frozen=True)
class SpeakerLookups(NameLookups):
    mohamed_folded: NameLookups
    near_miss_roster: NearMissRoster
    name_parliament_number_to_speaker_id: dict[tuple[str, int], int]
    speaker_id_to_name: dict[int, str]


def _get_variant_canonical_name(
    name: str,
    parliament_number: int,
    lookups: NameLookups,
    is_using_wordset: bool = True,
) -> Optional[str]:
    normalized = period_normalize(name)
    bin_normalized = period_normalize(strip_bin(name))
    canonical_name = (
        lookups.direct.get((normalized, parliament_number))
        or lookups.bin_free.get((bin_normalized, parliament_number))
        or lookups.direct.get((bin_normalized, parliament_number))
    )
    if canonical_name:
        return canonical_name
    if is_using_wordset:
        words = normalized.split()
        wordset_canonical_name = lookups.wordset.get(
            (frozenset(words), len(words), parliament_number)
        )
        if wordset_canonical_name:
            return wordset_canonical_name
        subset_words = [
            word for word in period_normalize(name).split() if len(word) > 1
        ]
        subset_canonical_name = lookups.wordset_subset.get(
            (frozenset(subset_words), parliament_number)
        )
        if subset_canonical_name:
            return subset_canonical_name
    return lookups.prefix.get((normalized, parliament_number))


def _resolve_roster_name(
    name: str, parliament_number: int, lookups: NameLookups
) -> Optional[str]:
    canonical_name = lookups.inverted.get(
        (normalize_for_lookup(name), parliament_number)
    )
    if canonical_name:
        return canonical_name
    canonical_name = _get_variant_canonical_name(name, parliament_number, lookups)
    if canonical_name:
        return canonical_name

    spelling_normalized_name = spelling_normalize(name)
    if spelling_normalized_name != name:
        canonical_name = _get_variant_canonical_name(
            spelling_normalized_name, parliament_number, lookups
        )
        if canonical_name:
            return canonical_name

    name_without_haji = strip_middle_haji(name)
    if name_without_haji != name:
        canonical_name = _get_variant_canonical_name(
            name_without_haji, parliament_number, lookups, is_using_wordset=False
        )
        if canonical_name:
            return canonical_name

    camel_split_name = _CAMEL_CASE_BOUNDARY_RE.sub(r"\1 \2", name)
    if camel_split_name != name:
        camel_split_stripped_name = strip_title(camel_split_name).strip()
        canonical_name = NAME_PARLIAMENT_TO_CANONICAL_SPEAKER.get(
            (period_normalize(camel_split_stripped_name), parliament_number)
        ) or _get_variant_canonical_name(
            camel_split_stripped_name, parliament_number, lookups
        )
        if canonical_name:
            return canonical_name

    normalized_words = period_normalize(name).split()
    if len(normalized_words) == 1:
        return lookups.surname_fallback.get((normalized_words[0], parliament_number))
    return None


def resolve_unfolded_canonical_name(
    name: str, parliament_number: int, lookups: SpeakerLookups
) -> Optional[str]:
    name = _OCR_FORM_TO_CORRECTED_NAME.get(period_normalize(name), name)
    canonical_name = NAME_PARLIAMENT_TO_CANONICAL_SPEAKER.get(
        (period_normalize(name), parliament_number)
    )
    if canonical_name:
        return canonical_name
    return _resolve_roster_name(name, parliament_number, lookups)


def resolve_folded_canonical_name(
    name: str, parliament_number: int, lookups: SpeakerLookups
) -> Optional[str]:
    corrected_name = _OCR_FORM_TO_CORRECTED_NAME.get(period_normalize(name), name)
    return _resolve_roster_name(
        fold_mohamed(corrected_name), parliament_number, lookups.mohamed_folded
    )


# NOTE: the fold never takes a name another tier links, so an Assembly name that a later Parliament's roster holds as printed is left to the colonial fallback.
def resolve_canonical_name(
    name: str, parliament_number: int, lookups: SpeakerLookups
) -> Optional[str]:
    canonical_name = resolve_unfolded_canonical_name(name, parliament_number, lookups)
    if canonical_name is not None:
        return canonical_name
    if parliament_number == COLONIAL_PARLIAMENT_NUMBER and any(
        resolve_unfolded_canonical_name(name, fallback_parliament_number, lookups)
        is not None
        for fallback_parliament_number in COLONIAL_PARLIAMENT_FALLBACKS
    ):
        return None
    return resolve_folded_canonical_name(name, parliament_number, lookups)


@dataclass(frozen=True)
class _ResolvedName:
    canonical_name: Optional[str]
    parliament_number: int


def _resolve_with_parliament_fallback(
    name: str,
    parliament_number: int,
    lookups: SpeakerLookups,
    name_parliament_number_to_speaker_id: dict[tuple[str, int], int],
) -> _ResolvedName:
    for resolve_name in (
        resolve_unfolded_canonical_name,
        resolve_folded_canonical_name,
    ):
        canonical_name = resolve_name(name, parliament_number, lookups)
        if canonical_name is not None:
            return _ResolvedName(canonical_name, parliament_number)
        if parliament_number != COLONIAL_PARLIAMENT_NUMBER:
            continue
        for fallback_parliament_number in COLONIAL_PARLIAMENT_FALLBACKS:
            candidate = resolve_name(name, fallback_parliament_number, lookups)
            if (
                candidate
                and (candidate, fallback_parliament_number)
                in name_parliament_number_to_speaker_id
            ):
                return _ResolvedName(candidate, fallback_parliament_number)
    return _ResolvedName(None, parliament_number)


def get_speaker_id(
    name: str,
    parliament_number: int,
    lookups: SpeakerLookups,
    name_parliament_number_to_speaker_id: dict[tuple[str, int], int],
) -> Optional[int]:
    resolved_name = _resolve_with_parliament_fallback(
        name, parliament_number, lookups, name_parliament_number_to_speaker_id
    )
    return (
        name_parliament_number_to_speaker_id.get(
            (resolved_name.canonical_name, resolved_name.parliament_number)
        )
        if resolved_name.canonical_name
        else None
    )


def get_attendance_speaker_id(
    speaker_name: str,
    parliament_number: int,
    lookups: SpeakerLookups,
    name_parliament_number_to_speaker_id: dict[tuple[str, int], int],
) -> Optional[int]:
    speaker_id = name_parliament_number_to_speaker_id.get(
        (speaker_name, parliament_number)
    )
    if speaker_id is not None:
        return speaker_id
    name = normalize_name(strip_title(speaker_name))
    return get_speaker_id(
        name, parliament_number, lookups, name_parliament_number_to_speaker_id
    )


# NOTE: only the tiers that need every word of the name; the hand list, the spelling, subset and prefix tiers and the surname fallback can match on part of a name.
def resolve_whole_canonical_name(
    name: str, parliament_number: int, lookups: SpeakerLookups
) -> Optional[str]:
    normalized = period_normalize(name)
    words = normalized.split()
    return (
        lookups.direct.get((normalized, parliament_number))
        or lookups.inverted.get((normalize_for_lookup(name), parliament_number))
        or lookups.wordset.get((frozenset(words), len(words), parliament_number))
    )


@dataclass(frozen=True)
class StrictNameMatch:
    canonical_name: str
    name_rule: DivisionVoteNameRule


def _build_strict_matches(
    name: str,
    parliament_number: int,
    lookups: NameLookups,
    inverted_name_to_canonical: dict[tuple[str, int], str],
    rule: Optional[DivisionVoteNameRule],
) -> list[StrictNameMatch]:
    normalized = period_normalize(name)
    bin_free_key = (period_normalize(strip_bin(name)), parliament_number)
    words = normalized.split()
    rule_and_canonical_names = (
        (
            DivisionVoteNameRule.EXACT,
            lookups.direct.get((normalized, parliament_number)),
        ),
        (
            DivisionVoteNameRule.INVERTED,
            inverted_name_to_canonical.get(
                (normalize_for_lookup(name), parliament_number)
            ),
        ),
        (
            DivisionVoteNameRule.BIN_FREE,
            lookups.bin_free.get(bin_free_key) or lookups.direct.get(bin_free_key),
        ),
        (
            DivisionVoteNameRule.SAME_WORDS,
            lookups.wordset.get((frozenset(words), len(words), parliament_number)),
        ),
    )
    return [
        StrictNameMatch(canonical_name, rule if rule is not None else tier_rule)
        for tier_rule, canonical_name in rule_and_canonical_names
        if canonical_name is not None
    ]


def _build_name_form_matches(
    name: str,
    parliament_number: int,
    lookups: NameLookups,
    inverted_name_to_canonical: dict[tuple[str, int], str],
) -> list[StrictNameMatch]:
    matches: list[StrictNameMatch] = []
    hand_listed_name = NAME_PARLIAMENT_TO_CANONICAL_SPEAKER.get(
        (period_normalize(name), parliament_number)
    )
    if hand_listed_name is not None:
        matches.append(
            StrictNameMatch(hand_listed_name, DivisionVoteNameRule.HAND_LIST)
        )
    corrected_name = _OCR_FORM_TO_CORRECTED_NAME.get(period_normalize(name))
    if corrected_name is not None:
        matches.extend(
            _build_strict_matches(
                corrected_name,
                parliament_number,
                lookups,
                inverted_name_to_canonical,
                DivisionVoteNameRule.HAND_LIST,
            )
        )
    matches.extend(
        _build_strict_matches(
            name, parliament_number, lookups, inverted_name_to_canonical, None
        )
    )
    natural_name = invert_to_natural(name)
    if natural_name is not None:
        matches.extend(
            _build_strict_matches(
                natural_name,
                parliament_number,
                lookups,
                inverted_name_to_canonical,
                DivisionVoteNameRule.INVERTED,
            )
        )
        hand_listed_natural_name = NAME_PARLIAMENT_TO_CANONICAL_SPEAKER.get(
            (period_normalize(natural_name), parliament_number)
        )
        if hand_listed_natural_name is not None:
            matches.append(
                StrictNameMatch(
                    hand_listed_natural_name, DivisionVoteNameRule.HAND_LIST
                )
            )
    return matches


def build_strict_name_matches(
    name: str,
    parliament_number: int,
    lookups: NameLookups,
    inverted_name_to_canonical: dict[tuple[str, int], str],
) -> list[StrictNameMatch]:
    return [
        match
        for name_form in dict.fromkeys((name, *get_vote_lookup_keys(name)))
        for match in _build_name_form_matches(
            name_form, parliament_number, lookups, inverted_name_to_canonical
        )
    ]


# NOTE: the printed form's matches come first, so a link it makes keeps its rule; every form must agree on one Member.
def resolve_strict_canonical_name(
    name: str,
    parliament_number: int,
    lookups: NameLookups,
    inverted_name_to_canonical: dict[tuple[str, int], str],
) -> Optional[StrictNameMatch]:
    matches = build_strict_name_matches(
        name, parliament_number, lookups, inverted_name_to_canonical
    )
    if len({match.canonical_name for match in matches}) != 1:
        return None
    return matches[0]
