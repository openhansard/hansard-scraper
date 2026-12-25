"""add budget_report.period_printed

Revision ID: 59eef13a85ed
Revises: 1537cdb1440d
Create Date: 2026-12-25 15:00:00.000000

"""

from typing import Optional, Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "59eef13a85ed"
down_revision: Optional[Union[str, Sequence[str]]] = "1537cdb1440d"
branch_labels: Optional[Union[str, Sequence[str]]] = None
depends_on: Optional[Union[str, Sequence[str]]] = None


# NOTE: no grant is needed. Every role holds table-level grants on `budget_report`, which cover a new column
def upgrade() -> None:
    op.add_column(
        "budget_report", sa.Column("period_printed", sa.Text(), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("budget_report", "period_printed")
