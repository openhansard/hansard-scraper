import io
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

_ALEMBIC_INI = Path(__file__).parent.parent / "alembic.ini"
_DOWN_REVISION = "8b6d2f0c4e17"
_REVISION = "1537cdb1440d"
_PERIOD_REVISION = "59eef13a85ed"
_TABLE_COUNT = 2
_ENUM_COUNT = 4


def _get_upgrade_sql(revision_range: str = f"{_DOWN_REVISION}:{_REVISION}") -> str:
    output = io.StringIO()
    command.upgrade(
        Config(str(_ALEMBIC_INI), output_buffer=output), revision_range, sql=True
    )
    return output.getvalue()


def test_upgrade_creates_the_two_tables_their_enums_and_unique_keys() -> None:
    upgrade_sql = _get_upgrade_sql()

    assert upgrade_sql.count("CREATE TABLE") == _TABLE_COUNT
    assert "CREATE TABLE budget_report" in upgrade_sql
    assert "CREATE TABLE budget_line" in upgrade_sql
    assert upgrade_sql.count("CREATE TYPE") == _ENUM_COUNT
    assert "UNIQUE (sprs_report_id)" in upgrade_sql
    assert (
        "CONSTRAINT uq_budget_line_sprs_report_id_ordinal_position UNIQUE (sprs_report_id, ordinal, position)"
        in upgrade_sql
    )
    assert upgrade_sql.count("REFERENCES report (report_id)") == _TABLE_COUNT


def test_the_period_upgrade_adds_one_nullable_column() -> None:
    upgrade_sql = _get_upgrade_sql(f"{_REVISION}:{_PERIOD_REVISION}")

    assert "ALTER TABLE budget_report ADD COLUMN period_printed TEXT;" in upgrade_sql


def test_the_revision_follows_the_previous_head_and_there_is_one_head() -> None:
    script_directory = ScriptDirectory.from_config(Config(str(_ALEMBIC_INI)))

    assert script_directory.get_revision(_REVISION).down_revision == _DOWN_REVISION
    assert len(script_directory.get_heads()) == 1
