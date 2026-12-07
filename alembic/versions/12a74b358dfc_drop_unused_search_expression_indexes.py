"""drop the two search expression indexes no reader uses

Revision ID: 12a74b358dfc
Revises: d4a8f2c61e07
Create Date: 2026-12-07 16:00:00.000000

"""

from typing import Optional, Sequence, Union

import sqlalchemy as sa
from sqlalchemy.exc import DBAPIError

from alembic import op

revision: str = "12a74b358dfc"
down_revision: Optional[Union[str, Sequence[str]]] = "d4a8f2c61e07"
branch_labels: Optional[Union[str, Sequence[str]]] = None
depends_on: Optional[Union[str, Sequence[str]]] = None

# NOTE: the API filters and ranks on the stored columns title_tsv and transcript_tsv and never writes to_tsvector over the text, so the planner cannot use these; production's pg_stat_user_indexes showed 0 scans for both on 7 Dec 2026, and every copy of speech rebuilt the larger one (59 of 187 s in bc992503025f's scratch run)
_INDEXES = (
    ("ix_report_title_fts", "report USING gin (to_tsvector('english', title))"),
    (
        "ix_speech_transcript_fts",
        "speech USING gin (to_tsvector('english', transcript))",
    ),
)


def _drop_invalid_index(name: str) -> bool:
    if op.get_context().as_sql:
        return False

    statement = sa.text(
        "SELECT indisvalid FROM pg_index WHERE indexrelid = to_regclass(:name)"
    )
    is_valid = op.get_bind().execute(statement, {"name": name}).scalar()
    if is_valid is not False:
        return False

    op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {name}")
    return True


def upgrade() -> None:
    # NOTE: concurrently, so readers and writers go on while it waits for the transactions that use each table; IF EXISTS, because the drop commits on its own and a failure later in the same alembic run rolls the revision back to d4a8f2c61e07 with the indexes already gone
    with op.get_context().autocommit_block():
        for name, _ in _INDEXES:
            op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {name}")


def downgrade() -> None:
    # NOTE: a concurrent build cannot run inside a transaction, and a failed one leaves an INVALID index behind
    with op.get_context().autocommit_block():
        for name, target in reversed(_INDEXES):
            if _drop_invalid_index(name):
                raise RuntimeError(
                    f"Dropped the invalid leftover index {name}; rerun the migration"
                )

            try:
                op.execute(
                    f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {name} ON {target}"
                )
            except DBAPIError:
                _drop_invalid_index(name)
                raise

            if _drop_invalid_index(name):
                raise RuntimeError(f"Index {name} built invalid and was dropped")
