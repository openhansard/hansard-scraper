"""split words joined by a slash in the title search vector

Revision ID: 7d44c2295c51
Revises: bc992503025f
Create Date: 2026-12-07 13:00:00.000000

"""

from typing import Optional, Sequence, Union

from alembic import op

revision: str = "7d44c2295c51"
down_revision: Optional[Union[str, Sequence[str]]] = "bc992503025f"
branch_labels: Optional[Union[str, Sequence[str]]] = None
depends_on: Optional[Union[str, Sequence[str]]] = None

_LOCK_TIMEOUT = "10s"
_REWRITE_STATEMENT_TIMEOUT = "30min"
_TITLE_TSV_SPLIT = "to_tsvector('english'::regconfig, CASE WHEN strpos(title, '/') = 0 THEN title ELSE regexp_replace(title, '(?<=[[:alnum:]])(?<=[[:alpha:]][[:alnum:]/]*)/(?=[[:alnum:]])|(?<=[[:alnum:]])/(?=[[:alnum:]])(?=[[:alnum:]/]*[[:alpha:]])', '/ ', 'g') END)"
_TITLE_TSV_JOINED = "to_tsvector('english'::regconfig, title)"


def _vacuum_analyze(table: str) -> None:
    # NOTE: VACUUM cannot run inside the migration's transaction, so its autocommit block commits everything before it
    with op.get_context().autocommit_block():
        op.execute(f"VACUUM (ANALYZE) {table}")


def _set_title_tsv_expression(title_tsv_expression: str) -> None:
    # NOTE: report is altered in place, because 14 tables hold foreign keys to it; the rewrite holds an ACCESS EXCLUSIVE lock on report and no lock on speech, so a report page that holds report and waits for speech cannot deadlock with it
    op.execute(f"SET LOCAL lock_timeout = '{_LOCK_TIMEOUT}'")
    op.execute(f"SET LOCAL statement_timeout = '{_REWRITE_STATEMENT_TIMEOUT}'")
    op.execute(
        f"ALTER TABLE report ALTER COLUMN title_tsv SET EXPRESSION AS ({title_tsv_expression})"
    )


def upgrade() -> None:
    # NOTE: the speech VACUUM runs first because its autocommit block commits bc992503025f's swap and revision before report is touched, so a failure from here on leaves split transcripts under bc992503025f and a rerun redoes only this revision
    _vacuum_analyze("speech")
    _set_title_tsv_expression(_TITLE_TSV_SPLIT)
    # NOTE: SET EXPRESSION drops title_tsv's statistics and leaves report with an empty visibility map
    _vacuum_analyze("report")


def downgrade() -> None:
    _set_title_tsv_expression(_TITLE_TSV_JOINED)
    # NOTE: this autocommit block also commits the report rewrite before bc992503025f's downgrade copies speech back
    _vacuum_analyze("report")
