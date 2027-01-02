import io
from pathlib import Path

from alembic import command
from alembic.config import Config

_ALEMBIC_INI = Path(__file__).parent.parent / "alembic.ini"
_DOWN_REVISION = "b8e4d1c7a290"
_REVISION = "c3f7a9e1d2b6"
_ALTER_COUNT = 2


def test_upgrade_adds_one_nullable_column_and_its_check() -> None:
    output = io.StringIO()
    command.upgrade(
        Config(str(_ALEMBIC_INI), output_buffer=output),
        f"{_DOWN_REVISION}:{_REVISION}",
        sql=True,
    )
    upgrade_sql = output.getvalue()

    assert "ALTER TABLE report_recheck ADD COLUMN outdated_copy_content TEXT;" in (
        upgrade_sql
    )
    assert (
        "ADD CONSTRAINT ck_report_recheck_outdated_copy_content CHECK (outcome = 'CHANGED' OR outdated_copy_content IS NULL)"
        in upgrade_sql
    )
    assert upgrade_sql.count("ALTER TABLE") == _ALTER_COUNT


def test_downgrade_drops_the_check_and_the_column() -> None:
    output = io.StringIO()
    command.downgrade(
        Config(str(_ALEMBIC_INI), output_buffer=output),
        f"{_REVISION}:{_DOWN_REVISION}",
        sql=True,
    )
    downgrade_sql = output.getvalue()

    assert (
        "ALTER TABLE report_recheck DROP CONSTRAINT ck_report_recheck_outdated_copy_content"
        in downgrade_sql
    )
    assert (
        "ALTER TABLE report_recheck DROP COLUMN outdated_copy_content" in downgrade_sql
    )
