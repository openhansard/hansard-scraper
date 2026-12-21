"""add bill.passed_bill_id

Revision ID: e2f6b9a1d405
Revises: c4a8e2d7f913
Create Date: 2026-12-21 22:35:00.000000

"""

from typing import Optional, Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "e2f6b9a1d405"
down_revision: Optional[Union[str, Sequence[str]]] = "c4a8e2d7f913"
branch_labels: Optional[Union[str, Sequence[str]]] = None
depends_on: Optional[Union[str, Sequence[str]]] = None


# NOTE: no grant is needed. `hansard_api` and `hansard_refresh` hold table-level grants on `bill`, which cover a new column, and `hansard_apply` holds every table privilege
def upgrade() -> None:
    op.add_column("bill", sa.Column("passed_bill_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "bill_passed_bill_id_fkey", "bill", "bill", ["passed_bill_id"], ["id"]
    )
    op.create_index("ix_bill_passed_bill_id", "bill", ["passed_bill_id"])


def downgrade() -> None:
    op.drop_index("ix_bill_passed_bill_id", table_name="bill")
    op.drop_constraint("bill_passed_bill_id_fkey", "bill", type_="foreignkey")
    op.drop_column("bill", "passed_bill_id")
