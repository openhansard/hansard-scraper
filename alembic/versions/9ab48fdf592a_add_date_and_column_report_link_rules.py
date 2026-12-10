"""add the date and column report link rules

Revision ID: 9ab48fdf592a
Revises: e7d2a5c9b314
Create Date: 2026-12-11 01:00:00.000000

"""

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "9ab48fdf592a"
down_revision: Union[str, Sequence[str], None] = "e7d2a5c9b314"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        "ALTER TYPE reportlinkrule ADD VALUE IF NOT EXISTS 'PRINTED_COLUMN_ON_PRINTED_DATE'"
    )
    op.execute(
        "ALTER TYPE reportlinkrule ADD VALUE IF NOT EXISTS 'PRINTED_COLUMN_ON_PARAGRAPH_DATE'"
    )


def downgrade() -> None:
    # NOTE: postgres cannot drop one value from an enum type
    pass
