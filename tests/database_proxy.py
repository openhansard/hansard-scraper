import socket
import threading
from typing import Optional

from sqlalchemy.engine import Engine
from sqlmodel import create_engine, text

# NOTE: conftest lets the tests connect to these as well as to 5435
PROXY_PORTS: set[int] = set()
_PROXY_HOST = "127.0.0.1"
_DATABASE_ADDRESS = ("127.0.0.1", 5435)
_CHUNK_BYTES = 65_536


def _shut(connection: socket.socket) -> None:
    try:
        connection.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass
    connection.close()


def _pump(source: socket.socket, target: socket.socket) -> None:
    try:
        while chunk := source.recv(_CHUNK_BYTES):
            target.sendall(chunk)
    except OSError:
        pass
    _shut(source)
    _shut(target)


class DatabaseProxy:
    def __init__(self):
        self.listener: Optional[socket.socket] = None
        self.port = 0
        self.connections: list[socket.socket] = []
        self.commit_answers_to_lose: list[bool] = []

    def _pump_queries(self, client: socket.socket, server: socket.socket) -> None:
        try:
            while chunk := client.recv(_CHUNK_BYTES):
                if self.commit_answers_to_lose and b"COMMIT" in chunk:
                    self.commit_answers_to_lose.pop()
                    # NOTE: the server stays open, so it commits before the reply fails
                    _shut(client)
                    server.sendall(chunk)
                    return
                server.sendall(chunk)
        except OSError:
            pass
        _shut(client)
        _shut(server)

    def _accept(self, listener: socket.socket) -> None:
        while True:
            try:
                client, _ = listener.accept()
            except OSError:
                return
            server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            server.connect(_DATABASE_ADDRESS)
            self.connections.extend([client, server])
            threading.Thread(
                target=self._pump_queries, args=(client, server), daemon=True
            ).start()
            threading.Thread(target=_pump, args=(server, client), daemon=True).start()

    def restore(self) -> None:
        if self.listener is not None:
            return
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        # NOTE: port 0 the first time, so the system picks a free one that restores reuse
        listener.bind((_PROXY_HOST, self.port))
        listener.listen()
        self.port = listener.getsockname()[1]
        PROXY_PORTS.add(self.port)
        self.listener = listener
        threading.Thread(target=self._accept, args=(listener,), daemon=True).start()

    def cut(self) -> None:
        if self.listener is not None:
            _shut(self.listener)
            self.listener = None
        for connection in self.connections:
            _shut(connection)
        self.connections.clear()


def build_proxied_engine(
    scratch_engine: Engine, port: int, password: Optional[str] = None
) -> Engine:
    with scratch_engine.connect() as connection:
        schema = connection.execute(text("SELECT current_schema()")).scalar_one()
    return create_engine(
        scratch_engine.url.set(host=_PROXY_HOST, port=port, password=password),
        pool_pre_ping=True,
        connect_args={"options": f"-csearch_path={schema},public"},
    )
