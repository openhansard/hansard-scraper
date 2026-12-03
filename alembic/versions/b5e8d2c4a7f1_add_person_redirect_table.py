"""add person_redirect table

Revision ID: b5e8d2c4a7f1
Revises: 4e3d2c747f49
Create Date: 2026-12-03 23:00:00.000000

"""

from typing import Optional, Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "b5e8d2c4a7f1"
down_revision: Optional[Union[str, Sequence[str]]] = "4e3d2c747f49"
branch_labels: Optional[Union[str, Sequence[str]]] = None
depends_on: Optional[Union[str, Sequence[str]]] = None


def upgrade() -> None:
    op.create_table(
        "person_redirect",
        sa.Column("old_person_id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("old_canonical_name", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("person_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["person_id"], ["person.id"]),
        sa.PrimaryKeyConstraint("old_person_id"),
    )


def downgrade() -> None:
    op.drop_table("person_redirect")
