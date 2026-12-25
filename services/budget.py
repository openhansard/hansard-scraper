import re
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Optional

from crud.bill_report import BillReadingRow
from crud.report import ReportSubtitleRow
from crud.speech import SpeechOrdinalKindRow
from enums import BudgetLineFlag, BudgetLineKind, BudgetReportKind, BudgetSide

# NOTE: a Budget debated from October is for the next year
_FIRST_MONTH_OF_NEXT_BUDGET = 10
_MAX_CUT_SUM_LINE_LENGTH = 200
_MAX_UNREAD_LINE_LENGTH = 250
_SPACE = " "
_VOTE_ON_ACCOUNT_TITLE = "vote on account"
_ON_ACCOUNT_WORDING = "on account"

_WHITESPACE_RE = re.compile(r"\s+")

_APPENDIX_TITLE_PREFIXES = ("appendix", "appendices", "appendixes")
_APPENDIX_OF_SUPPLEMENTARY_RE = re.compile(r"supplementary|excess")
_SUPPLEMENTARY_TITLE_RE = re.compile(
    r"supplementary|statements? of excess|\bfinal\b.*estimates"
)
_HEADS_TOGETHER_TITLE_RE = re.compile(r"committee of supply\s*\W\s*heads\b")
_ESTIMATES_TITLE_RE = re.compile(r"total sums|resolutions|estimates|vote on account")
_HEAD_DEBATE_TITLE_RE = re.compile(
    r"(bu+dget\s*[,(]|head [a-z]\b|committee of supply\s*\W+\s*head\b)"
)
_DEVELOPMENT_HEAD_RE = re.compile(r"D ?\d")
_DEVELOPMENT_PREFIX_RE = re.compile(r"^D ?(?=\d)")
_MAIN_SIDE_RE = re.compile(r"\bmain")
_NOT_BODY_KEY_RE = re.compile(r"[^A-Z0-9]")
_TITLE_HEAD_CODE_RE = re.compile(r"\b[Hh][Ee][Aa][Dd]\s+([A-Z])\b")
_BUDGET_COMMA_BODY_RE = re.compile(r"(?i)bu+dget\s*,\s*(.+)$")
_BUDGET_BRACKET_BODY_RE = re.compile(r"(?i)bu+dget\s*\((.+)\)$")
_HEAD_BODY_RE = re.compile(r"(?i)head [a-z]\b\s*\W+\s*(.+)$")
_COMMITTEE_TITLE_RE = re.compile(r"(?i)committee of supply")
# NOTE: the rule of scripts that rebuild Supply Acts; three "(No. 2)" Bills of 1958 to 1960 are not the main one
_NOT_MAIN_SUPPLY_BILL_RE = re.compile(r"(?i)supplementary|final|\(no\. 2\) \(\d{4}\)")

_SUM_START_RE = re.compile(r"(?i)^\W*(?:that )?the (?:\w+ )?sum of .*for head")
_SUM_INSIDE_RE = re.compile(
    r"(?<=[.?!”\"]) (?=The (?:increased |reduced |amended )?sum of \$)"
)
_SUM_END_RE = re.compile(
    r"(?i)(estimates|esimates|estimate|schedule|excess)\b|\bdevelopment\s*\.|\bmain\s*\."
)
_SENTENCE_STOPS = (".", "?", "!")

# NOTE: a number can print "l" for "1", as "l00l" does
_NUMBER_WITH_L = r"(?=l*\d)(?=\d*l)[\dl]{2,4}\b"
_CODE = (
    r"(?:"
    + _NUMBER_WITH_L
    + r"|D ?\d{1,4}|[A-Z]{1,2}(?:\. ?\d{1,2}| ?\d{2,4})?|\d{1,4}(?:\.\d+)?|[a-z]#?[a-z]?)"
)
_VOTE_LEAD_RE = re.compile(
    r"^(?:(?:Question(?: put)?,? and agreed to\.|Amendment[^.]{0,60}\.|Question,|Question is,|Question proposed,)\s*)?"
    r"(?P<quote>[\"“]?)(?P<that>That )?[Tt]he (?:increased |reduced |amended |revised |supplementary )?(?:sum|slim)(?: of|(?= \$))\s*"
)
_VOTE_RE = re.compile(
    r"^(?P<amount>\$*\s*[\d,. lO]*?)\s*(?:for['’]? (?:the )?)?[Hh](?:ea|oo)d\s*(?P<code>"
    + _CODE
    + r")(?:, as amended)?\s*[#~,*]*\s*"
    r"(?P<verb>(?:(?:[Oo]rdered|orderd|order)\b)?\s*(?:(?:to|w)?\s*(?:stand|#and)s?\b)?\s*(?:for )?(?:part|pan|art)?\s*(?:of|or)?)\s*"
    r"(?P<target>.*)$"
)
_VOTE_VERB_RE = re.compile(r"stand|#and|ordered")
_PRINTED_SUM = r"\$[\d,]*\d"
# NOTE: the "I" is a stray mark, as in "ordered Ito stand"
_UNNUMBERED_VOTE_RE = re.compile(
    r"^(?P<amount>"
    + _PRINTED_SUM
    + r")(?: for Head)? (?P<verb>ordered I?to stand part of) (?:the )?(?P<target>.*\b(?:Estimates|Schedule)\b.*)$"
)
_HEAD_AND_SUM = _PRINTED_SUM + r",? for Head " + _CODE
_JOINT_VOTE_RE = re.compile(
    r"(?P<votes>"
    + _HEAD_AND_SUM
    + r"(?:,? and "
    + _HEAD_AND_SUM
    + r")+) stands? part of (?:the )?(?P<target>.*)$"
)
_ONE_JOINT_VOTE_RE = re.compile(
    r"(?P<amount>" + _PRINTED_SUM + r"),? for Head (?P<code>" + _CODE + r")"
)
_AGREED_LINE_RE = re.compile(r"^Question put,? and agreed to\.$")
# NOTE: after one of these, an "agreed to" is for another question, or the motion was dropped
_MOTION_LEFT_RE = re.compile(
    r"(?i)^(?:question(?:,| put| proposed| on)|the question|amendment|resolved|thereupon|adjourned)"
    r"|^[\"“]?that (?:the sum|this)\b|\bbeg to move\b|\bleave,? (?:to )?withdr"
)
_SUPPLEMENTARY_TARGET_RE = re.compile(r"suppl[a-z]*\s?[a-z]*tary|excess")
_SUM_YEAR_RE = re.compile(
    r"(?i)Estimates of Expenditure for (?:the financial year )?(.*)$"
)
_AMOUNT_RE = re.compile(r"^\d{1,3}(,\d{3})*(\.\d{2})?$")
_NUMBERED_OR_LETTERED_HEAD_RE = re.compile(r"(D ?)?\d|[A-Z]")
_LETTER_FOR_ONE_HEAD_RE = re.compile(r"[IO] ?\d{3}")
_UNREAD_SUM_RE = re.compile(
    r"(?i)^\W*(?:that )?the (?:\w+ )?(?:sum|slim)\b.{0,60}?(?:\b(?:head|hood)\b.{0,30}?)?\bordered\b.{0,20}?\bstand"
    r"|^\W*the (?:\w+ )?sum (?:of |ot )?\$.{0,30}?for.{0,3}\bhead\b.{0,30}?\bstand"
)
_NOT_A_SUM_RE = re.compile(
    r"(?i)heads of expenditure|head of expenditure|stand part of the motion|sums stated"
)

