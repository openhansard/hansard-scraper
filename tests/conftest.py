import os
import socket
import uuid
from collections.abc import Callable, Iterator
from typing import cast

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine, make_url
from sqlmodel import Session, SQLModel

from exceptions import HansardTestGuardError

_SCRATCH_DATABASE_URL = "postgresql://user:password@localhost:5435/hansard_launch"
_ROUTING_ENV_VARS = (
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "http_proxy",
    "https_proxy",
    "all_proxy",
    "PGHOSTADDR",
    "PGSERVICE",
    "PGSERVICEFILE",
)

for routing_env_var in _ROUTING_ENV_VARS:
    os.environ.pop(routing_env_var, None)
os.environ["NO_PROXY"] = "*"
os.environ["no_proxy"] = "*"
os.environ["DATABASE_URL"] = _SCRATCH_DATABASE_URL
os.environ["CRAWL_CONTACT"] = "tests@example.invalid"

# NOTE: settings is imported below the assignment so it reads the scratch URL and never a .env URL
import database.act  # noqa: F401 registers the table for create_all
import database.acts_supplement  # noqa: F401 registers the table for create_all
import database.amendment  # noqa: F401 registers the table for create_all
import database.amendment_person  # noqa: F401 registers the table for create_all
import database.attached_file  # noqa: F401 registers the table for create_all
import database.attached_file_address_check  # noqa: F401 registers the table for create_all
import database.attached_file_pointer  # noqa: F401 registers the table for create_all
import database.attendance  # noqa: F401 registers the table for create_all
import database.attendance_office  # noqa: F401 registers the table for create_all
import database.bill  # noqa: F401 registers the table for create_all
import database.bill_assent  # noqa: F401 registers the table for create_all
import database.bill_key  # noqa: F401 registers the table for create_all
import database.bill_report_speaker  # noqa: F401 registers the table for create_all
import database.bill_stage_line  # noqa: F401 registers the table for create_all
import database.bills_supplement  # noqa: F401 registers the table for create_all
import database.budget  # noqa: F401 registers the table for create_all
import database.division  # noqa: F401 registers the table for create_all
import database.division_party_count  # noqa: F401 registers the table for create_all
import database.division_vote  # noqa: F401 registers the table for create_all
import database.egazette_supplement  # noqa: F401 registers the table for create_all
import database.hansard_sitting_date_response  # noqa: F401 registers the table for create_all
import database.hansard_website_response  # noqa: F401 registers the table for create_all
import database.leave_period  # noqa: F401 registers the table for create_all
import database.legislative_assembly  # noqa: F401 registers the table for create_all
import database.ministry  # noqa: F401 registers the table for create_all
import database.ministry_see_also  # noqa: F401 registers the table for create_all
import database.minutes  # noqa: F401 registers the table for create_all
import database.minutes_attendance_office  # noqa: F401 registers the table for create_all
import database.minutes_division  # noqa: F401 registers the table for create_all
import database.minutes_recorded_dissent  # noqa: F401 registers the table for create_all
import database.minutes_run  # noqa: F401 registers the table for create_all
import database.motion_result  # noqa: F401 registers the table for create_all
import database.office_printed_range  # noqa: F401 registers the table for create_all
import database.office_title_ministry  # noqa: F401 registers the table for create_all
import database.party_affiliation  # noqa: F401 registers the table for create_all
import database.person  # noqa: F401 registers the table for create_all
import database.person_name_spelling  # noqa: F401 registers the table for create_all
import database.person_redirect  # noqa: F401 registers the table for create_all
import database.put_forward  # noqa: F401 registers the table for create_all
import database.recheck_run  # noqa: F401 registers the table for create_all
import database.recorded_dissent  # noqa: F401 registers the table for create_all
import database.recorded_dissent_member  # noqa: F401 registers the table for create_all
import database.refresh_run  # noqa: F401 registers the table for create_all
import database.repealed_acts  # noqa: F401 registers the table for create_all
import database.report  # noqa: F401 registers the table for create_all
import database.report_asker  # noqa: F401 registers the table for create_all
import database.report_asker_repeat  # noqa: F401 registers the table for create_all
import database.report_link  # noqa: F401 registers the table for create_all
import database.report_participant  # noqa: F401 registers the table for create_all
import database.report_picture  # noqa: F401 registers the table for create_all
import database.report_put_to  # noqa: F401 registers the table for create_all
import database.report_question_state  # noqa: F401 registers the table for create_all
import database.report_recheck  # noqa: F401 registers the table for create_all
import database.report_search_word_mask  # noqa: F401 registers the table for create_all
import database.seat_holding  # noqa: F401 registers the table for create_all
import database.select_committee_report  # noqa: F401 registers the table for create_all
import database.select_committee_report_bill  # noqa: F401 registers the table for create_all
import database.sitting  # noqa: F401 registers the table for create_all
import database.speaker  # noqa: F401 registers the table for create_all
import database.speech  # noqa: F401 registers the table for create_all
from settings import settings
from tests.database_proxy import PROXY_PORTS
from tests.report_search_views import create_report_search_views

_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
_SCRATCH_PORT = 5435
_SCRATCH_DATABASE = "hansard_launch"
_TEST_SCHEMA_PREFIX = "test_"
_TEST_SCHEMA_SUFFIX_LENGTH = 12


