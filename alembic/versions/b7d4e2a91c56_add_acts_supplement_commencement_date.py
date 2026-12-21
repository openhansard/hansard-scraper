"""add acts supplement commencement date

Revision ID: b7d4e2a91c56
Revises: e2f6b9a1d405
Create Date: 2026-12-21 23:50:00.000000

"""

from typing import Optional, Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "b7d4e2a91c56"
down_revision: Optional[Union[str, Sequence[str]]] = "e2f6b9a1d405"
branch_labels: Optional[Union[str, Sequence[str]]] = None
depends_on: Optional[Union[str, Sequence[str]]] = None


def upgrade() -> None:
    op.add_column(
        "actssupplemententry", sa.Column("commencement_date", sa.Date(), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("actssupplemententry", "commencement_date")