_TABLE_ROW_RE = re.compile(
    r"^(?P<code>(?:D ?)?\d{1,4})\s+(?P<amount>\$\s*\d{1,3}(?:,\d{3})*)$"
)
_TABLE_QUESTION_RE = re.compile(
    r"(?i)stated for those heads of expenditure stand part of the (?P<target>(?:Development|Main)? ?Estimates)"
)

_HEAD_NAMED_RE = re.compile(
    r"(?i:allocated (?:for|to) Head|^\W*that the (?:total )?sum (?:to be )?(?:allotted|allocated) (?:for|to) Head)\s*((?:D ?)?\d{1,4}|[IO] ?\d{3}|[A-Z]{1,2})\b(?!!)"
    r"|^Head ((?:D ?)?\d{1,4}|[IO] ?\d{3}|[A-Z]{1,2})\s*[-–]"
)
_HEADING_RE = re.compile(r"^Head ((?:D ?)?\d{1,4}|[IO] ?\d{3}|[A-Z]{1,2})\s*(?:[-–]|$)")

_SUMS_STATED_RE = re.compile(
    r"sums? stated for (?:the )?Heads? (?P<codes>(?:[A-Z]{1,2}(?:,? and |, )?)+)\b(?P<rest>.*)stand part of (?:the )?(?P<target>.*)"
)
_NAMED_CODES_GO_ON_RE = re.compile(r"^\s*,?\s*[;&]")
_LETTER_CODE_RE = re.compile(r"\b[A-Z]{1,2}\b")
_CODE_IN_LIST = r"(?:D ?)?(?:\d{1,4}|[A-Z]{1,2})\b"
_CODE_IN_LIST_RE = re.compile(_CODE_IN_LIST)
_RANGE_END_IN_LIST = r"\s+to\s+\d{1,4}\s+inclusive(?:ly)?\b"
_RANGE_IN_LIST_RE = re.compile(
    r"(?P<prefix>D ?)?(?P<first>\d{1,4})\s+to\s+(?P<last>\d{1,4})\s+inclusive(?:ly)?\b"
)
# NOTE: a list may print each head's body after its number, and its sum in brackets
_BODY_IN_LIST = r"(?:\s+(?:(?:and|of)\s+)?[A-Z][A-Za-z'\-]*[a-z][A-Za-z'\-]*)*"
_BRACKETED_SUM_RE = re.compile(r"\((" + _PRINTED_SUM + r")\)")
_ITEM_IN_LIST = (
    r"(?:(?:D ?)?\d{1,4}\b(?:"
    + _RANGE_END_IN_LIST
    + r")?"
    + _BODY_IN_LIST
    + r"(?:\s*\("
    + _PRINTED_SUM
    + r"\))?|(?:D ?)?[A-Z]{1,2}\b)"
)
_ITEM_IN_LIST_RE = re.compile(_ITEM_IN_LIST)
_LIST_LEAD_RE = re.compile(
    r"(?:(?i:in respect of the (?:Main|Development) Estimates(?: of Expenditure)?, they are"
    r"|remaining heads of expenditure[^.]{0,120}?\bare"
    r"|no amendments? stands? on the Order Paper(?: Supplement)?(?:\. They)? are)"
    r"|[Tt]he(?: remaining)? Heads are)\b"
)
# NOTE: without the word "Heads" only a number starts a list, so "are I think" is not one
_LIST_RE = re.compile(
    r"\s*[,:]?\s*(?:[Hh]eads?\s+|(?=(?:D ?)?\d)|(?<=Heads are ))(?P<list>"
    + _ITEM_IN_LIST
    + r"(?:(?:\s*,\s*(?:and\s+)?|\s+and\s+|\.\s*(?="
    + _CODE_IN_LIST
    + r"(?:[,.]|\s+and\b)))(?:[Hh]ead )?"
    + _ITEM_IN_LIST
    + r")*)"
)
_LIST_ON_NEXT_PARAGRAPH_MARKS = " -–—:"
# NOTE: any number or head letter before the next full stop means the list goes on. After one, only a number set out as a list item counts, so a remark such as "D52 is not required" does not
_LIST_GOES_ON_RE = re.compile(
    r"^[^.]*?(?:\d|\b[A-Z]{1,2}\b)"
    r"|^\W*\.\W*(?:[Hh]eads?\s+)?(?:D ?)?\d{1,4}(?=\s*[,.]|\s+(?:and|to)\b)"
)
# NOTE: the question that votes a list, so one that follows no list means the list was not read
_LISTED_HEADS_QUESTION_RE = re.compile(
    r"(?i)\bsums? (?:stated )?for (?:those|these)(?: two)? heads\b"
)
_NAMED_ESTIMATES_RE = re.compile(r"(?i)\b(?:main|development) estimates\b")
_BLOCK_QUESTION_RE = re.compile(
    r"(?i)\bstated\b.{0,40}?\bheads\b.*?stand part of (?:the )?(?P<target>.*)"
)

