"""add near miss to the division vote name rule

Revision ID: 5c1e7f3b9a28
Revises: d7e2a9c4f1b6
Create Date: 2026-12-24 12:00:00.000000

"""

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "5c1e7f3b9a28"
down_revision: Union[str, Sequence[str], None] = "d7e2a9c4f1b6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("ALTER TYPE divisionvotenamerule ADD VALUE IF NOT EXISTS 'NEAR_MISS'")


def downgrade() -> None:
    # NOTE: postgres cannot drop one value from an enum type
    pass
