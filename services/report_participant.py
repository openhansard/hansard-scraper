import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Optional, Union

from crud.speech import SpeechAskerRow
from database.report_participant import ReportParticipant
from database.report_question_state import ReportQuestionState
from enums import (
    OfficeClass,
    OfficeSource,
    ParticipantRole,
    ParticipantRoleSource,
    QuestionState,
    ReportAskerSource,
    ReportVersion,
    SpeechKind,
)
from utils.asker_candidate import AskerCandidate
from utils.names import CHAIR_FORM_PATTERN, TITLE_PREFIXES
from utils.office import (
    Office,
    get_answering_for_printed,
    get_label_office,
    get_nested_answering_for_name,
    get_office_class,
    is_government_office,
)

_MAX_CALLED_QUESTION_WORDS = 30
_MAX_CHAIR_NAME_CALL_WORDS = 8
_MAX_EXCLAMATION_QUIP_WORDS = 6
_MAX_INLINE_SPEAKER_LABEL_WORDS = 8
_MAX_INTERJECTION_WORDS = 4
_MAX_QUESTION_QUIP_WORDS = 8
_MAX_REPLY_TO_CHAIR_WORDS = 6
_MIN_ANSWER_ROW_WORDS = 12
_MINISTER_CALL_TITLE = "Minister "
_THE_PREFIX = "The "
_ALTERNATION_SEPARATOR = "|"
_LABEL_COMMA = ","
_QUESTION_MARK = "?"
_EXCLAMATION_MARK = "!"
_ROLE_ORDER = tuple(ParticipantRole)

_SPEAKER_OFFICE_PATTERN = re.compile(
    r"^\s*(?:(?:Mr|Mdm|Madam)\s+|The\s+)?Speaker\s*$", re.IGNORECASE
)
_CHAIR_NAME_CALL_PATTERN = re.compile(
    r"^(?:"
    + _ALTERNATION_SEPARATOR.join(
        re.escape(title) for title in (*TITLE_PREFIXES, _MINISTER_CALL_TITLE)
    )
    + r")[^.:;?!,]+\.?$",
    re.IGNORECASE,
)
_NOT_A_QUESTION_TITLE_PATTERN = re.compile(
    r"^\W*(?:annex(?:e?s)?|appendix|appendices|tables?|lists?|listing|statements?"
    r"|addend(?:um|a))\b",
    re.IGNORECASE,
)
_CORRECTION_TITLE_PATTERN = re.compile(r"^\W*addend(?:um|a)\b", re.IGNORECASE)
_CORRECTION_ROW_PATTERN = re.compile(
    r"\bsupplied\s+the\s+following\s+(?:additional\s+)?(?:answers?|information)\b",
    re.IGNORECASE,
)
_ABSENT_WHEN_CALLED_PATTERN = re.compile(
    r"\bwas\s+absent\s+when\s+the\s+question\s+was\s+called\b", re.IGNORECASE
)
_STANDING_ORDER_PATTERN = re.compile(r"standing\s+orders?\b", re.IGNORECASE)
_SUPPLIED_IN_ABSENCE_PATTERN = re.compile(
    r"standing\s+order\s+(?:no\.?\s*)?\d+\s*\(\d+\)[^.]{0,120}supplied\s+the\s+following"
    r"|not\s+being\s+present[^.]{0,40}to\s+(?:answer|ask)\s+the\s+questions?,?"
    r"\s+the\s+following\s+answers?\s+(?:was|were)\s+supplied",
    re.IGNORECASE,
)
_PROCEDURAL_PATTERN = re.compile(
    r"point\s+of\s+(?:order|clarification|information|elucidation)"
    r"|out\s+of\s+order|standing\s+orders?|general\s+assent|may\s+i\s+reply"
    r"|what\s+is\s+your\s+question|should\s+not\s+make\s+any\s+comment",
    re.IGNORECASE,
)
_BARE_REPLY_PATTERN = re.compile(r"^(?:yes|no|correct)\.$", re.IGNORECASE)
_POINT_OF_ORDER_PATTERN = re.compile(
    r"point\s+of\s+order|extend\s+the\s+question\s+time|postpone\s+my\s+questions?"
    r"|minutes?\s+left\b",
    re.IGNORECASE,
)
_NON_ANSWER_PHRASE_PATTERN = re.compile(
    r"not\s+supposed\s+to\s+answer|reply\s+on\s+my\s+behalf"
    r"|leave\s+that\s+(?:entirely\s+)?to\s+you|allowing\s+me\s+to\s+join",
    re.IGNORECASE,
)
_EARLIER_QUESTION_PATTERN = re.compile(
    r"clarif\w+\s+(?:on|of)\s+my\s+previous\s+repl(?:y|ies)\b"
    r"|respond\s+to\s+the\s+earlier\s+clarification\b",
    re.IGNORECASE,
)
_ASKING_PATTERN = re.compile(
    r"\b(?:ask|have)\s+(?:a\s+)?supplementary"
    r"|(?:^|[,.]\s*)(?:a\s+)?supplementary\s+question\b"
    r"|\bmay\s+i\s+ask\b|\bmay\s+i\s+have\s+the\s+opportunity\s+to\s+ask\b"
    r"|(?:is|are)\s+the\s+minister\s+(?:not\s+)?aware|would\s+the\s+minister"
    r"|seek\s+(?:a\s+)?clarification|i\s+would\s+like\s+to\s+ask"
    r"|i\s+am\s+just\s+wondering"
    r"|\bcould\s+the\s+(?:hon\.?\s+)?member\b"
    r"|\bask\s+(?:a\s+)?clarification\s+(?:of|from)\b"
    r"|\bthe\s+leader\s+of\s+the\s+opposition\b[^.?!]*\?"
    r"|point\s+of\s+clarification\b[\s\S]*\?\s*$"
    r"|\b(?:will|would|can|could|does|is|are|has|did)\s+the\s+(?:\w+\.?\s+){0,5}"
    r"(?:minister|secretary)\b[^?]*\?\s*$",
    re.IGNORECASE,
)
_INLINE_SPEAKER_PATTERN = re.compile(
    r"^\s*(?P<label>(?:"
    + _ALTERNATION_SEPARATOR.join(
        re.escape(title) for title in (*TITLE_PREFIXES, _THE_PREFIX)
    )
    + r")[^:?!;]{0,150}?)\s*:"
)
_MID_ROW_SPEAKER_PATTERN = re.compile(
    r"[.!?]\s+(?P<label>"
    + re.escape(_THE_PREFIX)
    + r"[^:?!;]{0,150}?)\s*:\s*(?P<rest>\S.*)",
    re.DOTALL,
)
_BRACKET_PATTERN = re.compile(r"\([^)]*\)?")
_CALLED_QUESTION_PATTERN = re.compile(
    r"(?:^|[.?!]\s+)\W*questions?\s+(?:nos?\.?\s*|number\s*)?(?P<number>\d+)"
    r"(?:,?\s*(?:sir|please|madam|mdm\s+speaker|mr\s+speaker))*\W*$",
    re.IGNORECASE,
)
_CHAIR_CALL_PATTERN = re.compile(
    r"\bquestions?\s+(?:nos?\.?\s*|number\s*)\d+\W*$", re.IGNORECASE
)
_COLLECTIVE_LABEL_PATTERN = re.compile(
    r"^\W*(?:(?:some|an?)\s+)?hon\.?\s+members?\W*$", re.IGNORECASE
)
_PRIVATE_NOTICE_PATTERN = re.compile(r"\(\s*by private notice", re.IGNORECASE)
_URGENT_LEAVE_PATTERN = re.compile(
    r"(?=.*\bquestion\s+without\s+notice\b)"
    r"(?=.*(?:\bstanding\s+orders?\s+(?:no\.?\s*)?19\b|\burgent\b))",
    re.IGNORECASE | re.DOTALL,
)
_NOT_ASKED_ALOUD_PATTERN = re.compile(
    r"\b(?:stood\s+over|withdraw(?:n|al)?|postponed|deferred|not\s+reached|no\s+response"
    r"|is\s+not\s+here|stood\s+on\s+the\s+order\s+paper"
    r"|not\s+asking\b|do\s+not\s+ask\s+it|there\s+is\s+none"
    r"|who\s+is\s+answering|if\s+you\s+could\s+give\s+way"
    r"|appears\s+to\s+be\s+absent|does\s+not\s+appear\s+to\s+be\s+here)\b",
    re.IGNORECASE,
)
_MINISTER_ABSENT_PATTERN = re.compile(
    r"\bminister\b[^.]{0,40}\bappears\s+to\s+be\s+absent\b", re.IGNORECASE
)
_LATE_ARRIVAL_APOLOGY_PATTERN = re.compile(
    r"\bapologi[sz]e\s+for\s+the\s+late\s+arrival\b", re.IGNORECASE
)
_PROXY_PATTERN = re.compile(r"\bthrough\s+(?:his|her)\s+proxy\b", re.IGNORECASE)
_STOOD_OVER_LIST_TITLE_PATTERN = re.compile(
    r"^\s*questions for oral answer stood over\b", re.IGNORECASE
)


