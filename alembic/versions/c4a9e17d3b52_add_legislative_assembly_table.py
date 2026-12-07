"""add the legislative assembly table

Revision ID: c4a9e17d3b52
Revises: 7d44c2295c51
Create Date: 2026-12-07 17:30:00.000000

"""

from datetime import date
from typing import Optional, Sequence, Union

import sqlalchemy as sa
import sqlmodel.sql.sqltypes

from alembic import op

revision: str = "c4a9e17d3b52"
down_revision: Optional[Union[str, Sequence[str]]] = "7d44c2295c51"
branch_labels: Optional[Union[str, Sequence[str]]] = None
depends_on: Optional[Union[str, Sequence[str]]] = None

_ELD_PAST_ELECTIONS_URL = "https://www.eld.gov.sg/elections_past_parliamentary.html"

# NOTE: the three terms are a fixed rule, split at the Elections Department's polling days, so the rows live in the migration
_TERMS = (
    {
        "election_year": 1955,
        "polling_day": date(1955, 4, 2),
        "first_sitting_date": date(1955, 4, 22),
        "last_sitting_date": date(1959, 3, 19),
        "constitutional_order": "Singapore Colony Order in Council 1955",
        "polling_day_source_url": _ELD_PAST_ELECTIONS_URL,
        "opening_masthead": "FIRST SESSION OF THE FIRST LEGISLATIVE ASSEMBLY",
    },
    {
        "election_year": 1959,
        "polling_day": date(1959, 5, 30),
        "first_sitting_date": date(1959, 7, 1),
        "last_sitting_date": date(1963, 8, 1),
        "constitutional_order": "Singapore (Constitution) Order in Council 1958",
        "polling_day_source_url": _ELD_PAST_ELECTIONS_URL,
        "opening_masthead": "FIRST SESSION OF THE FIRST LEGISLATIVE ASSEMBLY",
    },
    {
        "election_year": 1963,
        "polling_day": date(1963, 9, 21),
        "first_sitting_date": date(1963, 10, 22),
        "last_sitting_date": date(1965, 6, 16),
        "constitutional_order": (
            "Constitution of the State of Singapore 1963, under the Sabah, Sarawak"
            " and Singapore (State Constitutions) Order in Council 1963"
        ),
        "polling_day_source_url": _ELD_PAST_ELECTIONS_URL,
        "opening_masthead": "FIRST SESSION OF THE FIRST LEGISLATIVE ASSEMBLY",
    },
)


def upgrade() -> None:
    table = op.create_table(
        "legislative_assembly",
        sa.Column("election_year", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("polling_day", sa.Date(), nullable=False),
        sa.Column("first_sitting_date", sa.Date(), nullable=False),
        sa.Column("last_sitting_date", sa.Date(), nullable=False),
        sa.Column(
            "constitutional_order",
            sqlmodel.sql.sqltypes.AutoString(),
            nullable=False,
        ),
        sa.Column(
            "polling_day_source_url",
            sqlmodel.sql.sqltypes.AutoString(),
            nullable=False,
        ),
        sa.Column(
            "opening_masthead", sqlmodel.sql.sqltypes.AutoString(), nullable=False
        ),
        sa.PrimaryKeyConstraint("election_year"),
    )
    op.bulk_insert(table, list(_TERMS))


def downgrade() -> None:
    op.drop_table("legislative_assembly")
