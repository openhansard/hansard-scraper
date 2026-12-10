import re
from dataclasses import dataclass
from typing import Optional

from crud.speech import SpeechParseRow
from enums import DivisionQuestionSource, SpeechKind

_MAX_SPEECH_ROWS_BEFORE_QUESTION = 15
_MAX_SPEECH_ROWS_BEFORE_REFERRED_MOTION = 40
# NOTE: the chair may read a motion of many limbs as rows of its own before the voices (14 Jan 2026)
_MAX_SPEECH_ROWS_BEFORE_DISSENT_QUESTION = 25
_ROW_SEPARATOR = "\n"
_LEADING_MARKUP_CHARACTERS = "`_* \t"
_MOTION_TRIM_CHARACTERS = ",:;-–— \t"
_RUN_ON_ENDINGS = (",", ":")
_OPENING_QUOTES = "\"“'‘"
_STRAIGHT_DOUBLE_QUOTE = '"'
_OPENING_DOUBLE_QUOTE = "“"
_CLOSING_DOUBLE_QUOTE = "”"
_QUOTE_PAIR_COUNT = 2
_RUN_ON_KINDS = frozenset(
    {
        None,
        SpeechKind.DOCUMENT_TEXT,
        SpeechKind.EDITORIAL_NOTE,
        SpeechKind.PROCEDURAL,
        SpeechKind.UNCLASSIFIED,
    }
)
_MOTION_BLOCK_KINDS = frozenset({SpeechKind.DOCUMENT_TEXT, SpeechKind.UNCLASSIFIED})
_PUT_LINE_START_PATTERN = re.compile(
    r"(?:on\s+)?(?:(?:main|original)\s+)?question(?:\s+again)?"
    r"(?:\s+on\s+the\s+[^.,;:]{1,80}?)?\s+put\b"
    r"|question[\s_]*,[\s_]*[\"“'‘]?\s*that\b.*?\bput\b"
    r"|(?:(?:main|original)\s+)?question\s*,\s*as\s+amended\s*,\s*put\b",
    re.IGNORECASE | re.DOTALL,
)
_GLUED_PUT_LINE_PATTERN = re.compile(r"(?<=[.!?] )Question (?:again )?put\b")
_CHAIR_STATEMENT_PATTERN = re.compile(
    r"\bthe\s+question\s+is\b(?=[,:.]?\s*[\"“'‘]|[,:]?\s*that\b|\s+the\s+motion\b|[.:]?\s*$)",
    re.IGNORECASE,
)
_CHAIR_STATEMENT_QUOTE_START_PATTERN = re.compile(
    r"\bthe\s+question\s+is[\s,:]*(?:that[\s,]*)?(?=[\"“'‘])", re.IGNORECASE
)
_QUOTE_CLOSE_PATTERNS = {
    '"': re.compile(r'"'),
    "“": re.compile(r"”"),
    "'": re.compile(r"'(?=[\s.,;:]|$)"),
    "‘": re.compile(r"’(?=[\s.,;:]|$)"),
}
_CLOSING_PERIOD = "."
_SENTENCE_END_PATTERN = re.compile(r"[.!?](?=\s|$)")
_COUNTS_AFTER_PUT_PATTERN = re.compile(
    r"[\s,:;]*(?:the\s+(?:house|committee)\s+divided\b|ayes?\b)", re.IGNORECASE
)
_VOICES_DECISION_PATTERN = re.compile(
    r"\bput[\s,_]*and\s+(?:agreed\s+to|negatived)\b", re.IGNORECASE
)
_DECISION_LINE_PATTERN = re.compile(
    r"\baccordingly\b|^resolved\b|\b(?:agreed\s+to|negatived)\.?$", re.IGNORECASE
)
_DISSENT_PUT_PATTERN = re.compile(
    r"^(?:the\s+)?(?:(?:main|original)\s+)?(?:question|motion)\b"
    r"(?:.*\bput\b|\s*,\s*[\"“'‘])",
    re.IGNORECASE | re.DOTALL,
)
_VOICES_LINE_PATTERN = re.compile(
    r"^(?:some\s+)?hon\.?\s+members?\s+(?:say|said)\b", re.IGNORECASE
)
_STATED_MOTION_PATTERN = re.compile(r"\bthat\b", re.IGNORECASE)
_AMENDED_MOTION_PATTERN = re.compile(
    r"\bas\s+amended\b|\b(?:main|original)\s+(?:question|motion)\b", re.IGNORECASE
)
_MOVING_WORDS = r"\b(?:beg\s+to|have\s+to|formally|I(?:\s+now)?)\s+move\b"
_MOVED_MOTION_PATTERN = re.compile(_MOVING_WORDS, re.IGNORECASE)
_MOVED_THAT_PATTERN = re.compile(
    _MOVING_WORDS + r"[\s,:;-]*(?:sir\b[\s,:;-]*)?(?=[\"“'‘]?\s*that\b)",
    re.IGNORECASE,
)
_MOTION_OPENING_PATTERN = re.compile(r"^[\"“'‘]?\s*(?:That|In|To)\b")
_MOTION_LIST_ENDINGS = (":", ";")
_CHAIR_READ_MOTION_PATTERN = re.compile(
    r"^(?:[\"“'‘]\s*That\b|That\s+(?:this|the)\s+"
    r"(?:House|Assembly|Parliament|Committee|Bill|words?|clause|sum|total|figure"
    r"|new|question|debate|Chairman|ruling)\b)"
)
_MOTION_FOOTNOTE_PATTERN = re.compile(
    r"^\*?\s*the\s+motion\s+reads\s+as\s+follows\b", re.IGNORECASE
)
_CHAIR_SPEAKER_PATTERN = re.compile(r"\b(?:speaker|chairman)\b", re.IGNORECASE)
_DIVIDED_OPENING_PATTERN = re.compile(
    r"^(?:the\s+(?:house|committee)\s+divided|division\s+taken)\b", re.IGNORECASE
)
_LETTER_PATTERN = re.compile(r"[A-Za-z]")
_EMPHASIS_MARK_PATTERN = re.compile(r"(?<!\w)_|_(?!\w)")
_FOOTNOTE_MARK_PATTERN = re.compile(r"(?<=\w)\*")
_STRAY_OPENING_MARK = "`"