@dataclass(frozen=True)
class ParticipantCandidate:
    role: ParticipantRole
    role_source: ParticipantRoleSource
    first_ordinal: int
    printed_name: str
    speaker_id: Optional[int]
    answering_for_printed: Optional[str] = None
    office_printed: Optional[str] = None
    office_class: Optional[OfficeClass] = None
    office_source: Optional[OfficeSource] = None


@dataclass(frozen=True)
class QuestionStateCandidate:
    state: QuestionState
    printed_text: str
    first_ordinal: Optional[int]


# NOTE: a row read out of the middle of another row shares that row's ordinal, so the type marks it
@dataclass(frozen=True)
class _InlineSplitRow(SpeechAskerRow):
    pass


@dataclass(frozen=True)
class _ParticipantRow:
    ordinal: int
    label: str
    transcript: str
    speaker_id: Optional[int]
    person_key: Union[int, str]
    is_inline_split: bool = False


@dataclass(frozen=True)
class _ReportRoles:
    question_ordinals: frozenset[int]
    chair_ordinals: frozenset[int]
    asker_person_keys: frozenset[Union[int, str]]
    reader_person_keys: frozenset[Union[int, str]]
    answerer_person_keys: frozenset[Union[int, str]]
    dropped_person_keys: frozenset[Union[int, str]]
    supplementary_person_keys: frozenset[Union[int, str]]
    procedural_person_keys: frozenset[Union[int, str]]
    first_answer_ordinal: Optional[int]


def _get_person_key(speaker_id: Optional[int], printed_name: str) -> Union[int, str]:
    if speaker_id is None:
        return printed_name
    return speaker_id


def _is_inline_speaker_label(label: str) -> bool:
    unbracketed_label = _BRACKET_PATTERN.sub("", label)
    if _LABEL_COMMA in unbracketed_label:
        return False
    return len(unbracketed_label.split()) <= _MAX_INLINE_SPEAKER_LABEL_WORDS


def _get_inline_speaker_label(transcript: str) -> Optional[str]:
    match = _INLINE_SPEAKER_PATTERN.search(transcript)
    if match is None:
        return None
    label = match.group("label")
    if not _is_inline_speaker_label(label):
        return None
    return label


def _build_mid_row_speaker(
    speech_asker_row: SpeechAskerRow, get_speaker_id: Callable[[str], Optional[int]]
) -> Optional[_InlineSplitRow]:
    match = _MID_ROW_SPEAKER_PATTERN.search(speech_asker_row.transcript)
    if match is None or not _is_inline_speaker_label(match.group("label")):
        return None
    speaker_id = get_speaker_id(match.group("label"))
    if speaker_id is None:
        return None
    return _InlineSplitRow(
        speech_asker_row.id,
        speech_asker_row.report_id,
        speech_asker_row.ordinal,
        match.group("label"),
        match.group("rest"),
        SpeechKind.SPEECH,
        speaker_id,
    )


@dataclass(frozen=True)
class _InlineSpeaker:
    label: str
    speaker_id: int


def read_inline_speakers(
    speech_asker_rows: list[SpeechAskerRow],
    get_speaker_id: Callable[[str], Optional[int]],
) -> list[SpeechAskerRow]:
    inline_speech_asker_rows: list[SpeechAskerRow] = []
    printed_speaker: Optional[str] = None
    inline_speaker: Optional[_InlineSpeaker] = None
    for speech_asker_row in speech_asker_rows:
        if speech_asker_row.speaker is None or (
            speech_asker_row.kind is not None
            and speech_asker_row.kind != SpeechKind.SPEECH
        ):
            inline_speech_asker_rows.append(speech_asker_row)
            continue
        is_chair_row = CHAIR_FORM_PATTERN.search(speech_asker_row.speaker) is not None
        label = (
            None
            if is_chair_row
            else _get_inline_speaker_label(speech_asker_row.transcript)
        )
        speaker_id = None if label is None else get_speaker_id(label)
        if (
            label is not None
            and speaker_id is not None
            and speaker_id != speech_asker_row.speaker_id
        ):
            printed_speaker = speech_asker_row.speaker
            inline_speaker = _InlineSpeaker(label, speaker_id)
        elif speech_asker_row.speaker != printed_speaker:
            inline_speaker = None
        if inline_speaker is None:
            inline_speech_asker_rows.append(speech_asker_row)
        else:
            inline_speech_asker_rows.append(
                replace(
                    speech_asker_row,
                    speaker=inline_speaker.label,
                    speaker_id=inline_speaker.speaker_id,
                )
            )
        mid_row_speaker = (
            None
            if is_chair_row
            else _build_mid_row_speaker(speech_asker_row, get_speaker_id)
        )
        if (
            mid_row_speaker is not None
            and mid_row_speaker.speaker_id != inline_speech_asker_rows[-1].speaker_id
        ):
            inline_speech_asker_rows.append(mid_row_speaker)
    return inline_speech_asker_rows


