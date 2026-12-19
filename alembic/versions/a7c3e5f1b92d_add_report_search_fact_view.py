"""add the report_search_fact view

Revision ID: a7c3e5f1b92d
Revises: f8a4c2e19b37
Create Date: 2026-12-19 14:00:00.000000

"""

import time
from typing import Optional, Sequence, Union

import sqlalchemy as sa
from sqlalchemy.exc import OperationalError

from alembic import op

revision: str = "a7c3e5f1b92d"
down_revision: Optional[Union[str, Sequence[str]]] = "f8a4c2e19b37"
branch_labels: Optional[Union[str, Sequence[str]]] = None
depends_on: Optional[Union[str, Sequence[str]]] = None

_OFFLINE_SCHEMA = "public"
_SOURCE_VIEW_NAME = "report_search"
_VIEW_NAME = "report_search_fact"
_INDEX_NAME = "ix_report_search_fact_report_id"
_LOCK_TIMEOUT = "10s"
_BUILD_STATEMENT_TIMEOUT = "30min"
# NOTE: each lock wait of a drop try gives up well inside Postgres's deadlock_timeout (1s by default), so readers wait at most about 0.3 s
_SWAP_LOCK_TIMEOUT = "100ms"
_SWAP_LOCK_TRIES = 1_800
_SWAP_LOCK_RETRY_SECONDS = 1
_LOCK_NOT_AVAILABLE = "55P03"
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
    # NOTE: one narrow row per report, so the unfiltered report search reads this small view once instead of probing report_search and report for every report that holds a word; report_search is read directly, so pg_dump sees the dependency
    quoted_schema = _quote_schema(schema)
    return [
        f"""
        CREATE MATERIALIZED VIEW {quoted_schema}.{_VIEW_NAME} AS
        SELECT
            report_search.report_id,
            report_search.character_count,
            report.sitting_date,
            report.title,
            report.title_tsv
        FROM {quoted_schema}.{_SOURCE_VIEW_NAME} AS report_search
        JOIN {quoted_schema}.report AS report ON report.id = report_search.report_id
        WITH DATA
        """,
        f"CREATE UNIQUE INDEX {_INDEX_NAME} ON {quoted_schema}.{_VIEW_NAME} (report_id)",
        f"ANALYZE {quoted_schema}.{_VIEW_NAME}",
    ]


def get_downgrade_statements(schema: str) -> list[str]:
    return [f"DROP MATERIALIZED VIEW {_quote_schema(schema)}.{_VIEW_NAME}"]


def _copy_grants(connection: sa.Connection, schema: str) -> None:
    quoted_schema = _quote_schema(schema)
    # NOTE: the new view gets the grants report_search has, which are the API's SELECT and the refresh and apply roles' MAINTAIN (docs/refresh.md), so the nightly refresh and a supervised write can refresh it
    grants = connection.execute(
        _COPY_GRANTS, {"schema": schema, "view_name": _SOURCE_VIEW_NAME}
    ).all()
    for grantee, privilege, is_grantable in grants:
        grant_option = " WITH GRANT OPTION" if is_grantable else ""
        connection.execute(
            sa.text(
                f"GRANT {privilege} ON {quoted_schema}.{_VIEW_NAME} TO {grantee}{grant_option}"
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


def _get_schema() -> str:
    if op.get_context().as_sql:
        return _OFFLINE_SCHEMA
    return op.get_bind().execute(sa.text("SELECT current_schema()")).scalar_one()


def upgrade() -> None:
    if op.get_context().as_sql:
        raise RuntimeError(
            "This migration copies grants from report_search, so it runs online only"
        )
    connection = op.get_bind()
    schema = _get_schema()
    connection.execute(sa.text(f"SET LOCAL lock_timeout = '{_LOCK_TIMEOUT}'"))
    connection.execute(
        sa.text(f"SET LOCAL statement_timeout = '{_BUILD_STATEMENT_TIMEOUT}'")
    )
    # NOTE: the build holds no lock that stops readers of the other two views, so it needs no swap
    for statement in get_upgrade_statements(schema):
        connection.execute(sa.text(statement))
    _copy_grants(connection, schema)


def downgrade() -> None:
    if op.get_context().as_sql:
        raise RuntimeError(
            "This migration drops a view that readers hold, so it runs online only"
        )
    connection = op.get_bind()
    schema = _get_schema()
    (drop_statement,) = get_downgrade_statements(schema)
    _drop_view_with_lock_retry(connection, schema, drop_statement)
