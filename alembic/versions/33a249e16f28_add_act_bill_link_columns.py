"""add act bill link columns

Revision ID: 33a249e16f28
Revises: e3c3159b49d8
Create Date: 2026-12-05 12:00:00.000000

"""

from typing import Optional, Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "33a249e16f28"
down_revision: Optional[Union[str, Sequence[str]]] = "e3c3159b49d8"
branch_labels: Optional[Union[str, Sequence[str]]] = None
depends_on: Optional[Union[str, Sequence[str]]] = None


def upgrade() -> None:
    op.execute(
        "ALTER TYPE billlinksource ADD VALUE IF NOT EXISTS 'ACT_TITLE_THIRD_READING_YEAR'"
    )
    op.add_column(
        "act",
        sa.Column(
            "bill_link_source",
            postgresql.ENUM(name="billlinksource", create_type=False),
            nullable=True,
        ),
    )
    op.add_column("act", sa.Column("bill_id", sa.Integer(), nullable=True))
    op.create_foreign_key("act_bill_id_fkey", "act", "bill", ["bill_id"], ["id"])
    op.create_index("ix_act_bill_id", "act", ["bill_id"])


def downgrade() -> None:
    op.drop_index("ix_act_bill_id", table_name="act")
    op.drop_constraint("act_bill_id_fkey", "act", type_="foreignkey")
    op.drop_column("act", "bill_id")
    op.drop_column("act", "bill_link_source")
    # NOTE: postgres cannot drop one value from an enum type