def read_nested_label_speakers(
    speech_asker_rows: list[SpeechAskerRow],
    get_speaker_id: Callable[[str], Optional[int]],
) -> list[SpeechAskerRow]:
    speaker_ids_in_report = {
        speech_asker_row.speaker_id
        for speech_asker_row in speech_asker_rows
        if speech_asker_row.speaker_id is not None
    }
    nested_speech_asker_rows: list[SpeechAskerRow] = []
    for speech_asker_row in speech_asker_rows:
        if (
            speech_asker_row.speaker is None
            or speech_asker_row.speaker_id is not None
            or (
                speech_asker_row.kind is not None
                and speech_asker_row.kind != SpeechKind.SPEECH
            )
        ):
            nested_speech_asker_rows.append(speech_asker_row)
            continue
        nested_name = get_nested_answering_for_name(speech_asker_row.speaker)
        speaker_id = None if nested_name is None else get_speaker_id(nested_name)
        if speaker_id in speaker_ids_in_report:
            speech_asker_row = replace(speech_asker_row, speaker_id=speaker_id)
        nested_speech_asker_rows.append(speech_asker_row)
    return nested_speech_asker_rows


def _build_participant_rows(
    speech_asker_rows: list[SpeechAskerRow],
) -> list[_ParticipantRow]:
    return [
        _ParticipantRow(
            speech_asker_row.ordinal,
            speech_asker_row.speaker,
            speech_asker_row.transcript,
            speech_asker_row.speaker_id,
            _get_person_key(speech_asker_row.speaker_id, speech_asker_row.speaker),
            isinstance(speech_asker_row, _InlineSplitRow),
        )
        for speech_asker_row in speech_asker_rows
        if speech_asker_row.speaker is not None
        and (
            speech_asker_row.kind is None or speech_asker_row.kind == SpeechKind.SPEECH
        )
    ]


def _get_kept_asker_candidates(
    asker_candidates: list[AskerCandidate],
) -> list[AskerCandidate]:
    kept_asker_candidates: list[AskerCandidate] = []
    kept_person_keys: set[Union[int, str]] = set()
    for asker_candidate in asker_candidates:
        person_key = _get_person_key(
            asker_candidate.speaker_id, asker_candidate.printed_name
        )
        if person_key in kept_person_keys:
            continue
        kept_person_keys.add(person_key)
        kept_asker_candidates.append(asker_candidate)
    return kept_asker_candidates


def _has_government_label_office(label: str) -> bool:
    label_office = get_label_office(label)
    if label_office is None:
        return False
    return is_government_office(label_office)


def _get_government_row_ordinals(
    participant_rows: list[_ParticipantRow], speaker_id_to_office: dict[int, Office]
) -> frozenset[int]:
    government_row_ordinals: set[int] = set()
    for participant_row in participant_rows:
        if _has_government_label_office(participant_row.label):
            government_row_ordinals.add(participant_row.ordinal)
            continue
        office = (
            None
            if participant_row.speaker_id is None
            else speaker_id_to_office.get(participant_row.speaker_id)
        )
        if office is not None and is_government_office(office.printed):
            government_row_ordinals.add(participant_row.ordinal)
    return frozenset(government_row_ordinals)


def _is_asking(transcript: str) -> bool:
    text = transcript.strip()
    if _ASKING_PATTERN.search(text):
        return True
    return (
        text.endswith(_QUESTION_MARK) and len(text.split()) <= _MAX_QUESTION_QUIP_WORDS
    )


def _get_called_question_ordinals(
    participant_rows: list[_ParticipantRow],
    asker_person_keys: frozenset[Union[int, str]],
) -> frozenset[int]:
    return frozenset(
        participant_row.ordinal
        for participant_row in participant_rows
        if not CHAIR_FORM_PATTERN.search(participant_row.label)
        and participant_row.person_key not in asker_person_keys
        and len(participant_row.transcript.split()) <= _MAX_CALLED_QUESTION_WORDS
        and _CALLED_QUESTION_PATTERN.search(participant_row.transcript)
        and not _is_asking(participant_row.transcript)
    )


def _get_question_ordinals(
    question_row_ordinals: frozenset[int], asker_candidates: list[AskerCandidate]
) -> frozenset[int]:
    candidate_ordinals = {
        asker_candidate.row_ordinal for asker_candidate in asker_candidates
    }
    reader_ordinals = {
        asker_candidate.reader_row_ordinal
        for asker_candidate in asker_candidates
        if asker_candidate.reader_row_ordinal is not None
    }
    return question_row_ordinals | candidate_ordinals | reader_ordinals


def _get_asker_role(asker_candidate: AskerCandidate) -> ParticipantRole:
    if (
        asker_candidate.source == ReportAskerSource.STOOD_IN_NAME_LINE
        or asker_candidate.reader_printed_name is not None
    ):
        return ParticipantRole.ABSENT_FILER
    return ParticipantRole.ASKER


def _build_asker_participants(
    kept_asker_candidates: list[AskerCandidate],
) -> list[ParticipantCandidate]:
    return [
        ParticipantCandidate(
            role=_get_asker_role(asker_candidate),
            role_source=ParticipantRoleSource.ASKER_RULES,
            first_ordinal=asker_candidate.row_ordinal,
            printed_name=asker_candidate.printed_name,
            speaker_id=asker_candidate.speaker_id,
        )
        for asker_candidate in kept_asker_candidates
    ]


def _build_reader_participants(
    kept_asker_candidates: list[AskerCandidate],
) -> list[ParticipantCandidate]:
    reader_participants: list[ParticipantCandidate] = []
    reader_person_keys: set[Union[int, str]] = set()
    for asker_candidate in kept_asker_candidates:
        if asker_candidate.reader_row_ordinal is None:
            continue
        if asker_candidate.reader_printed_name is None:
            continue
        person_key = _get_person_key(
            asker_candidate.reader_speaker_id, asker_candidate.reader_printed_name
        )
        if person_key in reader_person_keys:
            continue
        reader_person_keys.add(person_key)
        reader_participants.append(
            ParticipantCandidate(
                role=ParticipantRole.READER,
                role_source=ParticipantRoleSource.ASKER_RULES,
                first_ordinal=asker_candidate.reader_row_ordinal,
                printed_name=asker_candidate.reader_printed_name,
                speaker_id=asker_candidate.reader_speaker_id,
            )
        )
    return reader_participants


def _get_called_question_number(transcript: str) -> Optional[str]:
    match = _CALLED_QUESTION_PATTERN.search(transcript.strip())
    if match is None:
        return None
    return match.group("number")


def _build_other_role_participant(
    participant_row: _ParticipantRow,
    role: ParticipantRole,
    role_source: ParticipantRoleSource,
) -> ParticipantCandidate:
    return ParticipantCandidate(
        role=role,
        role_source=role_source,
        first_ordinal=participant_row.ordinal,
        printed_name=participant_row.label,
        speaker_id=participant_row.speaker_id,
    )


