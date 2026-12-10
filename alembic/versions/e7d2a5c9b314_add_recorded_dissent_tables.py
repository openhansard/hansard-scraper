"""add recorded dissent tables

Revision ID: e7d2a5c9b314
Revises: c9e3a7d5f2b8
Create Date: 2026-12-10 23:30:00.000000

"""

from typing import Optional, Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "e7d2a5c9b314"
down_revision: Optional[Union[str, Sequence[str]]] = "c9e3a7d5f2b8"
branch_labels: Optional[Union[str, Sequence[str]]] = None
depends_on: Optional[Union[str, Sequence[str]]] = None

_RECORDED_DISSENT_CHOICE_NAMES = ("DISSENT", "ABSTENTION")
_RECORDED_DISSENT_SOURCE_NAMES = ("HANSARD", "MINUTES")
_MINUTES_RECORDED_DISSENT_PAIRING_NAMES = (
    "PAIRED",
    "NO_MATCHING_DISSENT",
    "UNEQUAL_NUMBER",
    "TIED",
)


def upgrade() -> None:
    postgresql.ENUM(
        *_RECORDED_DISSENT_CHOICE_NAMES, name="recordeddissentchoice"
    ).create(op.get_bind())
    postgresql.ENUM(
        *_RECORDED_DISSENT_SOURCE_NAMES, name="recordeddissentsource"
    ).create(op.get_bind())
    postgresql.ENUM(
        *_MINUTES_RECORDED_DISSENT_PAIRING_NAMES,
        name="minutesrecordeddissentpairing",
    ).create(op.get_bind())
    op.create_table(
        "recorded_dissent",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("sitting_date", sa.Date(), nullable=False),
        sa.Column("parliament_number", sa.Integer(), nullable=False),
        sa.Column("report_dissent_number", sa.Integer(), nullable=True),
        sa.Column("speech_ordinal", sa.Integer(), nullable=True),
        sa.Column(
            "source",
            postgresql.ENUM(
                *_RECORDED_DISSENT_SOURCE_NAMES,
                name="recordeddissentsource",
                create_type=False,
            ),
            nullable=False,
        ),
        sa.Column(
            "choice",
            postgresql.ENUM(
                *_RECORDED_DISSENT_CHOICE_NAMES,
                name="recordeddissentchoice",
                create_type=False,
            ),
            nullable=False,
        ),
        sa.Column(
            "list_status",
            postgresql.ENUM(name="divisionliststatus", create_type=False),
            nullable=False,
        ),
        sa.Column("printed_list", sa.Text(), nullable=True),
        sa.Column("question_text", sa.Text(), nullable=True),
        sa.Column("question_speech_ordinal", sa.Integer(), nullable=True),
        sa.Column(
            "question_source",
            postgresql.ENUM(name="divisionquestionsource", create_type=False),
            nullable=False,
        ),
        sa.Column("question_referred_text", sa.Text(), nullable=True),
        sa.Column("question_referred_speech_ordinal", sa.Integer(), nullable=True),
        sa.Column("sprs_report_id", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["sprs_report_id"], ["report.report_id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "sprs_report_id",
            "report_dissent_number",
            name="uq_recorded_dissent_sprs_report_id_report_dissent_number",
        ),
    )
    op.create_index(
        "ix_recorded_dissent_sitting_date", "recorded_dissent", ["sitting_date"]
    )
    op.create_index(
        "ix_recorded_dissent_sprs_report_id", "recorded_dissent", ["sprs_report_id"]
    )
    op.create_table(
        "minutes_recorded_dissent",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column(
            "choice",
            postgresql.ENUM(
                *_RECORDED_DISSENT_CHOICE_NAMES,
                name="recordeddissentchoice",
                create_type=False,
            ),
            nullable=False,
        ),
        sa.Column("printed_decision", sa.Text(), nullable=False),
        sa.Column("question_text", sa.Text(), nullable=True),
        sa.Column("printed_count", sa.Integer(), nullable=True),
        sa.Column("printed_list", sa.Text(), nullable=False),
        sa.Column(
            "list_status",
            postgresql.ENUM(name="divisionliststatus", create_type=False),
            nullable=False,
        ),
        sa.Column(
            "pairing",
            postgresql.ENUM(
                *_MINUTES_RECORDED_DISSENT_PAIRING_NAMES,
                name="minutesrecordeddissentpairing",
                create_type=False,
            ),
            nullable=False,
        ),
        sa.Column("minutes_id", sa.Integer(), nullable=False),
        sa.Column("recorded_dissent_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["minutes_id"], ["minutes.id"]),
        sa.ForeignKeyConstraint(["recorded_dissent_id"], ["recorded_dissent.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "minutes_id",
            "ordinal",
            name="uq_minutes_recorded_dissent_minutes_id_ordinal",
        ),
    )
    op.create_index(
        "ix_minutes_recorded_dissent_minutes_id",
        "minutes_recorded_dissent",
        ["minutes_id"],
    )
    op.create_index(
        "ix_minutes_recorded_dissent_recorded_dissent_id",
        "minutes_recorded_dissent",
        ["recorded_dissent_id"],
    )
    op.create_table(
        "recorded_dissent_member",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("printed_name", sa.Text(), nullable=False),
        sa.Column(
            "list_source",
            postgresql.ENUM(
                *_RECORDED_DISSENT_SOURCE_NAMES,
                name="recordeddissentsource",
                create_type=False,
            ),
            nullable=False,
        ),
        sa.Column(
            "name_rule",
            postgresql.ENUM(name="divisionvotenamerule", create_type=False),
            nullable=True,
        ),
        sa.Column("recorded_dissent_id", sa.Integer(), nullable=False),
        sa.Column("speaker_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["recorded_dissent_id"], ["recorded_dissent.id"]),
        sa.ForeignKeyConstraint(["speaker_id"], ["speaker.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "recorded_dissent_id",
            "list_source",
            "ordinal",
            name="uq_recorded_dissent_member_dissent_id_list_source_ordinal",
        ),
    )
    op.create_index(
        "ix_recorded_dissent_member_recorded_dissent_id",
        "recorded_dissent_member",
        ["recorded_dissent_id"],
    )
    op.create_index(
        "ix_recorded_dissent_member_speaker_id",
        "recorded_dissent_member",
        ["speaker_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_recorded_dissent_member_speaker_id", table_name="recorded_dissent_member"
    )
    op.drop_index(
        "ix_recorded_dissent_member_recorded_dissent_id",
        table_name="recorded_dissent_member",
    )
    op.drop_table("recorded_dissent_member")
    op.drop_index(
        "ix_minutes_recorded_dissent_recorded_dissent_id",
        table_name="minutes_recorded_dissent",
    )
    op.drop_index(
        "ix_minutes_recorded_dissent_minutes_id",
        table_name="minutes_recorded_dissent",
    )
    op.drop_table("minutes_recorded_dissent")
    op.drop_index("ix_recorded_dissent_sprs_report_id", table_name="recorded_dissent")
    op.drop_index("ix_recorded_dissent_sitting_date", table_name="recorded_dissent")
    op.drop_table("recorded_dissent")
    postgresql.ENUM(name="minutesrecordeddissentpairing").drop(op.get_bind())
    postgresql.ENUM(name="recordeddissentsource").drop(op.get_bind())
    postgresql.ENUM(name="recordeddissentchoice").drop(op.get_bind())
