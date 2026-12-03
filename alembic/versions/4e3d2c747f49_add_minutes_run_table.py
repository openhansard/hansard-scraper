"""add minutes_run table

Revision ID: 4e3d2c747f49
Revises: c7e2a9d4f1b6
Create Date: 2026-12-03 13:00:00.000000

"""

from typing import Optional, Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "4e3d2c747f49"
down_revision: Optional[Union[str, Sequence[str]]] = "c7e2a9d4f1b6"
branch_labels: Optional[Union[str, Sequence[str]]] = None
depends_on: Optional[Union[str, Sequence[str]]] = None


def upgrade() -> None:
    op.create_table(
        "minutes_run",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("halt_reason", sa.Text(), nullable=True),
        sa.Column("failure_reason", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "status IN ('RUNNING', 'SUCCEEDED', 'HALTED', 'FAILED')",
            name="ck_minutes_run_status",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_minutes_run_started_at", "minutes_run", ["started_at"])


def downgrade() -> None:
    op.drop_index("ix_minutes_run_started_at", table_name="minutes_run")
    op.drop_table("minutes_run")
