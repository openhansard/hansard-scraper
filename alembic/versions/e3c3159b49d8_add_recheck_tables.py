"""add recheck_run and report_recheck tables

Revision ID: e3c3159b49d8
Revises: b5e8d2c4a7f1
Create Date: 2026-12-03 23:15:00.000000

"""

from typing import Optional, Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "e3c3159b49d8"
down_revision: Optional[Union[str, Sequence[str]]] = "b5e8d2c4a7f1"
branch_labels: Optional[Union[str, Sequence[str]]] = None
depends_on: Optional[Union[str, Sequence[str]]] = None

_COUNT_COLUMNS = (
    "reports_rechecked",
    "window_reports_rechecked",
    "reports_changed",
    "reports_without_text",
)


def upgrade() -> None:
    op.create_table(
        "recheck_run",
        sa.Column("id", sa.Integer(), nullable=False),
        *(sa.Column(name, sa.Integer(), nullable=False) for name in _COUNT_COLUMNS),
        sa.Column("halt_reason", sa.Text(), nullable=True),
        sa.Column("failure_reason", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "status IN ('RUNNING', 'SUCCEEDED', 'HALTED', 'FAILED')",
            name="ck_recheck_run_status",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_recheck_run_started_at", "recheck_run", ["started_at"])
    op.create_table(
        "report_recheck",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("report_id", sa.Text(), nullable=False),
        sa.Column("fetched_content_hash", sa.Text(), nullable=True),
        sa.Column("fetched_content", sa.Text(), nullable=True),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("outcome", sa.Text(), nullable=False),
        sa.Column("recheck_run_id", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "outcome IN ('SAME', 'CHANGED', 'NO_TEXT')",
            name="ck_report_recheck_outcome",
        ),
        sa.CheckConstraint(
            "(outcome = 'NO_TEXT') = (fetched_content_hash IS NULL)",
            name="ck_report_recheck_fetched_content_hash",
        ),
        sa.CheckConstraint(
            "(outcome = 'CHANGED') = (fetched_content IS NOT NULL)",
            name="ck_report_recheck_fetched_content",
        ),
        sa.ForeignKeyConstraint(["recheck_run_id"], ["recheck_run.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_report_recheck_report_id_checked_at",
        "report_recheck",
        ["report_id", "checked_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_report_recheck_report_id_checked_at", table_name="report_recheck")
    op.drop_table("report_recheck")
    op.drop_index("ix_recheck_run_started_at", table_name="recheck_run")
    op.drop_table("recheck_run")
