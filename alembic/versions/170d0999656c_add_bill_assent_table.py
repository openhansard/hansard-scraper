"""add the bill assent table

Revision ID: 170d0999656c
Revises: c4a9e17d3b52
Create Date: 2026-12-08 10:00:00.000000

"""

from typing import Optional, Sequence, Union

import sqlalchemy as sa
import sqlmodel.sql.sqltypes
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "170d0999656c"
down_revision: Optional[Union[str, Sequence[str]]] = "c4a9e17d3b52"
branch_labels: Optional[Union[str, Sequence[str]]] = None
depends_on: Optional[Union[str, Sequence[str]]] = None

_DATE_KIND_NAMES = ("ASSENT_DAY", "MESSAGE_DAY")
_SOURCE_NAMES = ("ASSENTS_TO_BILLS_PASSED",)


def upgrade() -> None:
    postgresql.ENUM(*_DATE_KIND_NAMES, name="billassentdatekind").create(op.get_bind())
    postgresql.ENUM(*_SOURCE_NAMES, name="billassentsource").create(op.get_bind())
    op.create_table(
        "bill_assent",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("printed_title", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("printed_date", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("assent_date", sa.Date(), nullable=False),
        sa.Column(
            "assent_date_kind",
            postgresql.ENUM(
                *_DATE_KIND_NAMES, name="billassentdatekind", create_type=False
            ),
            nullable=False,
        ),
        sa.Column(
            "source",
            postgresql.ENUM(*_SOURCE_NAMES, name="billassentsource", create_type=False),
            nullable=False,
        ),
        sa.Column("bill_id", sa.Integer(), nullable=False),
        sa.Column("report_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["bill_id"], ["bill.id"]),
        sa.ForeignKeyConstraint(["report_id"], ["report.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("bill_id"),
    )
    op.create_index(
        op.f("ix_bill_assent_report_id"), "bill_assent", ["report_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_bill_assent_report_id"), table_name="bill_assent")
    op.drop_table("bill_assent")
    postgresql.ENUM(name="billassentsource").drop(op.get_bind())
    postgresql.ENUM(name="billassentdatekind").drop(op.get_bind())
