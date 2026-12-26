import re
from dataclasses import dataclass, field
from typing import Optional

from enums import DivisionListStatus, RecordedDissentChoice

_PAGE_HEADER_PATTERN = re.compile(
    r"^\s*N\s?o\.\s*\d+\s+\d{1,2}\s*[A-Za-z]+\s*\d{4}\s*\d+\s*$"
)
_CHOICE_WORDS = r"(?:dissenting|abstaining)"
_LAYOUT_TRIGGER_PATTERN = re.compile(
    rf"\bwith\s+the\s+following\s+(?:(?P<first_count>\d+)\s+)?Members?\s+(?P<first_choice>{_CHOICE_WORDS})"
    rf"(?:\s+and\s+(?:(?P<second_count>\d+)\s+)?Members?\s+(?P<second_choice>{_CHOICE_WORDS}))?"
    r"[ \t]*:?[ \t]*-?",
    re.IGNORECASE,
)
_INLINE_TRIGGER_PATTERN = re.compile(
    rf"\bwith\s+(?!the\s+following\b)(?P<body>[^.]*?\)\s+{_CHOICE_WORDS})\s*\.",
    re.IGNORECASE,
)
_INLINE_SEGMENT_PATTERN = re.compile(
    rf"^(?P<names>.+\))\s+(?P<choice>{_CHOICE_WORDS})$", re.IGNORECASE | re.DOTALL
)
_INLINE_ENTRY_PATTERN = re.compile(r"\s*(?:,\s*)?(?:and\s+)?([^,()]+?\s*\([^()]*\))")
_MENTION_PATTERN = re.compile(rf"\b{_CHOICE_WORDS}\b", re.IGNORECASE)
_LIST_HEADING_PATTERN = re.compile(
    r"^\s*(?:Dissenting|Abstaining)(?:\s+(?:Dissenting|Abstaining))?\s*$",
    re.IGNORECASE,
)
_COMPLETE_ENTRY_PATTERN = re.compile(r"^[^()]+\([^()]*\)$")
_OPEN_ENTRY_PATTERN = re.compile(r"^[^()]+\([^()]*$")
_CLOSING_ENTRY_PATTERN = re.compile(r"^[^()]*\)$")
_TITLED_NAME_PATTERN = re.compile(r"^(?:Mr|Ms|Mdm|Mrs|Miss|Dr|Prof|Assoc Prof)\b")
_COLUMN_TOKEN_PATTERN = re.compile(r"\S+(?: \S+)*")
ITEM_START_PATTERN = re.compile(r"^\s*\d{1,3}\.?\s+[A-Z]")
_QUESTION_PATTERN = re.compile(r"\bQuestion\b[^\"“”]{0,60}?[\"“]([^\"“”]+)[\"”]")
_QUOTED_PATTERN = re.compile(r"[\"“]([^\"“”]+)[\"”]")
_DECISION_PATTERN = re.compile(
    r"\b(?:agreed\s+to|negatived|not\s+made|read\s+a\s+(?:second|third)\s+time)\b",
    re.IGNORECASE,
)
_SENTENCE_END_PATTERN = re.compile(r"\.[\"”]?\.?$")
_WHITESPACE_RUN_PATTERN = re.compile(r"\s+")
_DECISION_TRIM_CHARACTERS = ",;: \t"
_LINE_SEPARATOR = "\n"
_SPACE = " "
_ABSTAINING_PREFIX = "abst"
_TAB_WIDTH = 8
_MAX_DECISION_LINES = 4
_MAX_ITEM_LINES = 30
_MIN_COLUMN_SPREAD = 10


@dataclass(frozen=True)
class ParsedMinutesRecordedDissent:
    ordinal: int
    choice: RecordedDissentChoice
    printed_decision: str
    question_text: Optional[str]
    printed_count: Optional[int]
    printed_list: str
    list_status: DivisionListStatus
    printed_names: list[str]
    # NOTE: the first line of the decision in get_minutes_lines; left out of the comparison, because a replaced file that prints the same lists may move them
    decision_line_index: int = field(compare=False)


@dataclass(frozen=True)
class MinutesTextRecordedDissents:
    recorded_dissents: list[ParsedMinutesRecordedDissent]
    unread_mentions: list[str]


@dataclass(frozen=True)
class _PrintedList:
    choice: RecordedDissentChoice
    printed_count: Optional[int]


@dataclass(frozen=True)
class _ReadList:
    list_status: DivisionListStatus
    names_by_list: list[list[str]]
    last_line_index: int


def _collapse_whitespace(text: str) -> str:
    return _WHITESPACE_RUN_PATTERN.sub(_SPACE, text).strip()


def _get_choice(word: str) -> RecordedDissentChoice:
    if word.lower().startswith(_ABSTAINING_PREFIX):
        return RecordedDissentChoice.ABSTENTION
    return RecordedDissentChoice.DISSENT


def _get_line_index(text: str, position: int) -> int:
    return text.count(_LINE_SEPARATOR, 0, position)