_LINE_BREAK_HYPHEN_RE = re.compile(r"-\s+")
_TOTAL_RE = re.compile(
    r"(?i)sum of\s*(?P<amount>\$\s*[\d,.]*\d)\s*(?:(?:shall|should) be supplied"
    r"|for the Heads of Expenditure and for the services specified in the Schedule)"
)
_SUPPLEMENTARY_TOTAL_RE = re.compile(
    r"suppl[a-z]*\s?[a-z]*tary|excess|specified in the schedule"
)
_PAPER_RE = re.compile(
    r"(?i)\bcmd\.?\s*(?:\(new series\)\s*)?(?:no\.?\s*)?\d+\s*of\s*(?:19|20)\d\d"
)
_PERIOD_RE = re.compile(
    r"(?i)\b1(?:st)? (?:January|April),? (?:19|20)\d\d,? to (?:the )?31(?:st)? (?:March|December),? ?(?:19|20)\d\d"
)
# NOTE: the 1994 totals name the year "FY 1994/1995"; "FY " is left off, as the site prints "Financial year" before it.
_FY_PERIOD_RE = re.compile(r"\bFY ?(?P<period>(?:19|20)\d\d/(?:19|20)\d\d)\b")
_TOTAL_WORDING_RE = re.compile(r"(?i)\bon account\b|\bto complete the sum necessary\b")
_PRINTED_YEAR_RES = (
    re.compile(
        r"(?i)financial year,? (?:from )?1(?:st)? (?:January|April),? ((?:19|20)\d\d),? to"
    ),
    re.compile(r"(?i)\b(?:FY|financial year)\s*((?:19)?\d\d|20\d\d)\s*[/-]\s*\d{2,4}"),
    re.compile(
        r"(?i)(?:expenditure|estimates) for (?:the year )?((?:19|20)\d\d)(?![/-]?\d)"
    ),
    re.compile(r"(?i)\b(?:for|of) the year ((?:19|20)\d\d)\b(?![/-])"),
)
# NOTE: read from every row, because a vote on account names its year in the speech that moves it
_PART_OF_YEAR_RE = re.compile(
    r"(?i)\b(?:account|expenditure) for part of (?:the )?year ((?:19|20)\d\d)\b"
)
_TWO_DIGIT_YEAR_LIMIT = 100
_CENTURY = 1900


@dataclass(frozen=True)
class PrintedLine:
    ordinal: int
    text: str


@dataclass(frozen=True)
class _ListedHead:
    head_printed: str
    range_head_number: Optional[str]
    amount_printed: Optional[str]


@dataclass(frozen=True)
class _PrintedList:
    ordinal: int
    lead: str
    items: str
    is_whole: bool


@dataclass(frozen=True)
class BudgetEntry:
    ordinal: int
    kind: BudgetLineKind
    side: Optional[BudgetSide]
    head_printed: Optional[str]
    amount_printed: Optional[str]
    flag: Optional[BudgetLineFlag]
    paper_printed: Optional[str]
    period_printed: Optional[str]
    wording_printed: Optional[str]
    years: frozenset[int]
    is_supplementary: bool
    is_proposed: bool
    # NOTE: a printed range keeps its words in head_printed, so the one number this entry is for is held here
    range_head_number: Optional[str] = None


@dataclass(frozen=True)
class BudgetLineReading:
    ordinal: int
    position: int
    kind: BudgetLineKind
    side: Optional[BudgetSide]
    head_printed: Optional[str]
    head_code: Optional[str]
    amount_printed: Optional[str]
    flag: Optional[BudgetLineFlag]
    paper_printed: Optional[str]
    period_printed: Optional[str]
    wording_printed: Optional[str]


@dataclass(frozen=True)
class BudgetReportReading:
    sprs_report_id: str
    financial_year: int
    kind: BudgetReportKind
    body_printed: Optional[str]
    head_code: Optional[str]
    is_on_account: bool
    period_printed: Optional[str]
    lines: list[BudgetLineReading]
    has_unread_line: bool


@dataclass(frozen=True)
class BudgetReadings:
    reports: list[BudgetReportReading]
    year_to_report_count: Counter[int]


@dataclass(frozen=True)
class _ParsedReport:
    sprs_report_id: str
    sitting_date: datetime
    title: str
    kind: Optional[BudgetReportKind]
    is_supplementary: bool
    body_printed: Optional[str]
    title_head_code: Optional[str]
    heading_head_code: Optional[str]
    has_development_heading: bool
    named_head_codes: frozenset[str]
    entries: list[BudgetEntry]
    has_unread_line: bool
    part_of_year_years: frozenset[int]
    period_printed: Optional[str]


def _get_collapsed(text: str) -> str:
    return _WHITESPACE_RE.sub(_SPACE, text).strip()


def _is_progress_title(title_lowered: str) -> bool:
    return "reporting" in title_lowered and "progress" in title_lowered


def classify_title(title: str) -> Optional[BudgetReportKind]:
    low = _get_collapsed(title).lower()
    if low.startswith(
        _APPENDIX_TITLE_PREFIXES
    ) and not _APPENDIX_OF_SUPPLEMENTARY_RE.search(low):
        return None
    if _is_progress_title(low):
        return None
    if _SUPPLEMENTARY_TITLE_RE.search(low):
        return None
    if "annual budget statement" in low:
        if "debate" in low:
            return BudgetReportKind.STATEMENT_DEBATE
        return BudgetReportKind.STATEMENT
    if _HEADS_TOGETHER_TITLE_RE.match(low):
        return BudgetReportKind.HEADS_TOGETHER
    if _ESTIMATES_TITLE_RE.search(low):
        return BudgetReportKind.ESTIMATES
    if _HEAD_DEBATE_TITLE_RE.match(low):
        return BudgetReportKind.HEAD_DEBATE
    return None


def is_supplementary_title(title: str) -> bool:
    low = _get_collapsed(title).lower()
    if _is_progress_title(low):
        return False
    return _SUPPLEMENTARY_TITLE_RE.search(low) is not None


