import html
import re
from collections import Counter
from dataclasses import dataclass, replace
from datetime import datetime
from enum import Enum
from itertools import dropwhile
from typing import Optional

from database.report import Report
from database.speech import Speech
from enums import ReportType, ReportVersion, SpeechKind
from exceptions import HansardListedTurnError, HansardUnlabelledSpeechError
from schemas.listed_turn import ListedTurn
from schemas.unlabelled_speech import UnlabelledSpeechRange
from utils.markdown_parser import (
    ASCII_FOLDED_CHARACTERS,
    ASTERISK,
    BOLD_MARKER,
    BYTE_ORDER_MARK,
    EMPHASIS_MARK,
    HORIZONTAL_RULE,
    PROC_TEXT_CLOSE_TAG,
    PROC_TEXT_OPEN_TAG,
)
from utils.names import (
    CHAIR_FORM_PATTERN,
    CLOSING_PARENTHESIS,
    LABEL_COLON,
    MP_NAME_SEPARATOR,
    OPENING_PARENTHESIS,
)
from utils.text import HTML_TAG_PATTERN, fix_mojibake


@dataclass
class ParsedSpeech:
    speaker: Optional[str]
    transcript: str
    kind: SpeechKind
    language_note: Optional[str] = None


class ParsedSpeechType(Enum):
    PARSED = "PARSED"
    SINGLE_SPEAKER = "SINGLE_SPEAKER"
    MULTI_SPEAKER = "MULTI_SPEAKER"
    NO_SPEAKER = "NO_SPEAKER"


_ASTERISK_AND_SPACE = "* "
_PRESIDENT_LABEL = "The President"
_HEADING_MARKER = "#"
_ARTIFACT_MARK_CHARACTERS = "* _|"
_IMAGE_MARKER = "!["
_POSSESSIVE_SUFFIX = "'s"
_TABLE_PIPE = "|"
_OPENING_SQUARE_BRACKET = "["
_ALTERNATION_SEPARATOR = "|"
_SPACE = " "
_LINE_SEPARATOR = "\n"
_FULL_STOP = "."
_BOLD_LABEL_ENDING = LABEL_COLON + BOLD_MARKER
_TWO_LETTER_HONORIFICS = frozenset({"Mr", "Er", "Ms", "Dr"})
_DOLLAR_SIGN = "$"
_PERCENT_SIGN = "%"
_ADDENDA_SIGNATURE_ROW_COUNT = 2

_MP_SPEAK_RE = re.compile(r"MPs? Speaking:\|[ \t]*([^\n|]+)", re.IGNORECASE)

_ATBP_SPEAKER_RE = re.compile(
    r"\|\s+([A-Z][A-Z '.-]+?)\s*\n-+\|-+\s*\n\|[^\n]*[Ss]peaker",
    re.MULTILINE,
)

_ADDENDA_MINISTER_RE = re.compile(
    r"\*\*[^*]+\*\*[ \t]*\n(?:[ \t]*\n)*"
    r"[ \t]*((?:Mr|Mrs|Ms|Dr|Prof\.?|Mdm|Assoc|RAdm|BG|LG|MG|COL)\s+[A-Z][A-Za-z '.()\-]+?)[ \t]*\n"
    r"(?:Minister|Deputy|Senior|Acting|Second|Secretary|Permanent|Political|Director|Prime)",
    re.MULTILINE | re.IGNORECASE,
)

_ADDENDA_TITLE_RE = re.compile(r"Title:\|\s*ADDENDA", re.IGNORECASE)
_ADDENDA_SIGNATURE_NAME_RE = re.compile(r"^[A-Z][A-Z .'\-]+$")
_ADDENDA_SIGNATURE_TITLE_RE = re.compile(r"^_[^_]*Minister[^_]*_$")

_MINISTRY_HEADING_RE = re.compile(
    r"\*\*[^\n*]*(?:MINISTRY|PRIME MINISTER)[^\n*]*\*\*",
    re.IGNORECASE,
)

_LANGUAGE_NOTE = r"[_*]*\(\s*[_*]*\s*(?:in|dalam)\s+(?:Mandar\w+|Malay|English|Tamil|Hokkien|Cantonese|Teochew|Hakka)\s*[_*]*\s*\)[_*]*"
_LANGUAGE_NOTE_RE = re.compile(_LANGUAGE_NOTE + r"\s*:?\s*", re.IGNORECASE)
_LEADING_ITALIC_CLOSE_RE = re.compile(r"^_\s*")

_ADJOURNMENT_MOVER_RE = re.compile(
    r"[−–—\-]\s*\[((?:Mr|Mrs|Ms|Dr|Prof|Mdm|Assoc\s+Prof)[^]]+)\]",
    re.IGNORECASE,
)

_BILL_PRESENTER_RE = re.compile(
    r"presented\s+by[^(]*\(([^)]+)\)",
    re.IGNORECASE,
)

_FIRST_READING_RE = re.compile(
    r"\bpresented\s+(?:for\s+.{1,150}?\s+)?by\b.{1,400}?\bread\s+(?:for\s+)?(?:the|a)\s+First\s+time\b",
    re.IGNORECASE,
)

_NEWER_ADJOURNMENT_MOVER_RE = re.compile(
    r"[−–—‒\-]\s*\[(?:\()?((?:Mr|Mrs|Ms|Dr|Prof|Mdm|Assoc\s+Prof)[^]()]+)\)?\]",
    re.IGNORECASE,
)

_NEWER_BILL_PRESENTER_RE = re.compile(
    r"presented\s+by\s+(?:[^(;]*\(([^)]+)\)|([^(;.]+))",
    re.IGNORECASE,
)

_NEWER_SYSTEM_NAME_TRAILING_CHARS = ". "
_NEWER_SYSTEM_START_LINE = -1

_SPEAKER_HONORIFIC_RE = re.compile(
    r"\b(Mr|Mrs|Ms|Dr|Prof|Mdm|Assoc|Inche|Tuan|Haji|The|Er|Miss|Madam|Che)\b"
)
# NOTE: these titles count only at the start of a label, because a report title or an amendment note names members after them.
_LEADING_TITLE_RE = re.compile(r"^(?:Encik|BG|MG|LG|COL|RAdm|Maj|Cdre|Tun|Dato)\b")

_PROCEDURAL_STAGE_RE = re.compile(
    r"^(First|Second|Third)\s+Reading$|^Committee$|^,$|^Year$",
    re.IGNORECASE,
)

_TABLE_CAPTION_RE = re.compile(r"^_?Table\b")

_BROUGHT_UP_ANCHOR = r"Brought up, and read the First [Tt]ime"
_DIVISION_RECORD_ANCHOR = (
    r"(?:On question put, the|`?The) (?:[Hh]ouse|Assembly|Council|Committee) divided"
)
_DIVISION_LIST_HEADING_ANCHOR = r"Ayes\.?\s+Noes\.?$"
_DIVISION_RECORD_SPLIT_RE = re.compile(
    r"(?<=[.!?])\s+(?=" + _DIVISION_RECORD_ANCHOR + ":)"
)
_CONSENT_ANCHOR = r"With the consent of (?:Mr|Mdm|Madam|the) (?:Deputy )?Speaker"
_PROCEDURAL_LINE_ANCHORS = (
    r"Question (?:put[.,]? and agreed to|proposed|again proposed)",
    r"Question put[.,]?[\s*_]*$",
    r"Question put,? and negatived",
    r"(?:Original |Main )?[Qq]uestion (?:again )?(?:put|proposed)[.,]?[\s*_]*$",
    r"(?:Original |Main )?[Qq]uestion put,? (?:and|an|arid|anti) (?:agreed|disagreed|negatived|resolved)",
    r"Question put: Ayes",
    r"Division [Bb]ells? rung",
    r"The voting was as follows",
    r"Motion made,? and Question proposed",
    r"Bill accordingly read the (?:Second|Third) time",
    r"Bill accordingly (?:re)?committed",
    r"Clause read a Second time and added to the Bill",
    r"A ?m{1,2}endments?(?: to the amendment)?,? by,? leave[.,]? [Ww]ithdrawn",
    r"The sum of \$?[0-9,]+ .*ordered to stand part",  # Committee of Supply head
    r"Clauses?_? [0-9A-Za-z_, to and]{1,30} ordered to stand part",
    r"Bill (?:accordingly )?read a (?:Second|Third|second|third) time",
    r"Bill reported,? without [Aa]mendment",
    r"Bill considered in Committee",
    r"Motion (?:and Schedule(?: [A-Z])? )?(?:accordingly )?(?:committed to|considered in) (?:the )?Committee of Supply",
    r"(?:(?:First|Second|Third) [Rr]esolution|Resolutions?) (?:to be )?reported",
    r"Resolved(?:[,.]|[\s*_]*$)",
    r"Order for Second Reading read",
    r"Order read for",
    r"Adjourned according(?:ly)?\b",
    r"Thereupon,? (?:Mr|Mdm) (?:Deputy )?(?:Speaker|SPEAKER)",
    r"(?:Sitting|Debate) (?:according(?:ly)? )?(?:suspended|resumed)",
    r"Suspension of Sitting",
    r"resumed at \d",  # second half of a split suspension line
    r"\d{1,2}\.\d{2} [ap]\.?m\.? until \d|_\d{1,2}\.\d{2} [ap]\.?m\.? to \d",
    r"[A-Z][a-z]+(?:-[a-z]+)? minutes? (?:past|to) [A-Z][a-z]+ o'clock",
    r"(?:Amendments?|Notice of motion|Copies of [^.]{0,80}) handed in(?: to the Clerk| and distributed to hon\. Members)?[.,]?$",
    r"No Member rising",
    r"\*\s*The same amendment",
    _DIVISION_RECORD_ANCHOR,
    _DIVISION_LIST_HEADING_ANCHOR,
    r"Division taken",
    r"The following amendments? stood on the Order Paper",
    r"(?:The )?(?:Clause|Schedule)_?(?:, as amended,)? ordered to stand part",
    r"There being only one proposal, the Clerk",
    r"(?:Mr|Mdm|Madam) (?:Deputy )?Speaker,? _?went to the Chair",
    r"_?Then,? the Mace",
    r"Question negatived",
    r"Bill (?:presented and )?read the First [Tt]ime",
    _BROUGHT_UP_ANCHOR,
    _CONSENT_ANCHOR,
    r"Question, put,? and agreed to",
    r"The Question having been proposed at",
    r"At the conclusion of .{1,60}?(?:Address|speech), Mr (?:SPEAKER|Speaker), preceded by",
    r"The (?:Assembly|House|Council) resumed its sitting",
    r"\+?The following amendments? (?:also )?stood in the names? of",
    r"The time allotted for .{1,80}? having expired",
    r"Amendments? (?:accordingly )?(?:agreed to|negatived)",
    r"(?:[*+#]{1,2}\s*(?:The (?:amendments?|motion)(?:, [^:]{1,200},)? reads? as follows|Consequential amendments?:)|The amendments? reads? as follows)",
    r"Amendments? made: In (?:page|line|clause)",
    r"(?:First|Second|Third|Fourth|Fifth|Sixth|New) Schedule(?:, as amended,)? ordered to stand part",
    r"Parts? [IVXL]+\b.{0,80}ordered to stand part",
    r"Bill reported,? with (?:an )?[Aa]mendments?",
    r"Consideration of [Cc]lauses? [\dA-Za-z, ()]{1,30} postponed",
)
_QUESTION_DECISION_ANCHORS = (
    r"Question_?[\s,.]{1,3}_?[\"“'‘]?That\b.*(?:(?:\b|_)put\b|, agreed to\.?$|,? and negatived\.?$)",
    r"(?:Main |Original )?Question,? as amended,? .*(?:\bput\b|accordingly)",
    r"Questions? on the [^.]{1,60}? (?:put\b|accordingly)",
    r"Question accordingly (?:agreed|aggreed|negatived)",
    r"(?:Original |Main )?Question put[.,]?\s*[\"“'‘]\s*That\b",
    r"(?:Main |Original )Motion,? as amended,? agreed to",
)
_PROCEDURAL_LINE_RE = re.compile(
    r"^[\s*_]*(?:"
    + _ALTERNATION_SEPARATOR.join(_PROCEDURAL_LINE_ANCHORS + _QUESTION_DECISION_ANCHORS)
    + ")"
)

# NOTE: these procedural lines keep the current speaker, because the lines after them were often the mover's or the chair's own speech.
_TURN_KEEPING_PROCEDURAL_LINE_RE = re.compile(
    r"^[\s*_]*(?:Question (?:again )?proposed|\*\s*The same amendment|"
    + _BROUGHT_UP_ANCHOR
    + _ALTERNATION_SEPARATOR
    + _ALTERNATION_SEPARATOR.join(_QUESTION_DECISION_ANCHORS)
    + ")"
)

