"""add the report search views

Revision ID: d4a91c7e5b28
Revises: 711e4cf78235
Create Date: 2026-12-09 22:30:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d4a91c7e5b28"
down_revision: Union[str, Sequence[str], None] = "711e4cf78235"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_OFFLINE_SCHEMA = "public"
_BUILD_STATEMENT_TIMEOUT = "30min"


def _quote_schema(schema: str) -> str:
    return '"' + schema.replace('"', '""') + '"'


def get_upgrade_statements(schema: str) -> list[str]:
    # NOTE: the schema is a parameter so a test builds the views in its scratch schema; the string inside ts_stat names it too, because Postgres 17 reads that string at refresh time under a search path of pg_catalog and pg_temp
    quoted_schema = _quote_schema(schema)
    return [
        f"CREATE AGGREGATE {quoted_schema}.tsvector_agg(tsvector) (SFUNC = tsvector_concat, STYPE = tsvector, INITCOND = '')",
        f"""
        CREATE MATERIALIZED VIEW {quoted_schema}.report_search AS
        SELECT
            report.id AS report_id,
            setweight(coalesce(report.title_tsv, ''::tsvector), 'A')
                || setweight(coalesce(paragraphs.text_tsv, ''::tsvector), 'D') AS search_tsv,
            coalesce(paragraphs.character_count, 0) AS character_count
        FROM {quoted_schema}.report AS report
        LEFT JOIN (
            SELECT
                speech.report_id,
                {quoted_schema}.tsvector_agg(speech.transcript_tsv ORDER BY speech.ordinal) AS text_tsv,
                sum(char_length(speech.transcript)) AS character_count
            FROM {quoted_schema}.speech AS speech
            WHERE speech.report_id IS NOT NULL
            GROUP BY speech.report_id
        ) AS paragraphs ON paragraphs.report_id = report.id
        WITH DATA
        """,
        f"CREATE UNIQUE INDEX ix_report_search_report_id ON {quoted_schema}.report_search (report_id)",
        f"CREATE INDEX ix_report_search_search_tsv ON {quoted_schema}.report_search USING gin (search_tsv)",
        # NOTE: report_search_word reads report_search only inside the ts_stat string, so pg_dump cannot see the dependency and a restore refreshes the two views in name order; do not rename either view, or the restore may refresh the word view first
        f"""
        CREATE MATERIALIZED VIEW {quoted_schema}.report_search_word AS
        SELECT word AS lexeme, ndoc AS report_count
        FROM ts_stat('SELECT search_tsv FROM {quoted_schema}.report_search')
        WITH DATA
        """,
        f"CREATE UNIQUE INDEX ix_report_search_word_lexeme ON {quoted_schema}.report_search_word (lexeme)",
    ]


def get_downgrade_statements(schema: str) -> list[str]:
    quoted_schema = _quote_schema(schema)
    return [
        f"DROP MATERIALIZED VIEW IF EXISTS {quoted_schema}.report_search_word",
        f"DROP MATERIALIZED VIEW IF EXISTS {quoted_schema}.report_search",
        f"DROP AGGREGATE IF EXISTS {quoted_schema}.tsvector_agg(tsvector)",
    ]


def _get_schema() -> str:
    if op.get_context().as_sql:
        return _OFFLINE_SCHEMA
    return op.get_bind().execute(sa.text("SELECT current_schema()")).scalar_one()


def upgrade() -> None:
    # NOTE: the build reads every paragraph vector once; it took 43 s on the 3 December 2026 copy
    op.execute(f"SET LOCAL statement_timeout = '{_BUILD_STATEMENT_TIMEOUT}'")
    for statement in get_upgrade_statements(_get_schema()):
        op.execute(statement)


def downgrade() -> None:
    for statement in get_downgrade_statements(_get_schema()):
        op.execute(statement)