def _build_second_reader_participants(
    participant_rows: list[_ParticipantRow],
    reader_participants: list[ParticipantCandidate],
    question_ordinals: frozenset[int],
    first_answer_ordinal: Optional[int],
    held_person_keys: frozenset[Union[int, str]],
) -> list[ParticipantCandidate]:
    ordinal_to_transcript = {
        participant_row.ordinal: participant_row.transcript
        for participant_row in participant_rows
    }
    second_reader_participants: list[ParticipantCandidate] = []
    second_reader_person_keys = set(held_person_keys)
    for reader_participant in reader_participants:
        reader_transcript = ordinal_to_transcript.get(reader_participant.first_ordinal)
        called_number = (
            None
            if reader_transcript is None
            else _get_called_question_number(reader_transcript)
        )
        if called_number is None:
            continue
        for participant_row in participant_rows:
            if (
                participant_row.ordinal <= reader_participant.first_ordinal
                or participant_row.ordinal not in question_ordinals
                or participant_row.person_key in second_reader_person_keys
                or (
                    first_answer_ordinal is not None
                    and participant_row.ordinal >= first_answer_ordinal
                )
                or _get_called_question_number(participant_row.transcript)
                != called_number
            ):
                continue
            second_reader_person_keys.add(participant_row.person_key)
            second_reader_participants.append(
                _build_other_role_participant(
                    participant_row,
                    ParticipantRole.READER,
                    ParticipantRoleSource.QUESTION_NUMBER_CALL,
                )
            )
    return second_reader_participants


def _build_number_call_reader_participants(
    participant_rows: list[_ParticipantRow],
    called_question_ordinals: frozenset[int],
    chair_ordinals: frozenset[int],
    asker_participants: list[ParticipantCandidate],
    reader_participants: list[ParticipantCandidate],
    first_answer_ordinal: Optional[int],
    held_person_keys: frozenset[Union[int, str]],
) -> list[ParticipantCandidate]:
    if reader_participants:
        return []
    if not asker_participants:
        first_answer_participant_row = next(
            (
                participant_row
                for participant_row in participant_rows
                if participant_row.ordinal == first_answer_ordinal
            ),
            None,
        )
        if first_answer_participant_row is None or not _PROXY_PATTERN.search(
            first_answer_participant_row.transcript
        ):
            return []
    number_call_reader_participants: list[ParticipantCandidate] = []
    number_call_person_keys = set(held_person_keys)
    for participant_row in participant_rows:
        if (
            participant_row.ordinal not in called_question_ordinals
            or participant_row.ordinal in chair_ordinals
            or participant_row.person_key in number_call_person_keys
            or (
                first_answer_ordinal is not None
                and participant_row.ordinal >= first_answer_ordinal
            )
        ):
            continue
        number_call_person_keys.add(participant_row.person_key)
        number_call_reader_participants.append(
            _build_other_role_participant(
                participant_row,
                ParticipantRole.READER,
                ParticipantRoleSource.QUESTION_NUMBER_CALL,
            )
        )
    return number_call_reader_participants


def _get_reply_to_call_ordinals(
    participant_rows: list[_ParticipantRow],
) -> frozenset[int]:
    ordinal_to_participant_row = {
        participant_row.ordinal: participant_row for participant_row in participant_rows
    }
    reply_to_call_ordinals: set[int] = set()
    for participant_row in participant_rows:
        previous_participant_row = ordinal_to_participant_row.get(
            participant_row.ordinal - 1
        )
        if (
            previous_participant_row is not None
            and CHAIR_FORM_PATTERN.search(previous_participant_row.label)
            and _CHAIR_CALL_PATTERN.search(previous_participant_row.transcript.strip())
            and len(participant_row.transcript.split()) <= _MAX_REPLY_TO_CHAIR_WORDS
        ):
            reply_to_call_ordinals.add(participant_row.ordinal)
    return frozenset(reply_to_call_ordinals)


def _is_chair_name_call(transcript: str) -> bool:
    if len(transcript.split()) > _MAX_CHAIR_NAME_CALL_WORDS:
        return False
    return _CHAIR_NAME_CALL_PATTERN.search(transcript.strip()) is not None


def _get_office(
    speaker_id: int,
    speaker_id_to_label_office: dict[int, str],
    speaker_id_to_office: dict[int, Office],
) -> Optional[Office]:
    label_office = speaker_id_to_label_office.get(speaker_id)
    if label_office is not None:
        return Office(label_office, OfficeSource.LABEL_IN_REPORT)
    return speaker_id_to_office.get(speaker_id)


def _get_speaker_office_ids(
    participant_rows: list[_ParticipantRow],
    speaker_id_to_label_office: dict[int, str],
    speaker_id_to_office: dict[int, Office],
) -> frozenset[int]:
    speaker_ids: set[int] = set()
    for participant_row in participant_rows:
        if participant_row.speaker_id is None:
            continue
        office = _get_office(
            participant_row.speaker_id, speaker_id_to_label_office, speaker_id_to_office
        )
        if office is not None and _SPEAKER_OFFICE_PATTERN.search(office.printed):
            speaker_ids.add(participant_row.speaker_id)
    return frozenset(speaker_ids)


def _get_chair_ordinal_to_source(
    participant_rows: list[_ParticipantRow],
    speaker_office_ids: frozenset[int],
) -> dict[int, ParticipantRoleSource]:
    chair_speaker_ids = {
        participant_row.speaker_id
        for participant_row in participant_rows
        if participant_row.speaker_id is not None
        and CHAIR_FORM_PATTERN.search(participant_row.label)
    }
    chair_ordinal_to_source: dict[int, ParticipantRoleSource] = {}
    for participant_row in participant_rows:
        if CHAIR_FORM_PATTERN.search(participant_row.label):
            chair_ordinal_to_source[participant_row.ordinal] = (
                ParticipantRoleSource.CHAIR_LABEL
            )
            continue
        if participant_row.speaker_id in speaker_office_ids:
            chair_ordinal_to_source[participant_row.ordinal] = (
                ParticipantRoleSource.CHAIR_LABEL
            )
            continue
        if participant_row.speaker_id not in chair_speaker_ids:
            continue
        if _is_chair_name_call(participant_row.transcript):
            chair_ordinal_to_source[participant_row.ordinal] = (
                ParticipantRoleSource.CHAIR_NAME_CALL
            )
    return chair_ordinal_to_source


def _build_chair_participants(
    participant_rows: list[_ParticipantRow],
    chair_ordinal_to_source: dict[int, ParticipantRoleSource],
) -> list[ParticipantCandidate]:
    chair_participants: list[ParticipantCandidate] = []
    chair_person_keys: set[Union[int, str]] = set()
    for participant_row in participant_rows:
        role_source = chair_ordinal_to_source.get(participant_row.ordinal)
        if role_source is None:
            continue
        if participant_row.person_key in chair_person_keys:
            continue
        chair_person_keys.add(participant_row.person_key)
        chair_participants.append(
            ParticipantCandidate(
                role=ParticipantRole.CHAIR,
                role_source=role_source,
                first_ordinal=participant_row.ordinal,
                printed_name=participant_row.label,
                speaker_id=participant_row.speaker_id,
            )
        )
    return chair_participants


def _get_person_key_to_labels(
    participant_rows: list[_ParticipantRow],
) -> dict[Union[int, str], list[str]]:
    person_key_to_labels: dict[Union[int, str], list[str]] = {}
    for participant_row in participant_rows:
        labels = person_key_to_labels.setdefault(participant_row.person_key, [])
        if participant_row.label not in labels:
            labels.append(participant_row.label)
    return person_key_to_labels


