import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Mapping, Optional

from crud.speech import SpeechAskerRow

_MIN_MATCHABLE_CHARACTERS = 90
_MAX_SUB_PART_ROWS = 6
_MIN_ANSWER_WORDS = 30
_MAX_SHORT_ROW_WORDS = 40
_PREFIX_CHARACTERS = 300
_INLINE_ASKED_CHARACTERS = 200
_LAST_NAME_CHARACTERS = 160
_MAX_INLINE_ASKED_ORDINAL = 3
_MAX_QUESTION_NUMBER_LENGTH = 2
_CITATION_ROW_COUNT = 3
_OPENING_PATTERN = re.compile(r"^\W*(?:\d+\s*\.?\s*)?(?:to ask|asked)\b", re.IGNORECASE)
_INLINE_ASKED_PATTERN = re.compile(r"\basked\s+the\b", re.IGNORECASE)
_STOOD_PATTERN = re.compile(
    r"^[\s*>+_]*(the following questions?|questions?\s+nos?\.?\s*\d+\s*[*+]\s*stood|the questions?,\s+standing)",
    re.IGNORECASE,
)
_TO_ASK_PATTERN = re.compile(r"^\W*(?:\d+\s*\.?\s*)?to ask\b", re.IGNORECASE)
_SUB_PART_PATTERN = re.compile(r"^\W*\(?[a-z0-9]{1,3}\)", re.IGNORECASE)
_SPEAKER_ADDRESS_PATTERN = re.compile(r"^\W*(?:mr|madam|mdm)\.? speaker", re.IGNORECASE)
_CHAIR_PATTERN = re.compile(
    r"^(?:the\s+)?(?:mr|madam|mdm)\.?\s+(?:deputy\s+)?(?:speaker|chairman)"
    r"|^(?:the\s+)?(?:deputy\s+)?speaker|^mr\s+chairman",
    re.IGNORECASE,
)
_SUPPLIED_PATTERN = re.compile(
    r"supplied the following (?:answer|information)"
    r"|following answer was supplied|following written answer",
    re.IGNORECASE,
)
_DEFERRAL_PATTERN = re.compile(
    r"defer|postpone|another day|written (?:reply|answer)|no time"
    r"|end of question time|stand over|stood over|not (?:here|present)|absent"
    r"|moved earlier|ministerial statement",
    re.IGNORECASE,
)
_HOLDING_PATTERN = re.compile(
    r"will be tabled|take some time|will be supplied as soon as", re.IGNORECASE
)
_CROSS_REFERENCE_PATTERN = re.compile(
    r"please refer to|has been addressed in|addressed in the oral"
    r"|refer to (?:my|the) (?:oral|reply)",
    re.IGNORECASE,
)
_QUESTION_START_PATTERN = re.compile(r"\b(?:to ask|asked|ask)\b", re.IGNORECASE)
_QUESTION_WORD_PATTERN = re.compile(r"[a-z0-9]+(?:'[a-z]+)?")
_ARTICLES = frozenset({"the", "a", "an"})
_MONTH_NAMES = (
    "January|February|March|April|May|June|July|August|September|October|November"
    "|December"
)
# NOTE: the record prints the year 1958 as "l958" in 40360
_PRINTED_DATE_REGEX = (
    r"(?P<day>\d{1,2})(?:st|nd|rd|th)?\s+(?P<month>" + _MONTH_NAMES + r"),?"
    r"\s+(?P<year>[12l]\d{3})\b"
)
_CITATION_PATTERN = re.compile(
    r"(?:pursuant\s+to\s+his\s+(?:written\s+)?(?:reply|answer)\b[^.]{0,250}?"
    r"|stood\s+on\s+the\s+Order\s+Paper\s+of\s+)" + _PRINTED_DATE_REGEX,
    re.IGNORECASE,
)


@dataclass(frozen=True)
class QuestionBlock:
    row_index: int
    cleaned_text: str
    is_matchable: bool


def get_cleaned_question_text(transcript: str) -> str:
    start_match = _QUESTION_START_PATTERN.search(transcript)
    if start_match is not None:
        transcript = transcript[start_match.end() :]
    words = [
        word
        for word in _QUESTION_WORD_PATTERN.findall(
            transcript.lower().replace("’", "'").replace("‘", "'")
        )
        if word not in _ARTICLES
    ]
    while words and words[0].isdigit() and len(words[0]) <= _MAX_QUESTION_NUMBER_LENGTH:
        words.pop(0)
    return " ".join(words)


def _is_opening_row(speech_asker_row: SpeechAskerRow) -> bool:
    return bool(
        _OPENING_PATTERN.search(speech_asker_row.transcript)
        or _STOOD_PATTERN.search(speech_asker_row.transcript)
        or (
            speech_asker_row.speaker is None
            and _INLINE_ASKED_PATTERN.search(
                speech_asker_row.transcript[:_INLINE_ASKED_CHARACTERS]
            )
        )
    )


def _build_question_block(
    speech_asker_rows: list[SpeechAskerRow], row_index: int
) -> QuestionBlock:
    opening_row = speech_asker_rows[row_index]
    transcripts = [opening_row.transcript]
    for next_index in range(
        row_index + 1, min(row_index + 1 + _MAX_SUB_PART_ROWS, len(speech_asker_rows))
    ):
        next_row = speech_asker_rows[next_index]
        if (
            next_row.ordinal != speech_asker_rows[next_index - 1].ordinal + 1
            or next_row.speaker != opening_row.speaker
            or _SPEAKER_ADDRESS_PATTERN.search(next_row.transcript)
            or not _SUB_PART_PATTERN.search(next_row.transcript)
            or _OPENING_PATTERN.search(next_row.transcript)
        ):
            break
        transcripts.append(next_row.transcript)
    cleaned_text = get_cleaned_question_text(" ".join(transcripts))
    return QuestionBlock(
        row_index, cleaned_text, len(cleaned_text) >= _MIN_MATCHABLE_CHARACTERS
    )


