import re
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Optional, Union

from crud.bill_stage_line import BillStageLineRow
from crud.speech import SpeechOrdinalKindRow
from enums import (
    BillStage,
    MoveClass,
    PutForwardKind,
    PutForwardRole,
    PutForwardRule,
    SpeechKind,
)
from services.office_holder import (
    OfficeHolderIndex,
    get_attendance_title_speaker_ids,
    get_office_holder_speaker_ids,
)
from services.speaker_link import resolve_speech_speaker_id
from utils.speaker_resolution import SpeakerLookups

_MAX_VERB_PREFIX_LENGTH = 160
_MOVED_TEXT_ROW_COUNT = 3
_MOVED_TEXT_LENGTH = 600
_CLASSIFIED_LENGTH = 260
_THAT_CLAUSE_LENGTH = 40
_ON_BEHALF_SEARCH_LENGTH = 100
_FOOTNOTE_ROW_COUNT = 4
_SECOND_READING_ROW_COUNT = 3
_OPENING_ROW_COUNT = 3
_CONTINUATION_SPEECH_COUNT = 3
_CONTINUATION_SPEECH_LENGTH = 150
_QUOTE_MARKS = '"“‘'
_LEADING_PUNCTUATION = " ,:;*\"“”'‘’_"
_CLAUSE_PUNCTUATION = " ,.;:()_*"
_LEADING_MOVE_PUNCTUATION = " .,:;*+"
_LEADING_THE_PATTERN = re.compile(r"^the\s+", re.IGNORECASE)
_WHITESPACE_PATTERN = re.compile(r"\s+")
_QUESTION_PROPOSED_PATTERN = re.compile(r"\W*question\s+proposed", re.IGNORECASE)
_PURSUANT_TO_STANDING_ORDER_PATTERN = re.compile(
    r"^\W*pursuant\s+to\s+standing\s+order", re.IGNORECASE
)

