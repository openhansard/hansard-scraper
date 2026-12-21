"""add the hand-kept pair report link rule

Revision ID: c4a8e2d7f913
Revises: a5c2e8f4b719
Create Date: 2026-12-21 22:30:00.000000

"""

from typing import Optional, Sequence, Union

from alembic import op

revision: str = "c4a8e2d7f913"
down_revision: Optional[Union[str, Sequence[str]]] = "a5c2e8f4b719"
branch_labels: Optional[Union[str, Sequence[str]]] = None
depends_on: Optional[Union[str, Sequence[str]]] = None


# NOTE: no grant is needed. The rows of the rule reuse the columns of `report_link` that `hansard_refresh` inserts and the API reads, and the API's column grant on the table leaves out `rule`
def upgrade() -> None:
    op.execute("ALTER TYPE reportlinkrule ADD VALUE IF NOT EXISTS 'HAND_KEPT_PAIR'")


def downgrade() -> None:
    # NOTE: postgres cannot drop one value from an enum type
    pass