@dataclass(frozen=True)
class DivisionQuestion:
    question_text: Optional[str]
    question_speech_ordinal: Optional[int]
    question_source: DivisionQuestionSource
    question_referred_text: Optional[str]
    question_referred_speech_ordinal: Optional[int]


@dataclass(frozen=True)
class _ReadText:
    text: str
    speech_ordinal: int


@dataclass(frozen=True)
class _QuestionLine:
    read_text: _ReadText
    position: int
    source: DivisionQuestionSource
    is_stating_motion: bool


_NOT_READ = DivisionQuestion(None, None, DivisionQuestionSource.NOT_READ, None, None)


def _get_unmarked_text(transcript: str) -> str:
    return transcript.strip().lstrip(_LEADING_MARKUP_CHARACTERS)


def _get_printed_words(text: str) -> str:
    unmarked_text = _FOOTNOTE_MARK_PATTERN.sub("", _EMPHASIS_MARK_PATTERN.sub("", text))
    return unmarked_text.strip().removeprefix(_STRAY_OPENING_MARK).strip()


def _is_chair_row(speech_parse_row: SpeechParseRow) -> bool:
    return (
        speech_parse_row.speaker is not None
        and _CHAIR_SPEAKER_PATTERN.search(speech_parse_row.speaker) is not None
    )


def _is_decision_line(speech_parse_row: SpeechParseRow) -> bool:
    if speech_parse_row.kind == SpeechKind.SPEECH:
        return False
    return (
        _DECISION_LINE_PATTERN.search(_get_unmarked_text(speech_parse_row.transcript))
        is not None
    )


def _get_put_line_text(
    speech_parse_row: SpeechParseRow, is_count_row: bool
) -> Optional[str]:
    unmarked_text = _get_unmarked_text(speech_parse_row.transcript)
    start_match = _PUT_LINE_START_PATTERN.match(unmarked_text)
    if start_match is not None:
        put_line_text = speech_parse_row.transcript.strip()
    else:
        glued_match = _GLUED_PUT_LINE_PATTERN.search(speech_parse_row.transcript)
        if glued_match is None:
            return None
        put_line_text = speech_parse_row.transcript[glued_match.start() :].strip()
    if not is_count_row:
        return put_line_text
    counts_match = _COUNTS_AFTER_PUT_PATTERN.search(put_line_text)
    if counts_match is None:
        return put_line_text
    return put_line_text[: counts_match.start()]