# NOTE: an unmarked "The amendments read as follows:" keeps the speaker, because the member's own speech often follows the amendment list.
_UNMARKED_AMENDMENT_FOLLOWS_RE = re.compile(r"^\s*The amendments? reads? as follows")
_AMENDMENT_TEXT_RE = re.compile(
    r"^[\s_*]*(?:\(\d+\) )?In page \d+(?:, (?:after )?lines? [\d, and]+)?: (?:after|to|leave)"
)
_STOOD_IN_NAMES_NOTE_RE = re.compile(
    r"^[\s_(]*[*+#]{1,2}\s*The (?:[Mm]otion|amendment|same (?:motion|amendment)) (?:also )?stood in the names? of"
)
_AMENDMENT_FOLLOWS_NOTE_RE = re.compile(
    r"^[\s*_]*(?:[*+#]{1,2}\s*(?:The (?:amendments?|motion)(?:, [^:]{1,200},)? reads? as follows|Consequential amendments?:)|The amendments? reads? as follows)"
)
_COPIES_LINE_RE = re.compile(r"^[\s*_]*Copies of ")
_SUPPLY_AMENDMENT_TEXT_RE = re.compile(
    r"^[\s_*]*(?:\(\d+\)\s*)?(?:\([^()]*\):?\s*)?That the (?:total )?sum\b.{0,40}\ballocated for Head\b"
)
_UNANCHORED_PROCEDURAL_LINE_RE = re.compile(
    r"^[\s_*]*(?:Order for Third Reading read|(?:The )?(?:House|Assembly|Council) (?:immediately )?resolved itself into (?:a )?Committee"
    r"|(?:(?:Original|Main) )?(?:Question|Bill(?:, as amended,)?)(?: accordingly)?,? (?:put|read (?:a|the) (?:First|Second|Third) time|reported)\b)"
)
_ORDER_PAPER_TEXT_RE = re.compile(
    r"^[\s_*]*(?:\d+\\?\.\s+)?To ask the (?:Prime )?Minister\b|^[\s_*]*[\"“]?That (?:this|the) (?:Assembly|House|Parliament|Council)\b"
)
_CLAUSE_CAPTION_RE = re.compile(r"^[\s_*]*(?:New )?Clauses? \d+[A-Z]?\s*[-–—]+\s*$")
_SUPPLY_HEAD_RE = re.compile(r"^[\s_*]*Head [A-Z]{0,2} ?\d+ ?[-–—]")
_FOOTNOTE_LINE_RE = re.compile(
    r"^(?!\*\s*(?:Cols?\b|Vol\b|\d))(?:\*(?!\*)|\+{1,2}|#(?=\S)|\^|†|‡|\[\d{1,2}\])\s*\S"
    r"|^\d{1,2}\s+[A-Z](?!.*\s{3})"
)
_CLOSED_FOOTNOTE_START_RE = re.compile(
    r"^\(\d{1,2}\)\s|^The (?:motion|amendment|same (?:motion|amendment)) also stood in the names? of"
)
_MAX_CLOSED_FOOTNOTE_LINES = 10
_MIN_SPEECH_LINE_LENGTH = 120
_SPEECH_START_RE = re.compile(r"^(?!In page\b|That\b)[A-Z]")
_FOOTNOTE_REFERENCE_RE = re.compile(
    r"\b(?:Appendix|Annex|cols?\.?|columns?|See|reproduced|Letter)\b", re.IGNORECASE
)
_COLUMN_REFERENCE_NOTE_RE = re.compile(
    r"^[*#\s]*(?:Cols?|Vol)\b\.?(?:\s*\d|\s*$)|^\*\s*\d{3,5}-\d{3,5}\.?$"
)
_UNDERSCORE_RULE_RE = re.compile(r"^_{20,}$")
# NOTE: a caption is all capitals or opens with the document's label; speech that ends on a column reference ("will appear in the Official Report. (Cols. 395 - 398)") is neither.
APPENDIX_LINK_CAPTION_RE = re.compile(
    r"^[\s_*]*(?:[^a-z]+|(?:Appendix|Annex|Table|Chart)(?: [\w\"]{1,4})?(?: [-–] [^.?!]+| to [^.?!]+)?)"
    r"\s*\(Cols?\.?\s*\d+(?:\s*-\s*\d+)?\)[\s_*]*$"
)

_OATH_LINE_RE = re.compile(
    r"^(?!.*\b(?:I|[Ww]e|[Yy]ou|[Mm]y|[Oo]ur)\b)[\s_*]*[^?!\"“”\[\]]{0,250}?\b(?:took(?: and subscribed)? (?:the|an|his|her|their) Oath|made (?:an |the |his |her |their )?Affirmation)"
    r" of Allegiance\b[^.?!]{0,80}?[\s_*]*[.:]?[\s_*\-–—]*$"
)
_PROCEDURAL_RECORD_LINE_RE = re.compile(
    r"^[\s_*]*(?:Petition handed to the Clerk|Thereupon,? (?:the Clerk|a count)"
    r"|After (?:one|two|three) minutes?[\s_*]*[-–—]*[\s_*]*$|Certificate of Urgency signed by the President"
    r"|Members summoned into (?:the )?Chamber|\(?Whereupon\b|The Clerk (?:handed|then|read)"
    r"|Notice taken that \w+ Members were (?:not )?present|Members summoned as if for a division)"
)
# NOTE: the clerk's record that a paper was handed in ("Certificate of Urgency handed in.", "Plans handed in to the Clerk."); a line with a first or second person or an auxiliary is speech about handing something in
_HANDED_IN_RECORD_LINE_RE = re.compile(
    r"^(?!.*\b(?:I|[Ww]e|[Yy]ou|[Mm]y|[Oo]ur|Sir|have|has|had|been|was|were|is|are)\b)[\s_*]*[A-Z][^.?!\"“”\[\]]{0,120}?"
    r" handed in(?: to the Clerk)?(?: and distributed to hon\. Members)?(?: The [A-Z][\w ]{0,60})?[\s_*]*\.[\s_*]*$"
)
_WRITTEN_STATEMENT_NOTE_RE = re.compile(
    r"^[\s_*]*Written [Ss]tatement by .{1,200}?Standing Order"
)

_WHOLE_BRACKETED_LINE_RE = re.compile(r"^[\s_*]*\[(?:[^\[\]]|\[[^\[\]]*\])*\][\s_*.]*$")
# NOTE: a "Please refer" note must name a vernacular speech, because whole-line "[Please refer to ...]" rows in written answers are the minister's answer.
_VERNACULAR_NOTE_RE = re.compile(
    r"^[\s_*]*\[[\s_*]*(?:For\s*vernacular|Please\s*refer\s*to[^\]]*Vernacular)",
    re.IGNORECASE,
)
_STANDING_ORDER_NOTE_RE = re.compile(
    r"^[\s_*]*\[[\s_*]*Pursuant to Standing Order", re.IGNORECASE
)
_CHAIR_NOTE_RE = re.compile(
    r"^[\s_*]*\[[^\[\]]*\bin the Chair[\s_*.]*\]", re.IGNORECASE
)
_REACTION_NOTE_RE = re.compile(r"^[\s_*]*\[[\s_*]*(?:Laughter|Interruption)[\s_*.]*\]")
_SUPPLY_HEADER_NOTE_RE = re.compile(
    r"^[\s_*]*(?:Committee of Supply|Official Report) - [^\[\]]*[\s_*.]*$"
)
_CHAMBER_NOTE_RE = re.compile(
    r"^[\s_*\[(]*[^.?!;:\"“”\[\]]{0,250}?\b(?:left|entered) the Chamber"
    r"(?: and took his seat| to receive His Excellency)?[\s_*.)\]]*$"
)
_HOUSE_ROSE_NOTE_RE = re.compile(
    r"^[\s_*\[(]*The House rose\b[^.\[\]]{0,80}[\s_*.)\]]*$"
)
_COPIES_NOTE_RE = re.compile(
    r"^[\s_*\[(]*(?:Typed copies|Printed copies|Copies)\b(?: of [^\[\]]{1,150}?)?(?: accordingly)?"
    r" (?:handed in|distributed|circulated)(?: to (?:the )?Clerk(?: at the Table)?)?(?: and distributed)?"
    r"(?: to (?:[Hh]on\. |hon )?Members)?[\s_*.)\]]*$"
)

_ROSE_SUBJECT_WORD = r"(?:[A-Z(][\w.'’()-]*|and|hon|than|five|bin|binte|for)"
_PLAIN_CHAMBER_EVENT_RE = re.compile(
    r"^[\s_*]*(?=.*\b(?:Mr|Mrs|Ms|Mdm|Dr|Prof|Inche|Encik|Tuan|Dato|Members?|Minister)\b)"
    + _ROSE_SUBJECT_WORD
    + r"(?:,? "
    + _ROSE_SUBJECT_WORD
    + r")*"
    r" (?:rose(?: in (?:his|her|their) place)?(?: for their (?:dissent|abstention) to be recorded)?"
    r"|indicated (?:assent|dissent|agreement|for their (?:dissent|abstention) to be recorded)|resumed (?:his|her) seat)[\s_*]*[-–—.]*[\s_*]*$"
)
_LABELLED_CHAMBER_EVENT_RE = re.compile(
    r"^[\s_*]*(?:and \*\*[^*]+\*\* )?(?:again |later )?"
    r"(?:rose(?: in (?:his|her) place| and then resumed his seat)?|left the Chamber|entered the Chamber(?: and took his seat)?)"
    r"[\s_*]*[-–—.]*[\s_*]*(?:\[Interruption\])?[\s_*.]*$"
)
# NOTE: unlike "rose -", these end the turn: the unlabelled lines after them are procedural records, not the last speaker's words.
_LABELLED_TURN_ENDING_DIRECTION_RE = re.compile(
    r"^[\s_*]*(?:and \*\*[^*]+\*\* )?"
    r"(?:indicated (?:assent|dissent|agreement)|resumed (?:his|her) seat|_?went to the Chair(?: and sat down)?"
    r"|(?:, _?standing at the Table, )?_?(?:took(?: and subscribed)? (?:the|an|his|her) Oath|made (?:an |the )?Affirmation) of Allegiance)"
    r"[\s_*]*[-–—.]*[\s_*]*$"
)
_LABELLED_PROCEDURAL_DIRECTION_RE = re.compile(
    r"^[\s_*]*(?:and \*\*[^*]+\*\* )?"
    r"(?:_?went to the Chair|(?:, _?standing at the Table, )?_?(?:took(?: and subscribed)? (?:the|an|his|her) Oath|made (?:an |the )?Affirmation) of Allegiance)"
)

_PLAIN_HONORIFIC = r"(?:Mr|Mrs|Ms|Miss|Mdm|Madam|Dr|Prof|Assoc\.? Prof|Inche|Encik|Tuan|Haji|Che|Er|BG|RAdm|LG|MG|COL)\.?"
_PLAIN_ROLE_WORD = r"(?:[A-Z][A-Za-z'’.,&-]*|of|for|the|and|to)"
_PLAIN_ROLE = (
    r"The (?=[^:()]*\b(?:Minister|Secretary|Chairman|President|Leader|Attorney|Speaker)\b)"
    + _PLAIN_ROLE_WORD
    + r"(?: "
    + _PLAIN_ROLE_WORD
    + r"){0,15}"
)
# NOTE: a bare name label such as "Mr Tan:" is not matched: it is often a line quoted inside another speech.
_PLAIN_ROLE_LABEL_RE = re.compile(
    r"^(" + _PLAIN_ROLE + r" \(" + _PLAIN_HONORIFIC + r" [^()]{2,50}\)"
    r"(?:\s*\([^()]{1,100}\))*)\s*:\s*(.*)$"
)
# NOTE: a quoted line never carries a language note, so a bare name or an office without a name is a label when the note and a colon follow it; the optional ")" is a stray bracket the source prints after an office.
_PLAIN_LANGUAGE_NOTE_LABEL_RE = re.compile(
    r"^((?:" + _PLAIN_HONORIFIC + r" [A-Z][\w.'’-]*(?: [\w.'’-]+){0,7}"
    r"|" + _PLAIN_ROLE + r"(?:\)?\s*\(" + _PLAIN_HONORIFIC + r" [^()]{2,50}\))?)"
    r"(?:\s*\([^()]{2,60}\))?\s*(?i:" + _LANGUAGE_NOTE + r"))\s*:\s*(.*)$"
)

# NOTE: the chair's own label is matched bare, unlike "Mr Tan:", because in the newer system no quoted line opens with it.
_PLAIN_CHAIR_LABEL_RE = re.compile(
    r"^((?:Mr|Mdm|Madam) (?:Deputy )?Speaker)\s*:\s*(.*)$"
)

_QUESTION_REPORT_TYPES = frozenset(
    {
        ReportType.ORAL_ANSWER,
        ReportType.WRITTEN_ANSWER,
        ReportType.WRITTEN_ANSWER_NOT_AVAILABLE,
    }
)
_NOT_LETTER_OR_DIGIT_RE = re.compile(r"[^a-z0-9]")
_QUESTION_SECTION_LINE_RE = re.compile(r"(?:written|oral)answers?toquestions?")
_DAY_ORDINAL_SUFFIX_RE = re.compile(r"(?<=\d)(?:st|nd|rd|th)")
_INLINE_HONORIFIC = r"(?:Mr|Mrs|Ms|Miss|Mdm|Madam|Dr|Prof|Assoc\.? Prof|Asst\.? Prof|Inche|Encik|Tuan|Haji|Che|Er|BG|RAdm|LG|MG|COL|Tun|Sir)\.?"
_INLINE_NAME_WORD = (
    r"(?:[A-Z][\w.'’-]*|bin|binte|b\.|s/o|d/o|bte|@|van|de|di|al|a/l|a/p)"
)
# NOTE: unlike _PLAIN_ROLE_LABEL_RE, this reads a bare name ("Mr Tan:"), so _get_inline_name_label_match limits a bare name to the older system's question reports and to a turn already open; every hit of that corpus was read. An office that names its holder is read in every older-system report (ADR 0029).
_INLINE_NAME_LABEL_RE = re.compile(
    r"^(?P<label>"
    r"(?P<person>"
    + _INLINE_HONORIFIC
    + r"(?: "
    + _INLINE_NAME_WORD
    + r"){1,7})(?:\s*\([^()]{2,60}\))?"
    r"|The [A-Z][A-Za-z ,&'’()-]{2,90}?\s*\((?P<office_person>"
    + _INLINE_HONORIFIC
    + r" [^()]{2,50})\)?(?:\s*\([^()]{1,100}\)?)*"
    r")\s*:\s*(?P<text>.*)$"
)
_INLINE_LABEL_TITLE_WORD_RE = re.compile(
    r"\b(?:Mr|Mrs|Ms|Miss|Mdm|Madam|Dr|Prof|Assoc|Asst|Inche|Encik|Tuan|Haji|Che|Er|BG|RAdm|LG|MG|COL|Tun|Sir|bin|binte|bte|s/o|d/o|a/l|a/p|van|de|di|al)\b\.?",
    re.IGNORECASE,
)
_INLINE_LABEL_NAME_WORD_RE = re.compile(r"[A-Za-z][A-Za-z'’-]+")
_MAX_INLINE_LABEL_WORDS = 12
_INLINE_LABEL_QUESTION_TEXT_RE = re.compile(r"^\W*To ask\b", re.IGNORECASE)
_BOLD_OFFICE_NAME_RE = re.compile(
    r"^\(\s*(?P<name>" + _INLINE_HONORIFIC + r" [^()]{2,50}?)\s*\)?\s*:"
)

# NOTE: the list is explicit on purpose: other headings sit inside a member's speech.
_SECTION_BOUNDARY_HEADINGS = frozenset(
    {
        "ADJOURNMENT",
        "ADJOURNMENT OF DEBATE",
        "ADJOURNMENT TO A DATE TO BE FIXED",
        "ADJOURNMENT SINE DIE",
        "REARRANGEMENT OF ORDER OF BUSINESS",
        "COMMITTEE OF SUPPLY",
    }
)

