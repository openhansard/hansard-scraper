"""add budget_report and budget_line tables

Revision ID: 1537cdb1440d
Revises: 8b6d2f0c4e17
Create Date: 2026-12-24 16:00:00.000000

"""

from typing import Optional, Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "1537cdb1440d"
down_revision: Optional[Union[str, Sequence[str]]] = "8b6d2f0c4e17"
branch_labels: Optional[Union[str, Sequence[str]]] = None
depends_on: Optional[Union[str, Sequence[str]]] = None

_BUDGET_REPORT_KIND_NAMES = (
    "STATEMENT",
    "STATEMENT_DEBATE",
    "HEAD_DEBATE",
    "HEADS_TOGETHER",
    "ESTIMATES",
    "SUPPLY_BILL",
)
_BUDGET_LINE_KIND_NAMES = ("HEAD_VOTE", "HEAD_IN_BLOCK", "TOTAL")
_BUDGET_SIDE_NAMES = ("MAIN", "DEVELOPMENT")
_BUDGET_LINE_FLAG_NAMES = (
    "NO_FIGURE_PRINTED",
    "NO_DOLLAR_SIGN",
    "DOUBLED_DOLLAR_SIGN",
    "FIGURE_MISPRINTED",
    "HEAD_NUMBER_MISPRINTED",
    "WRONG_HEAD",
)


def upgrade() -> None:
    postgresql.ENUM(*_BUDGET_REPORT_KIND_NAMES, name="budgetreportkind").create(
        op.get_bind()
    )
    postgresql.ENUM(*_BUDGET_LINE_KIND_NAMES, name="budgetlinekind").create(
        op.get_bind()
    )
    postgresql.ENUM(*_BUDGET_SIDE_NAMES, name="budgetside").create(op.get_bind())
    postgresql.ENUM(*_BUDGET_LINE_FLAG_NAMES, name="budgetlineflag").create(
        op.get_bind()
    )
    op.create_table(
        "budget_report",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("financial_year", sa.Integer(), nullable=False),
        sa.Column(
            "kind",
            postgresql.ENUM(
                *_BUDGET_REPORT_KIND_NAMES, name="budgetreportkind", create_type=False
            ),
            nullable=False,
        ),
        sa.Column("body_printed", sa.Text(), nullable=True),
        sa.Column("head_code", sa.Text(), nullable=True),
        sa.Column("is_on_account", sa.Boolean(), nullable=False),
        sa.Column("sprs_report_id", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["sprs_report_id"], ["report.report_id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("sprs_report_id"),
    )
    op.create_table(
        "budget_line",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column(
            "kind",
            postgresql.ENUM(
                *_BUDGET_LINE_KIND_NAMES, name="budgetlinekind", create_type=False
            ),
            nullable=False,
        ),
        sa.Column(
            "side",
            postgresql.ENUM(*_BUDGET_SIDE_NAMES, name="budgetside", create_type=False),
            nullable=True,
        ),
        sa.Column("head_printed", sa.Text(), nullable=True),
        sa.Column("head_code", sa.Text(), nullable=True),
        sa.Column("amount_printed", sa.Text(), nullable=True),
        sa.Column(
            "flag",
            postgresql.ENUM(
                *_BUDGET_LINE_FLAG_NAMES, name="budgetlineflag", create_type=False
            ),
            nullable=True,
        ),
        sa.Column("paper_printed", sa.Text(), nullable=True),
        sa.Column("period_printed", sa.Text(), nullable=True),
        sa.Column("wording_printed", sa.Text(), nullable=True),
        sa.Column("sprs_report_id", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["sprs_report_id"], ["report.report_id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "sprs_report_id",
            "ordinal",
            "position",
            name="uq_budget_line_sprs_report_id_ordinal_position",
        ),
    )


def downgrade() -> None:
    op.drop_table("budget_line")
    op.drop_table("budget_report")
    postgresql.ENUM(name="budgetlineflag").drop(op.get_bind())
    postgresql.ENUM(name="budgetside").drop(op.get_bind())
    postgresql.ENUM(name="budgetlinekind").drop(op.get_bind())
    postgresql.ENUM(name="budgetreportkind").drop(op.get_bind())
