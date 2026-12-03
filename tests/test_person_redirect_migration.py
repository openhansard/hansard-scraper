import io
from pathlib import Path

from alembic import command
from alembic.config import Config

_ALEMBIC_INI = Path(__file__).parent.parent / "alembic.ini"
_DOWN_REVISION = "4e3d2c747f49"
_REVISION = "b5e8d2c4a7f1"
_CREATE_TABLE = "CREATE TABLE"


def _get_upgrade_sql() -> str:
    output = io.StringIO()
    command.upgrade(
        Config(str(_ALEMBIC_INI), output_buffer=output),
        f"{_DOWN_REVISION}:{_REVISION}",
        sql=True,
    )
    return output.getvalue()


def test_upgrade_creates_only_person_redirect() -> None:
    upgrade_sql = _get_upgrade_sql()

    assert upgrade_sql.count(_CREATE_TABLE) == 1
    assert f"{_CREATE_TABLE} person_redirect" in upgrade_sql
    assert "FOREIGN KEY(person_id) REFERENCES person (id)" in upgrade_sql
    assert "ALTER TABLE" not in upgrade_sql
    assert "DROP" not in upgrade_sql
    assert "CREATE TYPE" not in upgrade_sql
    assert "CREATE INDEX" not in upgrade_sql
    assert "SERIAL" not in upgrade_sql
    assert "nextval" not in upgrade_sql
    for line in upgrade_sql.splitlines():
        if "UPDATE" in line:
            assert "alembic_version" in line
