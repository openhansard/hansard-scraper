import re
from dataclasses import dataclass, replace
from typing import Optional

from crud.speech import SpeechOrdinalKindRow
from enums import AmendmentOutcome, SpeechKind
from services.printed_member import (
    clean_clause,
    get_split_names,
    is_chair_label,
    normalise_text,
)

_MOVED_TEXT_LENGTH = 400
_DECISION_LENGTH = 160
_PRINTED_TEXT_LENGTH = 300
_MIN_CHANGE_TEXT_LENGTH = 10
_DECISION_PUNCTUATION = " _*[]"
_COMMITTEE_START_RE = re.compile(
    r"resolved\s+itself\s+into\s+a\s+committee|^\W*bill\s+considered\s+in\s+committee\W*$|^\W*considered\s+in\s+committee",
    re.IGNORECASE,
)
_MOVE_RE = re.compile(
    r"\bI\s+(?:(?:would|should)\s+like\s+to\s+|wish\s+to\s+|propose\s+to\s+|beg(?:\s+leave)?\s+to\s+)?(?:formally\s+|now\s+)?move\b(?!\s+(?:on|to\s+the|away|towards)\b)",
    re.IGNORECASE,
)
_CHANGE_VERB = (
    r"(?:to\s+)?(?:leave\s+out|insert|add|delete|substitute|omit|renumber|replace)\b"
)
_AMENDMENT_MOVE_RE = re.compile(
    rf"\bamendments?\b|\bnew\s+(?:clause|schedule)\b|{_CHANGE_VERB}", re.IGNORECASE
)
_HOUSE_AMENDMENT_MOVE_RE = re.compile(
    r"^\W*(?:that\s+)?(?:the|an|my|this|two|three)\s+(?:following\s+)?amendments?\b",
    re.IGNORECASE,
)
_NEW_CLAUSE_MOVE_RE = re.compile(
    r"\bnew\s+(?:clause|schedule)\b.{0,40}\bread\s+a\s+second\s+time", re.IGNORECASE
)
_CHANGE_LEAD = r"\W*(?:\(\d+\)\W*|(?:and\s+)?(?:the\s+)?(?:\w+\s+)?amendments?\W+)?"
_CHANGE_RE = re.compile(rf"^{_CHANGE_LEAD}in\s+page\s+\d", re.IGNORECASE)
_INLINE_CHANGE_RE = re.compile(
    rf"\bin\s+page\s+\d.{{0,200}}?{_CHANGE_VERB}", re.IGNORECASE
)
_READ_AS_FOLLOWS_RE = re.compile(r"\breads?\s+as\s+follows?\b", re.IGNORECASE)
_STANDING_IN_NAME_RE = re.compile(
    r"\bstanding\s+in\s+(?:the\s+name\s+of\s+(the\s+[^,.;]*?minister[^.;]*?)|(the\s+minister)['’]s\s+name)(?=,?\s+(?:as\b|be\b|on\b)|[.;]|$)",
    re.IGNORECASE,
)
_ALSO_NAMED_RE = re.compile(
    r"\bwhich\s+also\s+stood\s+in\s+the\s+names?\s+of\s+(.+?),?\s+reads?\s+as\s+follows?",
    re.IGNORECASE,
)
_QUESTION_LEAD = r"(?:question\W+(?:put\W+)?(?:and\W+)?)?(?:the\s+)?"
_AGREED_RE = re.compile(
    rf"^{_QUESTION_LEAD}(?:(?:amendments?|new\s+clauses?)\W+)?(?:accordingly\W+)?agreed\s+to\b",
    re.IGNORECASE,
)
_NEW_CLAUSE_ADDED_RE = re.compile(
    r"^new\s+(?:clause|schedule)\b.{0,60}\badded\s+to\s+the\s+bill", re.IGNORECASE
)
_NEGATIVED_RE = re.compile(
    rf"^{_QUESTION_LEAD}(?:(?:amendments?|new\s+clauses?|motion)\W+)?(?:accordingly\W+)?negatived\b",
    re.IGNORECASE,
)
_WITHDRAWN_RE = re.compile(
    r"^(?:the\s+)?amendments?\b.{0,40}\bwithdrawn\b", re.IGNORECASE
)
_STAND_PART_RE = re.compile(r"\bordered\s+to\s+stand\s+part\b", re.IGNORECASE)
_AS_AMENDED_RE = re.compile(r"\bas\s+amended\b", re.IGNORECASE)
_NOT_PUT_RE = re.compile(
    r"\bwithdraw(?:ing|n)?\b.{0,60}\bamendments?\b|\bamendments?\b.{0,60}\b(?:withdraw(?:ing|n)?|cannot\s+be\s+moved|out\s+of\s+order)\b|\bnot\s+(?:be\s+)?(?:mov(?:e|ed|ing)|proceed(?:ing)?\s+with)\b.{0,60}\bamendments?\b",
    re.IGNORECASE,
)
_MOTION_AMENDMENT_MOVE_RE = re.compile(
    rf"^.{{0,80}}?(?:\bamendments?\b|{_CHANGE_VERB})", re.IGNORECASE
)
_ORDER_WORD = r"(?:one|two|three|four|five|six|first(?:ly)?|second(?:ly)?|third(?:ly)?|fourth(?:ly)?|fifth(?:ly)?|sixth(?:ly)?)"
_MOTION_CHANGE_RE = re.compile(
    rf"^\W*(?:and\W+)?(?:(?:\(?(?:\d+|[a-z])\)|amendment\s+(?:no\.?\s*)?\d+|{_ORDER_WORD})\W+)?(?:in\s+line\b|at\s+the\s+end\b|after\s+(?:line|the\s+words?)\b|{_CHANGE_VERB})",
    re.IGNORECASE,
)
_AMENDMENT_QUESTION_RE = re.compile(
    rf"^question(?:\s+is)?\W+(?:put\W+)?(?:that\s+)?(?:the\s+)?(?:amendments?\b|words?\b|in\s+line\b|at\s+the\s+end\b|after\s+the\b|{_CHANGE_VERB})",
    re.IGNORECASE,
)
_ENDS_AGREED_RE = re.compile(r"\bagreed?\s+to\W*$", re.IGNORECASE)
_ENDS_NEGATIVED_RE = re.compile(r"\bnegatived\W*$", re.IGNORECASE)
_REPORTED_WITH_AMENDMENT_RE = re.compile(
    r"\breported\s+with\s+(?:an\s+)?amendments?\b", re.IGNORECASE
)


