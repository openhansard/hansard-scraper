"""widen report_search_fact with parliament_number and report_type

Revision ID: b6e1d9a4c0f2
Revises: a7c3e5f1b92d
Create Date: 2026-12-20 20:30:00.000000

"""

import time
from typing import Optional, Sequence, Union

import sqlalchemy as sa
from sqlalchemy.exc import OperationalError

from alembic import op

revision: str = "b6e1d9a4c0f2"
down_revision: Optional[Union[str, Sequence[str]]] = "a7c3e5f1b92d"
branch_labels: Optional[Union[str, Sequence[str]]] = None
depends_on: Optional[Union[str, Sequence[str]]] = None

_OFFLINE_SCHEMA = "public"
_SOURCE_VIEW_NAME = "report_search"
_VIEW_NAME = "report_search_fact"
_INDEX_NAME = "ix_report_search_fact_report_id"
_UPGRADE_TEMP_VIEW_NAME = "report_search_fact_new"
_UPGRADE_TEMP_INDEX_NAME = "ix_report_search_fact_new_report_id"
_DOWNGRADE_TEMP_VIEW_NAME = "report_search_fact_old"
_DOWNGRADE_TEMP_INDEX_NAME = "ix_report_search_fact_old_report_id"
_LOCK_TIMEOUT = "10s"
_BUILD_STATEMENT_TIMEOUT = "30min"
# NOTE: each lock wait of a swap try gives up well inside Postgres's deadlock_timeout (1s by default), so readers wait at most about 0.3 s
_SWAP_LOCK_TIMEOUT = "100ms"
_SWAP_LOCK_TRIES = 1_800
_SWAP_LOCK_RETRY_SECONDS = 1
_LOCK_NOT_AVAILABLE = "55P03"
_COLUMN_SHAPE_PREFIX = "column "
_DOWNGRADED_COLUMNS = frozenset(
    {
        "column report_id integer false",
        "column character_count bigint false",
        "column sitting_date timestamp without time zone false",
        "column title character varying false",
        "column title_tsv tsvector false",
    }
)
_UPGRADED_COLUMNS = _DOWNGRADED_COLUMNS | {
    "column parliament_number integer false",
    "column report_type character varying false",
}
_VIEW_SHAPE = sa.text(
    """
    SELECT 'owner ' || pg_get_userbyid(pg_class.relowner) || ' ' || pg_class.relpersistence::text
        || ' ' || pg_class.relreplident::text || ' ' || pg_class.relrowsecurity
        || ' ' || coalesce(array_to_string(pg_class.reloptions, ','), '')
    FROM pg_class
    JOIN pg_namespace ON pg_namespace.oid = pg_class.relnamespace
    WHERE pg_namespace.nspname = :schema AND pg_class.relname = :view_name
    UNION ALL
    SELECT 'privilege ' || CASE WHEN acl.grantee = 0 THEN 'PUBLIC' ELSE pg_get_userbyid(acl.grantee) END
        || ' ' || acl.privilege_type || ' ' || acl.is_grantable
    FROM pg_class
    JOIN pg_namespace ON pg_namespace.oid = pg_class.relnamespace
    CROSS JOIN aclexplode(coalesce(pg_class.relacl, acldefault('r', pg_class.relowner))) AS acl
    WHERE pg_namespace.nspname = :schema AND pg_class.relname = :view_name
    UNION ALL
    SELECT 'column ' || pg_attribute.attname || ' ' || format_type(pg_attribute.atttypid, pg_attribute.atttypmod)
        || ' ' || pg_attribute.attnotnull
    FROM pg_class
    JOIN pg_namespace ON pg_namespace.oid = pg_class.relnamespace
    JOIN pg_attribute ON pg_attribute.attrelid = pg_class.oid
    WHERE pg_namespace.nspname = :schema AND pg_class.relname = :view_name
        AND pg_attribute.attnum > 0 AND NOT pg_attribute.attisdropped
    UNION ALL
    SELECT 'index ' || pg_get_indexdef(pg_index.indexrelid)
    FROM pg_class
    JOIN pg_namespace ON pg_namespace.oid = pg_class.relnamespace
    JOIN pg_index ON pg_index.indrelid = pg_class.oid
    WHERE pg_namespace.nspname = :schema AND pg_class.relname = :view_name
    """
)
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