def _get_chair_statement_text(speech_parse_row: SpeechParseRow) -> Optional[str]:
    statement_match = _CHAIR_STATEMENT_PATTERN.search(speech_parse_row.transcript)
    if statement_match is None:
        return None
    transcript = speech_parse_row.transcript
    quote_start_match = _CHAIR_STATEMENT_QUOTE_START_PATTERN.match(
        transcript, statement_match.start()
    )
    if quote_start_match is not None:
        opening_quote = transcript[quote_start_match.end()]
        close_match = _QUOTE_CLOSE_PATTERNS[opening_quote].search(
            transcript, quote_start_match.end() + 1
        )
        if close_match is None:
            return transcript[statement_match.start() :].strip()
        quote_end = close_match.end()
        if transcript[quote_end : quote_end + 1] == _CLOSING_PERIOD:
            quote_end += 1
        return transcript[statement_match.start() : quote_end].strip()
    sentence_end = _SENTENCE_END_PATTERN.search(transcript, statement_match.end())
    if sentence_end is None:
        return transcript[statement_match.start() :].strip()
    return transcript[statement_match.start() : sentence_end.end()].strip()


def _is_stating_motion(text: str) -> bool:
    return _STATED_MOTION_PATTERN.search(text) is not None


def _is_quote_open(text: str) -> bool:
    if text.count(_STRAIGHT_DOUBLE_QUOTE) % _QUOTE_PAIR_COUNT == 1:
        return True
    return text.count(_OPENING_DOUBLE_QUOTE) > text.count(_CLOSING_DOUBLE_QUOTE)


def _is_motion_complete(text: str) -> bool:
    if _is_quote_open(text):
        return False
    if text.rstrip().endswith(_RUN_ON_ENDINGS):
        return False
    return _is_stating_motion(text)


def _is_run_on_row(
    speech_parse_row: SpeechParseRow, first_speaker: Optional[str], text: str
) -> bool:
    if speech_parse_row.kind in _RUN_ON_KINDS and speech_parse_row.speaker is None:
        return True
    if speech_parse_row.speaker != first_speaker:
        return False
    if _is_quote_open(text):
        return True
    return _get_unmarked_text(speech_parse_row.transcript).startswith(
        tuple(_OPENING_QUOTES)
    )


def _is_motion_block_row(speech_parse_row: SpeechParseRow) -> bool:
    return (
        speech_parse_row.speaker is None
        and speech_parse_row.kind in _MOTION_BLOCK_KINDS
    )


# NOTE: a motion printed as its own block can run over several rows that each end a sentence (5 Apr 1956)
def _is_motion_block_continued(
    speech_parse_rows: list[SpeechParseRow], position: int, end_position: int
) -> bool:
    return (
        position + 1 < end_position
        and _is_motion_block_row(speech_parse_rows[position])
        and _is_motion_block_row(speech_parse_rows[position + 1])
    )


def _get_run_on_text(
    speech_parse_rows: list[SpeechParseRow],
    position: int,
    end_position: int,
    text: str,
) -> str:
    if _is_motion_complete(text):
        return text
    is_reading_motion_next = not text.rstrip().endswith(_RUN_ON_ENDINGS)
    first_speaker = speech_parse_rows[position].speaker
    run_on_text = text
    for next_position in range(position + 1, end_position):
        next_row = speech_parse_rows[next_position]
        if not _is_run_on_row(next_row, first_speaker, run_on_text):
            break
        if _get_put_line_text(next_row, is_count_row=False) is not None:
            break
        if (
            is_reading_motion_next
            and run_on_text == text
            and not _is_quote_open(text)
            and _CHAIR_READ_MOTION_PATTERN.match(
                _get_unmarked_text(next_row.transcript)
            )
            is None
        ):
            break
        run_on_text = run_on_text + _ROW_SEPARATOR + next_row.transcript.strip()
        if _is_motion_complete(run_on_text) and not _is_motion_block_continued(
            speech_parse_rows, next_position, end_position
        ):
            break
    return run_on_text


def _build_question_line(
    speech_parse_rows: list[SpeechParseRow],
    position: int,
    count_position: int,
) -> Optional[_QuestionLine]:
    speech_parse_row = speech_parse_rows[position]
    line_text = _get_put_line_text(
        speech_parse_row, is_count_row=position == count_position
    )
    source = DivisionQuestionSource.PUT_LINE
    if line_text is None:
        line_text = _get_chair_statement_text(speech_parse_row)
        source = DivisionQuestionSource.CHAIR_STATEMENT
    if line_text is None:
        return None
    text = _get_run_on_text(speech_parse_rows, position, count_position, line_text)
    return _QuestionLine(
        _ReadText(text, speech_parse_row.ordinal),
        position,
        source,
        _is_stating_motion(text),
    )