_WHOLE_BOLD_LINE_RE = re.compile(r"^\*\*[^*].*\*\*$")
_PROC_TEXT_LINE_RE = re.compile(
    r"^([_*]*)"
    + re.escape(PROC_TEXT_OPEN_TAG)
    + r"(.*)"
    + re.escape(PROC_TEXT_CLOSE_TAG)
    + r"([_*]*)$"
)
_RESOLVED_LINE_RE = re.compile(r"^[\s*_]*Resolved(?:[,.]|[\s*_]*$)")
_ADJOURNMENT_LINE_RE = re.compile(r"^[\s*_]*Adjourned according(?:ly)?\b")
_CONSENT_LINE_RE = re.compile(r"^[\s*_]*" + _CONSENT_ANCHOR)
_BARE_RESOLVED_LINE_RE = re.compile(r"^[\s*_]*Resolved[,.]?[\s*_]*$")
_QUOTE_MARK_RE = re.compile(r"[\"“]")
_MOVER_BRACKET_RE = re.compile(r"\[[^\]]+\]")
_SENTENCE_END_RE = re.compile(r"\.[\s_*]*$")
_RECORD_END_RE = re.compile(r"[.\]][\"'”’]*[\s_*]*$")
_MAX_RECORD_CONTINUATIONS = 12
_MIN_SPEECH_SENTENCE_WORDS = 8
_SENTENCE_BREAK_RE = re.compile(r"[.?!]")


_MARKDOWN_TITLE_SCAN_LINES = 12
_LISTED_LABEL_ENDING_CHARACTERS = " :;.-"
_PREFIX_TITLE_LENGTH_FLOOR = 8
_MIN_AFFIX_TITLE_LENGTH = 10
_MAX_SPEAKER_NAME_LENGTH = 80
_OPENING_QUOTE_MARKS = "\"“'"

_SPEAKER_ROLE_WORD_RE = re.compile(
    r"\b(President|Speaker|Minister|Secretary|Deputy|Senior|Acting)\b", re.IGNORECASE
)
_OFFICE_WORD_RE = re.compile(r"\b(?:Chairman|Clerk|Leader)\b")
_DEFINITE_ARTICLE = "The"
_MARKDOWN_TITLE_RE = re.compile(r"Title:\|\s*([^|\n]+)", re.IGNORECASE)
_MARKDOWN_MARKS_RE = re.compile(r"[_*]")
_QUOTE_MARKS_RE = re.compile(r"[\"“”]")
_WHITESPACE_RE = re.compile(r"\s+")
_CHAIR_PREFIX_RE = re.compile(r"^\[.*?\]\s*")
_TRAILING_PARENTHETICAL_RE = re.compile(r"\s*\([^)]*\)\s*$")
_TRAILING_ACRONYM_RE = re.compile(r"\s*\([A-Z]+\)$")
_TABLE_RULE_RE = re.compile(r"^-{3}(\|-{2,})+\s*$")
_BOLD_ONLY_LINE_RE = re.compile(r"^\*\*([^*]+)\*\*\s*$")
_BOLD_OPENING_RE = re.compile(r"^\*\*(?!\*)")
_LEADING_BOLD_ARTIFACT_RE = re.compile(r"^(\*{4})+")
_TIME_MARKER_RE = re.compile(
    r"^\d{1,2}(?:\s*[.:]\s*\d{2})?\s*(?:[ap]\.?\s?m|noon|midnight)\.?(?:\s\.)?$",
    re.IGNORECASE,
)
_MARKDOWN_HEADING_RE = re.compile(r"^#{1,6}(\s|$)")
_QUOTED_TEXT_RE = re.compile(r"^[\"“][^\"“”]+[\"”]$")
_CLASS_HEADING_RE = re.compile(
    r'<p\b[^>]*\bclass="p hcHeading"[^>]*>(.*?)</p>', re.DOTALL
)
_HEAD_CONTINUATION_RE = re.compile(r"^Head [A-Z]{1,2}\b.{0,4}\(cont")
_TRAILING_AT_RE = re.compile(r"\bat$")
_BOLD_FRAGMENT_START_RE = re.compile(r"^[a-z0-9]")
_RUNNING_SENTENCE_END_RE = re.compile(r"[a-z0-9,]$")
REPORT_HEADER_FIELD_RE = re.compile(
    r"^\|?\s*(?:Parliament No|Session No|Volume No|Sitting No|Sitting Date|Section Name|Title|MPs? Speaking):\|"
)
_LINE_EDGE_MARKUP_RE = re.compile(r"^(?:#{1,6}|\|)\s*|\s*\|$")
_MARKUP_ONLY_CHARACTERS = "* _|-"
_EMPHASIS_MARK_CHARACTERS = "*_ "
_BOLD_RUN_RE = re.compile(r"((?:\*\*[^*]+?\*\*\s*)+)")
_LEADING_COLON_RE = re.compile(r"^:\s*")
_PERSONAL_TITLE_RE = re.compile(
    r"^(?:Mr|Mrs|Ms|Dr|Prof|Mdm|Miss|Madam|Assoc ?Prof|Encik|Inche|Haji|Tuan|Tun|Che|Er)\b"
)
_PARENTHESISED_GROUP_RE = re.compile(r"\([^)]*\)?")
_NAME_PARTICLES = frozenset(
    {
        "bin",
        "binte",
        "binti",
        "bte",
        "bt",
        "b",
        "s/o",
        "d/o",
        "a/l",
        "a/p",
        "van",
        "de",
        "der",
        "di",
    }
)
_REPORTING_VERBS = frozenset(
    {"asked", "says", "said", "echoes", "raised", "stood", "remained"}
)
_MIN_FRAGMENT_LOWERCASE_WORDS = 2
_COLLECTIVE_LABEL_RE = re.compile(
    r"\b(?:hon\.?|Members?|Speaker|Chairman|Chair|Clerk|Interpreter)\b", re.IGNORECASE
)
_CONTINUATION_NOTE_RE = re.compile(r"^_?\(cont", re.IGNORECASE)
_QUESTION_NUMBER_ONLY_RE = re.compile(r"^\d+\s*$")
_BRACKETED_BOLD_OPENINGS = ("**[", "**(")
_CHAIR_ANNOTATION_FULL_RE = re.compile(r"[\[(]?\s*.+?\s*in the [Cc]hair\s*[.\])]*")
_CHAIR_ANNOTATION_PREFIX_RE = re.compile(r"[\[(]\s*.+?\s*in the [Cc]hair\s*[.\])]")
_ALPHANUMERIC_RE = re.compile(r"[A-Za-z0-9]")
_LETTER_RE = re.compile(r"[A-Za-z]")
_PARENTHESIS_RE = re.compile(r"[()]")
_MISS_RE = re.compile(r"\bMiss\b")
_LIST_ENUMERATOR_RE = re.compile(r"\(\s*[A-Za-z]{1,4}\s*\)")
_QUESTION_NUMBER_PREFIX_RE = re.compile(r"^\d+\\?\.\s+")
_UNSPACED_HONORIFIC_RE = re.compile(r"^(Mr|Mrs|Ms|Dr|Prof|Mdm|The|BG|RAdm|Er)([A-Z])")
_DROP_CAP_RE = re.compile(r"[A-Za-z]{1,2}")
_PARENTHESISED_RE = re.compile(r"^\(.*\)$")
_HONOURABLE_MEMBERS_RE = re.compile(r"^(?:Some |The )?[Hh]on(?:ourable|\.)? Members?$")
_LOWERCASE_START_RE = re.compile(r"^[a-z]")
_CHAMBER_EVENT_VERB_RE = re.compile(
    r"^(?:indicated|rose|resumed|say|said|signified|left|entered|took|made|stood|went|remained|again|later|and)\b"
)
_QUESTION_LEAD_IN_RE = re.compile(
    r"^The following questions? stood in the name of\s+(?:\*\*[^*]+\*\*\s*)+[–—-]*$"
)
_PLAIN_QUESTION_LEAD_IN_RE = re.compile(
    r"^The following [Qq]uestions? stood in the name of\s+([A-Z][^*]*?)\s*:?[–—-]*$"
)
_SUPPLIED_ANSWER_ANCHOR = (
    r"supplied the following (?:additional )?(?:answers?|information)\b"
)
_SUPPLIED_OFFICE_LEAD_IN_RE = re.compile(
    r"^Pursuant to Standing Order (?:No\.? ?)?\d+ ?\(\d+\) ?,\s*"
    r"the (?P<office>[A-Z][^:]*?),? " + _SUPPLIED_ANSWER_ANCHOR,
    re.IGNORECASE,
)
_ABSENT_MEMBER_LEAD_IN_RE = re.compile(
    r"^The (?P<office>[A-Z][^,:]*?),? not being present to answer the questions?,"
    r" the following answers? (?:was|were) supplied\b"
    r"|^The Member for [^,]+? not being present to ask the questions?,"
    r" the following answers? (?:was|were) supplied\b",
    re.IGNORECASE,
)
_FURNISHED_LEAD_IN_RE = re.compile(
    r"^\*?\s*The following information was furnished by the (?P<office>[^:]+?)"
    r"\s*:?[-\s]*$",
    re.IGNORECASE,
)
_BARE_SUPPLIED_START_RE = re.compile(r"^" + _SUPPLIED_ANSWER_ANCHOR, re.IGNORECASE)
_BARE_SUPPLIED_END_RE = re.compile(
    r"\b" + _SUPPLIED_ANSWER_ANCHOR + r"[^.]{0,60}$", re.IGNORECASE
)
_ASKED_OFFICE_RE = re.compile(
    r"\b(?:To ask|asked) the (?P<office>(?:Deputy Prime Minister|Prime Minister"
    r"|Chief Secretary|Financial Secretary|Attorney-General|Minister"
    r"|Parliamentary Secretary|Assistant Minister)"
    r"(?: (?:for|of|to the) [A-Z][A-Za-z ,&'-]+?)?)"
    r"(?=\s+(?:whether|if|what|when|how|why|to|in|the|he|which|who)\b|\s*[,;:(]|$)"
)
_QUESTION_OPENING_RE = re.compile(r"^(?:To ask|asked) the\b")
_ADDENDUM_PREFACE_RE = re.compile(
    r"pursuant to his reply|with reference to (?:the|his) repl(?:y|ies)", re.IGNORECASE
)
_HEADER_OFFICE_RE = re.compile(r"\(([^)]*)\)\s*$")
_NON_LETTER_RE = re.compile(r"[^a-z]")
_NON_LETTER_OR_SPACE_RE = re.compile(r"[^a-z ]")
_LEADING_ACTING_RE = re.compile(r"^acting ")
_OFFICE_MISPRINT_TO_SPELLING = {"developement": "development"}  # report 37981 header
_TRAILING_DASH_RE = re.compile(r"\s*[–—-]+$")
_ITALIC_HEADING_RE = re.compile(r"^_[^_].*_$")
_MAX_ITALIC_TITLE_LENGTH = 150
_ITALIC_TITLE_RE = re.compile(rf"^_[^_\n]{{1,{_MAX_ITALIC_TITLE_LENGTH}}}(?<!!)_$")
_SENTENCE_FINAL_RE = re.compile(r"[.?!][\"'”’)\]_*]*$")
_BRACKET_SPAN_RE = re.compile(
    r"(?:(?<=\s)[_*]+|^[_*]+)?\[([^\[\]]{1,250})\](?:[_*]*\.)?(?:[_*]+(?=\s|$))?"
)
_BRACKET_INNER_EDGE_CHARACTERS = " _*."
_EVENT_FULL_STOP_RE = re.compile(r"\][_*]*(\.)[_*]*$")
_EMPTY_EMPHASIS_TAIL_RE = re.compile(r"(?<=\])(?:__|\*\*)$")
_AUDIENCE_EVENT_PATTERN = r"(?i:(?:more |loud )?(?:applause|laughter|interruptions?|interjections?|pauses?|silence|background noise)\b(?:[ .][^\[\]]{0,60})?$)"
_DOCUMENT_ACTION_PATTERN = (
    r"(?:[A-Z(]"
    r"|(?=[^\[\]]*(?:(?i:\b(?:hon\.? members?|members?|house|screen|slides?|handouts?|photos?|charts?|cop(?:y|ies))\b)|\b(?:Mr|Mdm|Mrs|Ms|Dr|Prof) [A-Z])))"
    r"[^\[\]]*\b(?:shown|showed|distributed|circulated|handed(?: in| out| over)?|displayed)\b"
)
_MEMBER_ACTION_PATTERN = (
    r"(?:Mr|Mrs|Ms|Mdm|Madam|Dr|Prof|Assoc\.? Prof|Encik|Inche|[Hh]on\.?|[Tt]he hon\.?|The|Some|An?|Members?)\b[^\[\]]{0,80}?"
    r"\b(?:interrupted|interjected|rose|enters? the Chamber|entered the Chamber|left the Chamber|resumed (?:his|her) seat|took (?:his|her) seat"
    r"|indicated|raised (?:his|her) hand|stood up|walked|holds? up|pointed|gestured|waved|nodded)\b"
)
_SEAT_ACTION_PATTERN = (
    r"(?:and )?(?:resumed (?:his|her) seat|remained seated|entered the Chamber)"
)
_HON_MEMBERS_ACTION_PATTERN = (
    r"[Hh]on\.? Members?\b[^\[\]]{0,250}?\b(?:say|proposed|raised their hands)\b"
)
_GESTURE_PATTERN = r"(?i:(?:and )?(?:indicat(?:ing|ion)|gestur(?:ing|ed)|pointing|pointed|showing|shows|exhibiting|holds? up|holding up|waving|displaying)\b)"
_CHAMBER_EVENT_INNER_RE = re.compile(
    "^(?:"
    + _ALTERNATION_SEPARATOR.join(
        (
            _AUDIENCE_EVENT_PATTERN,
            _DOCUMENT_ACTION_PATTERN,
            _MEMBER_ACTION_PATTERN,
            _SEAT_ACTION_PATTERN,
            _HON_MEMBERS_ACTION_PATTERN,
            _GESTURE_PATTERN,
        )
    )
    + ")"
)


def extract_mps_speaking(markdown: str) -> list[str]:
    match = _MP_SPEAK_RE.search(markdown)
    if match is None:
        return []
    return [
        part.strip()
        for part in match.group(1).split(MP_NAME_SEPARATOR)
        if part.strip().strip(_ASTERISK_AND_SPACE)
    ]


def _classify_speech_type(
    parsed_speeches: list[ParsedSpeech], speaker_count: int
) -> ParsedSpeechType:
    if parsed_speeches:
        return ParsedSpeechType.PARSED
    if speaker_count == 1:
        return ParsedSpeechType.SINGLE_SPEAKER
    if speaker_count > 1:
        return ParsedSpeechType.MULTI_SPEAKER
    return ParsedSpeechType.NO_SPEAKER