def get_body_printed(title: str, subtitle: Optional[str]) -> Optional[str]:
    collapsed_title = _get_collapsed(title)
    for body_re in (
        _BUDGET_COMMA_BODY_RE,
        _BUDGET_BRACKET_BODY_RE,
        _HEAD_BODY_RE,
    ):
        match = body_re.match(collapsed_title)
        if match is not None:
            return match.group(1).strip()
    if subtitle is None or not _COMMITTEE_TITLE_RE.match(collapsed_title):
        return None
    collapsed_subtitle = subtitle.strip()
    if collapsed_subtitle.startswith("(") and collapsed_subtitle.endswith(")"):
        return collapsed_subtitle[1:-1].strip()
    return None


def get_printed_years(text: str) -> frozenset[int]:
    years = set()
    for year_re in _PRINTED_YEAR_RES:
        for match in year_re.finditer(text):
            year = int(match.group(1))
            years.add(year + _CENTURY if year < _TWO_DIGIT_YEAR_LIMIT else year)
    return frozenset(years)


def build_printed_lines(speech_rows: list[SpeechOrdinalKindRow]) -> list[PrintedLine]:
    lines = []
    index = 0
    while index < len(speech_rows):
        ordinal = speech_rows[index].ordinal
        text = _get_collapsed(speech_rows[index].transcript)
        # NOTE: a sum line cut across two stored rows is read as one
        if (
            _SUM_START_RE.match(text)
            and len(text) < _MAX_CUT_SUM_LINE_LENGTH
            and not _SUM_END_RE.search(text)
            and not text.endswith(_SENTENCE_STOPS)
            and index + 1 < len(speech_rows)
        ):
            text = f"{text} {_get_collapsed(speech_rows[index + 1].transcript)}"
            index += 1
        lines.extend(PrintedLine(ordinal, part) for part in _SUM_INSIDE_RE.split(text))
        index += 1
    return lines


def _classify_side(text: str, head_printed: Optional[str]) -> Optional[BudgetSide]:
    low = text.lower()
    if "develop" in low or "develoment" in low:
        return BudgetSide.DEVELOPMENT
    if head_printed is not None and _DEVELOPMENT_HEAD_RE.match(head_printed):
        return BudgetSide.DEVELOPMENT
    if _MAIN_SIDE_RE.search(low):
        return BudgetSide.MAIN
    return None


def _is_head_number_misprinted(head_printed: str) -> bool:
    if not _NUMBERED_OR_LETTERED_HEAD_RE.match(head_printed):
        return True
    if head_printed == "0":
        return True
    return _LETTER_FOR_ONE_HEAD_RE.match(head_printed) is not None


def _get_head_key(head_printed: str) -> str:
    return _DEVELOPMENT_PREFIX_RE.sub("", head_printed)


def _classify_amount_flag(amount_printed: str) -> Optional[BudgetLineFlag]:
    digits = amount_printed.lstrip("$").strip()
    if not digits:
        return BudgetLineFlag.NO_FIGURE_PRINTED
    if not amount_printed.startswith("$"):
        return BudgetLineFlag.NO_DOLLAR_SIGN
    if amount_printed.startswith("$$"):
        return BudgetLineFlag.DOUBLED_DOLLAR_SIGN
    if not _AMOUNT_RE.match(digits):
        return BudgetLineFlag.FIGURE_MISPRINTED
    return None


def parse_head_vote(line: PrintedLine) -> Optional[BudgetEntry]:
    lead = _VOTE_LEAD_RE.match(line.text)
    if lead is None:
        return None
    vote_text = line.text[lead.end() :]
    match = _UNNUMBERED_VOTE_RE.match(vote_text) or _VOTE_RE.match(vote_text)
    if match is None or not _VOTE_VERB_RE.search(match["verb"]):
        return None
    target = match["target"]
    code = match.groupdict().get("code")
    head_printed = None if code is None else _get_collapsed(code)
    amount_printed = match["amount"].strip()
    flag = _classify_amount_flag(amount_printed)
    if (
        flag is None
        and head_printed is not None
        and _is_head_number_misprinted(head_printed)
    ):
        flag = BudgetLineFlag.HEAD_NUMBER_MISPRINTED
    year_match = _SUM_YEAR_RE.search(target)
    # NOTE: quoted words, or a "That ...", with no "ordered" are the question put and vote nothing yet
    is_proposed = bool(lead["quote"] or lead["that"]) and "rdered" not in match["verb"]
    return BudgetEntry(
        line.ordinal,
        BudgetLineKind.HEAD_VOTE,
        _classify_side(target, head_printed),
        head_printed,
        amount_printed,
        flag,
        None,
        None,
        None,
        frozenset()
        if year_match is None
        else get_printed_years(f"Expenditure for {year_match.group(1)}")
        | get_printed_years(f"financial year {year_match.group(1)}"),
        _SUPPLEMENTARY_TARGET_RE.search(target.lower()) is not None,
        is_proposed and "agreed to" not in line.text,
    )


def parse_joint_votes(line: PrintedLine) -> list[BudgetEntry]:
    lead = _VOTE_LEAD_RE.match(line.text)
    if lead is None:
        return []
    match = _JOINT_VOTE_RE.match(line.text[lead.end() :])
    if match is None:
        return []
    target = match["target"]
    is_proposed = bool(lead["quote"] or lead["that"]) and "agreed to" not in line.text
    return [
        BudgetEntry(
            line.ordinal,
            BudgetLineKind.HEAD_VOTE,
            _classify_side(target, vote["code"]),
            vote["code"],
            vote["amount"],
            _classify_amount_flag(vote["amount"]),
            None,
            None,
            None,
            frozenset(),
            _SUPPLEMENTARY_TARGET_RE.search(target.lower()) is not None,
            is_proposed,
        )
        for vote in _ONE_JOINT_VOTE_RE.finditer(match["votes"])
    ]


def _get_total_period_printed(text: str) -> Optional[str]:
    if period_match := _PERIOD_RE.search(text):
        return period_match.group(0)
    if fy_match := _FY_PERIOD_RE.search(text):
        return fy_match["period"]
    return None