def _validate_can_use_database_url(database_url: str) -> None:
    url = make_url(database_url)
    if url.host not in _LOOPBACK_HOSTS:
        raise pytest.UsageError(f"Tests refuse database host {url.host}")
    if url.port != _SCRATCH_PORT:
        raise pytest.UsageError(f"Tests refuse database port {url.port}")
    if url.database != _SCRATCH_DATABASE:
        raise pytest.UsageError(f"Tests refuse database {url.database}")


_validate_can_use_database_url(settings.database_url)


@event.listens_for(Engine, "do_connect")
def _refuse_non_scratch_connection(
    dialect: object,
    connection_record: object,
    connection_args: tuple,
    connection_params: dict,
) -> None:
    if connection_args:
        raise HansardTestGuardError(
            "Tests refuse a positional database connection string"
        )
    if connection_params.get("host") not in _LOOPBACK_HOSTS:
        raise HansardTestGuardError(
            f"Tests refuse database host {connection_params.get('host')}"
        )
    if "hostaddr" in connection_params:
        raise HansardTestGuardError("Tests refuse a database hostaddr")
    if "service" in connection_params:
        raise HansardTestGuardError("Tests refuse a database service name")
    if "dsn" in connection_params:
        raise HansardTestGuardError("Tests refuse a database dsn string")
    if connection_params.get("port") is None:
        raise HansardTestGuardError("Tests refuse a database connection with no port")
    port = int(connection_params["port"])
    if port != _SCRATCH_PORT and port not in PROXY_PORTS:
        raise HansardTestGuardError(f"Tests refuse database port {port}")
    if connection_params.get("dbname") != _SCRATCH_DATABASE:
        raise HansardTestGuardError(
            f"Tests refuse database {connection_params.get('dbname')}"
        )


_ORIGINAL_SOCKET_CONNECT: Callable[..., None] = socket.socket.connect
_ORIGINAL_SOCKET_CONNECT_EX: Callable[..., int] = socket.socket.connect_ex
_ORIGINAL_CREATE_CONNECTION: Callable[..., socket.socket] = socket.create_connection
_ORIGINAL_GETADDRINFO: Callable[..., list] = socket.getaddrinfo


def _validate_can_connect_to_host(host: object) -> None:
    if host not in _LOOPBACK_HOSTS:
        raise HansardTestGuardError(f"Tests refuse a connection to {host}")


def _connect_to_loopback(self: socket.socket, address: object) -> None:
    if self.family != socket.AF_UNIX:
        _validate_can_connect_to_host(cast(tuple, address)[0])
    _ORIGINAL_SOCKET_CONNECT(self, address)


def _connect_ex_to_loopback(self: socket.socket, address: object) -> int:
    if self.family != socket.AF_UNIX:
        _validate_can_connect_to_host(cast(tuple, address)[0])
    return _ORIGINAL_SOCKET_CONNECT_EX(self, address)


def _create_loopback_connection(
    address: tuple, *args: object, **kwargs: object
) -> socket.socket:
    _validate_can_connect_to_host(address[0])
    return _ORIGINAL_CREATE_CONNECTION(address, *args, **kwargs)


def _get_loopback_address_info(host: object, *args: object, **kwargs: object) -> list:
    _validate_can_connect_to_host(host)
    return _ORIGINAL_GETADDRINFO(host, *args, **kwargs)


socket.socket.connect = _connect_to_loopback
socket.socket.connect_ex = _connect_ex_to_loopback
socket.create_connection = _create_loopback_connection
socket.getaddrinfo = _get_loopback_address_info


def _validate_can_use_test_schema(engine: Engine, schema: str) -> None:
    with engine.connect() as connection:
        statement = text(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = :schema"
        )
        table_names = set(connection.execute(statement, {"schema": schema}).scalars())
    if table_names != {table.name for table in SQLModel.metadata.sorted_tables}:
        raise HansardTestGuardError(f"Test schema {schema} does not hold every table")


@pytest.fixture(scope="session")
def scratch_engine() -> Iterator[Engine]:
    schema = f"{_TEST_SCHEMA_PREFIX}{uuid.uuid4().hex[:_TEST_SCHEMA_SUFFIX_LENGTH]}"
    admin_engine = create_engine(_SCRATCH_DATABASE_URL)
    with admin_engine.begin() as connection:
        connection.execute(text("CREATE EXTENSION IF NOT EXISTS rum"))
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_engine(
        _SCRATCH_DATABASE_URL,
        connect_args={"options": f"-csearch_path={schema},public"},
    )
    try:
        # NOTE: a checked create sees public's tables through the search path and would create nothing
        SQLModel.metadata.create_all(engine, checkfirst=False)
        _validate_can_use_test_schema(engine, schema)
        # NOTE: the views are not SQLModel tables, so create_all leaves them out; the refresh run refreshes them
        with engine.begin() as connection:
            create_report_search_views(connection, schema)
        yield engine
    finally:
        engine.dispose()
        with admin_engine.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin_engine.dispose()


@pytest.fixture
def scratch_session(scratch_engine: Engine) -> Iterator[Session]:
    with Session(scratch_engine) as session:
        yield session
    with scratch_engine.begin() as connection:
        schema = connection.execute(text("SELECT current_schema()")).scalar_one()
        if not schema.startswith(_TEST_SCHEMA_PREFIX):
            raise HansardTestGuardError(f"Tests refuse to empty schema {schema}")
        table_names = ", ".join(
            f'"{schema}"."{table.name}"' for table in SQLModel.metadata.sorted_tables
        )
        connection.execute(text(f"TRUNCATE {table_names} RESTART IDENTITY CASCADE"))