def _has_speaker_honorific(text: str) -> bool:
    return bool(_SPEAKER_HONORIFIC_RE.search(text)) or bool(
        _LEADING_TITLE_RE.match(text)
    )


def _is_section_header_speaker(name: str) -> bool:
    stripped = name.strip()
    if not stripped:
        return False
    if _has_speaker_honorific(stripped):
        return False
    if _SPEAKER_ROLE_WORD_RE.search(stripped):
        return False
    return stripped == stripped.upper()


def _extract_body_attribution(
    markdown: str, report_type: str, report_version: str
) -> Optional[str]:
    is_newer_system = report_version == ReportVersion.SPRS3

    if report_type == ReportType.ATBP:
        match = _ATBP_SPEAKER_RE.search(markdown)
        return match.group(1).strip() if match is not None else None

    if report_type == ReportType.PRESIDENT_ADDRESS:
        match = _ADDENDA_MINISTER_RE.search(markdown)
        if match is not None:
            return match.group(1).strip()
        if _ADDENDA_TITLE_RE.search(markdown):
            return None
        if not _MINISTRY_HEADING_RE.search(markdown):
            return _PRESIDENT_LABEL
        return None

    if is_newer_system and report_type == ReportType.MOTION:
        match = _NEWER_ADJOURNMENT_MOVER_RE.search(markdown)
        return (
            match.group(1).strip().rstrip(_NEWER_SYSTEM_NAME_TRAILING_CHARS)
            if match is not None
            else None
        )

    if is_newer_system and (
        report_type == ReportType.BILL or report_type == ReportType.BILL_INTRODUCTION
    ):
        match = _NEWER_BILL_PRESENTER_RE.search(markdown)
        if match is None:
            return None
        presenter = match.group(1) if match.group(1) is not None else match.group(2)
        return presenter.strip().rstrip(_NEWER_SYSTEM_NAME_TRAILING_CHARS)

    if report_type == ReportType.MOTION:
        match = _ADJOURNMENT_MOVER_RE.search(markdown)
        return match.group(1).strip() if match is not None else None

    if report_type == ReportType.BILL:
        match = _BILL_PRESENTER_RE.search(markdown)
        return match.group(1).strip() if match is not None else None

    return None


def _strip_markdown_marks(text: str) -> str:
    return _MARKDOWN_MARKS_RE.sub("", text)


def _extract_markdown_title(markdown_content: str) -> Optional[str]:
    for line in markdown_content.splitlines()[:_MARKDOWN_TITLE_SCAN_LINES]:
        match = _MARKDOWN_TITLE_RE.search(line)
        if match is not None:
            candidate = match.group(1).strip()
            if candidate:
                return candidate
    return None


def _is_line_matching_title(line: str, candidate: str) -> bool:
    line = _QUOTE_MARKS_RE.sub("", line.translate(ASCII_FOLDED_CHARACTERS))
    candidate = _QUOTE_MARKS_RE.sub("", candidate.translate(ASCII_FOLDED_CHARACTERS))
    if f"{candidate}**" in line:
        return True

    if line.startswith(_HEADING_MARKER):
        heading = _strip_markdown_marks(line.lstrip(_HEADING_MARKER).strip()).lower()
        if heading == _strip_markdown_marks(candidate).lower():
            return True

    stripped = _strip_markdown_marks(line).strip().lower()
    if stripped and stripped == _strip_markdown_marks(candidate).lower():
        return True

    normalized_line = _WHITESPACE_RE.sub("", stripped)
    normalized_candidate = _WHITESPACE_RE.sub(
        "", _strip_markdown_marks(candidate).lower()
    )
    if (
        normalized_line
        and normalized_candidate
        and (
            normalized_line == normalized_candidate
            or (
                normalized_line.startswith(normalized_candidate)
                and len(normalized_candidate) > _PREFIX_TITLE_LENGTH_FLOOR
            )
            or (
                normalized_candidate.endswith(normalized_line)
                and len(normalized_line) >= _MIN_AFFIX_TITLE_LENGTH
            )
            or (
                normalized_line.endswith(normalized_candidate)
                and len(normalized_candidate) >= _MIN_AFFIX_TITLE_LENGTH
            )
        )
    ):
        return True

    no_chair = _CHAIR_PREFIX_RE.sub("", stripped).strip()
    no_suffix = _TRAILING_PARENTHETICAL_RE.sub("", no_chair).strip()
    normalized_line_without_chair = _WHITESPACE_RE.sub("", no_suffix.lower())
    if (
        normalized_line_without_chair
        and normalized_line_without_chair == normalized_candidate
    ):
        return True

    return False


def _get_first_bold_line_start(markdown_content: str) -> Optional[int]:
    for line_index, line in enumerate(markdown_content.splitlines()):
        if line.startswith(BOLD_MARKER) and line.strip(_ASTERISK_AND_SPACE):
            # NOTE: a bold label followed by text is the first speech, so parsing starts on the line before it.
            return (
                line_index
                if _WHOLE_BOLD_LINE_RE.match(line.strip())
                else line_index - 1
            )
    return None


def get_start_of_speech_line(
    markdown_content: str,
    title: str,
    subtitle: Optional[str],
    original_title: str,
    report_type: str,
    report_version: str,
) -> Optional[int]:
    if report_version == ReportVersion.SPRS3:
        return _NEWER_SYSTEM_START_LINE

    title = fix_mojibake(title)
    subtitle = fix_mojibake(subtitle) if subtitle else subtitle
    original_title = fix_mojibake(original_title)
    original_title_clean = original_title.replace(_LINE_SEPARATOR, _SPACE).strip()

    markdown_title = fix_mojibake(_extract_markdown_title(markdown_content) or "")

    candidates = [
        candidate
        for candidate in [
            title,
            original_title_clean,
            f"{title} {subtitle}" if subtitle else None,
            markdown_title or None,
            _TRAILING_ACRONYM_RE.sub("", title)
            if _TRAILING_ACRONYM_RE.search(title)
            else None,
        ]
        if candidate
    ]

    for line_index, line in enumerate(markdown_content.splitlines()):
        for candidate in candidates:
            if _is_line_matching_title(line, candidate):
                return line_index

    return _get_first_bold_line_start(markdown_content)


def is_artifact_line(line: str) -> bool:
    if not line:
        return True
    if not line.strip(_ARTIFACT_MARK_CHARACTERS):
        return True
    if _TABLE_RULE_RE.match(line):
        return True
    if line.startswith(_IMAGE_MARKER):
        return True
    if line == BYTE_ORDER_MARK:
        return True
    return False


def _merge_wrapped_bold_lines(lines: list[str]) -> list[str]:
    merged: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        label = _BOLD_ONLY_LINE_RE.match(line.strip())
        if (
            label is not None
            and not label.group(1).rstrip().endswith(LABEL_COLON)
            and label.group(1).count(OPENING_PARENTHESIS)
            > label.group(1).count(CLOSING_PARENTHESIS)
        ):
            following = index + 1
            while following < len(lines) and not lines[following].strip():
                following += 1
            if following < len(lines) and _BOLD_OPENING_RE.match(
                lines[following].lstrip()
            ):
                merged.append(
                    line.rstrip()[: -len(BOLD_MARKER)]
                    + _SPACE
                    + lines[following].lstrip()[len(BOLD_MARKER) :]
                )
                index = following + 1
                continue
        merged.append(line)
        index += 1
    return merged


def _join_bold_sentence_fragments(lines: list[str]) -> list[str]:
    joined: list[str] = []
    open_sentence_index: Optional[int] = None
    for line in lines:
        stripped = line.strip()
        if not stripped:
            joined.append(line)
            continue
        if open_sentence_index is not None and not stripped.startswith(
            (BOLD_MARKER, _HEADING_MARKER)
        ):
            joined[open_sentence_index] += _SPACE + stripped
            open_sentence_index = None
            continue
        open_sentence_index = None
        bold_fragment = _BOLD_ONLY_LINE_RE.match(stripped)
        previous_index = next(
            (index for index in reversed(range(len(joined))) if joined[index].strip()),
            None,
        )
        # NOTE: the record sometimes sets a stretch of a sentence in bold on its own line; it runs on from the line before, so it is no label or heading and joins the sentence.
        if (
            bold_fragment is not None
            and previous_index is not None
            and _BOLD_FRAGMENT_START_RE.match(bold_fragment.group(1))
            and _RUNNING_SENTENCE_END_RE.search(joined[previous_index].rstrip())
            and not joined[previous_index]
            .lstrip()
            .startswith((BOLD_MARKER, _HEADING_MARKER))
        ):
            fragment_text = bold_fragment.group(1).strip()
            joined[previous_index] = (
                joined[previous_index].rstrip() + _SPACE + fragment_text
            )
            if not _SENTENCE_FINAL_RE.search(fragment_text):
                open_sentence_index = previous_index
            continue
        joined.append(line)
    return joined


def _split_division_records(lines: list[str]) -> list[str]:
    return [part for line in lines for part in _DIVISION_RECORD_SPLIT_RE.split(line)]


def _classify_bracketed_note_kind(note: str) -> Optional[SpeechKind]:
    if not _WHOLE_BRACKETED_LINE_RE.match(note):
        return None
    if _VERNACULAR_NOTE_RE.match(note) or _STANDING_ORDER_NOTE_RE.match(note):
        return SpeechKind.EDITORIAL_NOTE
    if _CHAIR_NOTE_RE.match(note):
        return SpeechKind.PROCEDURAL
    if _REACTION_NOTE_RE.match(note):
        return SpeechKind.CHAMBER_EVENT
    return None


def _classify_note_kind(line: str) -> Optional[SpeechKind]:
    language_note = _LANGUAGE_NOTE_RE.match(line)
    bracketed_note_kind = _classify_bracketed_note_kind(
        line[language_note.end() :] if language_note is not None else line
    )
    if bracketed_note_kind is not None:
        return bracketed_note_kind
    if _SUPPLY_HEADER_NOTE_RE.match(line):
        return SpeechKind.HEADING
    if APPENDIX_LINK_CAPTION_RE.match(line):
        return SpeechKind.EDITORIAL_NOTE
    if _HOUSE_ROSE_NOTE_RE.match(line):
        return SpeechKind.PROCEDURAL
    if _CHAMBER_NOTE_RE.match(line) or _COPIES_NOTE_RE.match(line):
        return SpeechKind.CHAMBER_EVENT
    return None


def _classify_non_speech_kind(line: str) -> Optional[SpeechKind]:
    if _AMENDMENT_TEXT_RE.match(line):
        return SpeechKind.DOCUMENT_TEXT
    if _STOOD_IN_NAMES_NOTE_RE.match(line) or _WRITTEN_STATEMENT_NOTE_RE.match(line):
        return SpeechKind.EDITORIAL_NOTE
    note_kind = _classify_note_kind(line)
    if note_kind is not None:
        return note_kind
    if _PLAIN_CHAMBER_EVENT_RE.match(line):
        return SpeechKind.CHAMBER_EVENT
    if (
        _OATH_LINE_RE.match(line)
        or _PROCEDURAL_RECORD_LINE_RE.match(line)
        or _HANDED_IN_RECORD_LINE_RE.match(line)
    ):
        return SpeechKind.PROCEDURAL
    if not _PROCEDURAL_LINE_RE.match(line):
        return None
    if _AMENDMENT_FOLLOWS_NOTE_RE.match(line):
        return SpeechKind.EDITORIAL_NOTE
    if _COPIES_LINE_RE.match(line):
        return SpeechKind.CHAMBER_EVENT
    return SpeechKind.PROCEDURAL


def _is_split_italic_title(line: str) -> bool:
    return (
        _ITALIC_TITLE_RE.match(line + EMPHASIS_MARK) is not None
        and _classify_non_speech_kind(line) is None
    )


# NOTE: the older system closes some titles after a line break ("<I>Title<BR></I>"), which leaves the closing "_" alone on the next line.
def _close_split_italic_titles(lines: list[str]) -> list[str]:
    closed: list[str] = []
    for line in lines:
        if (
            line.strip() == EMPHASIS_MARK
            and closed
            and _is_split_italic_title(closed[-1].strip())
        ):
            closed[-1] = closed[-1].strip() + EMPHASIS_MARK
            continue
        closed.append(line)
    return closed


def _classify_no_speaker_kind(line: str) -> SpeechKind:
    non_speech_kind = _classify_non_speech_kind(line)
    if non_speech_kind is not None:
        return non_speech_kind
    if _SUPPLY_AMENDMENT_TEXT_RE.match(line) or _ORDER_PAPER_TEXT_RE.match(line):
        return SpeechKind.DOCUMENT_TEXT
    if _UNANCHORED_PROCEDURAL_LINE_RE.match(line):
        return SpeechKind.PROCEDURAL
    if _SUPPLY_HEAD_RE.match(line) or _CLAUSE_CAPTION_RE.match(line):
        return SpeechKind.HEADING
    return SpeechKind.UNCLASSIFIED


def _is_subject_heading(heading_text: str) -> bool:
    if EMPHASIS_MARK not in heading_text or BOLD_MARKER in heading_text:
        return False
    if len(heading_text) > _MAX_ITALIC_TITLE_LENGTH:
        return False
    unmarked_text = _strip_markdown_marks(heading_text).strip()
    return not (
        unmarked_text.startswith(_OPENING_SQUARE_BRACKET)
        or _QUOTED_TEXT_RE.match(heading_text)
        or _HEAD_CONTINUATION_RE.match(unmarked_text)
        or _TIME_MARKER_RE.match(unmarked_text)
    )


def _build_current_speaker_speech(
    current_speaker: Optional[str], transcript: str
) -> ParsedSpeech:
    if _ITALIC_TITLE_RE.match(transcript):
        return ParsedSpeech(
            speaker=None, transcript=transcript, kind=SpeechKind.HEADING
        )
    if current_speaker is None:
        return ParsedSpeech(
            speaker=None,
            transcript=transcript,
            kind=_classify_no_speaker_kind(transcript),
        )
    return ParsedSpeech(
        speaker=current_speaker, transcript=transcript, kind=SpeechKind.SPEECH
    )


def _build_line_speech(line: str, current_speaker: Optional[str]) -> ParsedSpeech:
    non_speech_kind = _classify_non_speech_kind(line)
    if non_speech_kind is not None:
        return ParsedSpeech(speaker=None, transcript=line, kind=non_speech_kind)
    return _build_current_speaker_speech(current_speaker, line)


def _build_footnote_speech(line: str) -> ParsedSpeech:
    is_document_text = bool(_AMENDMENT_TEXT_RE.match(line)) or bool(
        _SUPPLY_AMENDMENT_TEXT_RE.match(line)
    )
    kind = SpeechKind.DOCUMENT_TEXT if is_document_text else SpeechKind.EDITORIAL_NOTE
    return ParsedSpeech(speaker=None, transcript=line, kind=kind)