_CHAIR_PATTERN = re.compile(
    r"^(?:the\s+|mr\s+|mdm\s+|madam\s+|mrs\s+|ms\s+)*(?:deputy\s+|assistant\s+)?"
    r"(?:speaker|chairman|chair)\b|^(?:some\s+|several\s+|a\s+)?hon\.?\s+members?\b",
    re.IGNORECASE,
)
_VERB_PATTERN = re.compile(
    r"\b(?:I|we)(?:\s+(?:now|therefore|also|humbly|hereby))*\s+beg\s+to\s+(?:move|propose)\b|"
    r"\bI(?:\s+(?:now|therefore|also|humbly|hereby))*\s+(?:rise|stand|wish|seek|propose|would\s+like|am\s+(?:glad|pleased)|have)\s+to\s+move\b|"
    r"\bI\s+move\b|\b(?:authority|permission|recommendation)\b[^.]{0,60}\bto\s+move\b|"
    r"\b(?:privilege|pleasure|opportunity|honour)\s+(?:today\s+)?to\s+move\b|\bin\s+rising\s+to\s+move\b",
    re.IGNORECASE,
)
_BEG_PATTERN = re.compile(r"\bbeg\b", re.IGNORECASE)
_BARE_MOVE_FOLLOWER_PATTERN = re.compile(
    r"^\s*(?:\*|,|:|\"|“|‘|'|$|that\b|the\s+(?:motion|following|first|second|adjournment)|"
    r"a\s+(?:business\s+)?motion|an\s+amendment|under\b|pursuant\b|my\s+motion|this\s+motion|motion\s+no\b)",
    re.IGNORECASE,
)
_RESUMED_PATTERN = re.compile(
    r"debate\s+resumed|resumption\s+of\s+(?:the\s+)?(?:debate|adjourned|proceedings)|"
    r"order\s+read\s+for\s+resum|for\s+resuming|resumed\s+debate|sitting\s+resumed|"
    r"question\s+again\s+proposed|further\s+resumed",
    re.IGNORECASE,
)
_LEAVE_PATTERN = re.compile(r"\bleave\s+(?:be\s+given\s+)?to\s+introduce\b")
_ADJOURNMENT_PATTERN = re.compile(
    r"\b(?:do|doth|shall)\s+(?:now\s+)?(?:stand\s+)?adjourn|"
    r"\b(?:debate|house|assembly|parliament|sitting|proceedings)\s+(?:be|do)\s+(?:now\s+|further\s+)?adjourn|"
    r"\bat\s+its\s+rising|\badjournment\s+(?:of|be\s+taken|till)|\bbe\s+(?:now\s+)?adjourned|"
    r"\bthe\s+adjournment\b|\bmotion\s+(?:for|to)\s+(?:the\s+)?adjourn"
)
_AMENDMENT_PATTERN = re.compile(
    r"^(?:that\s+)?(?:the\s+)?(?:original\s+)?(?:motion|question|resolution|address|statement|paragraph)\b"
    r"[^.]{0,120}\b(?:be|is)\s+amended\b|"
    r"^(?:that\s+)?(?:the\s+)?(?:following\s+)?amendments?\b|^(?:an?\s+)?amendment\b|"
    r"\bthat\s+the\s+(?:total\s+)?sum\b.{0,100}\b(?:reduced|increased)\b|"
    r"\bto\s+(?:reduce|increase)\s+by\s+\$|\bthat\s+the\s+words?\b.{0,100}\b(?:left\s+out|deleted|omitted)\b|^(?:that\s+)?clauses?\b[^.]{0,40}\bbe\s+amended\b|^to\s+insert\b|"
    r"^(?:to\s+)?leave\s+out\b|^(?:that\s+)?(?:at\s+the\s+end|in\s+(?:line|paragraph|the\s+(?:third|second|first|last)))\b|"
    r"^(?:that\s+)?(?:the\s+)?(?:words?|paragraph|sub-?paragraphs?|clauses?)\b.{0,100}"
    r"\b(?:deleted|omitted|inserted|added|substituted|left\s+out)\b|"
    r"\bto\s+(?:add|delete|leave\s+out)\b|\bat\s+the\s+end\s+of\s+the\s+words"
)
_BILL_READING_PATTERN = re.compile(
    r"\bbill\b.{0,80}\b(?:read|committed|referred|recommitted|withdrawn|brought)\b|"
    r"\b(?:second|third|first)\s+(?:reading|time)\b|\bcommitted\s+to\s+a\s+select\b"
)
_HOUSE_BUSINESS_PATTERN = re.compile(
    r"standing\s+orders?\b|\bexempt|\bsuspen[ds]|\btime\s+allowed|\bextend\s+the\s+(?:time|sitting)|"
    r"\bsitting\s+beyond|\btime\s+limit|\bone\s+hour\s+allowed|\bproceedings\s+on\b|"
    r"\bbusiness\s+set\s+down|\border\s+of\s+business|\bleave\s+to\s+sit|\b(?:do|shall)\s+sit\b|"
    r"\bresolve\s+itself\s+into|\bcommittee\s+of\s+(?:supply|ways)|\bbe\s+taken\s+now|"
    r"\bbe\s+elected\b|\belect(?:ed|ion)\s+of\s+(?:the\s+)?(?:speaker|deputy)|"
    r"\bmessage\s+from\s+the\s+president|\bdispensed\s+with|\bmotion\s+committed|"
    r"\brefer\w*\b[^.]{0,120}\bcommittee\s+of\s+privileges|\bcommittee\s+of\s+selection|\bthe\s+items?\s+(?:on|under)\b|"
    r"\breport\s+(?:from|of)\s+the\s+select\s+committee\b|\binstruction\s+to\s+the\s+select\s+committee\b|"
    r"\border\s+for\s+the\s+introduction\s+of\s+this\s+bill\s+be\s+discharged|"
    r"\bdoth\s+(?:the\s+)?agree\s+with\s+the\s+committee(?!\s+of\s+privileges)|\bbe\s+reported\s+to\s+the\s+assembly|"
    r"\bitems?\s+\d+\b.{0,40}\b(?:order\s+paper|taken)|\bthis\s+motion\s+be\s+(?:now\s+)?taken|"
    r"\b(?:discharged\s+from|added\s+to|appointed\s+to|substituted\s+for)\b.{0,80}\bcommittee\b"
)
_SITTING_SECTION_PATTERN = re.compile(r"_(\d{8})_S(\d{4})_T")
_SITTING_SEQUENCE_PATTERN = re.compile(r"^(\d+)-WA\.(\d+)-")
_BILL_TITLE_PATTERN = re.compile(r"\bbill\W*$", re.IGNORECASE)
_THAT_CLAUSE_PATTERN = re.compile(r"\bthat\b", re.IGNORECASE)
_HOUSE_BUSINESS_TITLE_PATTERN = re.compile(
    r"^(?:election\s+of|proceedings\s+on|amendment\s+of\s+standing\s+orders|acknowledgement\s+to\s+the\s+chair|adjournment|exempted\s+business|extension\s+of\s+sitting|suspension\s+of|"
    r"business\s+motion|time\s+limit|sittings?\s+of\s+parliament|order\s+of\s+business|"
    r"leave\s+to\s+sit|exemption|motion\s+to\s+(?:sit|adjourn))",
    re.IGNORECASE,
)
_ON_BEHALF_PATTERNS = (
    re.compile(
        r"\bon\s+behalf\s+of\s+(.+?)(?:\s+I\s+(?:beg|move)\b|[,.;*]|$)", re.IGNORECASE
    ),
    re.compile(
        r"\bin\s+the\s+(?:unavoidable\s+)?absence\s+of\s+(.+?)(?:[,.;*]|$)",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bstanding\s+in\s+the\s+names?\s+of\s+(.+?)(?:\s+as\s+it\s+appears|\s+on\s+the\s+order|\s+under\s+item|[,.;*]|$)",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:motion|order|bill)\b[^.;]{0,60}?(?<!stood\s)\bin\s+the\s+names?\s+of\s+(.+?)(?:\s+as\s+it\s+appears|\s+on\s+the\s+order|\s+under\s+item|[,.;*]|$)",
        re.IGNORECASE,
    ),
)
_LABEL_FOR_PATTERN = re.compile(r"\(\s*for\s+(the\s+[^)]+)\)", re.IGNORECASE)
_MEMBER_ON_BEHALF_PATTERN = re.compile(
    r"\bon\s+behalf\s+of\s+((?:the\s+)?(?:hon\.?\s+)?(?:Members?\s+)?"
    r"(?:(?:Assoc\s+)?(?:Mr|Mrs|Ms|Mdm|Dr|Prof|Er|Miss)\.?\s+)"
    r"(?:[A-Z][\w'’.-]*\s*){1,6})"
)
_ALSO_NAMED_PATTERN = re.compile(
    r"motion\s+also\s+stood\s+in\s+the\s+names?\s+of\s+(.+?)(?:\s+(?:in|on)\s+the\s+order\s+paper)?[.\s_]*$",
    re.IGNORECASE | re.DOTALL,
)
_TITLE_WORD = r"(?:BG|RAdm|Mr|Mrs|Ms|Mdm|Dr|Prof|Assoc|Er|Inche|Encik|Tuan|Haji|Dato|Miss|Ir|Rev|Hon|Enche|Che)"
_MINISTER_PHRASE_PATTERN = re.compile(r"^(?!my\b).*\bminister\b", re.IGNORECASE)
_OWN_MINISTER_PATTERN = re.compile(r"^my\s+minister$", re.IGNORECASE)
_OWN_MINISTRY_PATTERN = re.compile(
    r"(?:Parliamentary\s+Secretary\s+to|Minister\s+of\s+State\s+(?:for|of)|Assistant\s+Minister\s+for)\s+(?:the\s+Minister\s+(?:for|of)\s+)?([^()]+?)\s*(?:\(|$)",
    re.IGNORECASE,
)
_NAME_SPLIT_PATTERN = re.compile(rf",\s*(?:and\s+)?|\s+and\s+(?={_TITLE_WORD}\b)")
_NAME_PATTERN = re.compile(rf"\b{_TITLE_WORD}\b\.?\s+[A-Z]")
_FIRST_READING_END = (
    r"(?:\s*;|\s*,?\s*(?:and\s+)?read\s+(?:for\s+)?(?:the|a)\s+first\s+time)"
)
_PRESENTED_BY_PATTERN = re.compile(
    rf"presented\s+by\s+(.+?){_FIRST_READING_END}", re.IGNORECASE | re.DOTALL
)
_PRESENTED_FOR_PATTERN = re.compile(
    rf"presented\s+for\s+(.+?)\s+by\s+(.+?){_FIRST_READING_END}",
    re.IGNORECASE | re.DOTALL,
)
_BEHALF_CLAUSE_PATTERN = re.compile(
    r"[\s,(]*(?:\(\s*)?(?:\bon\s+behalf\s+of\s+|\(\s*for\s+)(.+?)[\s)]*$",
    re.IGNORECASE | re.DOTALL,
)
_INTRODUCTION_PATTERN = re.compile(
    r"\bbeg\s+to\s+(?:introduce|present|move\s+(?:the\s+first\s+reading|that\s+(?:a\s+|the\s+)?bill))|"
    r"\bI\s+(?:present|introduce|have\s+to\s+introduce)\b|"
    r"\bmove\s+that\s+it\s+be\s+read\s+the\s+first\s+time|\bmove\s+the\s+first\s+reading",
    re.IGNORECASE,
)
_INTRODUCTION_BEHALF_PATTERN = re.compile(
    r"\bon\s+behalf\s+of\s+(the\s+[^,;]+?),?\s+I\s+(?:beg|present|introduce|have)\b",
    re.IGNORECASE,
)
_SECOND_READING_MOVE_PATTERN = re.compile(r"\bsecond\s+time\b", re.IGNORECASE)
_NOT_SECOND_READING_PATTERN = re.compile(
    r"discharged|withdrawn|name\s+the\s+(?:first|day|sitting)|first\s+available\s+sitting",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class PutForwardCredit:
    kind: PutForwardKind
    role: PutForwardRole
    rule: PutForwardRule
    printed_name: str
    on_behalf_of: Optional[str]
    ordinal: int
    speaker_id: Optional[int]


@dataclass(frozen=True)
class ReportContext:
    sprs_report_id: str
    parliament_number: int
    sitting_date: datetime
    title: str


@dataclass(frozen=True)
class SpeakerResolution:
    lookups: SpeakerLookups
    name_parliament_number_to_speaker_id: dict[tuple[str, int], int]
    office_holder_index: OfficeHolderIndex
    date_title_to_speaker_ids: dict[tuple[datetime, str], frozenset[int]]


@dataclass(frozen=True)
class _Move:
    row_index: int
    ordinal: int
    speaker: Optional[str]
    speaker_id: Optional[int]
    move_class: MoveClass
    transcript: str
    moved_text: str


def _normalise_text(text: str) -> str:
    return _WHITESPACE_PATTERN.sub(" ", text).strip()


def _strip_leading_the(text: str) -> str:
    return _LEADING_THE_PATTERN.sub("", text)


def _clean_clause(text: str) -> str:
    return _normalise_text(text).strip(_CLAUSE_PUNCTUATION)


def is_chair_label(label: Optional[str]) -> bool:
    if label is None:
        return False
    return _CHAIR_PATTERN.match(label.strip()) is not None


def _resolve_name(
    label: str, context: ReportContext, speaker_resolution: SpeakerResolution
) -> Optional[int]:
    return resolve_speech_speaker_id(
        _strip_leading_the(_normalise_text(label)),
        context.parliament_number,
        context.sitting_date,
        speaker_resolution.lookups,
        speaker_resolution.name_parliament_number_to_speaker_id,
    )


def _resolve_office(
    office_phrase: str, context: ReportContext, speaker_resolution: SpeakerResolution
) -> Optional[int]:
    holder_speaker_ids = get_office_holder_speaker_ids(
        office_phrase, context.sitting_date, speaker_resolution.office_holder_index
    )
    if len(holder_speaker_ids) == 1:
        return next(iter(holder_speaker_ids))
    listed_speaker_ids = get_attendance_title_speaker_ids(
        office_phrase,
        context.sitting_date,
        speaker_resolution.date_title_to_speaker_ids,
    )
    if len(listed_speaker_ids) == 1:
        return next(iter(listed_speaker_ids))
    if holder_speaker_ids or listed_speaker_ids:
        return None
    return _resolve_name(
        f"The {_strip_leading_the(_clean_clause(office_phrase))}",
        context,
        speaker_resolution,
    )


def _get_moved_text(
    rows: list[SpeechOrdinalKindRow], row_index: int, after: int
) -> str:
    text = rows[row_index].transcript[after:]
    for next_row in rows[row_index + 1 : row_index + 1 + _MOVED_TEXT_ROW_COUNT]:
        if len(text) >= _MOVED_TEXT_LENGTH:
            break
        text = f"{text} {next_row.transcript}"
    return _normalise_text(text).lstrip(_LEADING_PUNCTUATION)


def get_move_class(moved_text: str, title: str) -> MoveClass:
    lead = moved_text[:_CLASSIFIED_LENGTH].lower().lstrip(_LEADING_MOVE_PUNCTUATION)
    if _LEAVE_PATTERN.search(lead) is not None:
        return MoveClass.LEAVE_TO_INTRODUCE
    if _ADJOURNMENT_PATTERN.search(lead) is not None:
        return MoveClass.ADJOURNMENT
    if _AMENDMENT_PATTERN.search(lead) is not None:
        return MoveClass.AMENDMENT
    if _BILL_READING_PATTERN.search(lead) is not None:
        return MoveClass.BILL_READING
    if _HOUSE_BUSINESS_PATTERN.search(lead) is not None:
        return MoveClass.HOUSE_BUSINESS
    if (
        _BILL_TITLE_PATTERN.search(title.strip()) is not None
        and _THAT_CLAUSE_PATTERN.search(lead[:_THAT_CLAUSE_LENGTH]) is None
    ):
        return MoveClass.BILL_READING
    if _HOUSE_BUSINESS_TITLE_PATTERN.match(title.strip()) is not None:
        return MoveClass.HOUSE_BUSINESS
    return MoveClass.MOTION_FOR_DEBATE


def _get_verb_match(transcript: str) -> Optional[re.Match[str]]:
    for verb_match in _VERB_PATTERN.finditer(transcript):
        prefix = transcript[: verb_match.start()]
        if len(prefix) > _MAX_VERB_PREFIX_LENGTH:
            return None
        if any(quote_mark in prefix for quote_mark in _QUOTE_MARKS):
            continue
        if (
            _BEG_PATTERN.search(verb_match.group(0)) is None
            and _BARE_MOVE_FOLLOWER_PATTERN.match(transcript[verb_match.end() :])
            is None
        ):
            continue
        return verb_match
    return None


def _get_moves(rows: list[SpeechOrdinalKindRow], title: str) -> list[_Move]:
    moves: list[_Move] = []
    for row_index, row in enumerate(rows):
        if row.kind != SpeechKind.SPEECH or is_chair_label(row.speaker):
            continue
        verb_match = _get_verb_match(row.transcript)
        if verb_match is None:
            continue
        moved_text = _get_moved_text(rows, row_index, verb_match.end())
        moves.append(
            _Move(
                row_index,
                row.ordinal,
                row.speaker,
                row.speaker_id,
                get_move_class(moved_text, title),
                row.transcript,
                moved_text,
            )
        )
    return moves


def get_sitting_section_key(sprs_report_id: str) -> Optional[tuple[str, str]]:
    section_match = _SITTING_SECTION_PATTERN.search(sprs_report_id)
    if section_match is None:
        return None
    return section_match.group(1), section_match.group(2)


def get_sitting_sequence_key(sprs_report_id: str) -> Optional[tuple[str, int]]:
    sequence_match = _SITTING_SEQUENCE_PATTERN.match(sprs_report_id)
    if sequence_match is None:
        return None
    return sequence_match.group(1), int(sequence_match.group(2))


def is_after_adjournment_report(
    sprs_report_id: str, adjournment_sequence_starts: dict[str, int]
) -> bool:
    sequence_key = get_sitting_sequence_key(sprs_report_id)
    if sequence_key is None:
        return False
    file_number, report_number = sequence_key
    if file_number not in adjournment_sequence_starts:
        return False
    return report_number > adjournment_sequence_starts[file_number]


def is_resumed_report(rows: list[SpeechOrdinalKindRow]) -> bool:
    return any(
        _RESUMED_PATTERN.search(row.transcript) is not None
        for row in rows[:_OPENING_ROW_COUNT]
        if row.kind != SpeechKind.SPEECH or is_chair_label(row.speaker)
    )


def _is_same_speaker(row: Union[SpeechOrdinalKindRow, _Move], move: _Move) -> bool:
    if row.speaker_id is not None and move.speaker_id is not None:
        return row.speaker_id == move.speaker_id
    return row.speaker == move.speaker


def _is_continuation(rows: list[SpeechOrdinalKindRow], move: _Move) -> bool:
    if _PURSUANT_TO_STANDING_ORDER_PATTERN.match(move.transcript) is not None:
        return False
    earlier_speeches = [
        row
        for row in rows[: move.row_index]
        if row.kind == SpeechKind.SPEECH
        and not is_chair_label(row.speaker)
        and not _is_same_speaker(row, move)
        and len(row.transcript) > _CONTINUATION_SPEECH_LENGTH
    ]
    return len(earlier_speeches) >= _CONTINUATION_SPEECH_COUNT


def _is_restated_house_business_move(moves: list[_Move], move: _Move) -> bool:
    if _QUESTION_PROPOSED_PATTERN.match(move.moved_text) is None:
        return False
    return any(
        earlier.move_class == MoveClass.HOUSE_BUSINESS
        and _is_same_speaker(earlier, move)
        for earlier in moves
        if earlier.row_index < move.row_index
    )


def _get_on_behalf_of(move: _Move) -> Optional[str]:
    verb_match = _get_verb_match(move.transcript)
    verb_end = 0 if verb_match is None else verb_match.end()
    head = move.transcript[: verb_end + _ON_BEHALF_SEARCH_LENGTH]
    for on_behalf_pattern in _ON_BEHALF_PATTERNS:
        on_behalf_match = on_behalf_pattern.search(head)
        if on_behalf_match is not None:
            return _clean_clause(on_behalf_match.group(1))
    if move.speaker is None:
        return None
    label_match = _LABEL_FOR_PATTERN.search(move.speaker)
    if label_match is None:
        return None
    return _clean_clause(label_match.group(1))


def get_also_named_names(rows: list[SpeechOrdinalKindRow], row_index: int) -> list[str]:
    for row in rows[row_index + 1 : row_index + 1 + _FOOTNOTE_ROW_COUNT]:
        if row.kind == SpeechKind.SPEECH and not row.transcript.lstrip(
            _LEADING_PUNCTUATION
        ).lower().startswith("the"):
            continue
        footnote_match = _ALSO_NAMED_PATTERN.search(_normalise_text(row.transcript))
        if footnote_match is None:
            continue
        return [
            name
            for name in (
                _clean_clause(part)
                for part in _NAME_SPLIT_PATTERN.split(footnote_match.group(1))
            )
            if name != ""
        ]
    return []


def _build_speech_credit(
    kind: PutForwardKind,
    role: PutForwardRole,
    move: _Move,
    on_behalf_of: Optional[str],
    context: ReportContext,
    speaker_resolution: SpeakerResolution,
) -> PutForwardCredit:
    printed_name = move.speaker if move.speaker is not None else ""
    speaker_id = move.speaker_id
    if speaker_id is None and move.speaker is not None:
        speaker_id = _resolve_name(move.speaker, context, speaker_resolution)
    return PutForwardCredit(
        kind,
        role,
        PutForwardRule.SPEECH_LINK,
        printed_name,
        on_behalf_of,
        move.ordinal,
        speaker_id,
    )


def _build_also_named_credits(
    kind: PutForwardKind,
    rows: list[SpeechOrdinalKindRow],
    move: _Move,
    mover_speaker_id: Optional[int],
    context: ReportContext,
    speaker_resolution: SpeakerResolution,
) -> list[PutForwardCredit]:
    credits: list[PutForwardCredit] = []
    for name in get_also_named_names(rows, move.row_index):
        speaker_id = (
            _resolve_name(name, context, speaker_resolution)
            if _NAME_PATTERN.search(name) is not None
            else _resolve_office(name, context, speaker_resolution)
        )
        if speaker_id is not None and speaker_id == mover_speaker_id:
            continue
        credits.append(
            PutForwardCredit(
                kind,
                PutForwardRole.ALSO_NAMED,
                PutForwardRule.FOOTNOTE,
                name,
                None,
                move.ordinal,
                speaker_id,
            )
        )
    return credits


def _build_motion_credits(
    mover: PutForwardCredit,
    context: ReportContext,
    speaker_resolution: SpeakerResolution,
) -> list[PutForwardCredit]:
    if mover.on_behalf_of is None:
        return [mover]
    office_phrase = mover.on_behalf_of
    if _OWN_MINISTER_PATTERN.match(mover.on_behalf_of) is not None:
        ministry_match = _OWN_MINISTRY_PATTERN.search(mover.printed_name)
        if ministry_match is None:
            return [mover]
        office_phrase = f"the Minister for {_clean_clause(ministry_match.group(1))}"
    elif (
        _MINISTER_PHRASE_PATTERN.search(_strip_leading_the(mover.on_behalf_of)) is None
    ):
        return [mover]
    minister_speaker_id = _resolve_office(office_phrase, context, speaker_resolution)
    if minister_speaker_id is not None and minister_speaker_id == mover.speaker_id:
        return [replace(mover, on_behalf_of=None)]
    return [
        PutForwardCredit(
            PutForwardKind.MOTION,
            PutForwardRole.MOVER,
            PutForwardRule.OFFICE_ON_DATE,
            mover.on_behalf_of,
            None,
            mover.ordinal,
            minister_speaker_id,
        ),
        replace(mover, role=PutForwardRole.STAND_IN),
    ]


def read_motion_credits(
    rows: list[SpeechOrdinalKindRow],
    context: ReportContext,
    speaker_resolution: SpeakerResolution,
    has_first_reading: bool,
) -> list[PutForwardCredit]:
    if is_resumed_report(rows):
        return []
    moves = _get_moves(rows, context.title)
    motion = next(
        (
            move
            for move in moves
            if move.move_class == MoveClass.MOTION_FOR_DEBATE
            and not _is_restated_house_business_move(moves, move)
        ),
        None,
    )
    leave = next(
        (move for move in moves if move.move_class == MoveClass.LEAVE_TO_INTRODUCE),
        None,
    )
    if motion is not None:
        if _is_continuation(rows, motion) or any(
            move.move_class == MoveClass.AMENDMENT and move.row_index < motion.row_index
            for move in moves
        ):
            return []
        mover = _build_speech_credit(
            PutForwardKind.MOTION,
            PutForwardRole.MOVER,
            motion,
            _get_on_behalf_of(motion),
            context,
            speaker_resolution,
        )
        return [
            *_build_motion_credits(mover, context, speaker_resolution),
            *_build_also_named_credits(
                PutForwardKind.MOTION,
                rows,
                motion,
                mover.speaker_id,
                context,
                speaker_resolution,
            ),
        ]
    if leave is None or has_first_reading or _is_continuation(rows, leave):
        return []
    mover = _build_speech_credit(
        PutForwardKind.LEAVE_MOTION,
        PutForwardRole.MOVER,
        leave,
        _get_member_on_behalf_of(rows, leave),
        context,
        speaker_resolution,
    )
    return [
        mover,
        *_build_also_named_credits(
            PutForwardKind.LEAVE_MOTION,
            rows,
            leave,
            mover.speaker_id,
            context,
            speaker_resolution,
        ),
    ]


def _get_member_on_behalf_of(
    rows: list[SpeechOrdinalKindRow], leave: _Move
) -> Optional[str]:
    for row in rows[leave.row_index :]:
        if row.kind != SpeechKind.SPEECH:
            continue
        if row.speaker_id != leave.speaker_id:
            break
        on_behalf_match = _MEMBER_ON_BEHALF_PATTERN.search(row.transcript)
        if on_behalf_match is not None:
            return _clean_clause(on_behalf_match.group(1))
    return None


def read_adjournment_matter_credit(
    rows: list[SpeechOrdinalKindRow],
    context: ReportContext,
    speaker_resolution: SpeakerResolution,
    ministerial_speaker_ids: frozenset[int],
) -> list[PutForwardCredit]:
    moves = _get_moves(rows, context.title)
    adjournment = next(
        (move for move in moves if move.move_class == MoveClass.ADJOURNMENT), None
    )
    start_index = 0 if adjournment is None else adjournment.row_index + 1
    mover_speaker_id = None if adjournment is None else adjournment.speaker_id
    for row in rows[start_index:]:
        if (
            row.kind != SpeechKind.SPEECH
            or row.speaker_id is None
            or is_chair_label(row.speaker)
            or row.speaker_id == mover_speaker_id
            or row.speaker_id in ministerial_speaker_ids
        ):
            continue
        return [
            PutForwardCredit(
                PutForwardKind.ADJOURNMENT_MATTER,
                PutForwardRole.MOVER,
                PutForwardRule.SPEECH_LINK,
                row.speaker if row.speaker is not None else "",
                None,
                row.ordinal,
                row.speaker_id,
            )
        ]
    return []


def read_second_reading_mover_credit(
    rows: list[SpeechOrdinalKindRow],
    order_ordinal: int,
    context: ReportContext,
    speaker_resolution: SpeakerResolution,
) -> list[PutForwardCredit]:
    for row_index, row in enumerate(rows):
        if row.ordinal <= order_ordinal:
            continue
        if row.ordinal > order_ordinal + _SECOND_READING_ROW_COUNT:
            return []
        if row.kind != SpeechKind.SPEECH or is_chair_label(row.speaker):
            continue
        verb_match = _get_verb_match(row.transcript)
        if verb_match is None:
            continue
        moved_text = _get_moved_text(rows, row_index, verb_match.end())
        second_time_match = _SECOND_READING_MOVE_PATTERN.search(
            moved_text[:_CLASSIFIED_LENGTH]
        )
        if second_time_match is None:
            continue
        if _NOT_SECOND_READING_PATTERN.search(moved_text[: second_time_match.end()]):
            continue
        move = _Move(
            row_index,
            row.ordinal,
            row.speaker,
            row.speaker_id,
            MoveClass.BILL_READING,
            row.transcript,
            moved_text,
        )
        return [
            _build_speech_credit(
                PutForwardKind.BILL,
                PutForwardRole.SECOND_READING_MOVER,
                move,
                _get_on_behalf_of(move),
                context,
                speaker_resolution,
            )
        ]
    return []


def _build_office_credits(
    office_phrase: str,
    stand_in_label: str,
    stand_in_speaker_id: Optional[int],
    stand_in_rule: PutForwardRule,
    ordinal: int,
    context: ReportContext,
    speaker_resolution: SpeakerResolution,
) -> list[PutForwardCredit]:
    name_match = _NAME_PATTERN.search(office_phrase)
    on_behalf_of = _clean_clause(office_phrase)
    if name_match is None:
        mover = PutForwardCredit(
            PutForwardKind.BILL,
            PutForwardRole.MOVER,
            PutForwardRule.OFFICE_ON_DATE,
            on_behalf_of,
            None,
            ordinal,
            _resolve_office(office_phrase, context, speaker_resolution),
        )
    else:
        printed_name = _clean_clause(office_phrase[name_match.start() :])
        mover = PutForwardCredit(
            PutForwardKind.BILL,
            PutForwardRole.MOVER,
            PutForwardRule.PRINTED_NAME,
            printed_name,
            None,
            ordinal,
            _resolve_name(printed_name, context, speaker_resolution),
        )
    if mover.speaker_id is not None and mover.speaker_id == stand_in_speaker_id:
        return [mover]
    stand_in = PutForwardCredit(
        PutForwardKind.BILL,
        PutForwardRole.STAND_IN,
        stand_in_rule,
        stand_in_label,
        on_behalf_of,
        ordinal,
        stand_in_speaker_id,
    )
    return [mover, stand_in]


def _balance_parenthesis(label: str) -> str:
    stripped = label.rstrip(" ,(")
    if stripped.count("(") > stripped.count(")"):
        return f"{stripped})"
    return stripped


def _get_introduction_row(
    rows: list[SpeechOrdinalKindRow], line_ordinal: int
) -> Optional[SpeechOrdinalKindRow]:
    return next(
        (
            row
            for row in reversed(rows)
            if row.ordinal < line_ordinal
            and row.kind == SpeechKind.SPEECH
            and _INTRODUCTION_PATTERN.search(row.transcript) is not None
        ),
        None,
    )


def _resolve_presenter(
    label: str, context: ReportContext, speaker_resolution: SpeakerResolution
) -> Optional[int]:
    speaker_id = _resolve_name(label, context, speaker_resolution)
    if speaker_id is not None:
        return speaker_id
    name_match = _NAME_PATTERN.search(label)
    if name_match is None:
        return _resolve_office(label, context, speaker_resolution)
    return _resolve_name(
        _clean_clause(label[name_match.start() :]), context, speaker_resolution
    )


def _read_printed_presenter_credits(
    printed_text: str,
    line_ordinal: int,
    introduction_row: Optional[SpeechOrdinalKindRow],
    context: ReportContext,
    speaker_resolution: SpeakerResolution,
) -> Optional[list[PutForwardCredit]]:
    text = _normalise_text(printed_text)
    for_match = _PRESENTED_FOR_PATTERN.search(text)
    if for_match is not None:
        presenter_label = _balance_parenthesis(for_match.group(2))
        return _build_office_credits(
            for_match.group(1),
            presenter_label,
            _resolve_presenter(presenter_label, context, speaker_resolution),
            PutForwardRule.PRINTED_NAME,
            line_ordinal,
            context,
            speaker_resolution,
        )
    by_match = _PRESENTED_BY_PATTERN.search(text)
    if by_match is None:
        return None
    label = by_match.group(1)
    behalf_match = _BEHALF_CLAUSE_PATTERN.search(label)
    presenter_label = _balance_parenthesis(
        label if behalf_match is None else label[: behalf_match.start()]
    )
    speaker_id = _resolve_presenter(presenter_label, context, speaker_resolution)
    rule = PutForwardRule.PRINTED_NAME
    if speaker_id is None and introduction_row is not None:
        speaker_id = introduction_row.speaker_id
        rule = PutForwardRule.SPEECH_LINK
    if behalf_match is None:
        return [
            PutForwardCredit(
                PutForwardKind.BILL,
                PutForwardRole.MOVER,
                rule,
                presenter_label,
                None,
                line_ordinal,
                speaker_id,
            )
        ]
    return _build_office_credits(
        behalf_match.group(1),
        presenter_label,
        speaker_id,
        rule,
        line_ordinal,
        context,
        speaker_resolution,
    )


def _read_unprinted_presenter_credits(
    rows: list[SpeechOrdinalKindRow],
    line_ordinal: int,
    introduction_row: Optional[SpeechOrdinalKindRow],
    context: ReportContext,
    speaker_resolution: SpeakerResolution,
) -> list[PutForwardCredit]:
    leave = next(
        (
            move
            for move in _get_moves(
                [row for row in rows if row.ordinal < line_ordinal], context.title
            )
            if move.move_class == MoveClass.LEAVE_TO_INTRODUCE
        ),
        None,
    )
    if leave is not None:
        mover = _build_speech_credit(
            PutForwardKind.BILL,
            PutForwardRole.MOVER,
            leave,
            _get_member_on_behalf_of(rows, leave),
            context,
            speaker_resolution,
        )
        return [
            mover,
            *_build_also_named_credits(
                PutForwardKind.BILL,
                rows,
                leave,
                mover.speaker_id,
                context,
                speaker_resolution,
            ),
        ]
    if introduction_row is None:
        return []
    presenter_label = (
        introduction_row.speaker if introduction_row.speaker is not None else ""
    )
    behalf_match = _INTRODUCTION_BEHALF_PATTERN.search(
        introduction_row.transcript
    ) or _LABEL_FOR_PATTERN.search(presenter_label)
    if behalf_match is not None:
        return _build_office_credits(
            behalf_match.group(1),
            presenter_label,
            introduction_row.speaker_id,
            PutForwardRule.SPEECH_LINK,
            line_ordinal,
            context,
            speaker_resolution,
        )
    return [
        PutForwardCredit(
            PutForwardKind.BILL,
            PutForwardRole.MOVER,
            PutForwardRule.SPEECH_LINK,
            presenter_label,
            None,
            line_ordinal,
            introduction_row.speaker_id,
        )
    ]


def read_first_reading_credits(
    stage_line: BillStageLineRow,
    rows: list[SpeechOrdinalKindRow],
    context: ReportContext,
    speaker_resolution: SpeakerResolution,
) -> list[PutForwardCredit]:
    if stage_line.stage != BillStage.FIRST_READING:
        return []
    introduction_row = _get_introduction_row(rows, stage_line.ordinal)
    printed_credits = _read_printed_presenter_credits(
        stage_line.printed_text,
        stage_line.ordinal,
        introduction_row,
        context,
        speaker_resolution,
    )
    if printed_credits is not None:
        return printed_credits
    return _read_unprinted_presenter_credits(
        rows, stage_line.ordinal, introduction_row, context, speaker_resolution
    )
