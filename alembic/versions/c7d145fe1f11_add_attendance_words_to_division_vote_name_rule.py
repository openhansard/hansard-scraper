"""add attendance words to the division vote name rule

Revision ID: c7d145fe1f11
Revises: e69a18459895
Create Date: 2026-12-05 12:30:00.000000

"""

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c7d145fe1f11"
down_revision: Union[str, Sequence[str], None] = "e69a18459895"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        "ALTER TYPE divisionvotenamerule ADD VALUE IF NOT EXISTS 'ATTENDANCE_WORDS'"
    )


def downgrade() -> None:
    # NOTE: postgres cannot drop one value from an enum type
    pass