@dataclass(frozen=True)
class AmendmentReading:
    report_id: int
    ordinal: int
    change_number: int
    printed_text: Optional[str]
    printed_name: str
    speaker_id: Optional[int]
    on_behalf_of: Optional[str]
    also_named_names: tuple[str, ...]
    outcome: Optional[AmendmentOutcome]
    outcome_report_id: Optional[int]
    outcome_text: Optional[str]
    outcome_ordinal: Optional[int]
    implied_outcome: Optional[AmendmentOutcome]
    implied_outcome_text: Optional[str]
    implied_outcome_ordinal: Optional[int]


@dataclass(frozen=True)
class AmendmentReport:
    readings: list[AmendmentReading]
    is_unread: bool


@dataclass(frozen=True)
class _Move:
    row: SpeechOrdinalKindRow
    is_new_clause: bool
    change_texts: list[str]
    also_named_names: tuple[str, ...]


def _is_member_speech(row: SpeechOrdinalKindRow) -> bool:
    return (
        row.kind == SpeechKind.SPEECH
        and row.speaker is not None
        and not is_chair_label(row.speaker)
    )


def _is_amendment_move(
    row: SpeechOrdinalKindRow, next_text: str, is_in_committee: bool
) -> bool:
    if not _is_member_speech(row):
        return False
    moved_pattern = _AMENDMENT_MOVE_RE if is_in_committee else _HOUSE_AMENDMENT_MOVE_RE
    return any(
        moved_pattern.search(
            f"{row.transcript[move_match.end() :]} {next_text}"[:_MOVED_TEXT_LENGTH]
        )
        is not None
        for move_match in _MOVE_RE.finditer(row.transcript)
    )


def _classify_outcome(text: str, is_new_clause: bool) -> Optional[AmendmentOutcome]:
    if _NEGATIVED_RE.match(text) is not None:
        return AmendmentOutcome.NEGATIVED
    if _WITHDRAWN_RE.match(text) is not None:
        return AmendmentOutcome.WITHDRAWN
    if is_new_clause:
        if _NEW_CLAUSE_ADDED_RE.match(text) is not None:
            return AmendmentOutcome.AGREED
        return None
    if _AGREED_RE.match(text) is not None:
        return AmendmentOutcome.AGREED
    return None


def _get_printed_text(transcript: str) -> str:
    return normalise_text(transcript)[:_PRINTED_TEXT_LENGTH]


def _get_block_end(
    rows: list[SpeechOrdinalKindRow], row_index: int, move_indexes: list[int]
) -> int:
    for later_index in range(row_index + 1, len(rows)):
        if later_index in move_indexes:
            return later_index
        text = rows[later_index].transcript.strip(_DECISION_PUNCTUATION)
        if _STAND_PART_RE.search(text) is not None or (
            not _is_member_speech(rows[later_index])
            and _classify_outcome(text, False) is not None
        ):
            return later_index
    return len(rows)


