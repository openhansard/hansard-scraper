import hashlib

PHRASE_MASK_BIT_COUNT = 128
PHRASE_MASK_HALF_BIT_COUNT = 64
_UNSIGNED_HALF_LIMIT = 1 << PHRASE_MASK_HALF_BIT_COUNT
_SIGN_BIT = 1 << (PHRASE_MASK_HALF_BIT_COUNT - 1)


# NOTE: two bits of 128 from the first two bytes of the md5 of the words joined by one space; the API computes the same bits for a quoted phrase, so a change here changes it there (hansard api/utils/phrase_masks.py), and tests/test_phrase_masks.py holds the values both sides must give
def get_gram_mask(gram: str) -> int:
    digest = hashlib.md5(gram.encode(), usedforsecurity=False).digest()
    return (1 << (digest[0] % PHRASE_MASK_BIT_COUNT)) | (
        1 << (digest[1] % PHRASE_MASK_BIT_COUNT)
    )


def get_signed_half(unsigned_half: int) -> int:
    if unsigned_half >= _SIGN_BIT:
        return unsigned_half - _UNSIGNED_HALF_LIMIT
    return unsigned_half
