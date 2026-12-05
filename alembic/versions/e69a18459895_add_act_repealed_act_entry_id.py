"""add act repealed act entry id

Revision ID: e69a18459895
Revises: 33a249e16f28
Create Date: 2026-12-05 13:00:00.000000

"""

from typing import Optional, Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "e69a18459895"
down_revision: Optional[Union[str, Sequence[str]]] = "33a249e16f28"
branch_labels: Optional[Union[str, Sequence[str]]] = None
depends_on: Optional[Union[str, Sequence[str]]] = None


def upgrade() -> None:
    op.add_column(
        "act", sa.Column("repealed_act_entry_id", sa.Integer(), nullable=True)
    )
    op.create_foreign_key(
        "act_repealed_act_entry_id_fkey",
        "act",
        "repealedactentry",
        ["repealed_act_entry_id"],
        ["id"],
    )
    op.create_index("ix_act_repealed_act_entry_id", "act", ["repealed_act_entry_id"])


def downgrade() -> None:
    op.drop_index("ix_act_repealed_act_entry_id", table_name="act")
    op.drop_constraint("act_repealed_act_entry_id_fkey", "act", type_="foreignkey")
    op.drop_column("act", "repealed_act_entry_id")
