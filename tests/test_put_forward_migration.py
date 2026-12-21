import io
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

_ALEMBIC_INI = Path(__file__).parent.parent / "alembic.ini"
_DOWN_REVISION = "d5f1a8c3e607"
_REVISION = "a5c2e8f4b719"
_ENUM_COUNT = 3


def _get_upgrade_sql() -> str:
    output = io.StringIO()
    command.upgrade(
        Config(str(_ALEMBIC_INI), output_buffer=output),
        f"{_DOWN_REVISION}:{_REVISION}",
        sql=True,
    )
    return output.getvalue()


def test_upgrade_creates_the_table_its_enums_indexes_and_unique_key() -> None:
    upgrade_sql = _get_upgrade_sql()

    assert upgrade_sql.count("CREATE TABLE") == 1
    assert "CREATE TABLE put_forward" in upgrade_sql
    assert upgrade_sql.count("CREATE TYPE") == _ENUM_COUNT
    assert "CREATE INDEX ix_put_forward_sprs_report_id" in upgrade_sql
    assert "CREATE INDEX ix_put_forward_speaker_id" in upgrade_sql
    assert (
        "CONSTRAINT uq_put_forward_sprs_report_id_kind_role_ordinal_printed_name UNIQUE (sprs_report_id, kind, role, ordinal, printed_name)"
        in upgrade_sql
    )
    assert "REFERENCES report (report_id)" in upgrade_sql
    assert "REFERENCES speaker (id)" in upgrade_sql


def test_the_revision_follows_the_previous_head_and_is_the_only_head() -> None:
    script_directory = ScriptDirectory.from_config(Config(str(_ALEMBIC_INI)))

    assert script_directory.get_revision(_REVISION).down_revision == _DOWN_REVISION
    assert script_directory.get_heads() == [_REVISION]