def _get_answerer_source(
    labels: list[str],
    speaker_id: Optional[int],
    speaker_id_to_office: dict[int, Office],
) -> Optional[ParticipantRoleSource]:
    if any(_has_government_label_office(label) for label in labels):
        return ParticipantRoleSource.OFFICE_LABEL
    if speaker_id is None:
        return None
    office = speaker_id_to_office.get(speaker_id)
    if office is None or office.source == OfficeSource.PARLIAMENT_GUESS:
        return None
    if is_government_office(office.printed):
        return ParticipantRoleSource.OFFICE_ON_THE_DAY
    return None


def _get_answering_for_printed(labels: list[str]) -> Optional[str]:
    for label in labels:
        answering_for_printed = get_answering_for_printed(label)
        if answering_for_printed is not None:
            return answering_for_printed
    return None


def _build_answerer_participant(
    first_participant_row: _ParticipantRow,
    role_source: ParticipantRoleSource,
    labels: list[str],
) -> ParticipantCandidate:
    return ParticipantCandidate(
        role=ParticipantRole.ANSWERER,
        role_source=role_source,
        first_ordinal=first_participant_row.ordinal,
        printed_name=first_participant_row.label,
        speaker_id=first_participant_row.speaker_id,
        answering_for_printed=_get_answering_for_printed(labels),
    )


def _build_answerer_participants(
    eligible_participant_rows: list[_ParticipantRow],
    person_key_to_labels: dict[Union[int, str], list[str]],
    reader_person_keys: frozenset[Union[int, str]],
    speaker_id_to_office: dict[int, Office],
    first_question_ordinal: int,
) -> list[ParticipantCandidate]:
    person_key_to_first_participant_row: dict[Union[int, str], _ParticipantRow] = {}
    for eligible_participant_row in eligible_participant_rows:
        person_key_to_first_participant_row.setdefault(
            eligible_participant_row.person_key, eligible_participant_row
        )
    answerer_participants: list[ParticipantCandidate] = []
    for (
        person_key,
        first_participant_row,
    ) in person_key_to_first_participant_row.items():
        labels = person_key_to_labels[person_key]
        role_source = _get_answerer_source(
            labels, first_participant_row.speaker_id, speaker_id_to_office
        )
        if role_source is None:
            continue
        answerer_participants.append(
            _build_answerer_participant(first_participant_row, role_source, labels)
        )
    if answerer_participants:
        return answerer_participants
    position_participant_row = next(
        (
            eligible_participant_row
            for eligible_participant_row in eligible_participant_rows
            if eligible_participant_row.ordinal > first_question_ordinal
            and eligible_participant_row.person_key not in reader_person_keys
        ),
        None,
    )
    if position_participant_row is None:
        return []
    return [
        _build_answerer_participant(
            position_participant_row,
            ParticipantRoleSource.POSITION,
            person_key_to_labels[position_participant_row.person_key],
        )
    ]


def _is_minister_absent_before_any_answer(
    participant_rows: list[_ParticipantRow],
    chair_ordinal_to_source: dict[int, ParticipantRoleSource],
    answerer_participants: list[ParticipantCandidate],
) -> bool:
    absent_call_ordinals = [
        participant_row.ordinal
        for participant_row in participant_rows
        if participant_row.ordinal in chair_ordinal_to_source
        and _MINISTER_ABSENT_PATTERN.search(participant_row.transcript)
    ]
    return bool(absent_call_ordinals) and all(
        participant.first_ordinal > min(absent_call_ordinals)
        for participant in answerer_participants
    )


def _is_answering_row(
    participant_row: _ParticipantRow, previous_label: Optional[str]
) -> bool:
    text = participant_row.transcript.strip()
    word_count = len(text.split())
    if _PROCEDURAL_PATTERN.search(text) or _is_asking(text):
        return False
    if text.endswith(_EXCLAMATION_MARK) and word_count <= _MAX_EXCLAMATION_QUIP_WORDS:
        return False
    return not (
        word_count <= _MAX_REPLY_TO_CHAIR_WORDS
        and previous_label is not None
        and CHAIR_FORM_PATTERN.search(previous_label)
    )


def _is_substantive_row(
    participant_row: _ParticipantRow, previous_label: Optional[str]
) -> bool:
    text = participant_row.transcript.strip()
    if len(text.split()) >= _MIN_ANSWER_ROW_WORDS:
        return True
    return (
        _BARE_REPLY_PATTERN.search(text) is not None
        and previous_label is not None
        and not CHAIR_FORM_PATTERN.search(previous_label)
    )


def _is_answering_run(
    run: list[_ParticipantRow], ordinal_to_label: dict[int, str]
) -> bool:
    if any(
        _NON_ANSWER_PHRASE_PATTERN.search(run_participant_row.transcript)
        for run_participant_row in run
    ):
        return False
    if _EARLIER_QUESTION_PATTERN.search(run[0].transcript):
        return False
    if not all(
        _is_answering_row(
            run_participant_row, ordinal_to_label.get(run_participant_row.ordinal - 1)
        )
        for run_participant_row in run
    ):
        return False
    return any(
        _is_substantive_row(
            run_participant_row, ordinal_to_label.get(run_participant_row.ordinal - 1)
        )
        for run_participant_row in run
    )


def _has_answering_run(
    person_participant_rows: list[_ParticipantRow], ordinal_to_label: dict[int, str]
) -> bool:
    runs: list[list[_ParticipantRow]] = []
    for person_participant_row in person_participant_rows:
        if runs and runs[-1][-1].ordinal + 1 == person_participant_row.ordinal:
            runs[-1].append(person_participant_row)
        else:
            runs.append([person_participant_row])
    for run in runs:
        if any(
            _is_asking(run_participant_row.transcript) for run_participant_row in run
        ):
            return False
        if _is_answering_run(run, ordinal_to_label):
            return True
    return False


def _has_answering_candidate(
    answerer_participants: list[ParticipantCandidate],
    eligible_participant_rows: list[_ParticipantRow],
    ordinal_to_label: dict[int, str],
) -> bool:
    answerer_person_keys = {
        _get_person_key(participant.speaker_id, participant.printed_name)
        for participant in answerer_participants
    }
    return _has_answering_run(
        [
            eligible_participant_row
            for eligible_participant_row in eligible_participant_rows
            if eligible_participant_row.person_key in answerer_person_keys
            and not _LATE_ARRIVAL_APOLOGY_PATTERN.search(
                eligible_participant_row.transcript
            )
        ],
        ordinal_to_label,
    )


@dataclass(frozen=True)
class _AnswererSplit:
    kept_participants: list[ParticipantCandidate]
    dropped_person_keys: frozenset[Union[int, str]]