def _contains_word(text: str, word: str) -> bool:
    return re.search(rf"\b{re.escape(word)}\b", text) is not None


def _is_row_of_person(
    speech_asker_row: SpeechAskerRow,
    person_id: int,
    last_name: str,
    speaker_id_to_person_id: Mapping[int, int],
) -> bool:
    if speech_asker_row.speaker_id is not None:
        return speaker_id_to_person_id.get(speech_asker_row.speaker_id) == person_id
    return _contains_word(
        (
            (speech_asker_row.speaker or "")
            + " "
            + speech_asker_row.transcript[:_LAST_NAME_CHARACTERS]
        ).lower(),
        last_name,
    )


def get_question_blocks(
    speech_asker_rows: list[SpeechAskerRow],
    person_id: int,
    printed_name: str,
    speaker_id_to_person_id: Mapping[int, int],
) -> list[QuestionBlock]:
    last_name = printed_name.split()[-1].lower()
    own_blocks: list[QuestionBlock] = []
    stood_blocks: list[QuestionBlock] = []
    for row_index, speech_asker_row in enumerate(speech_asker_rows):
        if not _OPENING_PATTERN.search(speech_asker_row.transcript) and not (
            (
                speech_asker_row.ordinal <= _MAX_INLINE_ASKED_ORDINAL
                or speech_asker_row.speaker is None
            )
            and _INLINE_ASKED_PATTERN.search(
                speech_asker_row.transcript[:_INLINE_ASKED_CHARACTERS]
            )
        ):
            continue
        if _is_row_of_person(
            speech_asker_row, person_id, last_name, speaker_id_to_person_id
        ):
            own_blocks.append(_build_question_block(speech_asker_rows, row_index))
            continue
        if (
            _TO_ASK_PATTERN.search(speech_asker_row.transcript)
            and row_index > 0
            and _STOOD_PATTERN.search(speech_asker_rows[row_index - 1].transcript)
            and _contains_word(
                speech_asker_rows[row_index - 1].transcript.lower(), last_name
            )
        ):
            stood_blocks.append(_build_question_block(speech_asker_rows, row_index))
    return own_blocks or stood_blocks


def is_question_answered(
    speech_asker_rows: list[SpeechAskerRow],
    block_row_index: int,
    person_id: int,
    speaker_id_to_person_id: Mapping[int, int],
    is_not_asked_aloud: bool,
) -> bool:
    row_index = block_row_index
    last_label = speech_asker_rows[row_index].speaker or ""
    is_supplied = False
    while row_index < len(speech_asker_rows) and (
        _is_opening_row(speech_asker_rows[row_index])
        or (
            last_label != ""
            and speech_asker_rows[row_index].speaker == last_label
            and _SUB_PART_PATTERN.search(speech_asker_rows[row_index].transcript)
        )
    ):
        if _is_opening_row(speech_asker_rows[row_index]):
            last_label = speech_asker_rows[row_index].speaker or ""
        if _SUPPLIED_PATTERN.search(
            speech_asker_rows[row_index].transcript[:_PREFIX_CHARACTERS]
        ):
            is_supplied = True
        row_index += 1
    word_count = 0
    is_deferred = False
    is_holding = False
    is_first_answer_row = True
    while row_index < len(speech_asker_rows):
        speech_asker_row = speech_asker_rows[row_index]
        if _is_opening_row(speech_asker_row):
            break
        label = speech_asker_row.speaker or ""
        is_chair_row = _CHAIR_PATTERN.search(label) is not None
        is_asker_row = (
            speech_asker_row.speaker_id is not None
            and speaker_id_to_person_id.get(speech_asker_row.speaker_id) == person_id
        )
        row_word_count = len(speech_asker_row.transcript.split())
        row_prefix = speech_asker_row.transcript[:_PREFIX_CHARACTERS]
        if _SUPPLIED_PATTERN.search(row_prefix):
            is_supplied = True
        if _DEFERRAL_PATTERN.search(row_prefix) and (
            row_word_count <= _MAX_SHORT_ROW_WORDS or is_chair_row
        ):
            is_deferred = True
        if label != "" and not is_chair_row and not is_asker_row:
            if is_first_answer_row and _HOLDING_PATTERN.search(row_prefix):
                is_holding = True
            is_first_answer_row = False
        if label != "" and not is_chair_row and (not is_asker_row or is_supplied):
            word_count += row_word_count
        row_index += 1
    if is_supplied:
        return True
    if is_not_asked_aloud or is_holding:
        return False
    return word_count >= _MIN_ANSWER_WORDS and not is_deferred


def has_cross_reference(speech_asker_rows: list[SpeechAskerRow]) -> bool:
    return any(
        _CROSS_REFERENCE_PATTERN.search(speech_asker_row.transcript)
        for speech_asker_row in speech_asker_rows
    )


def get_cited_date(
    speech_asker_rows: list[SpeechAskerRow], sitting_date: date
) -> Optional[date]:
    for speech_asker_row in speech_asker_rows[:_CITATION_ROW_COUNT]:
        match = _CITATION_PATTERN.search(speech_asker_row.transcript)
        if match is None:
            continue
        try:
            cited_date = datetime.strptime(
                f"{match.group('day')} {match.group('month')} "
                f"{match.group('year').replace('l', '1')}",
                "%d %B %Y",
            ).date()
        except ValueError:
            return None
        if cited_date < sitting_date:
            return cited_date
        return None
    return None