def _get_change_texts(
    move_row: SpeechOrdinalKindRow, following_rows: list[SpeechOrdinalKindRow]
) -> list[str]:
    change_rows = [
        row
        for row in following_rows
        if _CHANGE_RE.match(row.transcript) is not None
        and not is_chair_label(row.speaker)
    ]
    printed_texts = [
        _get_printed_text(row.transcript)
        for row in change_rows
        if not _is_member_speech(row)
    ]
    if printed_texts:
        return printed_texts
    move_text = normalise_text(move_row.transcript)
    inline_match = _INLINE_CHANGE_RE.search(move_text)
    inline_texts = (
        []
        if inline_match is None
        else [_get_printed_text(move_text[inline_match.start() :])]
    )
    return [
        *inline_texts,
        *(_get_printed_text(row.transcript) for row in change_rows),
    ]


def _get_new_clause_texts(following_rows: list[SpeechOrdinalKindRow]) -> list[str]:
    return [
        _get_printed_text(text_row.transcript)
        for heading_row, text_row in zip(following_rows, following_rows[1:])
        if not _is_member_speech(heading_row)
        and _READ_AS_FOLLOWS_RE.search(heading_row.transcript) is not None
    ][:1]


def _get_also_named_names(rows: list[SpeechOrdinalKindRow]) -> tuple[str, ...]:
    for row in rows:
        also_named_match = _ALSO_NAMED_RE.search(normalise_text(row.transcript))
        if also_named_match is not None:
            return tuple(get_split_names(also_named_match.group(1)))
    return ()


def _build_move(
    move_row: SpeechOrdinalKindRow, following_rows: list[SpeechOrdinalKindRow]
) -> _Move:
    is_new_clause = (
        _NEW_CLAUSE_MOVE_RE.search(normalise_text(move_row.transcript)) is not None
    )
    return _Move(
        move_row,
        is_new_clause,
        _get_new_clause_texts(following_rows)
        if is_new_clause
        else _get_change_texts(move_row, following_rows),
        _get_also_named_names(following_rows),
    )


def _is_same_mover(earlier: _Move, later: _Move) -> bool:
    if earlier.row.speaker_id is None:
        return earlier.row.speaker == later.row.speaker
    return earlier.row.speaker_id == later.row.speaker_id


def _get_on_behalf_of(transcript: str) -> Optional[str]:
    name_match = _STANDING_IN_NAME_RE.search(normalise_text(transcript))
    if name_match is None:
        return None
    return clean_clause(name_match.group(1) or name_match.group(2))


def _build_move_readings(move: _Move) -> list[AmendmentReading]:
    printed_texts: list[Optional[str]] = [*move.change_texts] or [None]
    return [
        AmendmentReading(
            move.row.report_id,
            move.row.ordinal,
            change_number,
            printed_text,
            move.row.speaker or "",
            move.row.speaker_id,
            _get_on_behalf_of(move.row.transcript),
            move.also_named_names,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
        )
        for change_number, printed_text in enumerate(printed_texts, start=1)
    ]


def _set_outcome(
    readings: list[AmendmentReading],
    outcome: AmendmentOutcome,
    row: SpeechOrdinalKindRow,
) -> list[AmendmentReading]:
    return [
        replace(
            reading,
            outcome=outcome,
            outcome_report_id=row.report_id,
            outcome_text=normalise_text(row.transcript),
            outcome_ordinal=row.ordinal,
        )
        for reading in readings
    ]


def _set_implied_agreement(
    readings: list[AmendmentReading], row: SpeechOrdinalKindRow
) -> list[AmendmentReading]:
    return [
        replace(
            reading,
            outcome=AmendmentOutcome.NO_DECISION,
            implied_outcome=AmendmentOutcome.AGREED,
            implied_outcome_text=normalise_text(row.transcript),
            implied_outcome_ordinal=row.ordinal,
        )
        for reading in readings
    ]