def _split_non_answering_holders(
    answerer_participants: list[ParticipantCandidate],
    eligible_participant_rows: list[_ParticipantRow],
    ordinal_to_label: dict[int, str],
) -> _AnswererSplit:
    kept_participants = answerer_participants[:1]
    dropped_person_keys: set[Union[int, str]] = set()
    for answerer_participant in answerer_participants[1:]:
        person_key = _get_person_key(
            answerer_participant.speaker_id, answerer_participant.printed_name
        )
        person_participant_rows = [
            eligible_participant_row
            for eligible_participant_row in eligible_participant_rows
            if eligible_participant_row.person_key == person_key
        ]
        if _has_answering_run(person_participant_rows, ordinal_to_label):
            kept_participants.append(answerer_participant)
        else:
            dropped_person_keys.add(person_key)
    return _AnswererSplit(kept_participants, frozenset(dropped_person_keys))


def _get_supplementary_person_keys(
    eligible_participant_rows: list[_ParticipantRow],
    dropped_person_keys: frozenset[Union[int, str]],
    first_answer_ordinal: Optional[int],
) -> frozenset[Union[int, str]]:
    if first_answer_ordinal is None:
        return frozenset()
    return frozenset(
        eligible_participant_row.person_key
        for eligible_participant_row in eligible_participant_rows
        if eligible_participant_row.person_key in dropped_person_keys
        and eligible_participant_row.ordinal > first_answer_ordinal
        and _is_asking(eligible_participant_row.transcript)
    )


def _is_called_by_name(participant_row: _ParticipantRow, chair_transcript: str) -> bool:
    name = _BRACKET_PATTERN.sub("", participant_row.label)
    for title in TITLE_PREFIXES:
        if name.startswith(title):
            name = name[len(title) :]
            break
    return name.strip().lower() in chair_transcript.lower()


def _is_reply_to_previous_row(
    participant_row: _ParticipantRow,
    previous_participant_row: Optional[_ParticipantRow],
    answerer_person_keys: frozenset[Union[int, str]],
) -> bool:
    if previous_participant_row is None:
        return False
    if CHAIR_FORM_PATTERN.search(previous_participant_row.label):
        return _is_called_by_name(participant_row, previous_participant_row.transcript)
    return (
        previous_participant_row.person_key in answerer_person_keys
        and previous_participant_row.transcript.strip().endswith(_QUESTION_MARK)
    )


def _is_procedural_row_text(transcript: str, is_reply_to_previous_row: bool) -> bool:
    text = transcript.strip()
    if _POINT_OF_ORDER_PATTERN.search(text):
        return True
    return (
        not is_reply_to_previous_row
        and len(text.split()) <= _MAX_INTERJECTION_WORDS
        and not text.endswith(_QUESTION_MARK)
        and not _is_asking(text)
    )


def _get_procedural_person_keys(
    participant_rows: list[_ParticipantRow],
    question_ordinals: frozenset[int],
    chair_ordinals: frozenset[int],
    answerer_person_keys: frozenset[Union[int, str]],
    first_answer_ordinal: Optional[int],
) -> frozenset[Union[int, str]]:
    if first_answer_ordinal is None:
        return frozenset()
    ordinal_to_participant_row = {
        participant_row.ordinal: participant_row for participant_row in participant_rows
    }
    person_key_to_is_procedural: dict[Union[int, str], bool] = {}
    for participant_row in participant_rows:
        if (
            participant_row.ordinal <= first_answer_ordinal
            or participant_row.ordinal in question_ordinals
            or participant_row.ordinal in chair_ordinals
        ):
            continue
        person_key_to_is_procedural[participant_row.person_key] = (
            person_key_to_is_procedural.get(participant_row.person_key, True)
            and _is_procedural_row_text(
                participant_row.transcript,
                _is_reply_to_previous_row(
                    participant_row,
                    ordinal_to_participant_row.get(participant_row.ordinal - 1),
                    answerer_person_keys,
                ),
            )
        )
    return frozenset(
        person_key
        for person_key, is_procedural in person_key_to_is_procedural.items()
        if is_procedural
    )


def _build_row_participant(
    participant_row: _ParticipantRow, report_roles: _ReportRoles
) -> Optional[ParticipantCandidate]:
    if participant_row.ordinal in report_roles.chair_ordinals:
        return None
    person_key = participant_row.person_key
    if participant_row.ordinal in report_roles.question_ordinals:
        if person_key in report_roles.asker_person_keys:
            return None
        if person_key in report_roles.reader_person_keys:
            return None
        if person_key in report_roles.answerer_person_keys:
            return None
        return _build_other_role_participant(
            participant_row, ParticipantRole.UNLABELLED, ParticipantRoleSource.NO_RULE
        )
    if _COLLECTIVE_LABEL_PATTERN.search(participant_row.label):
        return _build_other_role_participant(
            participant_row, ParticipantRole.UNLABELLED, ParticipantRoleSource.NO_RULE
        )
    if person_key in report_roles.answerer_person_keys:
        return None
    is_after_answer = (
        report_roles.first_answer_ordinal is not None
        and participant_row.ordinal > report_roles.first_answer_ordinal
    )
    if person_key in report_roles.dropped_person_keys:
        if person_key not in report_roles.supplementary_person_keys:
            return _build_other_role_participant(
                participant_row,
                ParticipantRole.UNLABELLED,
                ParticipantRoleSource.NO_RULE,
            )
        if not is_after_answer:
            return None
        return _build_other_role_participant(
            participant_row,
            ParticipantRole.SUPPLEMENTARY,
            ParticipantRoleSource.AFTER_ANSWER,
        )
    if person_key in report_roles.asker_person_keys:
        if not is_after_answer:
            return None
        return _build_other_role_participant(
            participant_row,
            ParticipantRole.ASKER_FOLLOW_UP,
            ParticipantRoleSource.AFTER_ANSWER,
        )
    if person_key in report_roles.reader_person_keys and not is_after_answer:
        return None
    if is_after_answer and person_key not in report_roles.procedural_person_keys:
        return _build_other_role_participant(
            participant_row,
            ParticipantRole.SUPPLEMENTARY,
            ParticipantRoleSource.AFTER_ANSWER,
        )
    return _build_other_role_participant(
        participant_row, ParticipantRole.UNLABELLED, ParticipantRoleSource.NO_RULE
    )


def _build_other_participants(
    participant_rows: list[_ParticipantRow], report_roles: _ReportRoles
) -> list[ParticipantCandidate]:
    other_participants: list[ParticipantCandidate] = []
    held_roles: set[tuple[ParticipantRole, Union[int, str]]] = set()
    for participant_row in participant_rows:
        participant = _build_row_participant(participant_row, report_roles)
        if participant is None:
            continue
        held_role = (participant.role, participant_row.person_key)
        if held_role in held_roles:
            continue
        held_roles.add(held_role)
        other_participants.append(participant)
    return other_participants


def _drop_unlabelled_of_role_holders(
    participants: list[ParticipantCandidate],
) -> list[ParticipantCandidate]:
    role_holder_person_keys = {
        _get_person_key(participant.speaker_id, participant.printed_name)
        for participant in participants
        if participant.role != ParticipantRole.UNLABELLED
    }
    return [
        participant
        for participant in participants
        if participant.role != ParticipantRole.UNLABELLED
        or _get_person_key(participant.speaker_id, participant.printed_name)
        not in role_holder_person_keys
    ]


