"""add bill bill_text_url column

Revision ID: d4a8f2c61e07
Revises: a0f307112619
Create Date: 2026-12-06 19:00:00.000000

"""

from typing import Optional, Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "d4a8f2c61e07"
down_revision: Optional[Union[str, Sequence[str]]] = "a0f307112619"
branch_labels: Optional[Union[str, Sequence[str]]] = None
depends_on: Optional[Union[str, Sequence[str]]] = None


def upgrade() -> None:
    op.add_column("bill", sa.Column("bill_text_url", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("bill", "bill_text_url")