def _join_rows(speech_parse_rows: list[SpeechParseRow]) -> _ReadText:
    return _ReadText(
        _ROW_SEPARATOR.join(
            speech_parse_row.transcript.strip()
            for speech_parse_row in speech_parse_rows
        ),
        speech_parse_rows[0].ordinal,
    )


def _get_footnote_motion(
    speech_parse_rows: list[SpeechParseRow], position: int, end_position: int
) -> Optional[_ReadText]:
    footnote_row = speech_parse_rows[position]
    if (
        _MOTION_FOOTNOTE_PATTERN.match(_get_unmarked_text(footnote_row.transcript))
        is None
    ):
        return None
    motion_rows: list[SpeechParseRow] = []
    for next_position in range(position + 1, end_position):
        next_row = speech_parse_rows[next_position]
        if next_row.kind != footnote_row.kind:
            break
        if next_row.speaker != footnote_row.speaker:
            break
        if _get_unmarked_text(next_row.transcript) == "":
            break
        motion_rows.append(next_row)
    if not motion_rows:
        return None
    return _join_rows(motion_rows)


def _is_moved_motion_row(
    speech_parse_row: SpeechParseRow,
    mover: Optional[str],
    motion_rows: list[SpeechParseRow],
) -> bool:
    if speech_parse_row.speaker != mover:
        return False
    if not motion_rows:
        return (
            _MOTION_OPENING_PATTERN.match(
                _get_unmarked_text(speech_parse_row.transcript)
            )
            is not None
        )
    return motion_rows[-1].transcript.rstrip().endswith(_MOTION_LIST_ENDINGS)


def _get_moved_motion(
    speech_parse_row: SpeechParseRow,
) -> Optional[_ReadText]:
    moved_match = _MOVED_THAT_PATTERN.search(speech_parse_row.transcript)
    if moved_match is not None:
        return _ReadText(
            speech_parse_row.transcript[moved_match.end() :].strip(),
            speech_parse_row.ordinal,
        )
    if (
        _is_chair_row(speech_parse_row)
        and _CHAIR_READ_MOTION_PATTERN.match(
            _get_unmarked_text(speech_parse_row.transcript)
        )
        is not None
    ):
        return _ReadText(speech_parse_row.transcript.strip(), speech_parse_row.ordinal)
    return None


def _get_referred_moved_motion(
    speech_parse_rows: list[SpeechParseRow], position: int, end_position: int
) -> Optional[_ReadText]:
    speech_parse_row = speech_parse_rows[position]
    moved_motion = _get_moved_motion(speech_parse_row)
    if moved_motion is not None:
        return moved_motion
    moving_match = _MOVED_MOTION_PATTERN.search(speech_parse_row.transcript)
    if moving_match is None:
        return None
    moved_tail = speech_parse_row.transcript[moving_match.end() :].strip()
    moved_text = moved_tail.strip(_MOTION_TRIM_CHARACTERS)
    if _MOTION_OPENING_PATTERN.match(moved_text) is not None:
        return _ReadText(moved_text, speech_parse_row.ordinal)
    # NOTE: "I now formally move the motion standing in my name," prints the motion on the rows below
    if _LETTER_PATTERN.search(moved_text) is not None and not moved_tail.endswith(
        _RUN_ON_ENDINGS
    ):
        return None
    motion_rows: list[SpeechParseRow] = []
    for next_position in range(position + 1, end_position):
        next_row = speech_parse_rows[next_position]
        if next_row.kind != SpeechKind.DOCUMENT_TEXT and not _is_moved_motion_row(
            next_row, speech_parse_row.speaker, motion_rows
        ):
            break
        motion_rows.append(next_row)
    if not motion_rows:
        return None
    return _join_rows(motion_rows)


def _get_window_start(
    speech_parse_rows: list[SpeechParseRow],
    end_position: int,
    previous_count_ordinal: Optional[int],
    max_speech_rows: int,
) -> int:
    speech_row_count = 0
    opening_position = next(
        (
            position
            for position in range(end_position - 1, -1, -1)
            if _DIVIDED_OPENING_PATTERN.match(
                _get_unmarked_text(speech_parse_rows[position].transcript)
            )
        ),
        None,
    )
    for position in range(end_position - 1, -1, -1):
        speech_parse_row = speech_parse_rows[position]
        if (
            previous_count_ordinal is not None
            and speech_parse_row.ordinal <= previous_count_ordinal
        ):
            return position + 1
        if opening_position is not None and position >= opening_position:
            continue
        if speech_parse_row.kind == SpeechKind.SPEECH:
            speech_row_count += 1
        if speech_row_count > max_speech_rows:
            return position + 1
    return 0


