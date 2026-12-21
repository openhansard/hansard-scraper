"""add put_forward table

Revision ID: a5c2e8f4b719
Revises: d5f1a8c3e607
Create Date: 2026-12-21 20:00:00.000000

"""

from typing import Optional, Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "a5c2e8f4b719"
down_revision: Optional[Union[str, Sequence[str]]] = "d5f1a8c3e607"
branch_labels: Optional[Union[str, Sequence[str]]] = None
depends_on: Optional[Union[str, Sequence[str]]] = None

_PUT_FORWARD_KIND_NAMES = (
    "BILL",
    "MOTION",
    "ADJOURNMENT_MATTER",
    "LEAVE_MOTION",
    "PETITION",
)
_PUT_FORWARD_ROLE_NAMES = ("MOVER", "ALSO_NAMED", "STAND_IN", "SECOND_READING_MOVER")
_PUT_FORWARD_RULE_NAMES = (
    "PRINTED_NAME",
    "OFFICE_ON_DATE",
    "SPEECH_LINK",
    "FOOTNOTE",
    "HAND_KEPT",
)


def upgrade() -> None:
    postgresql.ENUM(*_PUT_FORWARD_KIND_NAMES, name="putforwardkind").create(
        op.get_bind()
    )
    postgresql.ENUM(*_PUT_FORWARD_ROLE_NAMES, name="putforwardrole").create(
        op.get_bind()
    )
    postgresql.ENUM(*_PUT_FORWARD_RULE_NAMES, name="putforwardrule").create(
        op.get_bind()
    )
    op.create_table(
        "put_forward",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "kind",
            postgresql.ENUM(
                *_PUT_FORWARD_KIND_NAMES, name="putforwardkind", create_type=False
            ),
            nullable=False,
        ),
        sa.Column(
            "role",
            postgresql.ENUM(
                *_PUT_FORWARD_ROLE_NAMES, name="putforwardrole", create_type=False
            ),
            nullable=False,
        ),
        sa.Column(
            "rule",
            postgresql.ENUM(
                *_PUT_FORWARD_RULE_NAMES, name="putforwardrule", create_type=False
            ),
            nullable=False,
        ),
        sa.Column("printed_name", sa.Text(), nullable=False),
        sa.Column("on_behalf_of", sa.Text(), nullable=True),
        sa.Column("extract", sa.Text(), nullable=True),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("sprs_report_id", sa.Text(), nullable=False),
        sa.Column("speaker_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["sprs_report_id"], ["report.report_id"]),
        sa.ForeignKeyConstraint(["speaker_id"], ["speaker.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "sprs_report_id",
            "kind",
            "role",
            "ordinal",
            "printed_name",
            name="uq_put_forward_sprs_report_id_kind_role_ordinal_printed_name",
        ),
    )
    op.create_index("ix_put_forward_sprs_report_id", "put_forward", ["sprs_report_id"])
    op.create_index("ix_put_forward_speaker_id", "put_forward", ["speaker_id"])


def downgrade() -> None:
    op.drop_index("ix_put_forward_speaker_id", table_name="put_forward")
    op.drop_index("ix_put_forward_sprs_report_id", table_name="put_forward")
    op.drop_table("put_forward")
    postgresql.ENUM(name="putforwardrule").drop(op.get_bind())
    postgresql.ENUM(name="putforwardrole").drop(op.get_bind())
    postgresql.ENUM(name="putforwardkind").drop(op.get_bind())
