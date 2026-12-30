"""add amendment and motion result tables

Revision ID: b8e4d1c7a290
Revises: 7c1e5a9d3f42
Create Date: 2026-12-30 21:40:00.000000

"""

from typing import Optional, Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "b8e4d1c7a290"
down_revision: Optional[Union[str, Sequence[str]]] = "7c1e5a9d3f42"
branch_labels: Optional[Union[str, Sequence[str]]] = None
depends_on: Optional[Union[str, Sequence[str]]] = None

_AMENDMENT_TARGET_NAMES = ("BILL", "MOTION")
_AMENDMENT_OUTCOME_NAMES = (
    "AGREED",
    "NEGATIVED",
    "WITHDRAWN",
    "CANNOT_BE_MOVED",
    "NOT_MOVED",
    "NO_DECISION",
)
_MOTION_RESULT_KIND_NAMES = (
    "AGREED",
    "AGREED_AS_AMENDED",
    "NEGATIVED",
    "WITHDRAWN",
    "RESOLVED",
    "LAPSED",
    "REFERRED",
    "NOT_MOVED",
)


def upgrade() -> None:
    postgresql.ENUM(*_AMENDMENT_TARGET_NAMES, name="amendmenttarget").create(
        op.get_bind()
    )
    postgresql.ENUM(*_AMENDMENT_OUTCOME_NAMES, name="amendmentoutcome").create(
        op.get_bind()
    )
    postgresql.ENUM(*_MOTION_RESULT_KIND_NAMES, name="motionresultkind").create(
        op.get_bind()
    )
    op.create_table(
        "amendment",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "target",
            postgresql.ENUM(
                *_AMENDMENT_TARGET_NAMES, name="amendmenttarget", create_type=False
            ),
            nullable=False,
        ),
        sa.Column("target_motion", sa.Text(), nullable=True),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("change_number", sa.Integer(), nullable=False),
        sa.Column("printed_text", sa.Text(), nullable=True),
        sa.Column(
            "outcome",
            postgresql.ENUM(
                *_AMENDMENT_OUTCOME_NAMES, name="amendmentoutcome", create_type=False
            ),
            nullable=True,
        ),
        sa.Column("outcome_text", sa.Text(), nullable=True),
        sa.Column("outcome_ordinal", sa.Integer(), nullable=True),
        sa.Column(
            "implied_outcome",
            postgresql.ENUM(
                *_AMENDMENT_OUTCOME_NAMES, name="amendmentoutcome", create_type=False
            ),
            nullable=True,
        ),
        sa.Column("implied_outcome_text", sa.Text(), nullable=True),
        sa.Column("implied_outcome_ordinal", sa.Integer(), nullable=True),
        sa.Column("motion_ordinal", sa.Integer(), nullable=True),
        sa.Column("printed_name", sa.Text(), nullable=True),
        sa.Column(
            "rule",
            postgresql.ENUM(name="putforwardrule", create_type=False),
            nullable=True,
        ),
        sa.Column("on_behalf_of", sa.Text(), nullable=True),
        sa.Column("sprs_report_id", sa.Text(), nullable=False),
        sa.Column("outcome_sprs_report_id", sa.Text(), nullable=True),
        sa.Column("motion_sprs_report_id", sa.Text(), nullable=True),
        sa.Column("speaker_id", sa.Integer(), nullable=True),
        sa.Column("amends_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["sprs_report_id"], ["report.report_id"]),
        sa.ForeignKeyConstraint(["outcome_sprs_report_id"], ["report.report_id"]),
        sa.ForeignKeyConstraint(["motion_sprs_report_id"], ["report.report_id"]),
        sa.ForeignKeyConstraint(["speaker_id"], ["speaker.id"]),
        sa.ForeignKeyConstraint(["amends_id"], ["amendment.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "sprs_report_id",
            "ordinal",
            "change_number",
            name="uq_amendment_sprs_report_id_ordinal_change_number",
        ),
    )
    op.create_index(
        "ix_amendment_outcome_sprs_report_id", "amendment", ["outcome_sprs_report_id"]
    )
    op.create_index(
        "ix_amendment_motion_sprs_report_id", "amendment", ["motion_sprs_report_id"]
    )
    op.create_index("ix_amendment_speaker_id", "amendment", ["speaker_id"])
    op.create_index("ix_amendment_amends_id", "amendment", ["amends_id"])
    op.create_table(
        "amendment_person",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "role",
            postgresql.ENUM(name="putforwardrole", create_type=False),
            nullable=False,
        ),
        sa.Column(
            "rule",
            postgresql.ENUM(name="putforwardrule", create_type=False),
            nullable=False,
        ),
        sa.Column("printed_name", sa.Text(), nullable=False),
        sa.Column("amendment_id", sa.Integer(), nullable=False),
        sa.Column("speaker_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["amendment_id"], ["amendment.id"]),
        sa.ForeignKeyConstraint(["speaker_id"], ["speaker.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "amendment_id",
            "role",
            "printed_name",
            name="uq_amendment_person_amendment_id_role_printed_name",
        ),
    )
    op.create_index(
        "ix_amendment_person_speaker_id", "amendment_person", ["speaker_id"]
    )
    op.create_table(
        "motion_result",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column(
            "result",
            postgresql.ENUM(
                *_MOTION_RESULT_KIND_NAMES, name="motionresultkind", create_type=False
            ),
            nullable=False,
        ),
        sa.Column("result_text", sa.Text(), nullable=False),
        sa.Column("result_ordinal", sa.Integer(), nullable=False),
        sa.Column("sprs_report_id", sa.Text(), nullable=False),
        sa.Column("result_sprs_report_id", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["sprs_report_id"], ["report.report_id"]),
        sa.ForeignKeyConstraint(["result_sprs_report_id"], ["report.report_id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "sprs_report_id", "ordinal", name="uq_motion_result_sprs_report_id_ordinal"
        ),
    )
    op.create_index(
        "ix_motion_result_result_sprs_report_id",
        "motion_result",
        ["result_sprs_report_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_motion_result_result_sprs_report_id", table_name="motion_result")
    op.drop_table("motion_result")
    op.drop_index("ix_amendment_person_speaker_id", table_name="amendment_person")
    op.drop_table("amendment_person")
    op.drop_index("ix_amendment_amends_id", table_name="amendment")
    op.drop_index("ix_amendment_speaker_id", table_name="amendment")
    op.drop_index("ix_amendment_motion_sprs_report_id", table_name="amendment")
    op.drop_index("ix_amendment_outcome_sprs_report_id", table_name="amendment")
    op.drop_table("amendment")
    postgresql.ENUM(name="motionresultkind").drop(op.get_bind())
    postgresql.ENUM(name="amendmentoutcome").drop(op.get_bind())
    postgresql.ENUM(name="amendmenttarget").drop(op.get_bind())
