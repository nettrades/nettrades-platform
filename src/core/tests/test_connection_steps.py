"""#891: a connection that doesn't work says how far it came.

The gateway's side with real sockets: a name that nobody has, a port where
nothing listens, a service without encryption, a certificate that isn't
trusted. Then the Coordinator's side: what it keeps, and what people read.
"""

from __future__ import annotations

import asyncio
import json
import socket
import threading

import pytest

import connection_steps
import connections
from mail_server import PASSWORD, USER, MailServer
from test_application_keys import infra, rows
from test_application_keys import run as with_pool
from test_connections import add, ask, use, world

from adapters.odoo import Odoo  # isort: skip
from adapters.smtp import Smtp  # isort: skip
from adapters.sql import Sql  # isort: skip
from gateway import steps  # isort: skip
from gateway.errors import ConnectorError  # isort: skip

__all__ = ["infra", "world"]  # the fixtures

SECRET = "the-secret-of-this-test"


class Listener:
    """Takes connections, and answers each with the same bytes."""

    def __init__(self, answer: bytes):
        self._answer = answer
        self._socket = socket.create_server(("127.0.0.1", 0))
        self.port = self._socket.getsockname()[1]
        threading.Thread(target=self._listen, daemon=True).start()

    def _listen(self):
        while True:
            try:
                connection, _ = self._socket.accept()
            except OSError:
                return
            with connection:
                try:
                    connection.recv(4096)
                    connection.sendall(self._answer)
                except OSError:
                    pass

    def close(self):
        self._socket.shutdown(socket.SHUT_RDWR)
        self._socket.close()


@pytest.fixture
def plain():
    """A web server without encryption."""
    made = Listener(b"HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\n\r\n")
    yield made
    made.close()


@pytest.fixture
def encrypted(tmp_path):
    """A server whose certificate comes from an authority that nobody knows."""
    made = MailServer(tmp_path, tls=True)
    yield made
    made.close()


def closed_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def failing(make, **access):
    """What the connector says about a system that can't be reached."""

    async def main():
        system = make(
            {"user": USER, "api_key": SECRET, "ca": "", "database": "x"} | access
        )
        try:
            with pytest.raises(ConnectorError) as e:
                await system.test()
            return e.value
        finally:
            await system.close()

    return asyncio.run(main())


def web(host, port):
    return failing(Odoo, endpoint=f"https://{host}:{port}")


def database(host, port):
    return failing(lambda a: Sql(a, {}), endpoint=f"postgresql://{host}:{port}")


def post(host, port, monkeypatch, scheme="smtp"):
    monkeypatch.setattr("adapters.smtp.PORTS", (port,))
    return failing(Smtp, endpoint=f"{scheme}://{host}:{port}")


# -----------------------------------------------------------------------------
# The gateway
# -----------------------------------------------------------------------------
def test_a_web_system(plain, encrypted):
    for (host, port), step in (
        (("nobody.invalid", 443), "name"),
        (("127.0.0.1", closed_port()), "port"),
        # A name with two addresses, an error for each.
        (("localhost", closed_port()), "port"),
        (("127.0.0.1", plain.port), "encryption"),
        (("127.0.0.1", encrypted.port), "certificate"),
    ):
        e = web(host, port)
        assert (e.kind, e.step) == ("unreachable", step), (host, port)
        assert e.body()["error"]["step"] == step
        assert host not in str(e) and SECRET not in str(e)


def test_a_database(plain):
    for (host, port), step in (
        (("nobody.invalid", 5432), "name"),
        (("127.0.0.1", closed_port()), "port"),
        (("127.0.0.1", plain.port), "encryption"),
    ):
        e = database(host, port)
        assert (e.kind, e.step) == ("unreachable", step), (host, port)
        assert host not in str(e) and SECRET not in str(e)


def test_a_database_without_encryption():
    made = Listener(b"N")  # what PostgreSQL says then
    try:
        assert database("127.0.0.1", made.port).step == "encryption"
    finally:
        made.close()


def test_a_mail_server(tmp_path, encrypted, monkeypatch):
    for (host, port, scheme), step in (
        (("nobody.invalid", 587, "smtp"), "name"),
        (("127.0.0.1", closed_port(), "smtp"), "port"),
        (("127.0.0.1", encrypted.port, "smtps"), "certificate"),
    ):
        e = post(host, port, monkeypatch, scheme)
        assert (e.kind, e.step) == ("unreachable", step), (host, port)
    without = MailServer(tmp_path, starttls=False)
    try:
        for scheme in ("smtp", "smtps"):
            e = post("127.0.0.1", without.port, monkeypatch, scheme)
            assert e.step == "encryption", scheme
    finally:
        without.close()


def test_a_refused_password_is_the_sign_in(tmp_path, monkeypatch):
    server = MailServer(tmp_path)
    try:
        monkeypatch.setattr("adapters.smtp.PORTS", (server.port,))
        at = {"endpoint": f"smtp://127.0.0.1:{server.port}", "ca": server.ca}
        e = failing(Smtp, **at)
        assert (e.kind, e.step) == ("refused", "sign_in")
    finally:
        server.close()


def test_a_loop_in_the_causes_ends():
    a, b = OSError("a"), OSError("b")
    a.__cause__, b.__cause__ = b, a
    assert steps.of(a) == "address"


def test_the_address_that_came_furthest_counts():
    both = ExceptionGroup("x", [OSError("no route"), ConnectionRefusedError()])
    outer = OSError("All connection attempts failed")
    outer.__cause__ = both
    assert steps.of(outer) == "port"


# -----------------------------------------------------------------------------
# The Coordinator
# -----------------------------------------------------------------------------
def test_both_know_the_same_steps():
    assert tuple(connection_steps.STEPS) == steps.STEPS


def test_what_people_read():
    said = connection_steps.problem("port")
    assert [s["result"] for s in said["steps"]] == [
        *("works", "works", "failed"),
        *["not_known"] * 5,
    ]
    assert said["steps"][2]["title"] == "Port" and said["todo"]
    for unknown in ("", "elsewhere", None, 7):
        assert connection_steps.problem(unknown) is None
        assert connection_steps.explained("It fails", unknown) == "It fails"


def test_the_step_is_kept_and_goes_when_it_works(infra, world, monkeypatch):
    add(infra)
    use(infra)

    def now():
        return rows(infra, "SELECT status, last_test_step FROM nettrades_connection")[0]

    def test():
        return with_pool(infra, lambda p: connections.test(p, "erp"))

    answers = world.systems.by_host.copy()
    world.systems.by_host.clear()
    row = test()
    assert row["last_test_error"] == "the system can't be reached"
    assert now() == ("failed", "address")
    world.systems.by_host.update(answers)
    assert test()["status"] == "ok" and now() == ("ok", "")


def test_a_form_that_is_not_saved_says_what_to_do(infra, world):
    world.systems.by_host.clear()
    with pytest.raises(connections.Refused) as e:
        add(infra)
    assert connection_steps.STEPS["address"].todo in str(e.value)


def test_whoever_asks_a_question_hears_only_that_it_does_not_answer(infra, world):
    add(infra)
    use(infra)
    world.systems.by_host.clear()
    said = json.dumps(ask(infra))
    assert "can't be reached" in said
    for step in connection_steps.STEPS.values():
        assert step.wrong not in said and step.todo not in said
    assert '"step"' not in said
