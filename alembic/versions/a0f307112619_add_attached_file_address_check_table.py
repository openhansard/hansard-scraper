"""add the attached file address check table

Revision ID: a0f307112619
Revises: 3cda021fd0f8
Create Date: 2026-12-06 00:30:00.000000

"""

from typing import Optional, Sequence, Union

import sqlalchemy as sa
import sqlmodel.sql.sqltypes
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "a0f307112619"
down_revision: Optional[Union[str, Sequence[str]]] = "3cda021fd0f8"
branch_labels: Optional[Union[str, Sequence[str]]] = None
depends_on: Optional[Union[str, Sequence[str]]] = None

_ADDRESS_FINDING_NAMES = ("ANSWERED", "UNPROVEN", "FAILED")


def upgrade() -> None:
    postgresql.ENUM(*_ADDRESS_FINDING_NAMES, name="attachedfileaddressfinding").create(
        op.get_bind()
    )
    op.create_table(
        "attached_file_address_check",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("download_value", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("status_code", sa.Integer(), nullable=False),
        sa.Column("content_type", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column(
            "content_disposition", sqlmodel.sql.sqltypes.AutoString(), nullable=True
        ),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("is_body_empty", sa.Boolean(), nullable=False),
        sa.Column(
            "finding",
            postgresql.ENUM(
                *_ADDRESS_FINDING_NAMES,
                name="attachedfileaddressfinding",
                create_type=False,
            ),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "download_value",
            "checked_at",
            name="uq_attached_file_address_check_download_value_checked_at",
        ),
    )


def downgrade() -> None:
    op.drop_table("attached_file_address_check")
    postgresql.ENUM(name="attachedfileaddressfinding").drop(op.get_bind())
