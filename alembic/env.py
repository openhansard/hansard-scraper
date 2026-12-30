from logging.config import fileConfig
from typing import Optional

import sqlalchemy as sa
import sqlmodel.sql.sqltypes
from sqlalchemy import create_engine
from sqlmodel import SQLModel

import database.act  # noqa: F401 registers the table on the metadata
import database.acts_supplement  # noqa: F401 registers the table on the metadata
import database.amendment  # noqa: F401 registers the table on the metadata
import database.amendment_person  # noqa: F401 registers the table on the metadata
import database.attached_file  # noqa: F401 registers the table on the metadata
import database.attached_file_address_check  # noqa: F401 registers the table on the metadata
import database.attached_file_pointer  # noqa: F401 registers the table on the metadata
import database.attendance  # noqa: F401 registers the table on the metadata
import database.attendance_office  # noqa: F401 registers the table on the metadata
import database.bill  # noqa: F401 registers the table on the metadata
import database.bill_assent  # noqa: F401 registers the table on the metadata
import database.bill_key  # noqa: F401 registers the table on the metadata
import database.bill_report_speaker  # noqa: F401 registers the table on the metadata
import database.bill_stage_line  # noqa: F401 registers the table on the metadata
import database.bills_supplement  # noqa: F401 registers the table on the metadata
import database.budget  # noqa: F401 registers the table on the metadata
import database.division  # noqa: F401 registers the table on the metadata
import database.division_party_count  # noqa: F401 registers the table on the metadata
import database.division_vote  # noqa: F401 registers the table on the metadata
import database.egazette_supplement  # noqa: F401 registers the table on the metadata
import database.hansard_sitting_date_response  # noqa: F401 registers the table on the metadata
import database.hansard_website_response  # noqa: F401 registers the table on the metadata
import database.leave_period  # noqa: F401 registers the table on the metadata
import database.legislative_assembly  # noqa: F401 registers the table on the metadata
import database.ministry  # noqa: F401 registers the table on the metadata
import database.ministry_see_also  # noqa: F401 registers the table on the metadata
import database.minutes  # noqa: F401 registers the table on the metadata
import database.minutes_attendance_office  # noqa: F401 registers the table on the metadata
import database.minutes_division  # noqa: F401 registers the table on the metadata
import database.minutes_recorded_dissent  # noqa: F401 registers the table on the metadata
import database.minutes_run  # noqa: F401 registers the table on the metadata
import database.motion_result  # noqa: F401 registers the table on the metadata
import database.office_printed_range  # noqa: F401 registers the table on the metadata
import database.office_title_ministry  # noqa: F401 registers the table on the metadata
import database.party_affiliation  # noqa: F401 registers the table on the metadata
import database.person  # noqa: F401 registers the table on the metadata
import database.person_name_spelling  # noqa: F401 registers the table on the metadata
import database.person_redirect  # noqa: F401 registers the table on the metadata
import database.put_forward  # noqa: F401 registers the table on the metadata
import database.recheck_run  # noqa: F401 registers the table on the metadata
import database.recorded_dissent  # noqa: F401 registers the table on the metadata
import database.recorded_dissent_member  # noqa: F401 registers the table on the metadata
import database.refresh_run  # noqa: F401 registers the table on the metadata
import database.repealed_acts  # noqa: F401 registers the table on the metadata
import database.report  # noqa: F401 registers the table on the metadata
import database.report_asker  # noqa: F401 registers the table on the metadata
import database.report_asker_repeat  # noqa: F401 registers the table on the metadata
import database.report_link  # noqa: F401 registers the table on the metadata
import database.report_participant  # noqa: F401 registers the table on the metadata
import database.report_picture  # noqa: F401 registers the table on the metadata
import database.report_put_to  # noqa: F401 registers the table on the metadata
import database.report_question_state  # noqa: F401 registers the table on the metadata
import database.report_recheck  # noqa: F401 registers the table on the metadata
import database.report_search_word_mask  # noqa: F401 registers the table on the metadata
import database.seat_holding  # noqa: F401 registers the table on the metadata
import database.select_committee_report  # noqa: F401 registers the table on the metadata
import database.select_committee_report_bill  # noqa: F401 registers the table on the metadata
import database.sitting  # noqa: F401 registers the table on the metadata
import database.speaker  # noqa: F401 registers the table on the metadata
import database.speech  # noqa: F401 registers the table on the metadata
from alembic import context
from alembic.runtime.migration import MigrationContext
from settings import settings

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = SQLModel.metadata
_CONNECTION_ATTRIBUTE = "connection"

# NOTE: autogenerate would otherwise emit a type change between VARCHAR, TEXT and AutoString, which Postgres stores alike
_TEXT_LIKE = (sa.TEXT, sa.VARCHAR, sqlmodel.sql.sqltypes.AutoString)


def _compare_type(
    context: MigrationContext,
    inspected_column: sa.Column,
    metadata_column: sa.Column,
    inspected_type: sa.types.TypeEngine,
    metadata_type: sa.types.TypeEngine,
) -> Optional[bool]:
    if isinstance(inspected_type, _TEXT_LIKE) and isinstance(metadata_type, _TEXT_LIKE):
        return False
    return None


def run_migrations_offline() -> None:
    context.configure(
        url=settings.database_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=_compare_type,
    )
    with context.begin_transaction():
        context.run_migrations()


def _run_migrations_on(connection: sa.Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=_compare_type,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    # NOTE: a caller that holds its own transaction passes the connection, and Alembic then neither begins nor commits
    connection = config.attributes.get(_CONNECTION_ATTRIBUTE)
    if connection is not None:
        _run_migrations_on(connection)
        return
    connectable = create_engine(settings.database_url)
    with connectable.connect() as connection:
        _run_migrations_on(connection)


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