def _get_decision_start(
    lines: list[str], trigger_line_index: int, first_unread_line_index: int
) -> int:
    start = trigger_line_index
    while (
        start > first_unread_line_index
        and trigger_line_index - start < _MAX_DECISION_LINES
    ):
        previous_line = lines[start - 1].strip()
        if previous_line == "" or _SENTENCE_END_PATTERN.search(previous_line):
            break
        start -= 1
    return start


# NOTE: the decision's own quoted question wins; otherwise the last question of the numbered item, unless a decision follows it
def _get_question_text(
    lines: list[str], decision_start: int, printed_decision: str
) -> Optional[str]:
    own_question = _QUOTED_PATTERN.search(printed_decision)
    if own_question is not None:
        return _collapse_whitespace(own_question.group(1))
    item_start = decision_start
    while item_start > max(0, decision_start - _MAX_ITEM_LINES):
        item_start -= 1
        if ITEM_START_PATTERN.match(lines[item_start]):
            break
    item_text = _collapse_whitespace(_SPACE.join(lines[item_start:decision_start]))
    questions = list(_QUESTION_PATTERN.finditer(item_text))
    if not questions:
        return None
    last_question = questions[-1]
    if _DECISION_PATTERN.search(item_text, last_question.end()):
        return None
    return _collapse_whitespace(last_question.group(1))


def _is_entry_unit(text: str, is_open: bool) -> bool:
    if is_open:
        return _CLOSING_ENTRY_PATTERN.match(text) is not None
    return (
        _COMPLETE_ENTRY_PATTERN.match(text) is not None
        or _OPEN_ENTRY_PATTERN.match(text) is not None
    )


def _add_entry_unit(names: list[str], text: str, is_open: bool) -> bool:
    if is_open:
        names[-1] = f"{names[-1]} {text}"
    else:
        names.append(text)
    return _OPEN_ENTRY_PATTERN.match(_collapse_whitespace(names[-1])) is not None


def _get_column_units(line: str, column_split: int) -> list[tuple[int, str]]:
    column_to_texts: dict[int, list[str]] = {}
    for token in _COLUMN_TOKEN_PATTERN.finditer(line.expandtabs(_TAB_WIDTH)):
        column = 0 if token.start() < column_split else 1
        column_to_texts.setdefault(column, []).append(token.group())
    return [
        (column, _collapse_whitespace(_SPACE.join(texts)))
        for column, texts in sorted(column_to_texts.items())
    ]


def _get_column_split(lines: list[str]) -> Optional[int]:
    starts = [
        token.start()
        for line in lines
        for token in _COLUMN_TOKEN_PATTERN.finditer(line.expandtabs(_TAB_WIDTH))
    ]
    if not starts or max(starts) - min(starts) < _MIN_COLUMN_SPREAD:
        return None
    return (min(starts) + max(starts)) // 2


# NOTE: an entry the layout breaks over two lines counts only when the next line closes its bracket; otherwise the list ends before it
def _get_list_line_indexes(lines: list[str], first_index: int) -> list[int]:
    list_line_indexes: list[int] = []
    is_open = False
    for index in range(first_index, len(lines)):
        line = _collapse_whitespace(lines[index])
        if line == "" or _LIST_HEADING_PATTERN.match(line):
            continue
        if ITEM_START_PATTERN.match(line):
            break
        if is_open:
            if _CLOSING_ENTRY_PATTERN.match(line) is None:
                break
            is_open = False
        elif line.endswith(")") and "(" in line:
            pass
        elif _OPEN_ENTRY_PATTERN.match(line):
            is_open = True
        else:
            break
        list_line_indexes.append(index)
    if is_open:
        list_line_indexes.pop()
    return list_line_indexes


def _read_list(
    lines: list[str], trigger_line_index: int, printed_lists: list[_PrintedList]
) -> _ReadList:
    list_line_indexes = _get_list_line_indexes(lines, trigger_line_index + 1)
    if not list_line_indexes:
        return _ReadList(
            DivisionListStatus.LAYOUT_UNREADABLE,
            [[] for _ in printed_lists],
            trigger_line_index,
        )
    last_line_index = list_line_indexes[-1]
    names_by_list: list[list[str]] = [[] for _ in printed_lists]
    is_open_by_list = [False for _ in printed_lists]
    column_split = (
        _get_column_split([lines[index] for index in list_line_indexes])
        if len(printed_lists) > 1
        else None
    )
    if len(printed_lists) > 1 and column_split is None:
        return _ReadList(
            DivisionListStatus.LAYOUT_UNREADABLE, names_by_list, last_line_index
        )
    for index in list_line_indexes:
        units = (
            [(0, _collapse_whitespace(lines[index]))]
            if column_split is None
            else _get_column_units(lines[index], column_split)
        )
        for column, text in units:
            if not _is_entry_unit(text, is_open_by_list[column]):
                return _ReadList(
                    DivisionListStatus.LAYOUT_UNREADABLE,
                    [[] for _ in printed_lists],
                    last_line_index,
                )
            is_open_by_list[column] = _add_entry_unit(
                names_by_list[column], text, is_open_by_list[column]
            )
    next_line = next(
        (line.strip() for line in lines[last_line_index + 1 :] if line.strip() != ""),
        "",
    )
    # NOTE: a titled name with no bracket right after the list may be an entry the reader cannot see, so the list is not trusted
    if (
        any(is_open_by_list)
        or _TITLED_NAME_PATTERN.match(next_line)
        and not _SENTENCE_END_PATTERN.search(next_line)
    ):
        return _ReadList(
            DivisionListStatus.LAYOUT_UNREADABLE,
            [[] for _ in printed_lists],
            last_line_index,
        )
    for printed_list, names in zip(printed_lists, names_by_list, strict=True):
        if printed_list.printed_count is not None and printed_list.printed_count != len(
            names
        ):
            return _ReadList(
                DivisionListStatus.COUNTS_DISAGREE,
                [[] for _ in printed_lists],
                last_line_index,
            )
    return _ReadList(DivisionListStatus.STORED, names_by_list, last_line_index)