def parse_total(line: PrintedLine) -> Optional[BudgetEntry]:
    match = _TOTAL_RE.search(line.text)
    if match is None:
        return None
    amount_printed = match["amount"].rstrip(".")
    paper_match = _PAPER_RE.search(line.text)
    wording_match = _TOTAL_WORDING_RE.search(line.text)
    return BudgetEntry(
        line.ordinal,
        BudgetLineKind.TOTAL,
        _classify_side(
            _SPACE.join(
                _NAMED_ESTIMATES_RE.findall(_LINE_BREAK_HYPHEN_RE.sub("", line.text))
            ),
            head_printed=None,
        ),
        None,
        amount_printed,
        _classify_amount_flag(amount_printed),
        None if paper_match is None else paper_match.group(0),
        _get_total_period_printed(line.text),
        None if wording_match is None else wording_match.group(0),
        get_printed_years(line.text),
        _SUPPLEMENTARY_TOTAL_RE.search(line.text.lower()) is not None,
        False,
    )


def is_unread_sum_line(line: PrintedLine) -> bool:
    return (
        len(line.text) < _MAX_UNREAD_LINE_LENGTH
        and parse_head_vote(line) is None
        and parse_total(line) is None
        and _UNREAD_SUM_RE.search(line.text) is not None
        and not _NOT_A_SUM_RE.search(line.text)
    )


def _build_listed_head_entry(
    ordinal: int, head: _ListedHead, side_text: str, is_supplementary: bool
) -> BudgetEntry:
    return BudgetEntry(
        ordinal,
        BudgetLineKind.HEAD_IN_BLOCK
        if head.amount_printed is None
        else BudgetLineKind.HEAD_VOTE,
        _classify_side(side_text, head.head_printed),
        head.head_printed,
        head.amount_printed,
        None
        if head.amount_printed is None
        else _classify_amount_flag(head.amount_printed),
        None,
        None,
        None,
        frozenset(),
        is_supplementary,
        False,
        head.range_head_number,
    )


def _get_following_question_target(lines: list[PrintedLine], index: int) -> str:
    return next(
        (
            match["target"]
            for match in (
                _BLOCK_QUESTION_RE.search(line.text) for line in lines[index + 1 :]
            )
            if match is not None
        ),
        "",
    )


def _is_range_backwards(items: str) -> bool:
    return any(
        int(range_match["first"]) > int(range_match["last"])
        for range_match in _RANGE_IN_LIST_RE.finditer(items)
    )


def _is_named_list_read_in_part(line: PrintedLine) -> bool:
    match = _SUMS_STATED_RE.search(line.text)
    return match is not None and _NAMED_CODES_GO_ON_RE.match(match["rest"]) is not None


def _build_printed_lists(lines: list[PrintedLine], index: int) -> list[_PrintedList]:
    printed_lists = []
    text = lines[index].text
    for lead in _LIST_LEAD_RE.finditer(text):
        line, start = lines[index], lead.end()
        if not text[start:].strip(_LIST_ON_NEXT_PARAGRAPH_MARKS):
            if index + 1 == len(lines):
                continue
            line, start = lines[index + 1], 0
        match = _LIST_RE.match(line.text, start)
        if match is None:
            continue
        printed_lists.append(
            _PrintedList(
                line.ordinal,
                lead[0],
                match["list"],
                _LIST_GOES_ON_RE.match(line.text[match.end() :]) is None
                and not _is_range_backwards(match["list"]),
            )
        )
    return printed_lists


def _build_listed_heads(items: str) -> list[_ListedHead]:
    heads: list[_ListedHead] = []
    for item in _ITEM_IN_LIST_RE.findall(items):
        range_match = _RANGE_IN_LIST_RE.match(item)
        if range_match is None:
            sum_match = _BRACKETED_SUM_RE.search(item)
            heads.append(
                _ListedHead(
                    _CODE_IN_LIST_RE.findall(item)[0],
                    None,
                    None if sum_match is None else sum_match[1],
                )
            )
            continue
        prefix = range_match["prefix"] or ""
        heads.extend(
            _ListedHead(range_match[0], f"{prefix}{number}", None)
            for number in range(int(range_match["first"]), int(range_match["last"]) + 1)
        )
    return heads


# NOTE: the Chair's list often names no side, and the question put after it does
def parse_block_lists(lines: list[PrintedLine], index: int) -> list[BudgetEntry]:
    entries = []
    for printed_list in _build_printed_lists(lines, index):
        # NOTE: part of a list would read as the whole of it, so none is stored
        if not printed_list.is_whole:
            continue
        side_text = printed_list.lead
        if not _NAMED_ESTIMATES_RE.search(side_text):
            side_text = _get_following_question_target(lines, index)
        is_supplementary = (
            _SUPPLEMENTARY_TARGET_RE.search(side_text.lower()) is not None
        )
        entries.extend(
            _build_listed_head_entry(
                printed_list.ordinal, head, side_text, is_supplementary
            )
            for head in _build_listed_heads(printed_list.items)
        )
    return entries


def has_unread_list(lines: list[PrintedLine]) -> bool:
    table_ordinals = {entry.ordinal for entry in parse_vote_tables(lines)}
    is_list_awaiting_question = False
    for index, line in enumerate(lines):
        printed_lists = _build_printed_lists(lines, index)
        if not all(printed_list.is_whole for printed_list in printed_lists):
            return True
        if _is_named_list_read_in_part(line):
            return True
        if printed_lists or line.ordinal in table_ordinals:
            is_list_awaiting_question = True
        if not _LISTED_HEADS_QUESTION_RE.search(line.text):
            continue
        if _SUPPLEMENTARY_TARGET_RE.search(line.text.lower()):
            continue
        if not is_list_awaiting_question:
            return True
        is_list_awaiting_question = False
    return False


def _parse_sums_stated(line: PrintedLine) -> list[BudgetEntry]:
    match = _SUMS_STATED_RE.search(line.text)
    if match is None or _is_named_list_read_in_part(line):
        return []
    target = match["target"]
    return [
        _build_listed_head_entry(
            line.ordinal,
            _ListedHead(head_printed, None, None),
            target,
            _SUPPLEMENTARY_TARGET_RE.search(target.lower()) is not None,
        )
        for head_printed in _LETTER_CODE_RE.findall(match["codes"])
    ]


