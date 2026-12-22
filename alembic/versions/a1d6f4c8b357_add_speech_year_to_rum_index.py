"""add the speech's sitting year to the relevance rum index

Revision ID: a1d6f4c8b357
Revises: f3a7c1d9e8b2
Create Date: 2026-12-22 12:30:00.000000

"""

from typing import Optional, Sequence, Union

import sqlalchemy as sa
from sqlalchemy.exc import DBAPIError

from alembic import op

revision: str = "a1d6f4c8b357"
down_revision: Optional[Union[str, Sequence[str]]] = "f3a7c1d9e8b2"
branch_labels: Optional[Union[str, Sequence[str]]] = None
depends_on: Optional[Union[str, Sequence[str]]] = None

_INDEX_NAME = "ix_speech_transcript_tsv_rum"
_NEW_INDEX_NAME = "ix_speech_transcript_tsv_rum_new"
_PREVIOUS_TARGET = (
    "speech USING rum (transcript_tsv rum_tsvector_ops, report_type rum_varchar_ops)"
)
_YEAR_TARGET = (
    "speech USING rum (transcript_tsv rum_tsvector_ops, report_type rum_varchar_ops, "
    "(ARRAY[CAST(EXTRACT(year FROM sitting_date) AS integer)]) rum_anyarray_ops)"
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


def _create_index(name: str, target: str) -> None:
    if _drop_invalid_index(name):
        raise RuntimeError(
            f"Dropped the invalid leftover index {name}; rerun the migration"
        )

    try:
        op.execute(f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {name} ON {target}")
    except DBAPIError:
        _drop_invalid_index(name)
        raise

    if _drop_invalid_index(name):
        raise RuntimeError(f"Index {name} built invalid and was dropped")


def _replace_index(target: str) -> None:
    # NOTE: a concurrent build cannot run inside a transaction; the new index is built beside the old one and renamed, so a relevance search never runs without an index
    with op.get_context().autocommit_block():
        _create_index(_NEW_INDEX_NAME, target)
        op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {_INDEX_NAME}")
        op.execute(f"ALTER INDEX {_NEW_INDEX_NAME} RENAME TO {_INDEX_NAME}")

    # NOTE: an index on an expression has no statistics until the table is analysed again
    op.execute("ANALYZE speech")


def upgrade() -> None:
    _replace_index(_YEAR_TARGET)


def downgrade() -> None:
    _replace_index(_PREVIOUS_TARGET)