def _get_question_line(
    speech_parse_rows: list[SpeechParseRow],
    count_position: int,
    window_start: int,
) -> Optional[_QuestionLine]:
    chair_statement_line: Optional[_QuestionLine] = None
    for position in range(count_position, window_start - 1, -1):
        speech_parse_row = speech_parse_rows[position]
        question_line = _build_question_line(
            speech_parse_rows, position, count_position
        )
        if question_line is None:
            if _is_decision_line(speech_parse_row):
                return chair_statement_line
            continue
        if _VOICES_DECISION_PATTERN.search(question_line.read_text.text):
            return chair_statement_line
        # NOTE: the chair restates the question when declaring the count; the put line printed before it is the question as put
        if question_line.source == DivisionQuestionSource.CHAIR_STATEMENT:
            chair_statement_line = chair_statement_line or question_line
            continue
        if chair_statement_line is None or question_line.is_stating_motion:
            return question_line
        return chair_statement_line
    return chair_statement_line


def _get_window_motion(
    speech_parse_rows: list[SpeechParseRow],
    count_position: int,
    window_start: int,
) -> Optional[_ReadText]:
    for position in range(count_position - 1, window_start - 1, -1):
        speech_parse_row = speech_parse_rows[position]
        if _is_decision_line(speech_parse_row):
            return None
        footnote_motion = _get_footnote_motion(
            speech_parse_rows, position, count_position
        )
        if footnote_motion is not None:
            return footnote_motion
        moved_motion = _get_moved_motion(speech_parse_row)
        if moved_motion is not None:
            return moved_motion
    return None


def _get_referred_motion(
    speech_parse_rows: list[SpeechParseRow],
    question_position: int,
    count_position: int,
    previous_count_ordinal: Optional[int],
    is_amended_motion: bool,
) -> Optional[_ReadText]:
    for position in range(question_position + 1, count_position):
        footnote_motion = _get_footnote_motion(
            speech_parse_rows, position, count_position
        )
        if footnote_motion is not None:
            return footnote_motion
    window_start = _get_window_start(
        speech_parse_rows,
        question_position,
        previous_count_ordinal,
        _MAX_SPEECH_ROWS_BEFORE_REFERRED_MOTION,
    )
    for position in range(question_position - 1, window_start - 1, -1):
        speech_parse_row = speech_parse_rows[position]
        if _is_decision_line(speech_parse_row):
            return None
        question_line = _build_question_line(
            speech_parse_rows, position, question_position
        )
        if question_line is not None:
            if _VOICES_DECISION_PATTERN.search(question_line.read_text.text):
                return None
            if question_line.is_stating_motion:
                return question_line.read_text
            continue
        if is_amended_motion:
            continue
        moved_motion = _get_referred_moved_motion(
            speech_parse_rows, position, question_position
        )
        if moved_motion is not None:
            return moved_motion
    return None


def _get_line_question(
    speech_parse_rows: list[SpeechParseRow],
    question_line: _QuestionLine,
    anchor_position: int,
    previous_anchor_ordinal: Optional[int],
) -> DivisionQuestion:
    if question_line.is_stating_motion:
        return DivisionQuestion(
            _get_printed_words(question_line.read_text.text),
            question_line.read_text.speech_ordinal,
            question_line.source,
            None,
            None,
        )
    referred_motion = _get_referred_motion(
        speech_parse_rows,
        question_line.position,
        anchor_position,
        previous_anchor_ordinal,
        _AMENDED_MOTION_PATTERN.search(question_line.read_text.text) is not None,
    )
    if referred_motion is None:
        return DivisionQuestion(
            _get_printed_words(question_line.read_text.text),
            question_line.read_text.speech_ordinal,
            question_line.source,
            None,
            None,
        )
    return DivisionQuestion(
        _get_printed_words(question_line.read_text.text),
        question_line.read_text.speech_ordinal,
        question_line.source,
        _get_printed_words(referred_motion.text),
        referred_motion.speech_ordinal,
    )


