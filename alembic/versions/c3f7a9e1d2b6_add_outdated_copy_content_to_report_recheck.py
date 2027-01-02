"""add outdated_copy_content to report_recheck

Revision ID: c3f7a9e1d2b6
Revises: b8e4d1c7a290
Create Date: 2027-01-02 14:40:00.000000

"""

from typing import Optional, Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "c3f7a9e1d2b6"
down_revision: Optional[Union[str, Sequence[str]]] = "b8e4d1c7a290"
branch_labels: Optional[Union[str, Sequence[str]]] = None
depends_on: Optional[Union[str, Sequence[str]]] = None

_TABLE_NAME = "report_recheck"
_COLUMN_NAME = "outdated_copy_content"
_CONSTRAINT_NAME = "ck_report_recheck_outdated_copy_content"


def upgrade() -> None:
    op.add_column(_TABLE_NAME, sa.Column(_COLUMN_NAME, sa.Text(), nullable=True))
    op.create_check_constraint(
        _CONSTRAINT_NAME,
        _TABLE_NAME,
        "outcome = 'CHANGED' OR outdated_copy_content IS NULL",
    )


def downgrade() -> None:
    op.drop_constraint(_CONSTRAINT_NAME, _TABLE_NAME, type_="check")
    op.drop_column(_TABLE_NAME, _COLUMN_NAME)