def _is_turn_ending_line(line: str) -> bool:
    if _WHOLE_BRACKETED_LINE_RE.match(line) and _STANDING_ORDER_NOTE_RE.match(line):
        return True
    if _OATH_LINE_RE.match(line):
        return True
    if not _PROCEDURAL_LINE_RE.match(line):
        return False
    if _UNMARKED_AMENDMENT_FOLLOWS_RE.match(line):
        return False
    return not _TURN_KEEPING_PROCEDURAL_LINE_RE.match(line)


def _get_proc_text(line: str) -> Optional[str]:
    match = _PROC_TEXT_LINE_RE.match(line)
    if match is None:
        return None
    return match.group(1) + match.group(2).strip() + match.group(3)


def _is_first_reading_formula(line: str) -> bool:
    if not _FIRST_READING_RE.search(line):
        return False
    return not line.startswith(BOLD_MARKER) or bool(_WHOLE_BOLD_LINE_RE.match(line))


def _is_first_reading_lead_line(stripped: str, unmarked: str) -> bool:
    return (
        bool(_TIME_MARKER_RE.match(unmarked.strip(_EMPHASIS_MARK_CHARACTERS)))
        or bool(_MARKDOWN_HEADING_RE.match(stripped))
        or bool(_WHOLE_BOLD_LINE_RE.match(stripped))
        or not _SENTENCE_END_RE.search(unmarked)
        or not unmarked[:1].isupper()
    )


def _build_speaker_lines_speeches(
    speaker: str, speaker_lines: list[str]
) -> list[ParsedSpeech]:
    transcript = _SPACE.join(speaker_lines)
    if _TIME_MARKER_RE.match(transcript):
        return []
    return [
        ParsedSpeech(speaker=speaker, transcript=transcript, kind=SpeechKind.SPEECH)
    ]


# NOTE: a quoted motion may hold whole sentences, so only the mover's bracket ends it.
def _is_record_end(record: str, line: str) -> bool:
    if _QUOTE_MARK_RE.search(record):
        return bool(_MOVER_BRACKET_RE.search(line))
    return bool(_RECORD_END_RE.search(line))


def _is_note_line(line: str) -> bool:
    return (
        bool(_FOOTNOTE_LINE_RE.match(line))
        or bool(_CLOSED_FOOTNOTE_START_RE.match(line))
        or bool(_COLUMN_REFERENCE_NOTE_RE.match(line))
    )


def _is_closed_footnote_block(
    lines: list[str], block: list[int], is_closed: bool
) -> bool:
    if not is_closed or len(block) > _MAX_CLOSED_FOOTNOTE_LINES:
        return False
    if any(_BOLD_OPENING_RE.match(lines[index].strip()) for index in block):
        return False
    first_line = lines[block[0]].strip()
    # NOTE: a column reference is a whole note, so what follows it may be unlabelled speech; its block is read line by line instead.
    return _is_note_line(first_line) and not _COLUMN_REFERENCE_NOTE_RE.match(first_line)


def _get_speech_start_position(lines: list[str], block: list[int]) -> int:
    # NOTE: a page-bottom footnote is followed by the next page's speech before the next rule, so a long paragraph right after a finished note is speech.
    for position, index in enumerate(block):
        line = lines[index].strip()
        if _is_note_line(line):
            continue
        previous_line = lines[block[position - 1]].strip() if position > 0 else ""
        is_after_finished_note = bool(
            _COLUMN_REFERENCE_NOTE_RE.match(previous_line)
        ) or (
            bool(_SENTENCE_END_RE.search(previous_line))
            and not _FOOTNOTE_REFERENCE_RE.search(previous_line)
        )
        # NOTE: a footnote holds no subheading, so an italic heading after a finished note opens the next page's speech.
        is_speech = is_after_finished_note and (
            (
                len(line) >= _MIN_SPEECH_LINE_LENGTH
                and bool(_SPEECH_START_RE.match(line))
            )
            or bool(_ITALIC_TITLE_RE.match(line))
        )
        return position if is_speech else len(block)
    return len(block)


def _get_footnote_line_indexes(lines: list[str]) -> set[int]:
    rule_indexes = [
        index
        for index, line in enumerate(lines)
        if line.strip() == HORIZONTAL_RULE or _UNDERSCORE_RULE_RE.match(line.strip())
    ]
    footnote_line_indexes: set[int] = set()
    for position, rule_index in enumerate(rule_indexes):
        is_closed = position + 1 < len(rule_indexes)
        block_end = rule_indexes[position + 1] if is_closed else len(lines)
        block = [
            index for index in range(rule_index + 1, block_end) if lines[index].strip()
        ]
        if not block:
            continue
        if _is_closed_footnote_block(lines, block, is_closed):
            footnote_line_indexes.update(
                block[: _get_speech_start_position(lines, block)]
            )
            continue
        for index in block:
            if not _is_note_line(lines[index].strip()):
                break
            footnote_line_indexes.add(index)
    return footnote_line_indexes


def _build_single_speaker_speeches(
    markdown: str, start_of_speech_line: int, speaker: str
) -> list[ParsedSpeech]:
    speeches: list[ParsedSpeech] = []
    speaker_lines: list[str] = []
    is_body_started = False
    is_adjourned = False
    record_continuations = 0
    trailing_lead_line_count = 0
    lines = markdown.splitlines()[start_of_speech_line + 1 :]
    footnote_line_indexes = _get_footnote_line_indexes(lines)
    for line_index, line in enumerate(lines):
        stripped = line.strip()
        if REPORT_HEADER_FIELD_RE.match(stripped):
            continue
        edge_unmarked = _LINE_EDGE_MARKUP_RE.sub("", stripped)
        if not edge_unmarked.strip(_MARKUP_ONLY_CHARACTERS):
            continue
        proc_text = _get_proc_text(edge_unmarked)
        unmarked = edge_unmarked if proc_text is None else proc_text
        is_first_reading = proc_text is None and bool(
            _FIRST_READING_RE.search(unmarked)
        )
        is_heading_line = bool(_MARKDOWN_HEADING_RE.match(stripped)) or bool(
            _WHOLE_BOLD_LINE_RE.match(stripped)
        )
        if (
            record_continuations > 0
            and not is_heading_line
            and _classify_non_speech_kind(unmarked) is None
        ):
            speeches[-1].transcript += _SPACE + unmarked
            record_continuations = (
                0
                if _is_record_end(speeches[-1].transcript, unmarked)
                else record_continuations - 1
            )
            continue
        record_continuations = 0
        is_resolved_line = bool(_RESOLVED_LINE_RE.match(unmarked))
        if not is_body_started and not is_resolved_line and is_heading_line:
            continue
        non_speech_kind = _classify_non_speech_kind(unmarked)
        if is_resolved_line or non_speech_kind is None:
            is_body_started = True
            is_speaker_line = (
                proc_text is None and not is_first_reading and not is_resolved_line
            )
            if is_speaker_line and (
                line_index in footnote_line_indexes or is_adjourned
            ):
                if speaker_lines:
                    speeches.extend(
                        _build_speaker_lines_speeches(speaker, speaker_lines)
                    )
                    speaker_lines = []
                speeches.append(
                    _build_footnote_speech(unmarked)
                    if line_index in footnote_line_indexes
                    else _build_current_speaker_speech(None, unmarked)
                )
                continue
            if is_speaker_line:
                speaker_lines.append(unmarked)
                trailing_lead_line_count = (
                    trailing_lead_line_count + 1
                    if _is_first_reading_lead_line(stripped, unmarked)
                    else 0
                )
                continue
        # NOTE: only the bill's title quote, and the time stamp and heading just before it, belong to the first reading, so they join its row; earlier lines are speech.
        if is_first_reading:
            lead_start = len(speaker_lines) - trailing_lead_line_count
            unmarked = _SPACE.join(speaker_lines[lead_start:] + [unmarked])
            speaker_lines = speaker_lines[:lead_start]
        trailing_lead_line_count = 0
        if speaker_lines:
            speeches.extend(_build_speaker_lines_speeches(speaker, speaker_lines))
            speaker_lines = []
        speeches.append(
            ParsedSpeech(
                speaker=None,
                transcript=unmarked,
                kind=SpeechKind.PROCEDURAL
                if proc_text is not None or is_first_reading or is_resolved_line
                else non_speech_kind,
            )
        )
        is_adjournment_line = bool(_ADJOURNMENT_LINE_RE.match(unmarked))
        is_adjourned = is_adjourned or is_adjournment_line
        is_record_line = (
            is_adjournment_line
            or bool(_CONSENT_LINE_RE.match(unmarked))
            or is_resolved_line
        )
        if is_record_line and (
            _BARE_RESOLVED_LINE_RE.match(unmarked)
            or not _RECORD_END_RE.search(unmarked)
        ):
            record_continuations = _MAX_RECORD_CONTINUATIONS
    if speaker_lines:
        speeches.extend(_build_speaker_lines_speeches(speaker, speaker_lines))
    return speeches


def _is_speaker_name(name: str) -> bool:
    honorifics = _SPEAKER_HONORIFIC_RE.findall(name)
    if _LEADING_TITLE_RE.match(name):
        return True
    if not honorifics:
        return False
    if any(honorific != _DEFINITE_ARTICLE for honorific in honorifics):
        return True
    if OPENING_PARENTHESIS in name:
        return True
    return bool(_SPEAKER_ROLE_WORD_RE.search(name)) or bool(
        _OFFICE_WORD_RE.search(name)
    )


def _is_name_fragment(label: str) -> bool:
    if not _PERSONAL_TITLE_RE.match(label):
        return False
    words = _PARENTHESISED_GROUP_RE.sub("", label).split()[1:]
    lowercase_words = [
        word for word in words if word[:1].islower() and word not in _NAME_PARTICLES
    ]
    return len(lowercase_words) >= _MIN_FRAGMENT_LOWERCASE_WORDS or any(
        word in _REPORTING_VERBS or word.endswith(_POSSESSIVE_SUFFIX) for word in words
    )


def _is_person_label_before_pipe(parsed_line: str, bold_match: re.Match) -> bool:
    label = bold_match.group(0).replace(BOLD_MARKER, "").strip()
    after_label = parsed_line[bold_match.end() :].lstrip()
    if _TABLE_PIPE in parsed_line[: bold_match.end()] or after_label.startswith(
        _TABLE_PIPE
    ):
        return False
    if not label.endswith(LABEL_COLON) and not after_label.startswith(LABEL_COLON):
        return False
    return _is_speaker_name(label.removesuffix(LABEL_COLON).strip())


def _is_bold_mid_sentence(line: str) -> bool:
    bold_match = _BOLD_RUN_RE.search(line)
    if bold_match is None:
        return False
    bold_text = bold_match.group(0).replace(ASTERISK, "").strip()
    if (
        _has_speaker_honorific(bold_text)
        or _MISS_RE.search(bold_text)
        or _DROP_CAP_RE.fullmatch(bold_text)
    ):
        return False
    # NOTE: a lead-in the record prints before a bold name that rose ("_Several hon. Members having ..., the_ **Chief Minister** rose -") is part of the chamber event, not speech.
    text_after_bold = line[bold_match.end() :]
    if _LABELLED_CHAMBER_EVENT_RE.match(
        text_after_bold
    ) or _LABELLED_TURN_ENDING_DIRECTION_RE.match(text_after_bold):
        return False
    text_before_bold = _LIST_ENUMERATOR_RE.sub(
        "", _LANGUAGE_NOTE_RE.sub("", line[: bold_match.start()])
    )
    return bool(_LETTER_RE.search(text_before_bold))


def _is_bold_without_letters(line: str) -> bool:
    bold_match = _BOLD_RUN_RE.search(line)
    if bold_match is None:
        return False
    bold_text = bold_match.group(0)
    return (
        not _LETTER_RE.search(bold_text)
        and not _PARENTHESIS_RE.search(bold_text)
        and bool(_LETTER_RE.search(line))
    )


def _is_honourable_members_phrase(line: str) -> bool:
    bold_match = _BOLD_RUN_RE.search(line)
    if bold_match is None:
        return False
    if line[: bold_match.start()].strip():
        return False
    if not _HONOURABLE_MEMBERS_RE.match(
        bold_match.group(0).replace(ASTERISK, "").strip()
    ):
        return False
    text_after_bold = line[bold_match.end() :]
    return bool(
        _LOWERCASE_START_RE.match(text_after_bold)
    ) and not _CHAMBER_EVENT_VERB_RE.match(text_after_bold)


def _is_preamble_title_line(line: str) -> bool:
    return (
        bool(REPORT_HEADER_FIELD_RE.match(line))
        or line.startswith(BOLD_MARKER)
        or bool(_PARENTHESISED_RE.match(line.strip(_EMPHASIS_MARK_CHARACTERS)))
        or bool(_ITALIC_HEADING_RE.match(line))
    )


def _get_plain_label_match(line: str, report_version: str) -> Optional[re.Match]:
    role_label_match = _PLAIN_ROLE_LABEL_RE.match(line)
    if role_label_match is not None:
        return role_label_match
    if report_version == ReportVersion.SPRS3:
        chair_label_match = _PLAIN_CHAIR_LABEL_RE.match(line)
        if chair_label_match is not None:
            return chair_label_match
    return _PLAIN_LANGUAGE_NOTE_LABEL_RE.match(line)


def _get_label_name_words(label: str) -> frozenset[str]:
    return frozenset(
        word.lower()
        for word in _INLINE_LABEL_NAME_WORD_RE.findall(
            _INLINE_LABEL_TITLE_WORD_RE.sub(_SPACE, label)
        )
    )


def _get_inline_name_label_match(
    line: str, report_type: str, report_version: str, current_speaker: Optional[str]
) -> Optional[re.Match]:
    if report_version != ReportVersion.SPRS2:
        return None
    label_match = _INLINE_NAME_LABEL_RE.match(line)
    if label_match is None:
        return None
    # NOTE: an office that names its holder ("The Chief Minister (Tun Lim Yew Hock):") is read in every report and may open one. A bare name is read only in a question report while a turn is open: elsewhere it is often a line quoted inside a speech.
    if label_match.group("office_person") is None and (
        report_type not in _QUESTION_REPORT_TYPES or current_speaker is None
    ):
        return None
    # NOTE: a question printed under a member's name ("Mr X: To ask the Minister ...") is question text, not that member speaking.
    if _INLINE_LABEL_QUESTION_TEXT_RE.match(label_match.group("text")):
        return None
    outside_brackets = _PARENTHESISED_GROUP_RE.sub("", label_match.group("label"))
    # NOTE: an office run past 12 words outside the brackets is a sentence that opens with "The", not a label.
    if len(outside_brackets.split()) > _MAX_INLINE_LABEL_WORDS:
        return None
    label_name_words = _get_label_name_words(
        label_match.group("person") or label_match.group("office_person")
    )
    if not label_name_words or label_name_words <= _get_label_name_words(
        current_speaker or ""
    ):
        return None
    return label_match


