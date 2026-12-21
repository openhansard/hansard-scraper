from dataclasses import dataclass
from datetime import datetime
from typing import Iterable, Optional, Sequence

from sqlalchemy import not_, or_, text
from sqlmodel import Session, col, delete, func, select

from database.report import Report
from database.speech import Speech
from enums import ColumnNote, ReportType, SpeechKind
from utils.column_numbers import SpeechColumnNote
from utils.speech_language_note import SpeechLanguageNoteChange
from utils.speech_update import SpeechUpdate
from utils.text import TextChange

_STREAM_BATCH = 10_000
_BYTE_ORDER_COLLATION = "C"


@dataclass(frozen=True)
class SpeechRow:
    id: int
    ordinal: int
    speaker: Optional[str]
    transcript: str
    report_id: int
    speaker_id: Optional[int]


@dataclass(frozen=True)
class SpeechKindRow:
    id: int
    speaker: Optional[str]
    transcript: str
    kind: Optional[SpeechKind]
    speaker_id: Optional[int]


@dataclass(frozen=True)
class SpeechOrdinalLabelRow:
    report_id: int
    speaker_id: int
    ordinal: int
    speaker: Optional[str]


@dataclass(frozen=True)
class SpeechOrdinalKindRow:
    report_id: int
    ordinal: int
    kind: Optional[SpeechKind]
    speaker: Optional[str]
    speaker_id: Optional[int]
    transcript: str


@dataclass(frozen=True)
class SpeechOrdinalTranscriptRow:
    report_id: int
    ordinal: int
    transcript: str


@dataclass(frozen=True)
class SpeechSpeakerRow:
    id: int
    speaker: Optional[str]
    parliament_number: int
    sitting_date: datetime


@dataclass(frozen=True)
class SpeechSpeakerIdRow:
    id: int
    speaker_id: Optional[int]


@dataclass(frozen=True)
class SpeechReportTypeRow:
    speaker: str
    report_type: str
    parliament_number: int


@dataclass(frozen=True)
class SpeechLinkRow:
    report_id: int
    ordinal: int
    speaker: Optional[str]
    speaker_id: int
    transcript: str


@dataclass(frozen=True)
class SpeechTranscriptRow:
    id: int
    transcript: str


@dataclass(frozen=True)
class SpeechCitationRow:
    report_id: int
    ordinal: int
    transcript: str


@dataclass(frozen=True)
class SpeechLabelRow:
    id: int
    speaker: str


@dataclass(frozen=True)
class SpeechLinkedLabelRow:
    report_id: int
    speaker: Optional[str]
    speaker_id: Optional[int]


@dataclass(frozen=True)
class SpeechColumnRow:
    id: int
    report_id: int
    speaker: Optional[str]
    transcript: str
    column_start: Optional[int]
    column_note: Optional[ColumnNote]
    column_suggested: Optional[int]


@dataclass(frozen=True)
class SpeechAskerRow:
    id: int
    report_id: int
    ordinal: int
    speaker: Optional[str]
    transcript: str
    kind: Optional[SpeechKind]
    speaker_id: Optional[int]


@dataclass(frozen=True)
class SpeechSittingDateLabelRow:
    sitting_date: datetime
    report_id: int
    ordinal: int
    speaker_id: int
    speaker: str


@dataclass(frozen=True)
class SpeechParliamentLabelRow:
    parliament_number: int
    speaker_id: int
    speaker: str
    report_count: int


@dataclass(frozen=True)
class SpeechParseRow:
    id: int
    report_id: int
    ordinal: int
    speaker: Optional[str]
    transcript: str
    kind: Optional[SpeechKind]
    speaker_id: Optional[int]
    language_note: Optional[str]


@dataclass(frozen=True, slots=True)
class SpeechFrameRow:
    id: int
    parliament_number: int


@dataclass(frozen=True)
class SpeechSnapshotRow:
    id: int
    report_id: int
    hansard_report_id: str
    html_file_name: Optional[str]
    report_version: str
    report_type: str
    parliament_number: int
    sitting_date: datetime
    title: str
    ordinal: int
    speaker: Optional[str]
    speaker_id: Optional[int]
    kind: Optional[SpeechKind]
    transcript: str


