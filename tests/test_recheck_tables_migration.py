import io
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

_ALEMBIC_INI = Path(__file__).parent.parent / "alembic.ini"
_DOWN_REVISION = "b5e8d2c4a7f1"
_REVISION = "e3c3159b49d8"
_CREATE_TABLE = "CREATE TABLE"
_TABLE_COUNT = 2


def _get_upgrade_sql() -> str:
    output = io.StringIO()
    command.upgrade(
        Config(str(_ALEMBIC_INI), output_buffer=output),
        f"{_DOWN_REVISION}:{_REVISION}",
        sql=True,
    )
    return output.getvalue()


def test_upgrade_creates_only_the_recheck_tables() -> None:
    upgrade_sql = _get_upgrade_sql()

    assert upgrade_sql.count(_CREATE_TABLE) == _TABLE_COUNT
    assert f"{_CREATE_TABLE} recheck_run" in upgrade_sql
    assert f"{_CREATE_TABLE} report_recheck" in upgrade_sql
    assert "ALTER TABLE" not in upgrade_sql
    assert "DROP" not in upgrade_sql
    assert "CREATE TYPE" not in upgrade_sql
    assert "CREATE INDEX ix_recheck_run_started_at" in upgrade_sql
    assert "CREATE INDEX ix_report_recheck_report_id_checked_at" in upgrade_sql
    assert "CONSTRAINT ck_recheck_run_status" in upgrade_sql
    assert "CONSTRAINT ck_report_recheck_outcome" in upgrade_sql
    assert "CONSTRAINT ck_report_recheck_fetched_content_hash" in upgrade_sql
    assert "CONSTRAINT ck_report_recheck_fetched_content " in upgrade_sql
    assert "REFERENCES recheck_run (id)" in upgrade_sql
    for line in upgrade_sql.splitlines():
        if "UPDATE" in line:
            assert "alembic_version" in line


def test_migration_chain_has_one_head() -> None:
    assert len(ScriptDirectory.from_config(Config(str(_ALEMBIC_INI))).get_heads()) == 1
