"""add the report search wildcard word list

Revision ID: b3d7e1f90a26
Revises: b6e1d9a4c0f2
Create Date: 2026-12-19 15:00:00.000000

"""

from typing import Optional, Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "b3d7e1f90a26"
down_revision: Optional[Union[str, Sequence[str]]] = "b6e1d9a4c0f2"
branch_labels: Optional[Union[str, Sequence[str]]] = None
depends_on: Optional[Union[str, Sequence[str]]] = None

_VIEW_NAME = "report_search_wildcard_word"
_INDEX_NAME = "ix_report_search_wildcard_word_word"
_BUILD_STATEMENT_TIMEOUT = "30min"
_GRANT_SOURCE_VIEW_NAME = "report_search"
_COPY_GRANTS = sa.text(
    """
    SELECT CASE WHEN acl.grantee = 0 THEN 'PUBLIC' ELSE quote_ident(pg_get_userbyid(acl.grantee)) END,
        acl.privilege_type, acl.is_grantable
    FROM pg_class
    JOIN pg_namespace ON pg_namespace.oid = pg_class.relnamespace
    CROSS JOIN aclexplode(pg_class.relacl) AS acl
    WHERE pg_namespace.nspname = :schema
        AND pg_class.relname = :view_name
        AND acl.grantee <> pg_class.relowner
    """
)
# NOTE: a word touching a separator other than a space, comma, semicolon, mark, bracket, quote, dollar or percent sign, or a full stop with no letter or digit after it, is not clean: a hyphen, an apostrophe, a slash or a run-on full stop leaves the word to the paragraph check
# NOTE: a word holding U+0130 or the Kelvin sign U+212A is not clean either, because Postgres lowercases them to i and k, which the paragraph check's case-insensitive pattern does not match
_POISONED_WORD_PATTERN = (
    r"""[[:alnum:]]*([^[:alnum:]]*[^[:alnum:] \t\r\n,;!?()\[\]"$%.][^[:alnum:]]*"""
    r"""|[ \t\r\n,;!?()\[\]"$%.]*\.(?=[[:alnum:]])|[İK])[[:alnum:]]*"""
)


def _quote_schema(schema: str) -> str:
    return '"' + schema.replace('"', '""') + '"'


def get_upgrade_statements(schema: str) -> list[str]:
    # NOTE: the functions are schema-qualified and the tables are read in the schema, because Postgres 17 refreshes a view under a search path of pg_catalog and pg_temp
    quoted_schema = _quote_schema(schema)
    return [
        f"""
        CREATE MATERIALIZED VIEW {quoted_schema}.{_VIEW_NAME} AS
        SELECT d.word COLLATE "C" AS word,
            CASE WHEN d.word ~ '^[a-z0-9]{{1,20}}$' THEN d.clean_ids END AS clean_ids,
            CASE WHEN d.word ~ '^[a-z0-9]{{1,20}}$' THEN d.other_ids
                ELSE ARRAY(
                    SELECT pg_catalog.unnest(d.clean_ids || d.other_ids) AS report_id ORDER BY report_id
                ) END AS other_ids
        FROM (
            SELECT g.word,
                pg_catalog.array_agg(g.report_id ORDER BY g.report_id) FILTER (WHERE g.is_clean) AS clean_ids,
                pg_catalog.array_agg(g.report_id ORDER BY g.report_id) FILTER (WHERE NOT g.is_clean) AS other_ids
            FROM (
                SELECT r.report_id, u.word, u.is_clean
                FROM (
                    SELECT t.report_id,
                        pg_catalog.to_tsvector('pg_catalog.simple', pg_catalog.string_agg(
                            pg_catalog.regexp_replace(t.text, '[^[:alnum:]]+', ' ', 'g'), ' ')) AS all_tsv,
                        pg_catalog.to_tsvector('pg_catalog.simple', pg_catalog.string_agg(
                            pg_catalog.regexp_replace(t.text, '{_POISONED_WORD_PATTERN}',
                                ' ', 'g'), ' ')) AS clean_tsv
                    FROM (
                        SELECT speech.report_id, speech.transcript AS text
                        FROM {quoted_schema}.report_search AS report_search
                        JOIN {quoted_schema}.speech AS speech ON speech.report_id = report_search.report_id
                        UNION ALL
                        SELECT report.id, coalesce(report.title, '')
                        FROM {quoted_schema}.report_search AS report_search
                        JOIN {quoted_schema}.report AS report ON report.id = report_search.report_id
                    ) AS t
                    GROUP BY t.report_id
                ) AS r
                CROSS JOIN LATERAL (
                    SELECT pg_catalog.unnest(pg_catalog.tsvector_to_array(r.clean_tsv)) AS word, true AS is_clean
                    UNION ALL
                    SELECT pg_catalog.unnest(pg_catalog.tsvector_to_array(
                        pg_catalog.ts_delete(r.all_tsv, pg_catalog.tsvector_to_array(r.clean_tsv)))), false
                ) AS u
            ) AS g
            GROUP BY g.word
            OFFSET 0
        ) AS d
        WHERE pg_catalog.to_tsvector('pg_catalog.english', d.word) <> ''::tsvector
        WITH DATA
        """,
        f"CREATE UNIQUE INDEX {_INDEX_NAME} ON {quoted_schema}.{_VIEW_NAME} (word)",
        f"ANALYZE {quoted_schema}.{_VIEW_NAME}",
    ]


def get_downgrade_statements(schema: str) -> list[str]:
    return [f"DROP MATERIALIZED VIEW IF EXISTS {_quote_schema(schema)}.{_VIEW_NAME}"]


def _get_schema() -> str:
    return op.get_bind().execute(sa.text("SELECT current_schema()")).scalar_one()


def _copy_grants(connection: sa.Connection, schema: str) -> None:
    # NOTE: the read-only role and the refresh role get what report_search gives them, so the first refresh after this migration is not refused
    quoted_schema = _quote_schema(schema)
    grants = connection.execute(
        _COPY_GRANTS, {"schema": schema, "view_name": _GRANT_SOURCE_VIEW_NAME}
    ).all()
    for grantee, privilege, is_grantable in grants:
        grant_option = " WITH GRANT OPTION" if is_grantable else ""
        connection.execute(
            sa.text(
                f"GRANT {privilege} ON {quoted_schema}.{_VIEW_NAME} TO {grantee}{grant_option}"
            )
        )


def upgrade() -> None:
    if op.get_context().as_sql:
        raise RuntimeError(
            "This migration copies grants from report_search, so it runs online only"
        )
    # NOTE: the build reads every paragraph once; it took 3 min 26 s on the 19 December 2026 desktop copy
    op.execute(f"SET LOCAL statement_timeout = '{_BUILD_STATEMENT_TIMEOUT}'")
    schema = _get_schema()
    for statement in get_upgrade_statements(schema):
        op.execute(statement)
    _copy_grants(op.get_bind(), schema)


def downgrade() -> None:
    if op.get_context().as_sql:
        raise RuntimeError("This migration drops a view, so it runs online only")
    for statement in get_downgrade_statements(_get_schema()):
        op.execute(statement)