def _get_bold_office_name(raw_speaker: str, transcript: str) -> Optional[str]:
    if not raw_speaker.startswith(_DEFINITE_ARTICLE + _SPACE) or (
        OPENING_PARENTHESIS in raw_speaker
    ):
        return None
    name_match = _BOLD_OFFICE_NAME_RE.match(transcript.replace(BOLD_MARKER, "").strip())
    return None if name_match is None else name_match.group("name")


def _get_language_note(note_match: Optional[re.Match]) -> Optional[str]:
    if note_match is None:
        return None
    note = note_match.group(0)
    return note[
        note.index(OPENING_PARENTHESIS) + 1 : note.rindex(CLOSING_PARENTHESIS)
    ].strip(_EMPHASIS_MARK_CHARACTERS)


def _strip_leading_language_note(transcript: str) -> str:
    match = _LANGUAGE_NOTE_RE.match(transcript)
    if match is None:
        return transcript
    transcript_after_note = transcript[match.end() :]
    # NOTE: the close mark goes only when the note left an italic open, because in "(In Malay):_Salam_" the mark opens the speech's own italic.
    if match.group(0).count(EMPHASIS_MARK) % 2 != 0:
        return _LEADING_ITALIC_CLOSE_RE.sub("", transcript_after_note)
    return transcript_after_note


def _drop_empty_speeches(speeches: list[ParsedSpeech]) -> list[ParsedSpeech]:
    kept_speeches: list[ParsedSpeech] = []
    dropped_speech: Optional[ParsedSpeech] = None
    for speech in speeches:
        if speech.transcript.strip() == "":
            if speech.language_note is not None:
                dropped_speech = speech
            continue
        # NOTE: a note printed on a line with no text of its own introduces the speaker's next paragraph, so it moves to that row.
        if (
            dropped_speech is not None
            and speech.language_note is None
            and speech.speaker == dropped_speech.speaker
        ):
            speech.language_note = dropped_speech.language_note
        dropped_speech = None
        kept_speeches.append(speech)
    return kept_speeches


def _get_listed_turn(
    parsed_line: str, listed_turns: list[ListedTurn]
) -> Optional[ListedTurn]:
    unmarked_line = parsed_line.replace(BOLD_MARKER, "").strip()
    return next(
        (
            listed_turn
            for listed_turn in listed_turns
            if unmarked_line.startswith(listed_turn.first_words)
        ),
        None,
    )


def _is_listed_turn_printed_in_bold(lines: list[str], listed_turn: ListedTurn) -> bool:
    words_after_label = listed_turn.first_words.removeprefix(
        listed_turn.printed_label
    ).lstrip(_LISTED_LABEL_ENDING_CHARACTERS)
    for line in lines:
        parsed_line = _LEADING_BOLD_ARTIFACT_RE.sub("", line.strip())
        bold_match = _BOLD_RUN_RE.match(parsed_line)
        if bold_match is None:
            continue
        text_after_label = _LEADING_COLON_RE.sub(
            "", parsed_line[bold_match.end() :]
        ).replace(BOLD_MARKER, "")
        if text_after_label.startswith(words_after_label):
            return True
    return False


def _validate_listed_turns(
    lines: list[str],
    listed_turns: list[ListedTurn],
    matched_listed_turns: list[ListedTurn],
) -> None:
    for listed_turn in listed_turns:
        match_count = matched_listed_turns.count(listed_turn)
        if match_count > 1:
            raise HansardListedTurnError(
                f"Report {listed_turn.report_id}: {match_count} lines start with {listed_turn.first_words!r}"
            )
        if match_count == 0 and not _is_listed_turn_printed_in_bold(lines, listed_turn):
            raise HansardListedTurnError(
                f"Report {listed_turn.report_id}: no line starts with {listed_turn.first_words!r}"
            )


def _parse_speeches(
    markdown: str,
    start_of_speech_line: int,
    report_type: str,
    report_version: str,
    listed_turns: list[ListedTurn],
) -> list[ParsedSpeech]:
    matched_listed_turns: list[ListedTurn] = []
    current_speaker = None
    is_in_preamble = True
    preamble_speeches: list[ParsedSpeech] = []
    speeches: list[ParsedSpeech] = []
    lines = _split_division_records(
        _close_split_italic_titles(
            _join_bold_sentence_fragments(
                _merge_wrapped_bold_lines(
                    markdown.splitlines()[start_of_speech_line + 1 :]
                )
            )
        )
    )
    footnote_line_indexes = _get_footnote_line_indexes(lines)
    for line_index, line in enumerate(lines):
        parsed_line = line.strip()
        parsed_line = _LEADING_BOLD_ARTIFACT_RE.sub("", parsed_line)
        if is_artifact_line(parsed_line):
            continue
        proc_text = _get_proc_text(parsed_line)
        # NOTE: the older system does not tag a first reading, so its formula stands in for the tag.
        is_first_reading_formula = proc_text is None and _is_first_reading_formula(
            parsed_line
        )
        if is_first_reading_formula:
            proc_text = parsed_line
        if proc_text is not None:
            if (
                not is_in_preamble
                or is_first_reading_formula
                or not _is_preamble_title_line(proc_text)
            ):
                (preamble_speeches if is_in_preamble else speeches).append(
                    ParsedSpeech(
                        speaker=None, transcript=proc_text, kind=SpeechKind.PROCEDURAL
                    )
                )
            if not is_in_preamble and _is_turn_ending_line(proc_text):
                current_speaker = None
            continue
        if _TIME_MARKER_RE.match(parsed_line.strip(_EMPHASIS_MARK_CHARACTERS)):
            kept_speeches = preamble_speeches if is_in_preamble else speeches
            # NOTE: a time the record prints on its own line after "at" ends the sentence before it, so it joins that row and is no time stamp.
            if kept_speeches and _TRAILING_AT_RE.search(kept_speeches[-1].transcript):
                kept_speeches[-1] = replace(
                    kept_speeches[-1],
                    transcript=f"{kept_speeches[-1].transcript} {parsed_line}",
                )
            continue
        if (
            BOLD_MARKER not in parsed_line
            or _is_bold_mid_sentence(parsed_line)
            or _is_bold_without_letters(parsed_line)
            or (
                current_speaker is not None
                and _is_honourable_members_phrase(parsed_line)
            )
        ):
            if _MARKDOWN_HEADING_RE.match(parsed_line):
                heading_text = _MARKDOWN_HEADING_RE.sub("", parsed_line).strip()
                # NOTE: the newer system prints a subject heading of a Budget debate as an italic heading line, and the member carries on after it.
                if (
                    report_type == ReportType.BUDGET
                    and report_version == ReportVersion.SPRS3
                    and _is_subject_heading(heading_text)
                ):
                    (preamble_speeches if is_in_preamble else speeches).append(
                        ParsedSpeech(
                            speaker=None,
                            transcript=heading_text,
                            kind=SpeechKind.HEADING,
                        )
                    )
                    continue
                # NOTE: a headline a member reads out is printed as a heading in quote marks, and it is the member's words.
                if current_speaker is None or not _QUOTED_TEXT_RE.match(heading_text):
                    continue
                parsed_line = heading_text
            listed_turn = _get_listed_turn(parsed_line, listed_turns)
            if listed_turn is not None:
                # NOTE: a turn the hand-kept list names opens with its printed label as given, and the row keeps the line as printed (ADR 0013, ADR 0030).
                matched_listed_turns.append(listed_turn)
                current_speaker = listed_turn.printed_label
                is_in_preamble = False
                speeches.append(
                    _build_current_speaker_speech(current_speaker, parsed_line)
                )
                continue
            plain_lead_in_match = _PLAIN_QUESTION_LEAD_IN_RE.match(parsed_line)
            if plain_lead_in_match is not None:
                (preamble_speeches if is_in_preamble else speeches).append(
                    ParsedSpeech(
                        speaker=None, transcript=parsed_line, kind=SpeechKind.PROCEDURAL
                    )
                )
                current_speaker = plain_lead_in_match.group(1)
                is_in_preamble = False
                continue
            label_match = _get_plain_label_match(parsed_line, report_version)
            if label_match is not None:
                current_speaker = _LANGUAGE_NOTE_RE.sub(
                    "", label_match.group(1)
                ).strip()
                is_in_preamble = False
                if label_match.group(2):
                    speeches.append(
                        replace(
                            _build_current_speaker_speech(
                                current_speaker, label_match.group(2)
                            ),
                            language_note=_get_language_note(
                                _LANGUAGE_NOTE_RE.search(label_match.group(1))
                            ),
                        )
                    )
                continue
            inline_name_label_match = _get_inline_name_label_match(
                parsed_line, report_type, report_version, current_speaker
            )
            if inline_name_label_match is not None:
                # NOTE: the record prints the label in plain type as part of the line, so the row keeps it (ADR 0013, ADR 0027).
                current_speaker = inline_name_label_match.group("label")
                is_in_preamble = False
                speeches.append(
                    _build_current_speaker_speech(current_speaker, parsed_line)
                )
                continue
            if is_in_preamble:
                # NOTE: titles open the report, so once a preamble row is kept an italic line is a heading of the text, as it is after the first label.
                if not _is_preamble_title_line(parsed_line) or (
                    preamble_speeches and _ITALIC_HEADING_RE.match(parsed_line)
                ):
                    preamble_speeches.append(_build_line_speech(parsed_line, None))
                continue
            if line_index in footnote_line_indexes:
                speeches.append(_build_footnote_speech(parsed_line))
                continue
            speeches.append(_build_line_speech(parsed_line, current_speaker))
            if _is_turn_ending_line(parsed_line):
                current_speaker = None
            continue

        bold_match = _BOLD_RUN_RE.search(parsed_line)
        if bold_match is not None:
            unbolded_line = parsed_line.replace(BOLD_MARKER, "").strip()
            # NOTE: the source splits a bracketed chair annotation into several bold runs, so only the whole line shows it is no label.
            if parsed_line.startswith(
                _BRACKETED_BOLD_OPENINGS
            ) and _CHAIR_ANNOTATION_FULL_RE.fullmatch(unbolded_line):
                continue
            transcript = _LEADING_COLON_RE.sub(
                "", parsed_line.split(bold_match.group(0))[-1].strip()
            )
            # NOTE: a bold cell next to a pipe is a table row, not a label; a person's label with a colon may still have a pipe in its speech.
            if _TABLE_PIPE in parsed_line and not _is_person_label_before_pipe(
                parsed_line, bold_match
            ):
                if not is_in_preamble:
                    speeches.append(
                        _build_current_speaker_speech(current_speaker, parsed_line)
                    )
                continue
            raw_speaker = (
                bold_match.group(0)
                .replace(ASTERISK, "")
                .replace(LABEL_COLON, "")
                .strip()
            )
            label_language_note = _get_language_note(
                _LANGUAGE_NOTE_RE.search(parsed_line[: bold_match.start()])
            ) or _get_language_note(_LANGUAGE_NOTE_RE.search(raw_speaker))
            speaker_without_note = _LANGUAGE_NOTE_RE.sub("", raw_speaker).strip()
            is_language_note_line = speaker_without_note == "" and transcript == ""
            # NOTE: a bold line holding only a language note keeps its text so it stays a section annotation.
            raw_speaker = speaker_without_note or raw_speaker
            # NOTE: the lead-in sentence stands outside the bold name and a dash follows it, so the generic split would drop the sentence and keep the dash in the label.
            if report_version == ReportVersion.SPRS3 and _QUESTION_LEAD_IN_RE.match(
                parsed_line
            ):
                (preamble_speeches if is_in_preamble else speeches).append(
                    ParsedSpeech(
                        speaker=None,
                        transcript=unbolded_line,
                        kind=SpeechKind.PROCEDURAL,
                    )
                )
                current_speaker = _TRAILING_DASH_RE.sub("", raw_speaker)
                is_in_preamble = False
                continue
            # NOTE: the source bolds a label up to the constituency's last word and leaves its closing bracket outside the bold, or drops it.
            if raw_speaker.count(OPENING_PARENTHESIS) > raw_speaker.count(
                CLOSING_PARENTHESIS
            ):
                raw_speaker += CLOSING_PARENTHESIS
                transcript = _LEADING_COLON_RE.sub(
                    "", transcript.removeprefix(CLOSING_PARENTHESIS).lstrip()
                )
            # NOTE: a chair annotation names who presides, not a speaker, so text after it continues the current speaker.
            if _CHAIR_ANNOTATION_FULL_RE.fullmatch(
                raw_speaker
            ) or _CHAIR_ANNOTATION_PREFIX_RE.match(raw_speaker):
                if _ALPHANUMERIC_RE.search(transcript) and current_speaker is not None:
                    speeches.append(
                        _build_current_speaker_speech(current_speaker, transcript)
                    )
                continue
            if current_speaker is not None and _is_name_fragment(raw_speaker):
                speeches.append(
                    _build_current_speaker_speech(current_speaker, unbolded_line)
                )
                continue
            is_non_label_bold = (
                not _is_speaker_name(raw_speaker)
                and not _PERSONAL_TITLE_RE.match(raw_speaker)
                and not _COLLECTIVE_LABEL_RE.search(raw_speaker)
            )
            is_bold_ending_with_colon = (
                bold_match.group(0).rstrip().endswith(_BOLD_LABEL_ENDING)
            )
            is_heading_line = (
                (bool(_MARKDOWN_HEADING_RE.match(parsed_line)) and bool(transcript))
                or bool(_CONTINUATION_NOTE_RE.match(transcript))
                or (
                    is_bold_ending_with_colon
                    and not transcript.strip(_EMPHASIS_MARK_CHARACTERS)
                )
            )
            non_speech_kind = _classify_non_speech_kind(unbolded_line)
            is_question_stub = bool(
                _QUESTION_NUMBER_ONLY_RE.match(parsed_line[: bold_match.start()])
            )
            if is_non_label_bold and (
                is_heading_line or non_speech_kind is not None or is_question_stub
            ):
                if (
                    is_question_stub
                    and non_speech_kind is None
                    and current_speaker is not None
                ):
                    speeches.append(
                        _build_current_speaker_speech(current_speaker, unbolded_line)
                    )
                    continue
                if non_speech_kind is not None:
                    kind = non_speech_kind
                elif is_heading_line:
                    kind = SpeechKind.HEADING
                else:
                    kind = _classify_no_speaker_kind(unbolded_line)
                (preamble_speeches if is_in_preamble else speeches).append(
                    ParsedSpeech(speaker=None, transcript=unbolded_line, kind=kind)
                )
                if (
                    non_speech_kind is not None
                    and not is_in_preamble
                    and _is_turn_ending_line(unbolded_line)
                ):
                    current_speaker = None
                continue
            # NOTE: the source bolds an office and leaves its name bracket outside the bold run, so the label takes the name as printed and the row keeps its text.
            if report_version == ReportVersion.SPRS2:
                office_name = _get_bold_office_name(raw_speaker, transcript)
                if office_name is not None:
                    raw_speaker += f" ({office_name})"
            new_speaker = raw_speaker
            new_speaker = _QUESTION_NUMBER_PREFIX_RE.sub("", new_speaker)
            new_speaker = _UNSPACED_HONORIFIC_RE.sub(r"\1 \2", new_speaker)
            # NOTE: a bold drop cap, or in motions a bold line opening with a quote mark, continues the current speaker.
            is_drop_cap = (
                bool(_DROP_CAP_RE.fullmatch(new_speaker))
                and new_speaker not in _TWO_LETTER_HONORIFICS
            )
            if is_drop_cap or (
                report_type == ReportType.MOTION
                and new_speaker[:1] in _OPENING_QUOTE_MARKS
            ):
                prefix = parsed_line[: bold_match.start()]
                bold_text = bold_match.group(0).replace(ASTERISK, "").strip()
                body = (
                    bold_text + transcript
                    if is_drop_cap
                    else f"{bold_text} {transcript}"
                )
                (preamble_speeches if is_in_preamble else speeches).append(
                    _build_current_speaker_speech(
                        current_speaker, (prefix + body).strip()
                    )
                )
                continue
            if _PROCEDURAL_STAGE_RE.match(new_speaker):
                continue
            if _TABLE_CAPTION_RE.match(new_speaker):
                if report_version == ReportVersion.SPRS2:
                    (preamble_speeches if is_in_preamble else speeches).append(
                        ParsedSpeech(
                            speaker=None,
                            transcript=_MARKDOWN_HEADING_RE.sub("", unbolded_line),
                            kind=SpeechKind.HEADING,
                        )
                    )
                continue
            if (
                _DOLLAR_SIGN in new_speaker
                or _PERCENT_SIGN in new_speaker
                or not _LETTER_RE.search(new_speaker)
                or (
                    len(new_speaker) > _MAX_SPEAKER_NAME_LENGTH
                    and not _has_speaker_honorific(new_speaker)
                )
            ):
                continue
            # NOTE: a parenthesised annotation resets the speaker but an italic subheading sits inside a speech; the check must run before the section-title skip below.
            is_parenthesised_annotation = bool(_PARENTHESISED_RE.match(new_speaker))
            is_section_annotation = (
                is_parenthesised_annotation
                or bool(_ITALIC_HEADING_RE.match(new_speaker))
            ) and not _has_speaker_honorific(new_speaker)
            # NOTE: in the older system a bold line that is only a language note says how the speaker goes on, so the speaker stays.
            is_speaker_kept = (
                is_language_note_line and report_version == ReportVersion.SPRS2
            )
            if is_section_annotation:
                if is_parenthesised_annotation and not is_speaker_kept:
                    current_speaker = None
                if transcript:
                    (preamble_speeches if is_in_preamble else speeches).append(
                        _build_current_speaker_speech(current_speaker, transcript)
                    )
                continue
            if (
                not transcript.strip(_EMPHASIS_MARK_CHARACTERS)
                and not _is_speaker_name(raw_speaker)
                and (
                    LABEL_COLON not in bold_match.group(0)
                    or not is_bold_ending_with_colon
                )
            ):
                if raw_speaker in _SECTION_BOUNDARY_HEADINGS:
                    current_speaker = None
                continue
            is_turn_ending_direction = bool(
                _LABELLED_TURN_ENDING_DIRECTION_RE.match(transcript)
            )
            if is_turn_ending_direction or _LABELLED_CHAMBER_EVENT_RE.match(transcript):
                is_in_preamble = False
                text_before_bold = parsed_line[: bold_match.start()]
                has_lead_letters = bool(_LETTER_RE.search(text_before_bold))
                is_lead_sentence = has_lead_letters and bool(
                    _SENTENCE_FINAL_RE.search(text_before_bold.strip())
                )
                if is_lead_sentence:
                    speeches.append(
                        _build_current_speaker_speech(
                            current_speaker, text_before_bold.strip()
                        )
                    )
                bold_text = bold_match.group(0).replace(ASTERISK, "")
                name_separator = _SPACE if bold_text != bold_text.rstrip() else ""
                direction_lead = (
                    text_before_bold
                    if has_lead_letters and not is_lead_sentence
                    else ""
                )
                is_procedural_direction = bool(
                    _LABELLED_PROCEDURAL_DIRECTION_RE.match(transcript)
                )
                speeches.append(
                    ParsedSpeech(
                        speaker=None,
                        transcript=direction_lead
                        + bold_text.strip()
                        + name_separator
                        + transcript,
                        kind=SpeechKind.PROCEDURAL
                        if is_procedural_direction
                        else SpeechKind.CHAMBER_EVENT,
                    )
                )
                if is_turn_ending_direction:
                    current_speaker = None
                continue
            if new_speaker:
                current_speaker = new_speaker
                is_in_preamble = False
            if current_speaker is not None:
                speeches.append(
                    replace(
                        _build_current_speaker_speech(current_speaker, transcript),
                        language_note=label_language_note,
                    )
                )
            continue

        if is_in_preamble and _is_preamble_title_line(parsed_line):
            continue
        (preamble_speeches if is_in_preamble else speeches).append(
            _build_line_speech(parsed_line, current_speaker)
        )
        if _is_turn_ending_line(parsed_line):
            current_speaker = None

    _validate_listed_turns(lines, listed_turns, matched_listed_turns)
    # NOTE: preamble rows are kept only when a speaker follows; a report with no label at all falls through to the single-speaker path.
    if not is_in_preamble:
        speeches = preamble_speeches + speeches
    for speech in speeches:
        if speech.language_note is None:
            speech.language_note = _get_language_note(
                _LANGUAGE_NOTE_RE.match(speech.transcript)
            )
        speech.transcript = _strip_leading_language_note(speech.transcript)
    return _drop_empty_speeches(speeches)


