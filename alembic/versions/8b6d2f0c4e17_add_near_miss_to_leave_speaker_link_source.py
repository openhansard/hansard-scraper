"""add near miss to the leave speaker link source

Revision ID: 8b6d2f0c4e17
Revises: 5c1e7f3b9a28
Create Date: 2026-12-24 13:00:00.000000

"""

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "8b6d2f0c4e17"
down_revision: Union[str, Sequence[str], None] = "5c1e7f3b9a28"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("ALTER TYPE leavespeakerlinksource ADD VALUE IF NOT EXISTS 'NEAR_MISS'")


def downgrade() -> None:
    # NOTE: postgres cannot drop one value from an enum type
    pass