def _get_speaker_id_to_label_office(
    participant_rows: list[_ParticipantRow],
) -> dict[int, str]:
    speaker_id_to_label_office: dict[int, str] = {}
    for participant_row in participant_rows:
        if participant_row.speaker_id is None:
            continue
        if participant_row.speaker_id in speaker_id_to_label_office:
            continue
        label_office = get_label_office(participant_row.label)
        if label_office is None:
            continue
        speaker_id_to_label_office[participant_row.speaker_id] = label_office
    return speaker_id_to_label_office


def _add_office_mark(
    participant: ParticipantCandidate,
    speaker_id_to_label_office: dict[int, str],
    speaker_id_to_office: dict[int, Office],
) -> ParticipantCandidate:
    if participant.speaker_id is not None:
        office = _get_office(
            participant.speaker_id, speaker_id_to_label_office, speaker_id_to_office
        )
    else:
        label_office = get_label_office(participant.printed_name)
        office = (
            None
            if label_office is None
            else Office(label_office, OfficeSource.LABEL_IN_REPORT)
        )
    if office is None:
        return participant
    return replace(
        participant,
        office_printed=office.printed,
        office_class=get_office_class(office.printed),
        office_source=office.source,
    )


def _get_first_answer_ordinal(
    eligible_participant_rows: list[_ParticipantRow],
    answerer_participants: list[ParticipantCandidate],
    answerer_person_keys: frozenset[Union[int, str]],
    first_question_ordinal: int,
) -> Optional[int]:
    return next(
        (
            eligible_participant_row.ordinal
            for eligible_participant_row in eligible_participant_rows
            if eligible_participant_row.ordinal > first_question_ordinal
            and eligible_participant_row.person_key in answerer_person_keys
        ),
        min(
            (participant.first_ordinal for participant in answerer_participants),
            default=None,
        ),
    )


def get_participants(
    title: str,
    speech_asker_rows: list[SpeechAskerRow],
    asker_candidates: list[AskerCandidate],
    question_row_ordinals: frozenset[int],
    speaker_id_to_office: dict[int, Office],
    report_version: ReportVersion,
) -> list[ParticipantCandidate]:
    if _STOOD_OVER_LIST_TITLE_PATTERN.search(title):
        return []
    participant_rows = _build_participant_rows(speech_asker_rows)
    kept_asker_candidates = _get_kept_asker_candidates(asker_candidates)
    asker_participants = _build_asker_participants(kept_asker_candidates)
    asker_person_keys = frozenset(
        _get_person_key(participant.speaker_id, participant.printed_name)
        for participant in asker_participants
    )
    called_question_ordinals = _get_called_question_ordinals(
        participant_rows, asker_person_keys
    )
    question_ordinals = _get_question_ordinals(
        (question_row_ordinals | called_question_ordinals)
        - _get_government_row_ordinals(participant_rows, speaker_id_to_office),
        asker_candidates,
    )
    if not question_ordinals:
        return []
    reader_participants = _build_reader_participants(kept_asker_candidates)
    speaker_id_to_label_office = _get_speaker_id_to_label_office(participant_rows)
    chair_ordinal_to_source = _get_chair_ordinal_to_source(
        participant_rows,
        _get_speaker_office_ids(
            participant_rows, speaker_id_to_label_office, speaker_id_to_office
        ),
    )
    chair_participants = _build_chair_participants(
        participant_rows, chair_ordinal_to_source
    )
    reader_person_keys = frozenset(
        _get_person_key(participant.speaker_id, participant.printed_name)
        for participant in reader_participants
    )
    first_question_ordinal = min(question_ordinals)
    eligible_participant_rows = [
        participant_row
        for participant_row in participant_rows
        if (
            participant_row.ordinal not in question_ordinals
            or participant_row.is_inline_split
        )
        and participant_row.ordinal not in chair_ordinal_to_source
        and participant_row.person_key not in asker_person_keys
        and not _COLLECTIVE_LABEL_PATTERN.search(participant_row.label)
    ]
    answerer_candidates = _build_answerer_participants(
        eligible_participant_rows,
        _get_person_key_to_labels(participant_rows),
        reader_person_keys,
        speaker_id_to_office,
        first_question_ordinal,
    )
    ordinal_to_label = {
        participant_row.ordinal: participant_row.label
        for participant_row in participant_rows
    }
    # NOTE: a member who speaks after the chair says the minister appears to be absent is not answering the question (report 39958). Only the older system prints such reports, and a later answering run keeps its answerer.
    if (
        report_version == ReportVersion.SPRS2
        and _is_minister_absent_before_any_answer(
            participant_rows, chair_ordinal_to_source, answerer_candidates
        )
        and not _has_answering_candidate(
            answerer_candidates, eligible_participant_rows, ordinal_to_label
        )
    ):
        answerer_candidates = []
    answerer_split = _split_non_answering_holders(
        answerer_candidates, eligible_participant_rows, ordinal_to_label
    )
    answerer_participants = answerer_split.kept_participants
    dropped_person_keys = answerer_split.dropped_person_keys
    answerer_person_keys = frozenset(
        _get_person_key(participant.speaker_id, participant.printed_name)
        for participant in answerer_participants
    )
    first_answer_ordinal = _get_first_answer_ordinal(
        eligible_participant_rows,
        answerer_participants,
        answerer_person_keys,
        first_question_ordinal,
    )
    number_call_reader_participants = _build_second_reader_participants(
        participant_rows,
        reader_participants,
        question_ordinals,
        first_answer_ordinal,
        asker_person_keys | reader_person_keys | answerer_person_keys,
    )
    number_call_reader_participants += _build_number_call_reader_participants(
        participant_rows,
        called_question_ordinals,
        frozenset(chair_ordinal_to_source),
        asker_participants,
        reader_participants,
        first_answer_ordinal,
        asker_person_keys | reader_person_keys | answerer_person_keys,
    )
    report_question_ordinals = question_ordinals | _get_reply_to_call_ordinals(
        participant_rows
    )
    report_roles = _ReportRoles(
        question_ordinals=report_question_ordinals,
        chair_ordinals=frozenset(chair_ordinal_to_source),
        asker_person_keys=asker_person_keys,
        reader_person_keys=reader_person_keys
        | frozenset(
            _get_person_key(participant.speaker_id, participant.printed_name)
            for participant in number_call_reader_participants
        ),
        answerer_person_keys=answerer_person_keys,
        dropped_person_keys=dropped_person_keys,
        supplementary_person_keys=_get_supplementary_person_keys(
            eligible_participant_rows, dropped_person_keys, first_answer_ordinal
        ),
        procedural_person_keys=_get_procedural_person_keys(
            participant_rows,
            report_question_ordinals,
            frozenset(chair_ordinal_to_source),
            answerer_person_keys,
            first_answer_ordinal,
        ),
        first_answer_ordinal=first_answer_ordinal,
    )
    return [
        _add_office_mark(participant, speaker_id_to_label_office, speaker_id_to_office)
        for participant in _drop_unlabelled_of_role_holders(
            [
                *asker_participants,
                *reader_participants,
                *number_call_reader_participants,
                *chair_participants,
                *answerer_participants,
                *_build_other_participants(participant_rows, report_roles),
            ]
        )
    ]