def _split_speech_at_chamber_events(speech: ParsedSpeech) -> list[ParsedSpeech]:
    event_matches = [
        match
        for match in _BRACKET_SPAN_RE.finditer(speech.transcript)
        if _CHAMBER_EVENT_INNER_RE.match(
            match.group(1).strip(_BRACKET_INNER_EDGE_CHARACTERS)
        )
    ]
    if not event_matches:
        return [speech]
    parts: list[tuple[str, bool]] = []
    position = 0
    for match in event_matches:
        parts.append((speech.transcript[position : match.start()], False))
        parts.append((match.group(0), True))
        position = match.end()
    parts.append((speech.transcript[position:], False))
    paragraph_parts: list[str] = []
    event_rows: list[ParsedSpeech] = []
    for text, is_event in parts:
        full_stop = _EVENT_FULL_STOP_RE.search(text) if is_event else None
        # NOTE: a full stop after the brackets ends the sentence the event cut, so it goes back to the paragraph unless that already ends one.
        is_full_stop_returned = (
            full_stop is not None
            and bool(paragraph_parts)
            and not _SENTENCE_FINAL_RE.search(paragraph_parts[-1])
        )
        if is_full_stop_returned:
            paragraph_parts[-1] += _FULL_STOP
            event_text = _EMPTY_EMPHASIS_TAIL_RE.sub(
                "", text[: full_stop.start(1)] + text[full_stop.end(1) :]
            )
            event_rows.append(
                ParsedSpeech(
                    speaker=None, transcript=event_text, kind=SpeechKind.CHAMBER_EVENT
                )
            )
        elif is_event:
            event_rows.append(
                ParsedSpeech(
                    speaker=None, transcript=text, kind=SpeechKind.CHAMBER_EVENT
                )
            )
        # NOTE: punctuation left after an event ("[Interruption]-") belongs to the interrupted speech, so it stays on the event row.
        elif event_rows and not _ALPHANUMERIC_RE.search(text):
            event_rows[-1].transcript += text.rstrip()
        elif text.strip():
            paragraph_parts.append(text.strip())
    if not paragraph_parts:
        return event_rows
    # NOTE: the paragraph stays whole so no sentence is cut; the events follow it, so their place inside it is lost.
    return [
        ParsedSpeech(
            speaker=speech.speaker,
            transcript=_SPACE.join(paragraph_parts),
            kind=speech.kind,
            language_note=speech.language_note,
        ),
        *event_rows,
    ]


def _split_chamber_events(speeches: list[ParsedSpeech]) -> list[ParsedSpeech]:
    return [
        split_speech
        for speech in speeches
        for split_speech in (
            [speech]
            if speech.speaker is None
            else _split_speech_at_chamber_events(speech)
        )
    ]


def _build_unlabelled_speeches(
    markdown: str, start_of_speech_line: int
) -> list[ParsedSpeech]:
    speeches: list[ParsedSpeech] = []
    for line in markdown.splitlines()[start_of_speech_line + 1 :]:
        stripped = line.strip()
        if REPORT_HEADER_FIELD_RE.match(stripped):
            continue
        edge_unmarked = _LINE_EDGE_MARKUP_RE.sub("", stripped)
        if not edge_unmarked.strip(_MARKUP_ONLY_CHARACTERS):
            continue
        proc_text = _get_proc_text(edge_unmarked)
        if proc_text is not None:
            speeches.append(
                ParsedSpeech(
                    speaker=None, transcript=proc_text, kind=SpeechKind.PROCEDURAL
                )
            )
            continue
        kind = _classify_no_speaker_kind(edge_unmarked)
        speeches.append(
            ParsedSpeech(
                speaker=None,
                transcript=edge_unmarked,
                kind=SpeechKind.DOCUMENT_TEXT
                if kind == SpeechKind.UNCLASSIFIED
                else kind,
            )
        )
    return speeches


def _get_fallback_speaker_from_parsed(
    markdown: str,
    parsed_speeches: list[ParsedSpeech],
    speakers: list[str],
    report_type: str,
    report_version: str,
) -> Optional[str]:
    speech_type = _classify_speech_type(parsed_speeches, len(speakers))
    if speech_type == ParsedSpeechType.SINGLE_SPEAKER:
        return speakers[0]
    if speech_type == ParsedSpeechType.NO_SPEAKER:
        return _extract_body_attribution(markdown, report_type, report_version) or None
    if speech_type != ParsedSpeechType.PARSED:
        return None
    first_speaker = next(
        (speech.speaker for speech in parsed_speeches if speech.speaker is not None),
        None,
    )
    if (
        (report_type == ReportType.PRESIDENT_ADDRESS or report_type == ReportType.ATBP)
        and not speakers
        and first_speaker is not None
        and _is_section_header_speaker(first_speaker)
    ):
        return _extract_body_attribution(markdown, report_type, report_version) or None
    return None


def get_fallback_speaker(
    markdown: str,
    start_of_speech_line: int,
    report_type: str,
    report_version: str,
    listed_turns: list[ListedTurn],
) -> Optional[str]:
    parsed_speeches = _parse_speeches(
        markdown, start_of_speech_line, report_type, report_version, listed_turns
    )
    return _get_fallback_speaker_from_parsed(
        markdown,
        parsed_speeches,
        extract_mps_speaking(markdown),
        report_type,
        report_version,
    )


def _has_speech_sentence(transcript: str) -> bool:
    return any(
        sum(1 for word in sentence.split() if not word.isupper())
        >= _MIN_SPEECH_SENTENCE_WORDS
        for sentence in _SENTENCE_BREAK_RE.split(transcript)
    )


def _is_resolved_record_without_speech(speeches: list[ParsedSpeech]) -> bool:
    is_resolved_record = any(
        speech.speaker is None and _RESOLVED_LINE_RE.match(speech.transcript)
        for speech in speeches
    )
    return is_resolved_record and not any(
        speech.speaker is not None and _has_speech_sentence(speech.transcript)
        for speech in speeches
    )


def _is_addenda_signature(speeches: list[ParsedSpeech], index: int) -> bool:
    return (
        index + 1 < len(speeches)
        and bool(_ADDENDA_SIGNATURE_NAME_RE.match(speeches[index].transcript))
        and bool(_ADDENDA_SIGNATURE_TITLE_RE.match(speeches[index + 1].transcript))
    )


def _credit_addenda_signers(speeches: list[ParsedSpeech]) -> list[ParsedSpeech]:
    signature_indexes = [
        index
        for index in range(len(speeches))
        if _is_addenda_signature(speeches, index)
    ]
    credited = list(speeches)
    part_start = 0
    for signature_index in signature_indexes:
        signer = speeches[signature_index].transcript
        for index in range(part_start, signature_index):
            speech = speeches[index]
            if speech.transcript != speech.transcript.upper():
                credited[index] = ParsedSpeech(
                    speaker=signer, transcript=speech.transcript, kind=SpeechKind.SPEECH
                )
        part_start = signature_index + _ADDENDA_SIGNATURE_ROW_COUNT
    return credited


@dataclass(frozen=True)
class _SuppliedLeadIn:
    office: Optional[str]
    is_whole_row: bool
    is_furnished_note: bool
    is_bare: bool


def _parse_supplied_lead_in(transcript: str) -> Optional[_SuppliedLeadIn]:
    lead_in_text = transcript.strip()
    furnished_match = _FURNISHED_LEAD_IN_RE.match(lead_in_text)
    if furnished_match is not None:
        return _SuppliedLeadIn(
            office=furnished_match.group("office"),
            is_whole_row=True,
            is_furnished_note=True,
            is_bare=False,
        )
    office_match = _SUPPLIED_OFFICE_LEAD_IN_RE.match(
        lead_in_text
    ) or _ABSENT_MEMBER_LEAD_IN_RE.match(lead_in_text)
    if office_match is not None:
        return _SuppliedLeadIn(
            office=office_match.groupdict().get("office"),
            is_whole_row=True,
            is_furnished_note=False,
            is_bare=False,
        )
    if _BARE_SUPPLIED_START_RE.match(lead_in_text):
        return _SuppliedLeadIn(
            office=None, is_whole_row=True, is_furnished_note=False, is_bare=True
        )
    if _BARE_SUPPLIED_END_RE.search(lead_in_text):
        return _SuppliedLeadIn(
            office=None, is_whole_row=False, is_furnished_note=False, is_bare=True
        )
    return None


