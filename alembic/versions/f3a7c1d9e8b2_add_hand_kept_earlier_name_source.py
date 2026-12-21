"""add the hand-kept earlier name repealed Act link source

Revision ID: f3a7c1d9e8b2
Revises: b7d4e2a91c56
Create Date: 2026-12-22 07:45:00.000000

"""

from typing import Optional, Sequence, Union

from alembic import op

revision: str = "f3a7c1d9e8b2"
down_revision: Optional[Union[str, Sequence[str]]] = "b7d4e2a91c56"
branch_labels: Optional[Union[str, Sequence[str]]] = None
depends_on: Optional[Union[str, Sequence[str]]] = None


# NOTE: no grant is needed. The API does not read `repealed_act_url_source`, and `hansard_apply` writes every column of `bill`
def upgrade() -> None:
    op.execute(
        "ALTER TYPE repealedacturlsource ADD VALUE IF NOT EXISTS 'HAND_KEPT_EARLIER_NAME'"
    )


def downgrade() -> None:
    # NOTE: postgres cannot drop one value from an enum type
    pass