def _read_inline_names(names_text: str) -> Optional[list[str]]:
    entries = list(_INLINE_ENTRY_PATTERN.finditer(names_text))
    if not entries or "".join(entry.group() for entry in entries) != names_text:
        return None
    return [_collapse_whitespace(entry.group(1)) for entry in entries]


def get_minutes_lines(extracted_text: str) -> list[str]:
    return [
        line
        for line in extracted_text.split(_LINE_SEPARATOR)
        if _PAGE_HEADER_PATTERN.match(line) is None
    ]


def get_minutes_recorded_dissents(extracted_text: str) -> MinutesTextRecordedDissents:
    lines = get_minutes_lines(extracted_text)
    text = _LINE_SEPARATOR.join(lines)
    triggers = sorted(
        [
            *_LAYOUT_TRIGGER_PATTERN.finditer(text),
            *_INLINE_TRIGGER_PATTERN.finditer(text),
        ],
        key=lambda trigger: trigger.start(),
    )
    recorded_dissents: list[ParsedMinutesRecordedDissent] = []
    read_line_indexes: set[int] = set()
    first_unread_line_index = 0
    for trigger in triggers:
        trigger_line_index = _get_line_index(text, trigger.start())
        decision_start = _get_decision_start(
            lines, trigger_line_index, first_unread_line_index
        )
        decision_start_position = len(_LINE_SEPARATOR.join(lines[:decision_start])) + (
            1 if decision_start > 0 else 0
        )
        printed_decision = _collapse_whitespace(
            text[decision_start_position : trigger.start()]
        ).rstrip(_DECISION_TRIM_CHARACTERS)
        question_text = _get_question_text(lines, decision_start, printed_decision)
        if trigger.re is _LAYOUT_TRIGGER_PATTERN:
            printed_lists = [
                _PrintedList(
                    _get_choice(trigger["first_choice"]),
                    None
                    if trigger["first_count"] is None
                    else int(trigger["first_count"]),
                )
            ]
            if trigger["second_choice"] is not None:
                printed_lists.append(
                    _PrintedList(
                        _get_choice(trigger["second_choice"]),
                        None
                        if trigger["second_count"] is None
                        else int(trigger["second_count"]),
                    )
                )
            read_list = _read_list(
                lines, _get_line_index(text, trigger.end()), printed_lists
            )
            last_line_index = read_list.last_line_index
            list_status = read_list.list_status
            names_by_list = read_list.names_by_list
        else:
            printed_lists = []
            names_by_list = []
            list_status = DivisionListStatus.STORED
            for segment in trigger["body"].split(";"):
                segment_match = _INLINE_SEGMENT_PATTERN.match(segment.strip())
                names = (
                    None
                    if segment_match is None
                    else _read_inline_names(segment_match["names"])
                )
                if segment_match is None:
                    list_status = DivisionListStatus.LAYOUT_UNREADABLE
                    continue
                printed_lists.append(
                    _PrintedList(_get_choice(segment_match["choice"]), None)
                )
                if names is None:
                    list_status = DivisionListStatus.LAYOUT_UNREADABLE
                names_by_list.append(names or [])
            if list_status != DivisionListStatus.STORED:
                names_by_list = [[] for _ in printed_lists]
            last_line_index = _get_line_index(text, trigger.end())
        read_line_indexes.update(range(decision_start, last_line_index + 1))
        first_unread_line_index = last_line_index + 1
        printed_list_text = _LINE_SEPARATOR.join(
            lines[decision_start : last_line_index + 1]
        )
        for printed_list, names in zip(printed_lists, names_by_list, strict=True):
            recorded_dissents.append(
                ParsedMinutesRecordedDissent(
                    ordinal=len(recorded_dissents) + 1,
                    choice=printed_list.choice,
                    printed_decision=printed_decision,
                    question_text=question_text,
                    printed_count=printed_list.printed_count,
                    printed_list=printed_list_text,
                    list_status=list_status,
                    printed_names=names,
                    decision_line_index=decision_start,
                )
            )
    return MinutesTextRecordedDissents(
        recorded_dissents,
        [
            line.strip()
            for index, line in enumerate(lines)
            if index not in read_line_indexes and _MENTION_PATTERN.search(line)
        ],
    )
