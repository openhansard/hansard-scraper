"""add the Legislative History and title and year bill number sources

Revision ID: b6e2d4f81a37
Revises: 170d0999656c
Create Date: 2026-12-08 12:00:00.000000

"""

from typing import Optional, Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "b6e2d4f81a37"
down_revision: Optional[Union[str, Sequence[str]]] = "170d0999656c"
branch_labels: Optional[Union[str, Sequence[str]]] = None
depends_on: Optional[Union[str, Sequence[str]]] = None

_OLD_BILL_NUMBER_SOURCE_NAMES = (
    "BILLS_SUPPLEMENT_LISTING",
    "EGAZETTE_BILLS_SUPPLEMENT",
)
_NEW_BILL_NUMBER_SOURCE_NAMES = (
    "LEGISLATIVE_HISTORY",
    "BILLS_SUPPLEMENT_TITLE_AND_YEAR",
)


def upgrade() -> None:
    # NOTE: a value added to an enum cannot be used in the transaction that adds it, so the add commits first
    with op.get_context().autocommit_block():
        for source_name in _NEW_BILL_NUMBER_SOURCE_NAMES:
            op.execute(
                f"ALTER TYPE billnumbersource ADD VALUE IF NOT EXISTS '{source_name}'"
            )


def downgrade() -> None:
    held_bill_count = (
        op.get_bind()
        .execute(
            sa.text(
                "SELECT count(*) FROM bill WHERE bill_number_source::text IN "
                "('LEGISLATIVE_HISTORY', 'BILLS_SUPPLEMENT_TITLE_AND_YEAR')"
            )
        )
        .scalar_one()
    )
    if held_bill_count != 0:
        raise RuntimeError(
            f"{held_bill_count} bill rows hold a new bill number source; clear them before the downgrade"
        )

    op.execute(
        "ALTER TYPE billnumbersource RENAME TO billnumbersource_with_new_sources"
    )
    postgresql.ENUM(*_OLD_BILL_NUMBER_SOURCE_NAMES, name="billnumbersource").create(
        op.get_bind()
    )
    op.execute(
        "ALTER TABLE bill ALTER COLUMN bill_number_source TYPE billnumbersource "
        "USING bill_number_source::text::billnumbersource"
    )
    op.execute("DROP TYPE billnumbersource_with_new_sources")
