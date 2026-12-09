from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import ModuleType

from sqlalchemy import Connection, text

_MIGRATION_PATH = (
    Path(__file__).parent.parent
    / "alembic"
    / "versions"
    / "d4a91c7e5b28_add_report_search_views.py"
)
REPORT_SEARCH_VIEW_NAMES = ("report_search", "report_search_word")


def _load_migration() -> ModuleType:
    spec = spec_from_file_location("report_search_views_migration", _MIGRATION_PATH)
    assert spec is not None and spec.loader is not None
    migration = module_from_spec(spec)
    spec.loader.exec_module(migration)
    return migration


# NOTE: these run the migration's own statements, so a test sees the views the migration builds and not a copy of them
def create_report_search_views(connection: Connection, schema: str) -> None:
    for statement in _load_migration().get_upgrade_statements(schema):
        connection.execute(text(statement))


def drop_report_search_views(connection: Connection, schema: str) -> None:
    for statement in _load_migration().get_downgrade_statements(schema):
        connection.execute(text(statement))
