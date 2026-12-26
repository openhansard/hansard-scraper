"""add refresh_run.step_seconds

Revision ID: 7c1e5a9d3f42
Revises: 59eef13a85ed
Create Date: 2026-12-26 08:30:00.000000

"""

from typing import Optional, Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "7c1e5a9d3f42"
down_revision: Optional[Union[str, Sequence[str]]] = "59eef13a85ed"
branch_labels: Optional[Union[str, Sequence[str]]] = None
depends_on: Optional[Union[str, Sequence[str]]] = None


# NOTE: no grant is needed. `hansard_refresh` holds table-level grants on `refresh_run`, which cover a new column, and the API's role holds a column grant that leaves this one out
def upgrade() -> None:
    op.add_column(
        "refresh_run", sa.Column("step_seconds", postgresql.JSONB(), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("refresh_run", "step_seconds")
