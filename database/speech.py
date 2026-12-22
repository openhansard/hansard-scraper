from datetime import datetime
from typing import Optional

from sqlalchemy import Column, Computed, Index, literal_column
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlmodel import Field, Relationship, SQLModel

from database.report import Report
from enums import ColumnNote, SpeechKind


class Speech(SQLModel, table=True):
    __table_args__ = (
        Index(
            "ix_speech_speaker_id",
            "speaker_id",
            "sitting_date",
            "id",
            postgresql_include=["report_id", "speaker"],
        ),
        Index("ix_speech_transcript_tsv", "transcript_tsv", postgresql_using="gin"),
        Index(
            "ix_speech_transcript_tsv_rum",
            "transcript_tsv",
            "report_type",
            # NOTE: written as Postgres prints it, because alembic check compares the text
            literal_column("(ARRAY[EXTRACT(year FROM sitting_date)::integer])").label(
                "sitting_years"
            ),
            postgresql_using="rum",
            postgresql_ops={
                "transcript_tsv": "rum_tsvector_ops",
                "report_type": "rum_varchar_ops",
                "sitting_years": "rum_anyarray_ops",
            },
        ),
        Index(
            "ix_speech_transcript_tsv_sitting_date_rum",
            "transcript_tsv",
            "report_type",
            "sitting_date",
            postgresql_using="rum",
            postgresql_ops={
                "transcript_tsv": "rum_tsvector_addon_ops",
                "report_type": "rum_varchar_ops",
            },
            postgresql_with={"attach": "sitting_date", "to": "transcript_tsv"},
        ),
    )

    id: Optional[int] = Field(default=None, primary_key=True)

    ordinal: int
    speaker: Optional[str]
    transcript: str
    kind: Optional[SpeechKind] = None
    transcript_tsv: Optional[str] = Field(
        default=None,
        sa_column=Column(
            TSVECTOR,
            Computed(
                "to_tsvector('english'::regconfig, CASE WHEN strpos(transcript, '/') = 0 THEN transcript ELSE regexp_replace(transcript, '(?<=[[:alnum:]])(?<=[[:alpha:]][[:alnum:]/]*)/(?=[[:alnum:]])|(?<=[[:alnum:]])/(?=[[:alnum:]])(?=[[:alnum:]/]*[[:alpha:]])', '/ ', 'g') END)",
                persisted=True,
            ),
        ),
    )
    sitting_date: datetime
    report_type: str
    column_start: Optional[int] = None
    column_note: Optional[ColumnNote] = None
    column_suggested: Optional[int] = None
    language_note: Optional[str] = None

    report_id: int = Field(foreign_key="report.id", index=True)
    speaker_id: Optional[int] = Field(default=None, foreign_key="speaker.id")
    report: Report = Relationship(back_populates="speeches")