def _quote_schema(schema: str) -> str:
    return '"' + schema.replace('"', '""') + '"'


def get_upgrade_statements(schema: str) -> list[str]:
    # NOTE: the two columns are what the report search filters on, so a filtered search cuts the report ids on this view before it ranks them and no longer reads report for every report that holds a word
    return _get_swap_statements(
        schema,
        _UPGRADE_TEMP_VIEW_NAME,
        _UPGRADE_TEMP_INDEX_NAME,
        extra_columns=",\n            report.parliament_number,\n            report.report_type",
    )


def get_downgrade_statements(schema: str) -> list[str]:
    return _get_swap_statements(
        schema,
        _DOWNGRADE_TEMP_VIEW_NAME,
        _DOWNGRADE_TEMP_INDEX_NAME,
        extra_columns="",
    )


def _get_swap_statements(
    schema: str, temp_view_name: str, temp_index_name: str, extra_columns: str
) -> list[str]:
    quoted_schema = _quote_schema(schema)
    return [
        f"""
        CREATE MATERIALIZED VIEW {quoted_schema}.{temp_view_name} AS
        SELECT
            report_search.report_id,
            report_search.character_count,
            report.sitting_date,
            report.title,
            report.title_tsv{extra_columns}
        FROM {quoted_schema}.{_SOURCE_VIEW_NAME} AS report_search
        JOIN {quoted_schema}.report AS report ON report.id = report_search.report_id
        WITH DATA
        """,
        f"CREATE UNIQUE INDEX {temp_index_name} ON {quoted_schema}.{temp_view_name} (report_id)",
        f"ANALYZE {quoted_schema}.{temp_view_name}",
        f"DROP MATERIALIZED VIEW {quoted_schema}.{_VIEW_NAME}",
        f"ALTER MATERIALIZED VIEW {quoted_schema}.{temp_view_name} RENAME TO {_VIEW_NAME}",
        f"ALTER INDEX {quoted_schema}.{temp_index_name} RENAME TO {_INDEX_NAME}",
    ]


def _get_view_shape(connection: sa.Connection, schema: str) -> set[str]:
    return set(
        connection.execute(
            _VIEW_SHAPE, {"schema": schema, "view_name": _VIEW_NAME}
        ).scalars()
    )


def _copy_grants(connection: sa.Connection, schema: str, target_view_name: str) -> None:
    quoted_schema = _quote_schema(schema)
    grants = connection.execute(
        _COPY_GRANTS, {"schema": schema, "view_name": _VIEW_NAME}
    ).all()
    for grantee, privilege, is_grantable in grants:
        grant_option = " WITH GRANT OPTION" if is_grantable else ""
        connection.execute(
            sa.text(
                f"GRANT {privilege} ON {quoted_schema}.{target_view_name} TO {grantee}{grant_option}"
            )
        )


def _try_drop_view(connection: sa.Connection, drop_statement: str) -> bool:
    try:
        with connection.begin_nested():
            connection.execute(sa.text(drop_statement))
    except OperationalError as error:
        if getattr(error.orig, "pgcode", None) != _LOCK_NOT_AVAILABLE:
            raise
        return False
    return True