# NOTE: heads taken together can be listed as number and figure ahead of the question that votes them
def parse_vote_tables(lines: list[PrintedLine]) -> list[BudgetEntry]:
    entries: list[BudgetEntry] = []
    table_rows: list[tuple[int, re.Match[str]]] = []
    for line in lines:
        row_match = _TABLE_ROW_RE.match(line.text)
        if row_match is not None:
            table_rows.append((line.ordinal, row_match))
            continue
        question_match = _TABLE_QUESTION_RE.search(line.text)
        if question_match is not None:
            entries.extend(
                BudgetEntry(
                    ordinal,
                    BudgetLineKind.HEAD_VOTE,
                    _classify_side(question_match["target"], table_match["code"]),
                    table_match["code"],
                    table_match["amount"],
                    None,
                    None,
                    None,
                    None,
                    frozenset(),
                    False,
                    False,
                )
                for ordinal, table_match in table_rows
            )
        table_rows = []
    return entries


def _get_first_vote_head_code(entries: list[BudgetEntry]) -> Optional[str]:
    return next(
        (
            _get_head_key(entry.head_printed)
            for entry in entries
            if entry.kind == BudgetLineKind.HEAD_VOTE and entry.head_printed is not None
        ),
        None,
    )


# NOTE: a report that opens on a head's heading is on that head if it prints no other heading, whatever a stray cut motion says, or if it votes that head first. The heading alone is not enough, as a report can open on the end of the debate before. A report that opened on the heading and the vote of the head before would be read as that head, and no stored report does
def get_heading_head_code(
    lines: list[PrintedLine], entries: list[BudgetEntry]
) -> Optional[str]:
    opening_match = _HEADING_RE.match(lines[0].text) if lines else None
    if opening_match is None:
        return None
    opening_code = _get_head_key(opening_match[1])
    heading_codes = {
        _get_head_key(match[1])
        for match in (_HEADING_RE.match(line.text) for line in lines)
        if match is not None
    }
    if len(heading_codes) == 1 or _get_first_vote_head_code(entries) == opening_code:
        return opening_code
    return None


def _has_development_heading(lines: list[PrintedLine]) -> bool:
    return any(
        _DEVELOPMENT_HEAD_RE.match(match[1])
        for match in (_HEADING_RE.match(line.text) for line in lines)
        if match is not None
    )


def get_named_head_codes(lines: list[PrintedLine]) -> frozenset[str]:
    return frozenset(
        match[1] or match[2]
        for line in lines
        for match in _HEAD_NAMED_RE.finditer(line.text)
    )


def _get_entry_ordinal(entry: BudgetEntry) -> int:
    return entry.ordinal


def _is_question_agreed(lines: list[PrintedLine], index: int) -> bool:
    for line in lines[index + 1 :]:
        if _AGREED_LINE_RE.match(line.text):
            return True
        if _MOTION_LEFT_RE.search(line.text) or parse_head_vote(line) is not None:
            return False
    return False


def _is_voted_by_another_line(motion: BudgetEntry, entries: list[BudgetEntry]) -> bool:
    return any(
        entry.kind == BudgetLineKind.HEAD_VOTE
        and not entry.is_proposed
        and (
            entry.head_printed == motion.head_printed
            or entry.amount_printed == motion.amount_printed
        )
        for entry in entries
    )


def _parse_entries(lines: list[PrintedLine]) -> list[BudgetEntry]:
    entries: list[BudgetEntry] = []
    agreed_motions: list[BudgetEntry] = []
    for index, line in enumerate(lines):
        head_vote = parse_head_vote(line)
        if head_vote is not None:
            entries.append(head_vote)
            if head_vote.is_proposed and _is_question_agreed(lines, index):
                agreed_motions.append(head_vote)
        entries.extend(parse_joint_votes(line))
        total = parse_total(line)
        if total is not None:
            entries.append(total)
        entries.extend(parse_block_lists(lines, index))
        entries.extend(_parse_sums_stated(line))
    entries.extend(parse_vote_tables(lines))
    # NOTE: a motion shown agreed to is the vote only where the report prints no voted line for it
    for motion in agreed_motions:
        if not _is_voted_by_another_line(motion, entries):
            entries[entries.index(motion)] = replace(motion, is_proposed=False)
    return sorted(entries, key=_get_entry_ordinal)


def _classify_report(
    report_row: ReportSubtitleRow,
    hand_kept_kinds: dict[str, Optional[BudgetReportKind]],
) -> Optional[BudgetReportKind]:
    if report_row.report_id in hand_kept_kinds:
        return hand_kept_kinds[report_row.report_id]
    return classify_title(report_row.title)


def _is_supplementary_report(
    report_row: ReportSubtitleRow,
    entries: list[BudgetEntry],
    hand_kept_kinds: dict[str, Optional[BudgetReportKind]],
) -> bool:
    if report_row.report_id in hand_kept_kinds:
        return hand_kept_kinds[report_row.report_id] is None
    if is_supplementary_title(report_row.title):
        return True
    head_votes = [entry for entry in entries if entry.kind == BudgetLineKind.HEAD_VOTE]
    return (
        classify_title(report_row.title) == BudgetReportKind.HEAD_DEBATE
        and bool(head_votes)
        and all(entry.is_supplementary for entry in head_votes)
    )


def _get_report_body_printed(
    report_row: ReportSubtitleRow,
    hand_kept_kinds: dict[str, Optional[BudgetReportKind]],
) -> Optional[str]:
    body_printed = get_body_printed(report_row.title, report_row.subtitle)
    # NOTE: the two hand-kept head debates are titled with the body alone
    if (
        body_printed is None
        and hand_kept_kinds.get(report_row.report_id) == BudgetReportKind.HEAD_DEBATE
    ):
        return _get_collapsed(report_row.title)
    return body_printed


def _get_first_period_printed(lines: list[PrintedLine]) -> Optional[str]:
    return next(
        (match.group(0) for line in lines if (match := _PERIOD_RE.search(line.text))),
        None,
    )


def _parse_report(
    report_row: ReportSubtitleRow,
    speech_rows: list[SpeechOrdinalKindRow],
    hand_kept_kinds: dict[str, Optional[BudgetReportKind]],
) -> _ParsedReport:
    lines = build_printed_lines(speech_rows)
    entries = _parse_entries(lines)
    title_head_match = _TITLE_HEAD_CODE_RE.search(report_row.title)
    return _ParsedReport(
        report_row.report_id,
        report_row.sitting_date,
        report_row.title,
        _classify_report(report_row, hand_kept_kinds),
        _is_supplementary_report(report_row, entries, hand_kept_kinds),
        _get_report_body_printed(report_row, hand_kept_kinds),
        None if title_head_match is None else title_head_match.group(1),
        get_heading_head_code(lines, entries),
        _has_development_heading(lines),
        get_named_head_codes(lines),
        entries,
        any(is_unread_sum_line(line) for line in lines) or has_unread_list(lines),
        frozenset(
            int(match.group(1))
            for text in (report_row.title, *(line.text for line in lines))
            for match in _PART_OF_YEAR_RE.finditer(text)
        ),
        _get_first_period_printed(lines),
    )


