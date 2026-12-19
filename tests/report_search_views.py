from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import ModuleType

from sqlalchemy import Connection, text

_VERSIONS_DIRECTORY = Path(__file__).parent.parent / "alembic" / "versions"
_INITIAL_MIGRATION_PATH = (
    _VERSIONS_DIRECTORY / "d4a91c7e5b28_add_report_search_views.py"
)
_WIDEN_MIGRATION_PATH = (
    _VERSIONS_DIRECTORY / "f8a4c2e19b37_widen_report_search_word_with_mention_counts.py"
)
_FACT_MIGRATION_PATH = (
    _VERSIONS_DIRECTORY / "a7c3e5f1b92d_add_report_search_fact_view.py"
)
_FACT_WIDEN_MIGRATION_PATH = (
    _VERSIONS_DIRECTORY
    / "b6e1d9a4c0f2_widen_report_search_fact_with_parliament_and_type.py"
)
_WILDCARD_MIGRATION_PATH = (
    _VERSIONS_DIRECTORY / "b3d7e1f90a26_add_report_search_wildcard_word.py"
)
REPORT_SEARCH_VIEW_NAMES = (
    "report_search",
    "report_search_fact",
    "report_search_word",
    "report_search_wildcard_word",
)


def _load_migration(path: Path, module_name: str) -> ModuleType:
    spec = spec_from_file_location(module_name, path)
    assert spec is not None and spec.loader is not None
    migration = module_from_spec(spec)
    spec.loader.exec_module(migration)
    return migration


# NOTE: these run the migrations' own statements, so a test sees the views the migrations build and not a copy of them
def create_report_search_views(connection: Connection, schema: str) -> None:
    for statement in _load_migration(
        _INITIAL_MIGRATION_PATH, "report_search_views_migration"
    ).get_upgrade_statements(schema):
        connection.execute(text(statement))
    for statement in _load_migration(
        _WIDEN_MIGRATION_PATH, "widen_report_search_word_migration"
    ).get_upgrade_statements(schema):
        connection.execute(text(statement))
    for statement in _load_migration(
        _FACT_MIGRATION_PATH, "report_search_fact_migration"
    ).get_upgrade_statements(schema):
        connection.execute(text(statement))
    for statement in _load_migration(
        _FACT_WIDEN_MIGRATION_PATH, "widen_report_search_fact_migration"
    ).get_upgrade_statements(schema):
        connection.execute(text(statement))
    for statement in _load_migration(
        _WILDCARD_MIGRATION_PATH, "report_search_wildcard_word_migration"
    ).get_upgrade_statements(schema):
        connection.execute(text(statement))


def drop_report_search_views(connection: Connection, schema: str) -> None:
    for statement in _load_migration(
        _WILDCARD_MIGRATION_PATH, "report_search_wildcard_word_migration"
    ).get_downgrade_statements(schema):
        connection.execute(text(statement))
    for statement in _load_migration(
        _FACT_MIGRATION_PATH, "report_search_fact_migration"
    ).get_downgrade_statements(schema):
        connection.execute(text(statement))
    for statement in _load_migration(
        _INITIAL_MIGRATION_PATH, "report_search_views_migration"
    ).get_downgrade_statements(schema):
        connection.execute(text(statement))


def swap_report_search_word(
    connection: Connection, schema: str, is_upgrade: bool
) -> None:
    _load_migration(
        _WIDEN_MIGRATION_PATH, "widen_report_search_word_migration"
    ).swap_report_search_word(connection, schema, is_upgrade)


def copy_report_search_fact_grants(connection: Connection, schema: str) -> None:
    _load_migration(_FACT_MIGRATION_PATH, "report_search_fact_migration")._copy_grants(
        connection, schema
    )


def swap_report_search_fact(
    connection: Connection, schema: str, is_upgrade: bool
) -> None:
    _load_migration(
        _FACT_WIDEN_MIGRATION_PATH, "widen_report_search_fact_migration"
    ).swap_report_search_fact(connection, schema, is_upgrade)


def get_report_search_wildcard_word_statements(
    schema: str, is_upgrade: bool
) -> list[str]:
    migration = _load_migration(
        _WILDCARD_MIGRATION_PATH, "report_search_wildcard_word_migration"
    )
    if is_upgrade:
        return migration.get_upgrade_statements(schema)
    return migration.get_downgrade_statements(schema)
