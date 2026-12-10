"""add report asker repeat table

Revision ID: c9e3a7d5f2b8
Revises: d4a91c7e5b28
Create Date: 2026-12-10 13:00:00.000000

"""

from typing import Optional, Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "c9e3a7d5f2b8"
down_revision: Optional[Union[str, Sequence[str]]] = "d4a91c7e5b28"
branch_labels: Optional[Union[str, Sequence[str]]] = None
depends_on: Optional[Union[str, Sequence[str]]] = None

_REPEAT_RULE_NAMES = ("SAME_TEXT", "CITATION", "HAND_KEPT")
_REPEAT_KIND_NAMES = (
    "DEFERRED",
    "WRITTEN_COPY",
    "CONTINUED",
    "FURTHER_INFORMATION",
    "TAKEN_IN_STATEMENT",
)


def upgrade() -> None:
    postgresql.ENUM(*_REPEAT_RULE_NAMES, name="repeatrule").create(op.get_bind())
    postgresql.ENUM(*_REPEAT_KIND_NAMES, name="repeatkind").create(op.get_bind())
    op.create_table(
        "report_asker_repeat",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "rule",
            postgresql.ENUM(*_REPEAT_RULE_NAMES, name="repeatrule", create_type=False),
            nullable=False,
        ),
        sa.Column(
            "kind",
            postgresql.ENUM(*_REPEAT_KIND_NAMES, name="repeatkind", create_type=False),
            nullable=False,
        ),
        sa.Column("report_asker_id", sa.Integer(), nullable=False),
        sa.Column("kept_report_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["report_asker_id"], ["report_asker.id"]),
        sa.ForeignKeyConstraint(["kept_report_id"], ["report.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "report_asker_id",
            "kept_report_id",
            name="uq_report_asker_repeat_report_asker_id_kept_report_id",
        ),
    )
    op.create_index(
        "ix_report_asker_repeat_kept_report_id",
        "report_asker_repeat",
        ["kept_report_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_report_asker_repeat_kept_report_id", table_name="report_asker_repeat"
    )
    op.drop_table("report_asker_repeat")
    postgresql.ENUM(name="repeatkind").drop(op.get_bind())
    postgresql.ENUM(name="repeatrule").drop(op.get_bind())