def build_report_participants(
    report_id: int, participant_candidates: list[ParticipantCandidate]
) -> list[ReportParticipant]:
    sorted_candidates = sorted(
        participant_candidates,
        key=lambda participant_candidate: (
            participant_candidate.first_ordinal,
            _ROLE_ORDER.index(participant_candidate.role),
        ),
    )
    return [
        ReportParticipant(
            ordinal=ordinal,
            role=participant_candidate.role,
            role_source=participant_candidate.role_source,
            first_ordinal=participant_candidate.first_ordinal,
            printed_name=participant_candidate.printed_name,
            answering_for_printed=participant_candidate.answering_for_printed,
            office_printed=participant_candidate.office_printed,
            office_class=participant_candidate.office_class,
            office_source=participant_candidate.office_source,
            report_id=report_id,
            speaker_id=participant_candidate.speaker_id,
        )
        for ordinal, participant_candidate in enumerate(sorted_candidates, start=1)
    ]


def _get_first_matching_row(
    speech_asker_rows: list[SpeechAskerRow], pattern: re.Pattern[str]
) -> Optional[SpeechAskerRow]:
    return next(
        (
            speech_asker_row
            for speech_asker_row in speech_asker_rows
            if pattern.search(speech_asker_row.transcript)
        ),
        None,
    )


def _build_correction_state(
    title: str, speech_asker_rows: list[SpeechAskerRow]
) -> Optional[QuestionStateCandidate]:
    if _CORRECTION_TITLE_PATTERN.search(title):
        return QuestionStateCandidate(QuestionState.CORRECTION, title, None)
    correction_speech_asker_row = _get_first_matching_row(
        [
            speech_asker_row
            for speech_asker_row in speech_asker_rows
            if not _STANDING_ORDER_PATTERN.search(speech_asker_row.transcript)
            and not _ABSENT_WHEN_CALLED_PATTERN.search(speech_asker_row.transcript)
        ],
        _CORRECTION_ROW_PATTERN,
    )
    if correction_speech_asker_row is None:
        return None
    return QuestionStateCandidate(
        QuestionState.CORRECTION,
        correction_speech_asker_row.transcript,
        correction_speech_asker_row.ordinal,
    )


def get_not_a_question_state(
    title: str,
    speech_asker_rows: list[SpeechAskerRow],
    asker_candidates: list[AskerCandidate],
    question_row_ordinals: frozenset[int],
) -> Optional[QuestionStateCandidate]:
    if asker_candidates or not speech_asker_rows:
        return None
    if _build_correction_state(title, speech_asker_rows) is not None:
        return None
    if (
        _get_first_matching_row(speech_asker_rows, _ABSENT_WHEN_CALLED_PATTERN)
        is not None
    ):
        return None
    is_non_question_title = _NOT_A_QUESTION_TITLE_PATTERN.search(title) is not None
    if not is_non_question_title and question_row_ordinals:
        return None
    return QuestionStateCandidate(QuestionState.NOT_A_QUESTION, title, None)


def _has_asker_and_no_answerer(
    participant_candidates: list[ParticipantCandidate],
) -> bool:
    roles = {
        participant_candidate.role for participant_candidate in participant_candidates
    }
    if ParticipantRole.ANSWERER in roles:
        return False
    return ParticipantRole.ASKER in roles or ParticipantRole.ABSENT_FILER in roles


def _build_supplied_in_absence_state(
    speech_asker_rows: list[SpeechAskerRow],
    supplied_speech_asker_row: SpeechAskerRow,
) -> QuestionStateCandidate:
    not_asked_aloud_speech_asker_row = _get_first_matching_row(
        [
            speech_asker_row
            for speech_asker_row in speech_asker_rows
            if speech_asker_row.ordinal < supplied_speech_asker_row.ordinal
        ],
        _NOT_ASKED_ALOUD_PATTERN,
    )
    if not_asked_aloud_speech_asker_row is None:
        not_asked_aloud_speech_asker_row = supplied_speech_asker_row
    return QuestionStateCandidate(
        QuestionState.NOT_ASKED_ALOUD,
        not_asked_aloud_speech_asker_row.transcript,
        not_asked_aloud_speech_asker_row.ordinal,
    )


def get_question_states(
    title: str,
    speech_asker_rows: list[SpeechAskerRow],
    participant_candidates: list[ParticipantCandidate],
) -> list[QuestionStateCandidate]:
    question_states: list[QuestionStateCandidate] = []
    correction_state = _build_correction_state(title, speech_asker_rows)
    if correction_state is not None:
        question_states.append(correction_state)
    urgent_speech_asker_row = _get_first_matching_row(
        speech_asker_rows, _PRIVATE_NOTICE_PATTERN
    ) or _get_first_matching_row(speech_asker_rows, _URGENT_LEAVE_PATTERN)
    if urgent_speech_asker_row is not None:
        question_states.append(
            QuestionStateCandidate(
                QuestionState.URGENT,
                urgent_speech_asker_row.transcript,
                urgent_speech_asker_row.ordinal,
            )
        )
    if _STOOD_OVER_LIST_TITLE_PATTERN.search(title):
        question_states.append(
            QuestionStateCandidate(QuestionState.NOT_ASKED_ALOUD, title, None)
        )
        return question_states
    absent_when_called_speech_asker_row = _get_first_matching_row(
        speech_asker_rows, _ABSENT_WHEN_CALLED_PATTERN
    )
    if absent_when_called_speech_asker_row is not None:
        question_states.append(
            QuestionStateCandidate(
                QuestionState.NOT_ASKED_ALOUD,
                absent_when_called_speech_asker_row.transcript,
                absent_when_called_speech_asker_row.ordinal,
            )
        )
        return question_states
    supplied_in_absence_speech_asker_row = _get_first_matching_row(
        speech_asker_rows, _SUPPLIED_IN_ABSENCE_PATTERN
    )
    if supplied_in_absence_speech_asker_row is not None:
        question_states.append(
            _build_supplied_in_absence_state(
                speech_asker_rows, supplied_in_absence_speech_asker_row
            )
        )
        return question_states
    if not _has_asker_and_no_answerer(participant_candidates):
        return question_states
    not_asked_aloud_speech_asker_row = _get_first_matching_row(
        speech_asker_rows, _NOT_ASKED_ALOUD_PATTERN
    )
    if not_asked_aloud_speech_asker_row is not None:
        question_states.append(
            QuestionStateCandidate(
                QuestionState.NOT_ASKED_ALOUD,
                not_asked_aloud_speech_asker_row.transcript,
                not_asked_aloud_speech_asker_row.ordinal,
            )
        )
    return question_states


def build_report_question_states(
    report_id: int, question_state_candidates: list[QuestionStateCandidate]
) -> list[ReportQuestionState]:
    return [
        ReportQuestionState(
            state=question_state_candidate.state,
            printed_text=question_state_candidate.printed_text,
            first_ordinal=question_state_candidate.first_ordinal,
            report_id=report_id,
        )
        for question_state_candidate in question_state_candidates
    ]
