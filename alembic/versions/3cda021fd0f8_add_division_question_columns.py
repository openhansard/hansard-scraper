"""add the question each division decided to division

Revision ID: 3cda021fd0f8
Revises: c7d145fe1f11
Create Date: 2026-12-05 23:10:00.000000

"""

from typing import Optional, Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "3cda021fd0f8"
down_revision: Optional[Union[str, Sequence[str]]] = "c7d145fe1f11"
branch_labels: Optional[Union[str, Sequence[str]]] = None
depends_on: Optional[Union[str, Sequence[str]]] = None

_DIVISION_QUESTION_SOURCE_NAMES = (
    "PUT_LINE",
    "CHAIR_STATEMENT",
    "MOTION_MOVED",
    "NOT_READ",
)
_NOT_READ = "NOT_READ"


def upgrade() -> None:
    postgresql.ENUM(
        *_DIVISION_QUESTION_SOURCE_NAMES, name="divisionquestionsource"
    ).create(op.get_bind())
    op.add_column("division", sa.Column("question_text", sa.String(), nullable=True))
    op.add_column(
        "division", sa.Column("question_speech_ordinal", sa.Integer(), nullable=True)
    )
    # NOTE: the default stays so a job still running older code can insert a division
    op.add_column(
        "division",
        sa.Column(
            "question_source",
            postgresql.ENUM(
                *_DIVISION_QUESTION_SOURCE_NAMES,
                name="divisionquestionsource",
                create_type=False,
            ),
            nullable=False,
            server_default=_NOT_READ,
        ),
    )
    op.add_column(
        "division", sa.Column("question_referred_text", sa.String(), nullable=True)
    )
    op.add_column(
        "division",
        sa.Column("question_referred_speech_ordinal", sa.Integer(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("division", "question_referred_speech_ordinal")
    op.drop_column("division", "question_referred_text")
    op.drop_column("division", "question_source")
    op.drop_column("division", "question_speech_ordinal")
    op.drop_column("division", "question_text")
    postgresql.ENUM(name="divisionquestionsource").drop(op.get_bind())