def _get_year_of_date(sitting_date: datetime) -> int:
    if sitting_date.month >= _FIRST_MONTH_OF_NEXT_BUDGET:
        return sitting_date.year + 1
    return sitting_date.year


def _get_report_printed_years(parsed_report: _ParsedReport) -> frozenset[int]:
    return get_printed_years(parsed_report.title).union(
        parsed_report.part_of_year_years,
        *(entry.years for entry in parsed_report.entries if not entry.is_supplementary),
    )


def _get_only_value(values: frozenset[int]) -> Optional[int]:
    if len(values) != 1:
        return None
    return next(iter(values))


def _get_financial_year(
    parsed_report: _ParsedReport, sitting_date_to_years: dict[datetime, set[int]]
) -> int:
    own_year = _get_only_value(_get_report_printed_years(parsed_report))
    if own_year is not None:
        return own_year
    day_year = _get_only_value(
        frozenset(sitting_date_to_years[parsed_report.sitting_date])
    )
    if day_year is not None:
        return day_year
    return _get_year_of_date(parsed_report.sitting_date)


def _is_vote_on_account(parsed_report: _ParsedReport) -> bool:
    if _VOTE_ON_ACCOUNT_TITLE in parsed_report.title.lower():
        return True
    return any(
        entry.wording_printed is not None
        and entry.wording_printed.lower() == _ON_ACCOUNT_WORDING
        for entry in parsed_report.entries
    )


def _get_vote_head_codes(entries: list[BudgetEntry]) -> frozenset[str]:
    return frozenset(
        _get_head_key(entry.head_printed)
        for entry in entries
        if entry.kind == BudgetLineKind.HEAD_VOTE
        and entry.head_printed is not None
        and not entry.is_supplementary
        and not _is_head_number_misprinted(entry.head_printed)
    )


def _get_usable_named_head_codes(parsed_report: _ParsedReport) -> frozenset[str]:
    return frozenset(
        _get_head_key(head_printed)
        for head_printed in parsed_report.named_head_codes
        if not _is_head_number_misprinted(head_printed)
    )


# NOTE: the heading and cut motions come before the vote line, which the record misprints more often
def _get_head_code(parsed_report: _ParsedReport) -> Optional[str]:
    if parsed_report.title_head_code is not None:
        return parsed_report.title_head_code
    heading_code = parsed_report.heading_head_code
    if heading_code is not None and not _is_head_number_misprinted(heading_code):
        return heading_code
    named_codes = _get_usable_named_head_codes(parsed_report)
    if len(named_codes) == 1:
        return next(iter(named_codes))
    voted_codes = _get_vote_head_codes(parsed_report.entries)
    if len(voted_codes) == 1:
        return next(iter(voted_codes))
    return None


def _get_line_head_code(
    entry: BudgetEntry, head_code: Optional[str], *, is_vote_misprinted: bool
) -> Optional[str]:
    if entry.head_printed is None:
        # NOTE: a vote with no head printed is kept only in one head's debate, so it is that head's
        return head_code if entry.kind == BudgetLineKind.HEAD_VOTE else None
    if entry.range_head_number is not None:
        return _get_head_key(entry.range_head_number)
    if entry.kind == BudgetLineKind.HEAD_VOTE and (
        is_vote_misprinted or _is_head_number_misprinted(entry.head_printed)
    ):
        return head_code
    return _get_head_key(entry.head_printed)


def _get_line_flag(
    entry: BudgetEntry, *, is_vote_misprinted: bool
) -> Optional[BudgetLineFlag]:
    if entry.flag is not None:
        return entry.flag
    if entry.kind == BudgetLineKind.HEAD_VOTE and is_vote_misprinted:
        return BudgetLineFlag.WRONG_HEAD
    return None


def _is_unnumbered_vote(entry: BudgetEntry) -> bool:
    return (
        entry.kind == BudgetLineKind.HEAD_VOTE
        and entry.head_printed is None
        and not entry.is_supplementary
        and not entry.is_proposed
    )


def _is_one_heads_debate(
    parsed_report: _ParsedReport, head_code: Optional[str]
) -> bool:
    if head_code is None:
        return False
    printed_codes = _get_usable_named_head_codes(parsed_report) | _get_vote_head_codes(
        parsed_report.entries
    )
    return printed_codes <= {head_code}


def _build_lines(
    entries: list[BudgetEntry], head_code: Optional[str], *, is_on_account_day: bool
) -> list[BudgetLineReading]:
    voted_codes = _get_vote_head_codes(
        [entry for entry in entries if not entry.is_proposed]
    )
    # NOTE: one head voted and it is not the debate's own head means the vote line misprints it
    is_vote_misprinted = (
        head_code is not None and len(voted_codes) == 1 and head_code not in voted_codes
    )
    lines: list[BudgetLineReading] = []
    ordinal_to_line_count: Counter[int] = Counter()
    listed_blocks: set[tuple[Optional[BudgetSide], Optional[str]]] = set()
    for entry in entries:
        if entry.is_supplementary or entry.is_proposed:
            continue
        if is_on_account_day and entry.kind != BudgetLineKind.TOTAL:
            continue
        line_head_code = _get_line_head_code(
            entry, head_code, is_vote_misprinted=is_vote_misprinted
        )
        if entry.kind == BudgetLineKind.HEAD_IN_BLOCK:
            block_key = (entry.side, line_head_code)
            if block_key in listed_blocks:
                continue
            listed_blocks.add(block_key)
        lines.append(
            BudgetLineReading(
                entry.ordinal,
                ordinal_to_line_count[entry.ordinal],
                entry.kind,
                entry.side,
                entry.head_printed,
                line_head_code,
                entry.amount_printed,
                _get_line_flag(entry, is_vote_misprinted=is_vote_misprinted),
                entry.paper_printed,
                entry.period_printed,
                entry.wording_printed,
            )
        )
        ordinal_to_line_count[entry.ordinal] += 1
    return lines


