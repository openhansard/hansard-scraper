"""add the third reading order stage and the select committee report tables

Revision ID: f5d2b8a7c316
Revises: a3f1c7d92e5b
Create Date: 2026-11-30 19:00:00.000000

"""

from typing import Optional, Sequence, Union

import sqlalchemy as sa
import sqlmodel.sql.sqltypes
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "f5d2b8a7c316"
down_revision: Optional[Union[str, Sequence[str]]] = "a3f1c7d92e5b"
branch_labels: Optional[Union[str, Sequence[str]]] = None
depends_on: Optional[Union[str, Sequence[str]]] = None

_OLD_BILL_STAGE_NAMES = (
    "FIRST_READING",
    "SECOND_READING_ORDER",
    "SECOND_READING_AGREED",
    "THIRD_READING",
)
_LINK_RULE_NAMES = ("BILL_NUMBER", "TITLE_DATE", "HAND_KEPT")


def upgrade() -> None:
    # NOTE: a value added to an enum cannot be used in the transaction that adds it, so the add commits first
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE billstage ADD VALUE IF NOT EXISTS 'THIRD_READING_ORDER'")
    postgresql.ENUM(*_LINK_RULE_NAMES, name="selectcommitteelinkrule").create(
        op.get_bind()
    )
    op.create_table(
        "select_committee_report",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("parliament_report_id", sa.Integer(), nullable=False),
        sa.Column("printed_title", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("presentation_date", sa.Date(), nullable=False),
        sa.Column(
            "printed_parliament", sqlmodel.sql.sqltypes.AutoString(), nullable=False
        ),
        sa.Column(
            "printed_session", sqlmodel.sql.sqltypes.AutoString(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("parliament_report_id"),
    )
    op.create_table(
        "select_committee_report_bill",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "rule",
            postgresql.ENUM(
                *_LINK_RULE_NAMES, name="selectcommitteelinkrule", create_type=False
            ),
            nullable=False,
        ),
        sa.Column("select_committee_report_id", sa.Integer(), nullable=False),
        sa.Column("bill_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["select_committee_report_id"], ["select_committee_report.id"]
        ),
        sa.ForeignKeyConstraint(["bill_id"], ["bill.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "select_committee_report_id",
            "bill_id",
            name="uq_select_committee_report_bill_report_id_bill_id",
        ),
    )
    op.create_index(
        "ix_select_committee_report_bill_bill_id",
        "select_committee_report_bill",
        ["bill_id"],
    )


def downgrade() -> None:
    held_line_count = (
        op.get_bind()
        .execute(
            sa.text(
                "SELECT count(*) FROM billstageline WHERE stage::text = 'THIRD_READING_ORDER'"
            )
        )
        .scalar_one()
    )
    if held_line_count != 0:
        raise RuntimeError(
            f"{held_line_count} billstageline rows hold THIRD_READING_ORDER; delete them before the downgrade"
        )

    op.drop_index(
        "ix_select_committee_report_bill_bill_id",
        table_name="select_committee_report_bill",
    )
    op.drop_table("select_committee_report_bill")
    op.drop_table("select_committee_report")
    postgresql.ENUM(name="selectcommitteelinkrule").drop(op.get_bind())
    op.execute("ALTER TYPE billstage RENAME TO billstage_with_third_reading_order")
    postgresql.ENUM(*_OLD_BILL_STAGE_NAMES, name="billstage").create(op.get_bind())
    op.execute(
        "ALTER TABLE billstageline ALTER COLUMN stage TYPE billstage "
        "USING stage::text::billstage"
    )
    op.execute("DROP TYPE billstage_with_third_reading_order")
