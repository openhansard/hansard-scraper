"""add repealed act commencement columns

Revision ID: d5f1a8c3e607
Revises: b3d7e1f90a26
Create Date: 2026-12-21 19:30:00.000000

"""

from typing import Optional, Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "d5f1a8c3e607"
down_revision: Optional[Union[str, Sequence[str]]] = "b3d7e1f90a26"
branch_labels: Optional[Union[str, Sequence[str]]] = None
depends_on: Optional[Union[str, Sequence[str]]] = None

_SOURCE_TYPE_NAME = "repealedactcommencementsource"
_SOURCE_NAMES = ("LEGISLATIVE_HISTORY", "REVISED_EDITION")


def upgrade() -> None:
    postgresql.ENUM(*_SOURCE_NAMES, name=_SOURCE_TYPE_NAME).create(op.get_bind())
    op.add_column(
        "repealedactentry", sa.Column("commencement_date", sa.Date(), nullable=True)
    )
    op.add_column(
        "repealedactentry",
        sa.Column("commencement_law_number", sa.String(), nullable=True),
    )
    op.add_column(
        "repealedactentry",
        sa.Column(
            "commencement_source",
            postgresql.ENUM(*_SOURCE_NAMES, name=_SOURCE_TYPE_NAME, create_type=False),
            nullable=True,
        ),
    )
    op.add_column(
        "repealedactentry",
        sa.Column("commencement_source_url", sa.String(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("repealedactentry", "commencement_source_url")
    op.drop_column("repealedactentry", "commencement_source")
    op.drop_column("repealedactentry", "commencement_law_number")
    op.drop_column("repealedactentry", "commencement_date")
    postgresql.ENUM(name=_SOURCE_TYPE_NAME).drop(op.get_bind())