# NOTE: one head's debate can print under the general Estimates title, where it votes that head and prints no total
def _build_reading_by_votes(reading: BudgetReportReading) -> BudgetReportReading:
    if reading.kind != BudgetReportKind.ESTIMATES:
        return reading
    if any(line.kind != BudgetLineKind.HEAD_VOTE for line in reading.lines):
        return reading
    head_codes = {line.head_code for line in reading.lines}
    if len(head_codes) != 1 or None in head_codes:
        return reading
    return replace(
        reading,
        kind=BudgetReportKind.HEAD_DEBATE,
        head_code=next(iter(head_codes)),
        period_printed=None,
    )


def build_budget_readings(
    report_rows: list[ReportSubtitleRow],
    report_id_to_speech_rows: dict[int, list[SpeechOrdinalKindRow]],
    hand_kept_kinds: dict[str, Optional[BudgetReportKind]],
) -> BudgetReadings:
    parsed_reports = [
        _parse_report(
            report_row,
            report_id_to_speech_rows.get(report_row.id, []),
            hand_kept_kinds,
        )
        for report_row in report_rows
    ]
    main_reports = [
        parsed_report
        for parsed_report in parsed_reports
        if not parsed_report.is_supplementary
    ]
    sitting_date_to_years: defaultdict[datetime, set[int]] = defaultdict(set)
    on_account_dates = set()
    for parsed_report in main_reports:
        sitting_date_to_years[parsed_report.sitting_date] |= _get_report_printed_years(
            parsed_report
        )
        if _is_vote_on_account(parsed_report):
            on_account_dates.add(parsed_report.sitting_date)
    readings = []
    year_to_report_count: Counter[int] = Counter()
    for parsed_report in main_reports:
        financial_year = _get_financial_year(parsed_report, sitting_date_to_years)
        year_to_report_count[financial_year] += 1
        if parsed_report.kind is None:
            continue
        # NOTE: the vote on account of December 1961 took the ordinary Estimates alone, and Development heads were debated the next day
        is_on_account = _is_vote_on_account(parsed_report) or (
            parsed_report.sitting_date in on_account_dates
            and not parsed_report.has_development_heading
        )
        head_code = (
            _get_head_code(parsed_report)
            if parsed_report.kind == BudgetReportKind.HEAD_DEBATE and not is_on_account
            else None
        )
        unplaced_votes = (
            []
            if _is_one_heads_debate(parsed_report, head_code)
            else [
                entry for entry in parsed_report.entries if _is_unnumbered_vote(entry)
            ]
        )
        reading = BudgetReportReading(
            parsed_report.sprs_report_id,
            financial_year,
            parsed_report.kind,
            parsed_report.body_printed,
            head_code,
            is_on_account,
            # NOTE: an Estimates alone, because a statement or its debate prints the periods of other years
            parsed_report.period_printed
            if parsed_report.kind == BudgetReportKind.ESTIMATES
            else None,
            # NOTE: by the day and not the report's mark, because Paper Cmd. 38 of 1961, which a Development head was voted from on 19 December 1961, was withdrawn that day
            _build_lines(
                [
                    entry
                    for entry in parsed_report.entries
                    if entry not in unplaced_votes
                ],
                head_code,
                is_on_account_day=parsed_report.sitting_date in on_account_dates,
            ),
            parsed_report.has_unread_line or bool(unplaced_votes),
        )
        readings.append(_build_reading_by_votes(reading))
    return BudgetReadings(readings, year_to_report_count)


def _get_body_key(body_printed: str) -> str:
    return _NOT_BODY_KEY_RE.sub("", body_printed.upper())


# NOTE: only for a whole-corpus read, because a debate joins a number another report of the year prints
def join_head_codes_by_body(
    readings: list[BudgetReportReading],
) -> list[BudgetReportReading]:
    year_body_to_head_codes: defaultdict[tuple[int, str], set[str]] = defaultdict(set)
    for reading in readings:
        if reading.head_code is not None and reading.body_printed is not None:
            year_body_to_head_codes[
                (reading.financial_year, _get_body_key(reading.body_printed))
            ].add(reading.head_code)
    joined_readings = []
    for reading in readings:
        if (
            reading.kind != BudgetReportKind.HEAD_DEBATE
            or reading.head_code is not None
            or reading.body_printed is None
            or reading.is_on_account
        ):
            joined_readings.append(reading)
            continue
        head_codes = year_body_to_head_codes.get(
            (reading.financial_year, _get_body_key(reading.body_printed)), set()
        )
        joined_readings.append(
            replace(reading, head_code=next(iter(head_codes)))
            if len(head_codes) == 1
            else reading
        )
    return joined_readings


# NOTE: the Assembly of 1956 agreed one head's sum the next day, in a report titled as the Appropriation Bill
def _build_supply_bill_lines(
    speech_rows: list[SpeechOrdinalKindRow],
) -> list[BudgetLineReading]:
    head_votes = [
        entry
        for entry in map(parse_head_vote, build_printed_lines(speech_rows))
        if entry is not None and entry.head_printed is not None
    ]
    return _build_lines(head_votes, head_code=None, is_on_account_day=False)


def build_supply_bill_readings(
    bill_reading_rows: list[BillReadingRow],
    report_id_to_speech_rows: dict[int, list[SpeechOrdinalKindRow]],
) -> list[BudgetReportReading]:
    sprs_report_id_to_reading = {
        bill_reading_row.sprs_report_id: BudgetReportReading(
            bill_reading_row.sprs_report_id,
            _get_year_of_date(bill_reading_row.first_sitting_date),
            BudgetReportKind.SUPPLY_BILL,
            None,
            None,
            False,
            None,
            _build_supply_bill_lines(
                report_id_to_speech_rows.get(bill_reading_row.report_id, [])
            ),
            False,
        )
        for bill_reading_row in bill_reading_rows
        if not _NOT_MAIN_SUPPLY_BILL_RE.search(bill_reading_row.bill_title)
    }
    return list(sprs_report_id_to_reading.values())