def read_bill_amendments(rows: list[SpeechOrdinalKindRow]) -> AmendmentReport:
    committee_start = next(
        (
            row_index
            for row_index, row in enumerate(rows)
            if not _is_member_speech(row)
            and _COMMITTEE_START_RE.search(row.transcript) is not None
        ),
        len(rows),
    )
    readings: list[AmendmentReading] = []
    pending: list[_Move] = []
    is_unread = False
    move_indexes = [
        row_index
        for row_index, row in enumerate(rows)
        if _is_amendment_move(
            row,
            rows[row_index + 1].transcript
            if committee_start < row_index < len(rows) - 1
            else "",
            row_index > committee_start,
        )
    ]
    for row_index, row in enumerate(rows):
        text = row.transcript.strip(_DECISION_PUNCTUATION)
        if row_index in move_indexes:
            if row_index < committee_start:
                is_unread = True
                continue
            move = _build_move(
                row, rows[row_index + 1 : _get_block_end(rows, row_index, move_indexes)]
            )
            pending = [
                earlier
                for earlier in pending
                if (earlier.change_texts or not _is_same_mover(earlier, move))
                and earlier.change_texts != move.change_texts
            ]
            pending.append(move)
            continue
        if row_index < committee_start:
            continue
        if _is_member_speech(row) or is_chair_label(row.speaker):
            is_unread = is_unread or _NOT_PUT_RE.search(row.transcript) is not None
            continue
        if len(text) > _DECISION_LENGTH:
            continue
        outcome = _classify_outcome(text, any(move.is_new_clause for move in pending))
        is_stand_part = _STAND_PART_RE.search(text) is not None
        if outcome is None and not (is_stand_part and pending):
            continue
        pending_readings = [
            reading for move in pending for reading in _build_move_readings(move)
        ]
        is_unread = is_unread or any(
            reading.printed_text is None for reading in pending_readings
        )
        if outcome is not None and len(pending) == 1:
            readings.extend(_set_outcome(pending_readings, outcome, row))
        elif (
            outcome is None
            and len(pending) == 1
            and _AS_AMENDED_RE.search(text) is not None
        ):
            readings.extend(_set_implied_agreement(pending_readings, row))
        else:
            is_unread = True
            readings.extend(pending_readings)
        pending = []
    readings.extend(
        reading for move in pending for reading in _build_move_readings(move)
    )
    is_reported_with_amendment = any(
        _REPORTED_WITH_AMENDMENT_RE.search(row.transcript) is not None
        for row in rows
        if not _is_member_speech(row)
    )
    return AmendmentReport(
        readings,
        is_unread or pending != [] or (is_reported_with_amendment and not readings),
    )


def _is_motion_amendment_move(rows: list[SpeechOrdinalKindRow], row_index: int) -> bool:
    row = rows[row_index]
    if not _is_member_speech(row):
        return False
    next_text = rows[row_index + 1].transcript if row_index + 1 < len(rows) else ""
    return any(
        _MOTION_AMENDMENT_MOVE_RE.match(
            f"{row.transcript[move_match.end() :]} {next_text}"
        )
        is not None
        for move_match in _MOVE_RE.finditer(row.transcript)
    )


def _get_motion_change_texts(
    rows: list[SpeechOrdinalKindRow], row_index: int
) -> list[str]:
    printed_texts: list[str] = []
    for row in rows[row_index + 1 :]:
        if is_chair_label(row.speaker):
            break
        if _MOTION_CHANGE_RE.match(row.transcript) is not None:
            printed_texts.append(_get_printed_text(row.transcript))
    if printed_texts:
        return printed_texts
    *_, move_match = _MOVE_RE.finditer(rows[row_index].transcript)
    move_text = _get_printed_text(rows[row_index].transcript[move_match.end() :])
    return [move_text] if len(move_text) >= _MIN_CHANGE_TEXT_LENGTH else []


def _classify_question_outcome(text: str) -> Optional[AmendmentOutcome]:
    if _AMENDMENT_QUESTION_RE.match(text) is None:
        if _classify_outcome(text, False) is None or "amendment" not in text.lower():
            return None
        return _classify_outcome(text, False)
    if _ENDS_NEGATIVED_RE.search(text) is not None:
        return AmendmentOutcome.NEGATIVED
    if _ENDS_AGREED_RE.search(text) is not None:
        return AmendmentOutcome.AGREED
    return None


# NOTE: an amendment to a motion is decided by its own question, so an outcome is read only where the questions put match the changes one for one, or where every question on a single change ends the same way
def read_motion_amendments(rows: list[SpeechOrdinalKindRow]) -> AmendmentReport:
    readings = [
        reading
        for row_index, row in enumerate(rows)
        if _is_motion_amendment_move(rows, row_index)
        and (change_texts := _get_motion_change_texts(rows, row_index))
        for reading in _build_move_readings(
            _Move(
                row,
                False,
                change_texts,
                _get_also_named_names(rows[row_index + 1 : row_index + 4]),
            )
        )
    ]
    decisions = [
        (row, outcome)
        for row in rows
        if not _is_member_speech(row)
        and not is_chair_label(row.speaker)
        and (
            outcome := _classify_question_outcome(
                normalise_text(row.transcript).strip(_DECISION_PUNCTUATION)
            )
        )
        is not None
    ]
    if len(readings) == 1 and len({outcome for _, outcome in decisions}) == 1:
        row, outcome = decisions[-1]
        return AmendmentReport(_set_outcome(readings, outcome, row), False)
    if len(readings) != len(decisions):
        return AmendmentReport(readings, True)
    return AmendmentReport(
        [
            decided_reading
            for reading, (row, outcome) in zip(readings, decisions)
            for decided_reading in _set_outcome([reading], outcome, row)
        ],
        False,
    )
