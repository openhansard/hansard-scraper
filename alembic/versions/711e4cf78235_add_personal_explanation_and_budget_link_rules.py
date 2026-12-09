"""add the personal explanation and budget statement report link rules

Revision ID: 711e4cf78235
Revises: b6e2d4f81a37
Create Date: 2026-12-09 20:30:00.000000

"""

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "711e4cf78235"
down_revision: Union[str, Sequence[str], None] = "b6e2d4f81a37"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        "ALTER TYPE reportlinkrule ADD VALUE IF NOT EXISTS 'PERSONAL_EXPLANATION_TITLE_ON_PRINTED_DATE'"
    )
    op.execute(
        "ALTER TYPE reportlinkrule ADD VALUE IF NOT EXISTS 'ANNUAL_BUDGET_STATEMENT_ON_PRINTED_DATE'"
    )


def downgrade() -> None:
    # NOTE: postgres cannot drop one value from an enum type
    pass