def _drop_view_with_lock_retry(
    connection: sa.Connection, schema: str, drop_statement: str
) -> None:
    # NOTE: Postgres refuses LOCK TABLE on materialized views, so DROP MATERIALIZED VIEW itself retries under short savepoint lock timeouts
    connection.execute(sa.text(f"SET LOCAL lock_timeout = '{_SWAP_LOCK_TIMEOUT}'"))
    for _ in range(_SWAP_LOCK_TRIES):
        if _try_drop_view(connection, drop_statement):
            connection.execute(sa.text(f"SET LOCAL lock_timeout = '{_LOCK_TIMEOUT}'"))
            return
        time.sleep(_SWAP_LOCK_RETRY_SECONDS)
    raise RuntimeError(
        f"{schema}.{_VIEW_NAME} was never free of readers in {_SWAP_LOCK_TRIES} tries"
    )


def _get_non_column_shape(shape: set[str]) -> set[str]:
    return {line for line in shape if not line.startswith(_COLUMN_SHAPE_PREFIX)}


def _get_column_shape(shape: set[str]) -> set[str]:
    return {line for line in shape if line.startswith(_COLUMN_SHAPE_PREFIX)}


def _validate_swapped_shape(
    connection: sa.Connection,
    schema: str,
    shape_before: set[str],
    is_upgrade: bool,
) -> None:
    shape_after = _get_view_shape(connection, schema)
    non_column_before = _get_non_column_shape(shape_before)
    non_column_after = _get_non_column_shape(shape_after)
    lost = sorted(non_column_before - non_column_after)
    added = sorted(non_column_after - non_column_before)
    if lost or added:
        raise RuntimeError(f"The copy lost {lost} and added {added}")
    expected_columns = _UPGRADED_COLUMNS if is_upgrade else _DOWNGRADED_COLUMNS
    actual_columns = _get_column_shape(shape_after)
    if actual_columns != expected_columns:
        raise RuntimeError(
            f"The copy columns {sorted(actual_columns)} differ from {sorted(expected_columns)}"
        )


def swap_report_search_fact(
    connection: sa.Connection, schema: str, is_upgrade: bool
) -> None:
    # NOTE: built under a temporary name so report searches keep reading report_search_word while the view builds
    connection.execute(sa.text(f"SET LOCAL lock_timeout = '{_LOCK_TIMEOUT}'"))
    connection.execute(
        sa.text(f"SET LOCAL statement_timeout = '{_BUILD_STATEMENT_TIMEOUT}'")
    )
    shape_before = _get_view_shape(connection, schema)
    statements = (
        get_upgrade_statements(schema)
        if is_upgrade
        else get_downgrade_statements(schema)
    )
    temp_view_name = (
        _UPGRADE_TEMP_VIEW_NAME if is_upgrade else _DOWNGRADE_TEMP_VIEW_NAME
    )
    (
        build_statement,
        index_statement,
        analyze_statement,
        drop_statement,
        *rename_statements,
    ) = statements

    connection.execute(sa.text(build_statement))
    connection.execute(sa.text(index_statement))
    _copy_grants(connection, schema, temp_view_name)
    # NOTE: analysed before the swap, because statistics follow the view through rename
    connection.execute(sa.text(analyze_statement))

    _drop_view_with_lock_retry(connection, schema, drop_statement)
    for rename_statement in rename_statements:
        connection.execute(sa.text(rename_statement))
    _validate_swapped_shape(connection, schema, shape_before, is_upgrade)


def _get_schema() -> str:
    if op.get_context().as_sql:
        return _OFFLINE_SCHEMA
    return op.get_bind().execute(sa.text("SELECT current_schema()")).scalar_one()


def upgrade() -> None:
    if op.get_context().as_sql:
        raise RuntimeError(
            "This migration copies grants and checks the swapped view, so it runs online only"
        )
    swap_report_search_fact(op.get_bind(), _get_schema(), is_upgrade=True)


def downgrade() -> None:
    if op.get_context().as_sql:
        raise RuntimeError(
            "This migration copies grants and checks the swapped view, so it runs online only"
        )
    swap_report_search_fact(op.get_bind(), _get_schema(), is_upgrade=False)