def _get_header_entry_office(header_entry: str) -> Optional[str]:
    match = _HEADER_OFFICE_RE.search(header_entry)
    if match is None:
        return None
    return match.group(1)


def _normalize_office(office: str) -> str:
    folded_office = office.lower()
    for misprint, spelling in _OFFICE_MISPRINT_TO_SPELLING.items():
        folded_office = folded_office.replace(misprint, spelling)
    spaced_office = _WHITESPACE_RE.sub(
        _SPACE, _NON_LETTER_OR_SPACE_RE.sub(_SPACE, folded_office)
    ).strip()
    return _LEADING_ACTING_RE.sub("", spaced_office)


def _get_name_key(label: str) -> str:
    unquoted_label = _QUOTE_MARKS_RE.sub("", _PARENTHESISED_GROUP_RE.sub(" ", label))
    name = _PERSONAL_TITLE_RE.sub("", unquoted_label.strip())
    return _NON_LETTER_RE.sub("", name.lower())


def _get_question_office(speeches: list[ParsedSpeech], index: int) -> Optional[str]:
    asker = speeches[index].speaker
    for earlier_speech in reversed(speeches[:index]):
        if earlier_speech.speaker != asker:
            continue
        asked_office_match = _ASKED_OFFICE_RE.search(earlier_speech.transcript)
        if asked_office_match is not None:
            return asked_office_match.group("office").strip()
    return None


def _is_supplied_lead_in_speaker(
    speaker: str, lead_in: _SuppliedLeadIn, header_entries: list[str]
) -> bool:
    if lead_in.is_furnished_note:
        return CHAIR_FORM_PATTERN.search(speaker) is not None
    speaker_key = _get_name_key(speaker)
    asker_entries = [
        header_entry
        for header_entry in header_entries
        if _get_name_key(header_entry) == speaker_key
    ]
    return len(asker_entries) > 0 and _get_header_entry_office(asker_entries[0]) is None


def _is_header_entry_for_office(header_entry: str, printed_office: str) -> bool:
    entry_office = _get_header_entry_office(header_entry)
    return entry_office is not None and _normalize_office(
        entry_office
    ) == _normalize_office(printed_office)


def _get_supplied_answerer_label(
    speeches: list[ParsedSpeech],
    index: int,
    lead_in_office: Optional[str],
    header_entries: list[str],
) -> Optional[str]:
    asker_key = _get_name_key(speeches[index].speaker or "")
    other_entries = [
        header_entry
        for header_entry in header_entries
        if _get_name_key(header_entry) != asker_key
    ]
    printed_office = lead_in_office
    if printed_office is None:
        printed_office = _get_question_office(speeches, index)
    if printed_office is None:
        if (
            len(other_entries) == 1
            and _get_header_entry_office(other_entries[0]) is not None
        ):
            return other_entries[0]
        return None
    office_entries = [
        header_entry
        for header_entry in other_entries
        if _is_header_entry_for_office(header_entry, printed_office)
    ]
    if len(office_entries) == 1:
        return office_entries[0]
    return f"{_DEFINITE_ARTICLE} {printed_office}"


def _credit_supplied_answer(
    speeches: list[ParsedSpeech], index: int, header_entries: list[str]
) -> list[ParsedSpeech]:
    lead_in_speech = speeches[index]
    if lead_in_speech.speaker is None:
        return speeches
    lead_in = _parse_supplied_lead_in(lead_in_speech.transcript)
    if lead_in is None:
        return speeches
    if lead_in.is_bare and not any(
        _ADDENDUM_PREFACE_RE.search(earlier_speech.transcript)
        for earlier_speech in speeches[:index]
    ):
        return speeches
    if not _is_supplied_lead_in_speaker(
        lead_in_speech.speaker, lead_in, header_entries
    ):
        return speeches
    answerer_label = _get_supplied_answerer_label(
        speeches, index, lead_in.office, header_entries
    )
    if answerer_label is None:
        return speeches
    credited = list(speeches)
    if lead_in.is_whole_row:
        credited[index] = replace(
            lead_in_speech, speaker=None, kind=SpeechKind.EDITORIAL_NOTE
        )
    for answer_index in range(index + 1, len(credited)):
        if credited[answer_index].speaker != lead_in_speech.speaker:
            break
        if _QUESTION_OPENING_RE.match(credited[answer_index].transcript.strip()):
            break
        credited[answer_index] = replace(credited[answer_index], speaker=answerer_label)
    return credited


def _credit_supplied_answers(
    speeches: list[ParsedSpeech], markdown: str, report_type: str, report_version: str
) -> list[ParsedSpeech]:
    if report_version != ReportVersion.SPRS2:
        return speeches
    if (
        report_type != ReportType.ORAL_ANSWER
        and report_type != ReportType.WRITTEN_ANSWER
    ):
        return speeches
    header_entries = extract_mps_speaking(markdown)
    credited = speeches
    for index in range(len(speeches)):
        credited = _credit_supplied_answer(credited, index, header_entries)
    return credited


def _build_unsplit_speeches(
    markdown: str,
    start_of_speech_line: int,
    report_type: str,
    report_version: str,
    listed_turns: list[ListedTurn],
) -> list[ParsedSpeech]:
    parsed_speeches = _parse_speeches(
        markdown, start_of_speech_line, report_type, report_version, listed_turns
    )
    speakers = extract_mps_speaking(markdown)
    fallback_speaker = _get_fallback_speaker_from_parsed(
        markdown, parsed_speeches, speakers, report_type, report_version
    )
    if fallback_speaker is not None:
        speeches = _build_single_speaker_speeches(
            markdown, start_of_speech_line, fallback_speaker
        )
        if _is_resolved_record_without_speech(speeches):
            return [
                _build_current_speaker_speech(None, speech.transcript)
                if speech.speaker is not None
                else speech
                for speech in speeches
            ]
        return speeches
    if parsed_speeches:
        return parsed_speeches
    if report_type == ReportType.PRESIDENT_ADDRESS:
        return _credit_addenda_signers(
            _build_unlabelled_speeches(markdown, start_of_speech_line)
        )
    return _build_unlabelled_speeches(markdown, start_of_speech_line)


def get_speeches(
    markdown: str,
    start_of_speech_line: int,
    report_type: str,
    report_version: str,
    listed_turns: list[ListedTurn],
) -> list[ParsedSpeech]:
    speeches = _split_chamber_events(
        _credit_supplied_answers(
            _build_unsplit_speeches(
                markdown,
                start_of_speech_line,
                report_type,
                report_version,
                listed_turns,
            ),
            markdown,
            report_type,
            report_version,
        )
    )
    unmarked_speeches = [
        ParsedSpeech(
            speaker=speech.speaker,
            transcript=speech.transcript.replace(BOLD_MARKER, "").strip(),
            kind=speech.kind,
            language_note=speech.language_note,
        )
        for speech in speeches
    ]
    return [speech for speech in unmarked_speeches if speech.transcript != ""]


def _get_unlabelled_range_start(
    speeches: list[ParsedSpeech], speech_range: UnlabelledSpeechRange
) -> int:
    for index, speech in enumerate(speeches):
        if speech.speaker == speech_range.speaker and speech.transcript.startswith(
            speech_range.first_transcript_start
        ):
            return index
    raise HansardUnlabelledSpeechError(
        f"Report {speech_range.report_id}: no row starts with {speech_range.first_transcript_start!r}"
    )


def _get_unlabelled_range_end(
    speeches: list[ParsedSpeech], speech_range: UnlabelledSpeechRange, start: int
) -> int:
    for index in range(start, len(speeches)):
        speech = speeches[index]
        if speech.speaker == speech_range.speaker and speech.transcript.startswith(
            speech_range.last_transcript_start
        ):
            return index
    raise HansardUnlabelledSpeechError(
        f"Report {speech_range.report_id}: no row starts with {speech_range.last_transcript_start!r}"
    )


def _is_unlabellable(speech: ParsedSpeech, speaker: Optional[str]) -> bool:
    return speech.speaker == speaker and (
        speech.kind == SpeechKind.SPEECH or speech.kind == SpeechKind.UNCLASSIFIED
    )


def apply_unlabelled_speech_range(
    speeches: list[ParsedSpeech], speech_range: UnlabelledSpeechRange
) -> list[ParsedSpeech]:
    start = _get_unlabelled_range_start(speeches, speech_range)
    end = _get_unlabelled_range_end(speeches, speech_range, start)
    return [
        ParsedSpeech(
            speaker=None,
            transcript=speech.transcript,
            kind=SpeechKind.SPEECH,
            language_note=speech.language_note,
        )
        if start <= index <= end and _is_unlabellable(speech, speech_range.speaker)
        else speech
        for index, speech in enumerate(speeches)
    ]


def _get_letters_and_digits(text: str) -> str:
    return _NOT_LETTER_OR_DIGIT_RE.sub("", text.lower())


def _get_class_heading_key_to_count(report_content: str) -> Counter[str]:
    heading_texts = [
        " ".join(html.unescape(re.sub(HTML_TAG_PATTERN, "", paragraph)).split())
        for paragraph in _CLASS_HEADING_RE.findall(report_content)
    ]
    return Counter(
        _get_letters_and_digits(heading_text)
        for heading_text in heading_texts
        if len(heading_text) <= _MAX_ITALIC_TITLE_LENGTH
        and not _HEAD_CONTINUATION_RE.match(heading_text)
    )


# NOTE: the markdown drops the paragraph class, so the older pages of 2012 mark a subject heading only in the raw page.
def apply_class_headings(
    speeches: list[ParsedSpeech], report_type: str, report_content: Optional[str]
) -> list[ParsedSpeech]:
    if report_type != ReportType.BUDGET or report_content is None:
        return speeches
    heading_key_to_count = _get_class_heading_key_to_count(report_content)
    headed_speeches = []
    for speech in speeches:
        key = _get_letters_and_digits(speech.transcript)
        if not heading_key_to_count[key]:
            headed_speeches.append(speech)
            continue
        heading_key_to_count[key] -= 1
        headed_speeches.append(
            ParsedSpeech(
                speaker=None, transcript=speech.transcript, kind=SpeechKind.HEADING
            )
        )
    return headed_speeches


def _is_repeated_question_header(
    speech: ParsedSpeech, titles: set[str], printed_date: str
) -> bool:
    text = _get_letters_and_digits(speech.transcript)
    return (
        _QUESTION_SECTION_LINE_RE.fullmatch(text) is not None
        or _DAY_ORDINAL_SUFFIX_RE.sub("", text) == printed_date
        or text in titles
    )


def drop_repeated_question_headers(
    speeches: list[ParsedSpeech],
    report_type: str,
    title: str,
    subtitle: Optional[str],
    sitting_date: datetime,
) -> list[ParsedSpeech]:
    if report_type not in _QUESTION_REPORT_TYPES or any(
        speech.speaker is not None for speech in speeches
    ):
        return speeches
    titles = {
        _get_letters_and_digits(title),
        _get_letters_and_digits(f"{title}{subtitle or ''}"),
    }
    printed_date = _get_letters_and_digits(
        f"{sitting_date:%A}{sitting_date.day}{sitting_date:%B}{sitting_date.year}"
    )
    kept = list(
        dropwhile(
            lambda speech: _is_repeated_question_header(speech, titles, printed_date),
            speeches,
        )
    )
    return kept or speeches


def get_parsed_speeches(
    report: Report,
    markdown: str,
    unlabelled_range: Optional[UnlabelledSpeechRange],
    listed_turns: list[ListedTurn],
) -> Optional[list[ParsedSpeech]]:
    start_of_speech_line = get_start_of_speech_line(
        markdown,
        report.title,
        report.subtitle,
        report.original_title,
        report.report_type,
        report.report_version,
    )
    if start_of_speech_line is None:
        return None
    speeches = drop_repeated_question_headers(
        get_speeches(
            markdown,
            start_of_speech_line,
            report.report_type,
            report.report_version,
            listed_turns,
        ),
        report.report_type,
        report.title,
        report.subtitle,
        report.sitting_date,
    )
    if unlabelled_range is not None:
        speeches = apply_unlabelled_speech_range(speeches, unlabelled_range)
    return apply_class_headings(speeches, report.report_type, report.content)


def build_speeches(report: Report, parsed_speeches: list[ParsedSpeech]) -> list[Speech]:
    return [
        Speech(
            ordinal=ordinal,
            speaker=parsed_speech.speaker,
            transcript=parsed_speech.transcript,
            kind=parsed_speech.kind,
            language_note=parsed_speech.language_note,
            sitting_date=report.sitting_date,
            report_type=report.report_type,
            report_id=report.id,
        )
        for ordinal, parsed_speech in enumerate(parsed_speeches, start=1)
    ]


class ReportSkipReason(Enum):
    NO_MARKDOWN_CONTENT = "NO_MARKDOWN_CONTENT"
    NO_START_OF_SPEECH_LINE = "NO_START_OF_SPEECH_LINE"


@dataclass(frozen=True)
class ReportSpeeches:
    speeches: list[Speech]
    skip_reason: Optional[ReportSkipReason]


def build_report_speeches(
    report: Report,
    report_id_to_unlabelled_range: dict[str, UnlabelledSpeechRange],
    report_id_to_listed_turns: dict[str, list[ListedTurn]],
) -> ReportSpeeches:
    if report.markdown_content is None:
        return ReportSpeeches([], ReportSkipReason.NO_MARKDOWN_CONTENT)
    start_of_speech_line = get_start_of_speech_line(
        report.markdown_content,
        report.title,
        report.subtitle,
        report.original_title,
        report.report_type,
        report.report_version,
    )
    if start_of_speech_line is None:
        return ReportSpeeches([], ReportSkipReason.NO_START_OF_SPEECH_LINE)
    speeches = get_speeches(
        report.markdown_content,
        start_of_speech_line,
        report.report_type,
        report.report_version,
        report_id_to_listed_turns.get(report.report_id, []),
    )
    unlabelled_range = report_id_to_unlabelled_range.get(report.report_id)
    speeches_to_store = (
        speeches
        if unlabelled_range is None
        else apply_unlabelled_speech_range(speeches, unlabelled_range)
    )
    return ReportSpeeches(
        build_speeches(
            report,
            apply_class_headings(speeches_to_store, report.report_type, report.content),
        ),
        None,
    )
