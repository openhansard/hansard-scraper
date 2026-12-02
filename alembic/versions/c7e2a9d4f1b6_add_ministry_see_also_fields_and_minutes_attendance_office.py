"""add ministry see-also fields and the minutes attendance office table

Revision ID: c7e2a9d4f1b6
Revises: f5d2b8a7c316
Create Date: 2026-12-02 14:00:00.000000

"""

from typing import Optional, Sequence, Union

import sqlalchemy as sa
import sqlmodel.sql.sqltypes
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "c7e2a9d4f1b6"
down_revision: Optional[Union[str, Sequence[str]]] = "f5d2b8a7c316"
branch_labels: Optional[Union[str, Sequence[str]]] = None
depends_on: Optional[Union[str, Sequence[str]]] = None

_MINISTRY_SEE_ALSO_KIND_NAMES = ("RENAMED", "FORMED_FROM")


def upgrade() -> None:
    postgresql.ENUM(*_MINISTRY_SEE_ALSO_KIND_NAMES, name="ministryseealsokind").create(
        op.get_bind()
    )
    op.add_column(
        "ministry_see_also",
        sa.Column(
            "source_title",
            sqlmodel.sql.sqltypes.AutoString(),
            nullable=True,
            server_default="",
        ),
    )
    op.add_column(
        "ministry_see_also",
        sa.Column(
            "effective_date_printed",
            sqlmodel.sql.sqltypes.AutoString(),
            nullable=True,
            server_default="",
        ),
    )
    op.add_column(
        "ministry_see_also",
        sa.Column(
            "kind",
            postgresql.ENUM(
                *_MINISTRY_SEE_ALSO_KIND_NAMES,
                name="ministryseealsokind",
                create_type=False,
            ),
            nullable=True,
            server_default="RENAMED",
        ),
    )
    op.alter_column(
        "ministry_see_also", "source_title", nullable=False, server_default=None
    )
    op.alter_column(
        "ministry_see_also",
        "effective_date_printed",
        nullable=False,
        server_default=None,
    )
    op.alter_column("ministry_see_also", "kind", nullable=False, server_default=None)
    op.create_table(
        "minutes_attendance_office",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("office_printed", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column(
            "entry_line_printed", sqlmodel.sql.sqltypes.AutoString(), nullable=False
        ),
        sa.Column("extracted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("minutes_id", sa.Integer(), nullable=False),
        sa.Column("speaker_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["minutes_id"], ["minutes.id"]),
        sa.ForeignKeyConstraint(["speaker_id"], ["speaker.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "minutes_id",
            "speaker_id",
            name="uq_minutes_attendance_office_minutes_id_speaker_id",
        ),
    )
    op.create_index(
        "ix_minutes_attendance_office_minutes_id",
        "minutes_attendance_office",
        ["minutes_id"],
    )
    op.create_index(
        "ix_minutes_attendance_office_speaker_id",
        "minutes_attendance_office",
        ["speaker_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_minutes_attendance_office_speaker_id",
        table_name="minutes_attendance_office",
    )
    op.drop_index(
        "ix_minutes_attendance_office_minutes_id",
        table_name="minutes_attendance_office",
    )
    op.drop_table("minutes_attendance_office")
    op.drop_column("ministry_see_also", "kind")
    op.drop_column("ministry_see_also", "effective_date_printed")
    op.drop_column("ministry_see_also", "source_title")
    postgresql.ENUM(name="ministryseealsokind").drop(op.get_bind())