@dataclass(frozen=True)
class SpeakerStringCount:
    speaker: str
    row_count: int


class CRUDSpeech:
    def __init__(self, session: Session):
        self.session = session

    def create_many(self, speeches: list[Speech]) -> None:
        self.session.add_all(speeches)
        self.session.commit()

    def add_many(self, speeches: list[Speech]) -> None:
        self.session.add_all(speeches)
        self.session.flush()

    def get_distinct_report_ids(self) -> set[int]:
        statement = select(Speech.report_id).distinct()
        return set(self.session.exec(statement).all())

    def get_report_type_rows_by_speaker_not_null(self) -> list[SpeechReportTypeRow]:
        statement = (
            select(Speech.speaker, Report.report_type, Report.parliament_number)
            .join(Report, Report.id == Speech.report_id)
            .where(Speech.speaker.is_not(None))
        )
        return [SpeechReportTypeRow(*row) for row in self.session.exec(statement).all()]

    def get_speaker_rows_by_speaker_id_null(self) -> Iterable[SpeechSpeakerRow]:
        statement = (
            select(
                Speech.id, Speech.speaker, Report.parliament_number, Report.sitting_date
            )
            .join(Report)
            .where(col(Speech.speaker_id).is_(None))
            .execution_options(yield_per=_STREAM_BATCH)
        )
        return (SpeechSpeakerRow(*row) for row in self.session.exec(statement))

    def get_speaker_rows_by_report_ids_and_speaker_id_null(
        self, report_ids: list[int]
    ) -> list[SpeechSpeakerRow]:
        statement = (
            select(
                Speech.id, Speech.speaker, Report.parliament_number, Report.sitting_date
            )
            .join(Report)
            .where(col(Speech.report_id).in_(report_ids))
            .where(col(Speech.speaker_id).is_(None))
        )
        return [SpeechSpeakerRow(*row) for row in self.session.exec(statement).all()]

    def get_link_rows_by_speaker_id_not_null(self) -> Iterable[SpeechLinkRow]:
        statement = (
            select(
                Speech.report_id,
                Speech.ordinal,
                Speech.speaker,
                Speech.speaker_id,
                Speech.transcript,
            )
            .where(col(Speech.speaker_id).is_not(None))
            .order_by(Speech.report_id, Speech.ordinal)
            .execution_options(yield_per=_STREAM_BATCH)
        )
        return (SpeechLinkRow(*row) for row in self.session.exec(statement))

    def get_frame_rows_by_speaker_id_not_null(self) -> Iterable[SpeechFrameRow]:
        statement = (
            select(Speech.id, Report.parliament_number)
            .join(Report, Report.id == Speech.report_id)
            .where(col(Speech.speaker_id).is_not(None))
            .order_by(
                Report.parliament_number,
                col(Report.report_version).collate(_BYTE_ORDER_COLLATION),
                col(Report.report_type).collate(_BYTE_ORDER_COLLATION),
                Report.sitting_date,
                col(Report.report_id).collate(_BYTE_ORDER_COLLATION),
                Speech.ordinal,
                Speech.id,
            )
            .execution_options(yield_per=_STREAM_BATCH)
        )
        return (SpeechFrameRow(*row) for row in self.session.exec(statement))

    def get_speaker_counts_by_speaker_id_null_and_speaker_not_null(
        self,
    ) -> list[SpeakerStringCount]:
        statement = (
            select(Speech.speaker, func.count())
            .where(col(Speech.speaker_id).is_(None))
            .where(col(Speech.speaker).is_not(None))
            .group_by(Speech.speaker)
        )
        return [SpeakerStringCount(*row) for row in self.session.exec(statement).all()]

    def get_report_ids_by_speaker_id_null_and_speaker_regex(
        self, pattern: str
    ) -> list[int]:
        statement = (
            select(Speech.report_id)
            .distinct()
            .where(col(Speech.speaker_id).is_(None))
            .where(Speech.speaker.regexp_match(pattern, flags="i"))
        )
        return list(self.session.exec(statement).all())

    def get_report_ids_by_transcript_regex(self, pattern: str) -> list[int]:
        statement = (
            select(Speech.report_id)
            .distinct()
            .where(col(Speech.transcript).regexp_match(pattern))
        )
        return list(self.session.exec(statement).all())

    def get_report_ids_by_report_ids_and_transcript_regex_and_transcript_not_regexes(
        self,
        report_ids: list[int],
        pattern: str,
        not_patterns: tuple[str, ...],
    ) -> list[int]:
        statement = (
            select(Speech.report_id)
            .distinct()
            .where(col(Speech.report_id).in_(report_ids))
            .where(col(Speech.transcript).regexp_match(pattern, flags="i"))
        )
        for not_pattern in not_patterns:
            statement = statement.where(
                not_(col(Speech.transcript).regexp_match(not_pattern, flags="i"))
            )
        return list(self.session.exec(statement).all())

    def get_report_ids_by_report_types_and_transcript_ilike_and_transcript_regex_and_transcript_not_regexes(
        self,
        report_types: tuple[ReportType, ...],
        phrase: str,
        pattern: str,
        not_patterns: tuple[str, ...],
    ) -> list[int]:
        # NOTE: the cheap ILIKE goes first so Postgres runs the regex only on rows holding the phrase
        statement = (
            select(Speech.report_id)
            .distinct()
            .where(col(Speech.report_type).in_(report_types))
            .where(col(Speech.transcript).ilike(f"%{phrase}%"))
            .where(col(Speech.transcript).regexp_match(pattern, flags="i"))
        )
        for not_pattern in not_patterns:
            statement = statement.where(
                not_(col(Speech.transcript).regexp_match(not_pattern, flags="i"))
            )
        return list(self.session.exec(statement).all())

    def get_report_ids_by_report_ids_and_transcript_ilike_and_transcript_regex_and_transcript_not_regexes(
        self,
        report_ids: list[int],
        phrase: str,
        pattern: str,
        not_patterns: tuple[str, ...],
    ) -> list[int]:
        # NOTE: the cheap ILIKE goes first so Postgres runs the regex only on rows holding the phrase
        statement = (
            select(Speech.report_id)
            .distinct()
            .where(col(Speech.report_id).in_(report_ids))
            .where(col(Speech.transcript).ilike(f"%{phrase}%"))
            .where(col(Speech.transcript).regexp_match(pattern, flags="i"))
        )
        for not_pattern in not_patterns:
            statement = statement.where(
                not_(col(Speech.transcript).regexp_match(not_pattern, flags="i"))
            )
        return list(self.session.exec(statement).all())

    def get_report_ids_by_report_ids_and_speaker_id_null_and_speaker_regex(
        self, report_ids: list[int], pattern: str
    ) -> list[int]:
        statement = (
            select(Speech.report_id)
            .distinct()
            .where(col(Speech.report_id).in_(report_ids))
            .where(col(Speech.speaker_id).is_(None))
            .where(col(Speech.speaker).regexp_match(pattern, flags="i"))
        )
        return list(self.session.exec(statement).all())

    def get_kind_rows_by_report_id(self, report_id: int) -> list[SpeechKindRow]:
        statement = (
            select(
                Speech.id,
                Speech.speaker,
                Speech.transcript,
                Speech.kind,
                Speech.speaker_id,
            )
            .where(Speech.report_id == report_id)
            .order_by(Speech.ordinal)
        )
        return [SpeechKindRow(*row) for row in self.session.exec(statement).all()]

    def get_rows_by_report_ids(self, report_ids: list[int]) -> list[SpeechRow]:
        statement = (
            select(
                Speech.id,
                Speech.ordinal,
                Speech.speaker,
                Speech.transcript,
                Speech.report_id,
                Speech.speaker_id,
            )
            .where(col(Speech.report_id).in_(report_ids))
            .order_by(Speech.report_id, Speech.ordinal)
        )
        return [SpeechRow(*row) for row in self.session.exec(statement).all()]

    def get_ordinal_kind_rows_by_report_ids(
        self, report_ids: list[int]
    ) -> list[SpeechOrdinalKindRow]:
        statement = (
            select(
                Speech.report_id,
                Speech.ordinal,
                Speech.kind,
                Speech.speaker,
                Speech.speaker_id,
                Speech.transcript,
            )
            .where(col(Speech.report_id).in_(report_ids))
            .order_by(Speech.report_id, Speech.ordinal)
        )
        return [
            SpeechOrdinalKindRow(*row) for row in self.session.exec(statement).all()
        ]

    def get_ordinal_label_rows_by_report_ids_and_kind_and_speaker_id_not_null(
        self, report_ids: list[int], kind: SpeechKind
    ) -> list[SpeechOrdinalLabelRow]:
        statement = (
            select(Speech.report_id, Speech.speaker_id, Speech.ordinal, Speech.speaker)
            .where(col(Speech.report_id).in_(report_ids))
            .where(Speech.kind == kind)
            .where(col(Speech.speaker_id).is_not(None))
            .order_by(Speech.report_id, Speech.ordinal)
        )
        return [
            SpeechOrdinalLabelRow(*row) for row in self.session.exec(statement).all()
        ]

    def get_ordinal_transcript_rows_by_report_ids_and_kinds_and_transcript_regex_and_transcript_not_regexes(
        self,
        report_ids: list[int],
        kinds: tuple[SpeechKind, ...],
        pattern: str,
        not_patterns: tuple[str, ...],
    ) -> list[SpeechOrdinalTranscriptRow]:
        statement = (
            select(Speech.report_id, Speech.ordinal, Speech.transcript)
            .where(col(Speech.report_id).in_(report_ids))
            .where(col(Speech.kind).in_(kinds))
            .where(col(Speech.transcript).regexp_match(pattern, flags="i"))
            .order_by(Speech.report_id, Speech.ordinal)
        )
        for not_pattern in not_patterns:
            statement = statement.where(
                not_(col(Speech.transcript).regexp_match(not_pattern, flags="i"))
            )
        return [
            SpeechOrdinalTranscriptRow(*row)
            for row in self.session.exec(statement).all()
        ]

    def get_parse_rows_by_report_ids(
        self, report_ids: list[int]
    ) -> list[SpeechParseRow]:
        statement = (
            select(
                Speech.id,
                Speech.report_id,
                Speech.ordinal,
                Speech.speaker,
                Speech.transcript,
                Speech.kind,
                Speech.speaker_id,
                Speech.language_note,
            )
            .where(col(Speech.report_id).in_(report_ids))
            .order_by(Speech.report_id, Speech.ordinal, Speech.id)
        )
        return [SpeechParseRow(*row) for row in self.session.exec(statement).all()]

    def get_snapshot_rows_by_ids(
        self, speech_ids: list[int]
    ) -> list[SpeechSnapshotRow]:
        statement = (
            select(
                Speech.id,
                Speech.report_id,
                Report.report_id,
                Report.html_file_name,
                Report.report_version,
                Report.report_type,
                Report.parliament_number,
                Report.sitting_date,
                Report.title,
                Speech.ordinal,
                Speech.speaker,
                Speech.speaker_id,
                Speech.kind,
                Speech.transcript,
            )
            .join(Report, Report.id == Speech.report_id)
            .where(col(Speech.id).in_(speech_ids))
            .order_by(Speech.id)
        )
        return [SpeechSnapshotRow(*row) for row in self.session.exec(statement).all()]

    def get_column_rows_by_report_ids(
        self, report_ids: list[int]
    ) -> list[SpeechColumnRow]:
        statement = (
            select(
                Speech.id,
                Speech.report_id,
                Speech.speaker,
                Speech.transcript,
                Speech.column_start,
                Speech.column_note,
                Speech.column_suggested,
            )
            .where(col(Speech.report_id).in_(report_ids))
            .order_by(Speech.report_id, Speech.ordinal)
        )
        return [SpeechColumnRow(*row) for row in self.session.exec(statement).all()]

    def get_asker_rows_by_report_ids(
        self, report_ids: list[int]
    ) -> list[SpeechAskerRow]:
        statement = (
            select(
                Speech.id,
                Speech.report_id,
                Speech.ordinal,
                Speech.speaker,
                Speech.transcript,
                Speech.kind,
                Speech.speaker_id,
            )
            .where(col(Speech.report_id).in_(report_ids))
            .order_by(Speech.report_id, Speech.ordinal)
        )
        return [SpeechAskerRow(*row) for row in self.session.exec(statement).all()]

    def get_label_rows_by_sitting_dates_and_speaker_id_not_null_and_speaker_not_null(
        self, sitting_dates: list[datetime]
    ) -> list[SpeechSittingDateLabelRow]:
        statement = (
            select(
                Report.sitting_date,
                Speech.report_id,
                Speech.ordinal,
                Speech.speaker_id,
                Speech.speaker,
            )
            .join(Report)
            .where(col(Report.sitting_date).in_(sitting_dates))
            .where(col(Speech.speaker_id).is_not(None))
            .where(col(Speech.speaker).is_not(None))
            .distinct(Report.sitting_date, Speech.speaker_id, Speech.speaker)
            .order_by(
                Report.sitting_date,
                Speech.speaker_id,
                Speech.speaker,
                Speech.report_id,
                Speech.ordinal,
            )
        )
        return [
            SpeechSittingDateLabelRow(*row)
            for row in self.session.exec(statement).all()
        ]

    def get_label_rows_by_parliament_numbers_and_report_types_and_speaker_id_not_null_and_speaker_not_null(
        self, parliament_numbers: list[int], report_types: Sequence[str]
    ) -> list[SpeechParliamentLabelRow]:
        statement = (
            select(
                Report.parliament_number,
                Speech.speaker_id,
                Speech.speaker,
                func.count(col(Speech.report_id).distinct()),
            )
            .join(Report)
            .where(col(Report.parliament_number).in_(parliament_numbers))
            .where(col(Report.report_type).in_(report_types))
            .where(col(Speech.speaker_id).is_not(None))
            .where(col(Speech.speaker).is_not(None))
            .group_by(Report.parliament_number, Speech.speaker_id, Speech.speaker)
        )
        return [
            SpeechParliamentLabelRow(*row) for row in self.session.exec(statement).all()
        ]

    def get_transcript_rows_by_transcript_regex(
        self, pattern: str
    ) -> list[SpeechTranscriptRow]:
        statement = (
            select(Speech.id, Speech.transcript)
            .where(col(Speech.transcript).regexp_match(pattern))
            .order_by(Speech.id)
        )
        return [SpeechTranscriptRow(*row) for row in self.session.exec(statement).all()]

    def get_citation_rows_by_transcript_ilike_patterns(
        self, patterns: Sequence[str]
    ) -> list[SpeechCitationRow]:
        statement = (
            select(Speech.report_id, Speech.ordinal, Speech.transcript)
            .where(
                or_(*[col(Speech.transcript).ilike(pattern) for pattern in patterns])
            )
            .order_by(Speech.report_id, Speech.ordinal)
        )
        return [SpeechCitationRow(*row) for row in self.session.exec(statement).all()]

    def get_citation_rows_by_report_ids(
        self, report_ids: Sequence[int]
    ) -> list[SpeechCitationRow]:
        statement = (
            select(Speech.report_id, Speech.ordinal, Speech.transcript)
            .where(col(Speech.report_id).in_(report_ids))
            .order_by(col(Speech.report_id), col(Speech.ordinal))
        )
        return [SpeechCitationRow(*row) for row in self.session.exec(statement).all()]

    def get_citation_rows_by_transcript_regex(
        self, pattern: str
    ) -> list[SpeechCitationRow]:
        statement = (
            select(Speech.report_id, Speech.ordinal, Speech.transcript)
            .where(col(Speech.transcript).regexp_match(pattern, flags="i"))
            .order_by(col(Speech.report_id), col(Speech.ordinal))
        )
        return [SpeechCitationRow(*row) for row in self.session.exec(statement).all()]

    def get_transcript_rows_by_speaker_id_null_and_kind(
        self, kind: SpeechKind
    ) -> list[SpeechTranscriptRow]:
        statement = (
            select(Speech.id, Speech.transcript)
            .where(col(Speech.speaker_id).is_(None))
            .where(Speech.kind == kind)
            .order_by(Speech.id)
        )
        return [SpeechTranscriptRow(*row) for row in self.session.exec(statement).all()]

    def get_label_rows_by_speaker_regex(self, pattern: str) -> list[SpeechLabelRow]:
        statement = (
            select(Speech.id, Speech.speaker)
            .where(col(Speech.speaker).regexp_match(pattern))
            .order_by(Speech.id)
        )
        return [SpeechLabelRow(*row) for row in self.session.exec(statement).all()]

    def get_linked_label_rows_by_speaker_id_not_null_and_speaker_regex(
        self, pattern: str
    ) -> list[SpeechLinkedLabelRow]:
        statement = (
            select(Speech.report_id, Speech.speaker, Speech.speaker_id)
            .where(col(Speech.speaker_id).is_not(None))
            .where(col(Speech.speaker).regexp_match(pattern, flags="i"))
        )
        return [
            SpeechLinkedLabelRow(*row) for row in self.session.exec(statement).all()
        ]

    def set_speakers_bulk_by_speaker(self, text_changes: list[TextChange]) -> int:
        if not text_changes:
            return 0

        # NOTE: a row whose label is no longer the before text is left alone and not counted.
        update_result = self.session.execute(
            text(
                "UPDATE speech SET speaker = v.after "
                "FROM UNNEST(CAST(:ids AS integer[]), CAST(:befores AS text[]), CAST(:afters AS text[])) AS v(id, before, after) "
                "WHERE speech.id = v.id AND speech.speaker = v.before"
            ),
            {
                "ids": [text_change.id for text_change in text_changes],
                "befores": [text_change.before for text_change in text_changes],
                "afters": [text_change.after for text_change in text_changes],
            },
        )

        return update_result.rowcount

    def set_transcripts_bulk_by_transcript(self, text_changes: list[TextChange]) -> int:
        if not text_changes:
            return 0

        # NOTE: a row whose transcript is no longer the before text is left alone and not counted.
        update_result = self.session.execute(
            text(
                "UPDATE speech SET transcript = v.after "
                "FROM UNNEST(CAST(:ids AS integer[]), CAST(:befores AS text[]), CAST(:afters AS text[])) AS v(id, before, after) "
                "WHERE speech.id = v.id AND speech.transcript = v.before"
            ),
            {
                "ids": [text_change.id for text_change in text_changes],
                "befores": [text_change.before for text_change in text_changes],
                "afters": [text_change.after for text_change in text_changes],
            },
        )

        return update_result.rowcount

    def set_language_notes_bulk_by_ordinal_and_speaker_and_transcript(
        self, language_note_changes: list[SpeechLanguageNoteChange]
    ) -> int:
        if not language_note_changes:
            return 0

        # NOTE: a row whose ordinal, label or transcript is no longer the paired one is left alone and not counted.
        update_result = self.session.execute(
            text(
                "UPDATE speech SET language_note = v.language_note "
                "FROM UNNEST(CAST(:ids AS integer[]), CAST(:ordinals AS integer[]), CAST(:speakers AS text[]), "
                "CAST(:transcripts AS text[]), CAST(:language_notes AS text[])) AS v(id, ordinal, speaker, transcript, language_note) "
                "WHERE speech.id = v.id AND speech.ordinal = v.ordinal AND speech.speaker IS NOT DISTINCT FROM v.speaker "
                "AND speech.transcript = v.transcript"
            ),
            {
                "ids": [
                    language_note_change.id
                    for language_note_change in language_note_changes
                ],
                "ordinals": [
                    language_note_change.ordinal
                    for language_note_change in language_note_changes
                ],
                "speakers": [
                    language_note_change.speaker
                    for language_note_change in language_note_changes
                ],
                "transcripts": [
                    language_note_change.transcript
                    for language_note_change in language_note_changes
                ],
                "language_notes": [
                    language_note_change.language_note
                    for language_note_change in language_note_changes
                ],
            },
        )

        return update_result.rowcount

    def get_speaker_id_rows_by_ids_for_update(
        self, speech_ids: list[int]
    ) -> list[SpeechSpeakerIdRow]:
        statement = (
            select(Speech.id, Speech.speaker_id)
            .where(col(Speech.id).in_(speech_ids))
            .with_for_update()
        )
        return [SpeechSpeakerIdRow(*row) for row in self.session.exec(statement).all()]

    def delete_by_report_ids(self, report_ids: list[int]) -> int:
        statement = delete(Speech).where(col(Speech.report_id).in_(report_ids))

        return self.session.exec(statement).rowcount

    def delete_by_ids(self, speech_ids: list[int]) -> int:
        statement = delete(Speech).where(col(Speech.id).in_(speech_ids))

        return self.session.exec(statement).rowcount

    def update_many(self, speech_updates: list[SpeechUpdate]) -> int:
        if not speech_updates:
            return 0

        update_result = self.session.execute(
            text(
                "UPDATE speech SET ordinal = v.ordinal, speaker = v.speaker, transcript = v.transcript, kind = v.kind, speaker_id = v.speaker_id, "
                "language_note = v.language_note "
                "FROM UNNEST(CAST(:ids AS integer[]), CAST(:ordinals AS integer[]), CAST(:speakers AS text[]), CAST(:transcripts AS text[]), "
                "CAST(:kinds AS speechkind[]), CAST(:speaker_ids AS integer[]), CAST(:language_notes AS text[])) "
                "AS v(id, ordinal, speaker, transcript, kind, speaker_id, language_note) "
                "WHERE speech.id = v.id"
            ),
            {
                "ids": [speech_update.id for speech_update in speech_updates],
                "ordinals": [speech_update.ordinal for speech_update in speech_updates],
                "speakers": [speech_update.speaker for speech_update in speech_updates],
                "transcripts": [
                    speech_update.transcript for speech_update in speech_updates
                ],
                "kinds": [
                    None if speech_update.kind is None else speech_update.kind.value
                    for speech_update in speech_updates
                ],
                "speaker_ids": [
                    speech_update.speaker_id for speech_update in speech_updates
                ],
                "language_notes": [
                    speech_update.language_note for speech_update in speech_updates
                ],
            },
        )

        return update_result.rowcount

    def set_speaker_ids_bulk(
        self, speech_id_to_speaker_id: dict[int, Optional[int]]
    ) -> None:
        if not speech_id_to_speaker_id:
            return

        self.session.execute(
            text(
                "UPDATE speech SET speaker_id = v.speaker_id "
                "FROM UNNEST(:ids, CAST(:speaker_ids AS integer[])) AS v(id, speaker_id) "
                "WHERE speech.id = v.id"
            ),
            {
                "ids": list(speech_id_to_speaker_id.keys()),
                "speaker_ids": list(speech_id_to_speaker_id.values()),
            },
        )

    def set_column_starts_bulk(
        self, speech_id_to_column_start: dict[int, Optional[int]]
    ) -> int:
        if not speech_id_to_column_start:
            return 0

        update_result = self.session.execute(
            text(
                "UPDATE speech SET column_start = v.column_start "
                "FROM UNNEST(CAST(:ids AS integer[]), CAST(:column_starts AS integer[])) AS v(id, column_start) "
                "WHERE speech.id = v.id"
            ),
            {
                "ids": list(speech_id_to_column_start.keys()),
                "column_starts": list(speech_id_to_column_start.values()),
            },
        )

        return update_result.rowcount

    def set_column_notes_bulk(self, speech_column_notes: list[SpeechColumnNote]) -> int:
        if not speech_column_notes:
            return 0

        update_result = self.session.execute(
            text(
                "UPDATE speech SET column_note = v.column_note, column_suggested = v.column_suggested "
                "FROM UNNEST(CAST(:ids AS integer[]), CAST(:column_notes AS columnnote[]), CAST(:column_suggesteds AS integer[])) "
                "AS v(id, column_note, column_suggested) "
                "WHERE speech.id = v.id"
            ),
            {
                "ids": [
                    speech_column_note.id for speech_column_note in speech_column_notes
                ],
                "column_notes": [
                    speech_column_note.column_note
                    for speech_column_note in speech_column_notes
                ],
                "column_suggesteds": [
                    speech_column_note.column_suggested
                    for speech_column_note in speech_column_notes
                ],
            },
        )

        return update_result.rowcount