def get_division_question(
    speech_parse_rows: list[SpeechParseRow],
    count_ordinal: int,
    previous_count_ordinal: Optional[int],
) -> DivisionQuestion:
    count_position = next(
        (
            position
            for position, speech_parse_row in enumerate(speech_parse_rows)
            if speech_parse_row.ordinal == count_ordinal
        ),
        None,
    )
    if count_position is None:
        return _NOT_READ
    window_start = _get_window_start(
        speech_parse_rows,
        count_position,
        previous_count_ordinal,
        _MAX_SPEECH_ROWS_BEFORE_QUESTION,
    )
    question_line = _get_question_line(speech_parse_rows, count_position, window_start)
    if question_line is None:
        window_motion = _get_window_motion(
            speech_parse_rows, count_position, window_start
        )
        if window_motion is None:
            return _NOT_READ
        return DivisionQuestion(
            _get_printed_words(window_motion.text),
            window_motion.speech_ordinal,
            DivisionQuestionSource.MOTION_MOVED,
            None,
            None,
        )
    return _get_line_question(
        speech_parse_rows, question_line, count_position, previous_count_ordinal
    )


def _build_dissent_question_line(
    speech_parse_rows: list[SpeechParseRow], position: int, dissent_position: int
) -> Optional[_QuestionLine]:
    question_line = _build_question_line(speech_parse_rows, position, dissent_position)
    if question_line is not None:
        return question_line
    speech_parse_row = speech_parse_rows[position]
    if speech_parse_row.kind != SpeechKind.PROCEDURAL:
        return None
    # NOTE: "The question, "That Amendment No 1 be made", put." and "Original Motion, as amended, put and agreed to." put the question a dissent follows
    if (
        _DISSENT_PUT_PATTERN.match(_get_unmarked_text(speech_parse_row.transcript))
        is None
    ):
        return None
    text = _get_run_on_text(
        speech_parse_rows,
        position,
        dissent_position,
        speech_parse_row.transcript.strip(),
    )
    return _QuestionLine(
        _ReadText(text, speech_parse_row.ordinal),
        position,
        DivisionQuestionSource.PUT_LINE,
        _is_stating_motion(text),
    )


# NOTE: a later step ("Clause 13 ordered to stand part", "Bill considered in Committee") means a question before it is not the one dissented from
def _is_dissent_window_stop(speech_parse_row: SpeechParseRow) -> bool:
    if speech_parse_row.kind != SpeechKind.PROCEDURAL:
        return False
    if _is_decision_line(speech_parse_row):
        return False
    return (
        _VOICES_LINE_PATTERN.match(_get_unmarked_text(speech_parse_row.transcript))
        is None
    )


def _get_earlier_dissent_question_line(
    speech_parse_rows: list[SpeechParseRow],
    stop_position: int,
    window_start: int,
    dissent_position: int,
) -> Optional[_QuestionLine]:
    for position in range(stop_position - 1, window_start - 1, -1):
        question_line = _build_dissent_question_line(
            speech_parse_rows, position, dissent_position
        )
        if question_line is not None:
            return question_line
    return None


# NOTE: a dissent is recorded on a question decided on the voices, so the put line the division reader stops at is the question here
def get_recorded_dissent_question(
    speech_parse_rows: list[SpeechParseRow],
    dissent_ordinal: int,
    previous_anchor_ordinal: Optional[int],
) -> DivisionQuestion:
    dissent_position = next(
        (
            position
            for position, speech_parse_row in enumerate(speech_parse_rows)
            if speech_parse_row.ordinal == dissent_ordinal
        ),
        None,
    )
    if dissent_position is None:
        return _NOT_READ
    window_start = _get_window_start(
        speech_parse_rows,
        dissent_position,
        previous_anchor_ordinal,
        _MAX_SPEECH_ROWS_BEFORE_DISSENT_QUESTION,
    )
    for position in range(dissent_position - 1, window_start - 1, -1):
        speech_parse_row = speech_parse_rows[position]
        question_line = _build_dissent_question_line(
            speech_parse_rows, position, dissent_position
        )
        if question_line is not None:
            return _get_line_question(
                speech_parse_rows,
                question_line,
                dissent_position,
                previous_anchor_ordinal,
            )
        if not _is_dissent_window_stop(speech_parse_row):
            continue
        # NOTE: a motion printed as its own rows under its put line ("2. Resolves, ...") is part of that line, not a later step
        earlier_line = _get_earlier_dissent_question_line(
            speech_parse_rows, position, window_start, dissent_position
        )
        if earlier_line is None:
            return _NOT_READ
        if speech_parse_row.transcript.strip() not in earlier_line.read_text.text:
            return _NOT_READ
        return _get_line_question(
            speech_parse_rows, earlier_line, dissent_position, previous_anchor_ordinal
        )
    return _NOT_READ
    return _NOT_READ
