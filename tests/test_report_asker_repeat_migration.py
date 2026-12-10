import io
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

_ALEMBIC_INI = Path(__file__).parent.parent / "alembic.ini"
_DOWN_REVISION = "d4a91c7e5b28"
_REVISION = "c9e3a7d5f2b8"
_CREATE_TABLE = "CREATE TABLE"
_TYPE_COUNT = 2


def _get_upgrade_sql() -> str:
    output = io.StringIO()
    command.upgrade(
        Config(str(_ALEMBIC_INI), output_buffer=output),
        f"{_DOWN_REVISION}:{_REVISION}",
        sql=True,
    )
    return output.getvalue()


def test_upgrade_creates_only_report_asker_repeat() -> None:
    upgrade_sql = _get_upgrade_sql()

    assert upgrade_sql.count(_CREATE_TABLE) == 1
    assert f"{_CREATE_TABLE} report_asker_repeat" in upgrade_sql
    assert upgrade_sql.count("CREATE TYPE") == _TYPE_COUNT
    assert (
        "CREATE TYPE repeatrule AS ENUM ('SAME_TEXT', 'CITATION', 'HAND_KEPT')"
        in upgrade_sql
    )
    assert (
        "CREATE TYPE repeatkind AS ENUM ('DEFERRED', 'WRITTEN_COPY', 'CONTINUED', 'FURTHER_INFORMATION', 'TAKEN_IN_STATEMENT')"
        in upgrade_sql
    )
    assert upgrade_sql.count("CREATE INDEX") == 1
    assert (
        "CREATE INDEX ix_report_asker_repeat_kept_report_id ON report_asker_repeat (kept_report_id)"
        in upgrade_sql
    )
    assert (
        "CONSTRAINT uq_report_asker_repeat_report_asker_id_kept_report_id UNIQUE (report_asker_id, kept_report_id)"
        in upgrade_sql
    )
    assert "FOREIGN KEY(report_asker_id) REFERENCES report_asker (id)" in upgrade_sql
    assert "FOREIGN KEY(kept_report_id) REFERENCES report (id)" in upgrade_sql
    assert "ALTER TABLE" not in upgrade_sql
    assert "DROP" not in upgrade_sql
    for line in upgrade_sql.splitlines():
        if "UPDATE" in line:
            assert "alembic_version" in line


def test_migration_chain_has_one_head() -> None:
    assert len(ScriptDirectory.from_config(Config(str(_ALEMBIC_INI))).get_heads()) == 1
