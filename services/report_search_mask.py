from array import array
from dataclasses import dataclass, field
from itertools import compress
from operator import or_

from utils.phrase_masks import PHRASE_MASK_HALF_BIT_COUNT, get_gram_mask

_MAX_CACHED_GRAM_COUNT = 500_000
_HALF_MASK = (1 << PHRASE_MASK_HALF_BIT_COUNT) - 1


@dataclass(slots=True)
class ReportMask:
    left: int = 0
    right: int = 0


@dataclass
class LexemeMaskColumns:
    report_ids: array = field(default_factory=lambda: array("i"))
    left_low: array = field(default_factory=lambda: array("Q"))
    left_high: array = field(default_factory=lambda: array("Q"))
    right_low: array = field(default_factory=lambda: array("Q"))
    right_high: array = field(default_factory=lambda: array("Q"))

    def append(self, report_id: int, report_mask: ReportMask) -> None:
        self.report_ids.append(report_id)
        self.left_low.append(report_mask.left & _HALF_MASK)
        self.left_high.append(report_mask.left >> PHRASE_MASK_HALF_BIT_COUNT)
        self.right_low.append(report_mask.right & _HALF_MASK)
        self.right_high.append(report_mask.right >> PHRASE_MASK_HALF_BIT_COUNT)


# NOTE: a bigram and a trigram each add their bits to the mask of the lexeme at their end, as a left context, and of the lexeme at their start, as a right context; every paragraph and the title is its own segment, because the phrase check reads one paragraph or one title, so no gram crosses a segment; a gram with neither end in a common lexeme adds nothing, so only the grams with an end in anchor_token_to_lexeme are built
def get_lexeme_to_report_mask(
    segments: list[list[str]],
    anchor_token_to_lexeme: dict[str, str],
    gram_to_mask: dict[tuple[str, ...], int],
) -> dict[str, ReportMask]:
    bigrams: set[tuple[str, ...]] = set()
    trigrams: set[tuple[str, ...]] = set()
    for tokens in segments:
        is_anchor_flags = list(map(anchor_token_to_lexeme.__contains__, tokens))
        bigrams.update(
            compress(
                zip(tokens, tokens[1:]), map(or_, is_anchor_flags, is_anchor_flags[1:])
            )
        )
        trigrams.update(
            compress(
                zip(tokens, tokens[1:], tokens[2:]),
                map(or_, is_anchor_flags, is_anchor_flags[2:]),
            )
        )
    if len(gram_to_mask) > _MAX_CACHED_GRAM_COUNT:
        gram_to_mask.clear()
    lexeme_to_left: dict[str, int] = {}
    lexeme_to_right: dict[str, int] = {}
    get_lexeme = anchor_token_to_lexeme.get
    for grams in (bigrams, trigrams):
        for gram in grams:
            gram_mask = gram_to_mask.get(gram)
            if gram_mask is None:
                gram_mask = get_gram_mask(" ".join(gram))
                gram_to_mask[gram] = gram_mask
            first_lexeme = get_lexeme(gram[0])
            last_lexeme = get_lexeme(gram[-1])
            if first_lexeme is not None:
                lexeme_to_right[first_lexeme] = (
                    lexeme_to_right.get(first_lexeme, 0) | gram_mask
                )
            if last_lexeme is not None:
                lexeme_to_left[last_lexeme] = (
                    lexeme_to_left.get(last_lexeme, 0) | gram_mask
                )
    return {
        lexeme: ReportMask(
            lexeme_to_left.get(lexeme, 0), lexeme_to_right.get(lexeme, 0)
        )
        for lexeme in lexeme_to_left.keys() | lexeme_to_right.keys()
    }
