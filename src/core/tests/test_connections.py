"""#267: the organisation's business systems, as the Coordinator sees them.

The requests go through the real gateway code to recorded Odoos
(gateway_world.py), so both sides are tested together.

  - connecting: the credential is tried first, goes to OpenBao, and is never
    read back, shown, logged or stored in the database;
  - what may be asked: only what an administrator switched on, by the
    workspaces it is for, and in 100% Sovereign AI only of systems in the
    organisation's own place;
  - a system that is away makes one answer fail and nothing else;
  - every question is recorded, without what was asked or answered."""

from __future__ import annotations

import datetime as dt
import json
import logging

import httpx
import pytest

import connections
import jobs
import operational_mode
import tenancy
import test_application_keys as keys
from gateway_world import KEY, RECORDED
from gateway_world import Odoo as RecordedOdoo
from gateway_world import OpenBao
from test_application_keys import SERVICE, execute, infra, rows, run, sign_in

from gateway.access import Connections  # isort: skip
from gateway.app import create_app  # isort: skip
from gateway.capabilities import CHANGES  # isort: skip

base_coordinator = keys.coordinator
__all__ = ["infra"]

LEADS, ASKED, ANSWER = RECORDED["19"]["calls"][0]
NEW = {
    "name": "erp",
    "title": "Our ERP",
    "kind": "odoo",
    "endpoint": "https://erp.example.org/",
    "place": "own",
    "database": "nt19",
    "api_key": "READER00",
}
USE = {"title": "Our ERP", "capabilities": [LEADS], "workspaces": None, "enabled": True}


class Systems:
    """The Odoos by their address. READER00 stands for the key READER, as a key
    has at least eight characters, and LITTLE00 for LITTLE, who may see less."""

    def __init__(self):
        self.by_host = {"erp.example.org": RecordedOdoo("19")}

    def __call__(self, r):
        given = r.headers.get("authorization", "")
        known = {
            "bearer READER00": "bearer READER",
            "bearer LITTLE00": "bearer LITTLE",
        }.get(given, "bearer WRONG")
        if given:
            r.headers["authorization"] = known
        if r.url.host not in self.by_host:
            raise httpx.ConnectError("no such host")
        return self.by_host[r.url.host](r)


class World:
    def __init__(self, tmp_path):
        self.bao, self.systems = OpenBao(), Systems()
        for name, value in (
            ("writer", OpenBao.WRITER),
            ("reader", OpenBao.READER),
            ("key", KEY),
        ):
            (tmp_path / name).write_text(value)
        bao = httpx.MockTransport(self.bao)
        app = create_app()
        app.state.connections = Connections(
            "http://openbao:8200",
            tmp_path / "reader",
            transport=bao,
            systems=httpx.MockTransport(self.systems),
        )
        self.gateway_connections = app.state.connections
        self.up = True

        async def network(request):
            if not self.up:
                raise httpx.ConnectError("the gateway is away")
            return await httpx.ASGITransport(app).handle_async_request(request)

        class Network(httpx.AsyncBaseTransport):
            handle_async_request = staticmethod(network)

        connections.configure(
            connections.Store(
                "http://openbao:8200", tmp_path / "writer", transport=bao
            ),
            connections.Gateway(
                "http://gateway", str(tmp_path / "key"), transport=Network()
            ),
        )

    def secrets(self):
        return sorted(self.bao.kv)


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setenv("GATEWAY_KEY_FILE", str(tmp_path / "key"))
    monkeypatch.setenv("NETTRADES_JOB_SLOTS", "0")
    yield World(tmp_path)
    connections.configure(None, None)


@pytest.fixture
def coordinator(monkeypatch, base_coordinator, world, tmp_path):
    client, dsn = base_coordinator
    # The start of the service has set up its own.
    again = World(tmp_path)
    ada, _ = sign_in(client, dsn, "ada", "admin")
    return client, dsn, ada, again


def add(dsn, **change):
    return run(dsn, lambda p: connections.add(p, NEW | change, changed_by="test"))


def use(dsn, name="erp", **change):
    return run(
        dsn, lambda p: connections.change(p, name, USE | change, changed_by="test")
    )


def ask(dsn, workspace_id=None, capability=LEADS, arguments=ASKED):
    return run(
        dsn,
        lambda p: connections.ask(
            p, capability, arguments, workspace_id=workspace_id, asked_by="prn_x"
        ),
        max_size=8,
    )


def set_mode(dsn, mode):
    execute(dsn, "UPDATE nettrades_operational_mode SET mode = %s", mode)


# -----------------------------------------------------------------------------
# Connecting
# -----------------------------------------------------------------------------
def test_connect_ask_and_remove(infra, world, caplog):
    with caplog.at_level(logging.DEBUG):
        made = add(infra)
        assert made["available"] == RECORDED["19"]["test"]["capabilities"] | {
            name: "" for name in CHANGES
        }
        assert (made["version"], made["enabled"], made["capabilities"]) == (
            "19.0",
            False,
            [],
        )
        assert made["endpoint"] == "https://erp.example.org"
        # Nothing may be asked before somebody switches it on.
        with pytest.raises(connections.NotConnected):
            ask(infra)
        use(infra)
        found = ask(infra)
    assert found == {
        "answers": [{"connection": "erp", "title": "Our ERP"} | ANSWER],
        "failed": [],
    }
    # The trial left nothing, and the credential is in OpenBao only.
    assert world.secrets() == [
        "nettrades-connections/erp/access",
        "nettrades-connections/erp/rules",
    ]
    assert "READER00" not in caplog.text
    everything = rows(infra, "SELECT row_to_json(c)::text FROM nettrades_connection c")
    everything += rows(
        infra, "SELECT row_to_json(c)::text FROM nettrades_connection_change c"
    )
    assert everything and "READER00" not in str(everything)

    noted = rows(
        infra,
        "SELECT destination, port, initiated_by, failed, connection, purpose, result,"
        " records, row_to_json(e)::text FROM nettrades_egress_audit e ORDER BY id",
    )
    # The trial of the credential contacts the system as well.
    assert [n[:8] for n in noted] == [
        ("erp.example.org", 443, "test", False, None, "connection.test", "ok", None),
        ("erp.example.org", 443, "prn_x", False, "erp", LEADS, "ok", 1),
    ]
    assert not any("office" in n[8].lower() or "READER00" in n[8] for n in noted)

    run(infra, lambda p: connections.remove(p, "erp", changed_by="test"))
    assert world.secrets() == [] and run(infra, connections.listed) == []
    changes = rows(
        infra, "SELECT action, target FROM nettrades_audit WHERE domain = 'connection'"
        " ORDER BY entry",
    )  # fmt: skip
    assert changes == [("connect", "erp"), ("change", "erp"), ("remove", "erp")]


@pytest.mark.parametrize(
    "change, error, message",
    [
        ({"api_key": "somethingelse"}, connections.Refused, "refuses the API key"),
        ({"endpoint": "https://nobody.example.org"}, connections.Refused, "reached"),
        ({"kind": "nothing"}, connections.Refused, "complete"),
        ({"endpoint": "http://erp.example.org"}, connections.Invalid, "https"),
        ({"endpoint": "https://a:b@erp.example.org"}, connections.Invalid, "password"),
        ({"name": "Erp"}, connections.Invalid, "lower-case"),
        ({"name": "check-1"}, connections.Invalid, "name"),
        ({"name": "a/b"}, connections.Invalid, "name"),
        ({"name": "erp\n"}, connections.Invalid, "name"),
        ({"title": ""}, connections.Invalid, "title"),
        ({"title": "a\nb"}, connections.Invalid, "line"),
        ({"place": "moon"}, connections.Invalid, "place"),
        ({"api_key": "short"}, connections.Invalid, "8 to 4096"),
        ({"ca": "no certificate"}, connections.Invalid, "PEM"),
        ({"key_ends_on": "soon"}, connections.Invalid, "date"),
        ({"place": "cloud"}, connections.Refused, "100% Sovereign AI"),
    ],
)
def test_what_is_not_connected(infra, world, change, error, message):
    with pytest.raises(error, match=message):
        add(infra, **change)
    assert world.secrets() == [] and run(infra, connections.listed) == []


def test_a_name_is_used_once(infra, world):
    add(infra)
    before = json.dumps(world.bao.kv)
    with pytest.raises(connections.Exists):
        add(infra, title="Another")
    # Two at the same moment: the second finds the credential of the first.
    execute(infra, "DELETE FROM nettrades_connection")
    with pytest.raises(connections.Exists):
        add(infra, title="Another")
    assert json.dumps(world.bao.kv) == before


def test_the_database_fails_after_the_credential_was_stored(infra, world, monkeypatch):
    async def fails(*a):
        raise RuntimeError("the database is away")

    monkeypatch.setattr(connections, "_record", fails)
    with pytest.raises(RuntimeError):
        add(infra)
    assert world.secrets() == [] and run(infra, connections.listed) == []


def test_another_credential(infra, world):
    add(infra)
    use(infra)
    access = {k: NEW[k] for k in ("kind", "endpoint", "database", "api_key")}

    def renew(**c):
        new = access | c
        return run(infra, lambda p: connections.renew(p, "erp", new, changed_by="test"))

    with pytest.raises(connections.Refused):
        renew(api_key="somethingelse")
    with pytest.raises(connections.Invalid, match="kind"):
        renew(kind="other")
    assert ask(infra)["answers"], "the old one goes on"
    ends = dt.date.today() + dt.timedelta(days=80)
    assert renew(key_ends_on=ends.isoformat())["key_ends_on"] == ends
    assert len(world.bao.kv["nettrades-connections/erp/access"]) == 2
    assert ask(infra)["answers"]


# -----------------------------------------------------------------------------
# Who may ask what
# -----------------------------------------------------------------------------
def test_only_what_is_ticked_and_only_for_its_workspaces(infra, world):
    add(infra)
    run(infra, lambda p: tenancy.ensure_tenant(p, changed_by="test"))
    one = run(infra, lambda p: tenancy.create_workspace(p, "One", changed_by="test"))
    two = run(infra, lambda p: tenancy.create_workspace(p, "Two", changed_by="test"))
    one, two = one["workspace_id"], two["workspace_id"]
    use(infra, workspaces=[one])
    assert ask(infra, one)["answers"]
    for workspace, capability in (
        (two, LEADS),
        (None, LEADS),
        (one, "contacts.search"),
    ):
        with pytest.raises(connections.NotConnected):
            ask(infra, workspace, capability)
    use(infra, enabled=False)
    with pytest.raises(connections.NotConnected):
        ask(infra, one)
    for wrong, error in (
        ({"workspaces": []}, connections.Invalid),
        ({"workspaces": ["wsp_nothing"]}, connections.Invalid),
        ({"enabled": 1}, connections.Invalid),
        ({"capabilities": "all"}, connections.Invalid),
        ({"capabilities": ["users.delete"]}, connections.Refused),
    ):
        with pytest.raises(error):
            use(infra, **wrong)


def test_what_the_system_cannot_do_is_not_switched_on(infra, world):
    add(infra)
    little = RECORDED["19"]["little"]["capabilities"]
    execute(
        infra, "UPDATE nettrades_connection SET available = %s::jsonb",
        json.dumps(little),
    )  # fmt: skip
    with pytest.raises(connections.Refused, match="may not read CRM"):
        use(infra)


def test_the_gateway_checks_the_rules_too(infra, world):
    add(infra)
    use(infra)
    world.bao.kv["nettrades-connections/erp/rules"].append(
        {"enabled": True, "capabilities": []}
    )
    found = ask(infra)
    assert found["answers"] == []
    assert [f["kind"] for f in found["failed"]] == ["not_allowed"]
    # A test brings the two together again.
    run(infra, lambda p: connections.test(p, "erp"))
    assert ask(infra)["answers"]


def test_the_operational_mode(infra, world):
    set_mode(infra, operational_mode.HYBRID)
    add(infra, place="cloud")
    use(infra)
    assert ask(infra)["answers"]
    set_mode(infra, operational_mode.SOVEREIGN)
    asked = len(world.systems.by_host["erp.example.org"].asked)
    with pytest.raises(connections.NotConnected, match="100% Sovereign AI"):
        ask(infra)
    with pytest.raises(connections.Refused):
        run(infra, lambda p: connections.test(p, "erp"))
    assert len(world.systems.by_host["erp.example.org"].asked) == asked


# -----------------------------------------------------------------------------
# When something is away
# -----------------------------------------------------------------------------
def test_one_of_two_systems_is_away(infra, world):
    world.systems.by_host["two.example.org"] = RecordedOdoo("19")
    add(infra)
    add(infra, name="two", title="Shop", endpoint="https://two.example.org")
    use(infra)
    use(infra, "two", title="Shop")
    assert [a["title"] for a in ask(infra)["answers"]] == ["Our ERP", "Shop"]
    del world.systems.by_host["two.example.org"]
    found = ask(infra)
    assert [a["connection"] for a in found["answers"]] == ["erp"]
    assert found["failed"] == [
        {"connection": "two", "title": "Shop", "kind": "unreachable"}
        | {"message": "the system can't be reached"}
    ]
    noted = rows(
        infra, "SELECT connection, result, failed, records FROM nettrades_egress_audit"
        " ORDER BY id DESC LIMIT 2",
    )  # fmt: skip
    assert set(noted) == {("erp", "ok", False, 1), ("two", "unreachable", True, None)}


def test_a_server_without_a_gateway_has_no_connected_system(infra):
    # Not a fault: an installation without business systems works like this.
    connections.configure(None, None)
    with pytest.raises(connections.NotConnected, match="no business system"):
        ask(infra)


def test_only_the_named_system_is_asked(infra, world):
    # The ID of a record means something only in the system it came from.
    for name in ("two", "three"):
        world.systems.by_host[f"{name}.example.org"] = RecordedOdoo("19")
        add(infra, name=name, title=name, endpoint=f"https://{name}.example.org")
    use(infra, "two", title="two")

    def named(name):
        return run(
            infra,
            lambda p: connections.ask(
                p, LEADS, ASKED, workspace_id=None, asked_by="x", connection=name
            ),
            max_size=8,
        )

    assert [a["connection"] for a in named("two")["answers"]] == ["two"]
    # Naming a system doesn't go around the rules: this one isn't switched on.
    three = world.systems.by_host["three.example.org"]
    three.asked.clear()  # connecting it has asked it
    with pytest.raises(connections.NotConnected):
        named("three")
    assert not three.asked


def test_the_gateway_or_openbao_is_away(infra, world, tmp_path):
    add(infra)
    use(infra)
    world.up = False
    with pytest.raises(connections.Unavailable, match="can't be reached"):
        ask(infra)
    noted = rows(infra, "SELECT result, failed FROM nettrades_egress_audit ORDER BY id")
    assert noted == [("ok", False), ("unavailable", True)]
    world.up, world.bao.down = True, True
    with pytest.raises(connections.Unavailable):
        use(infra, enabled=False)
    assert run(infra, connections.listed)[0]["enabled"] is True
    (tmp_path / "key").write_text("")
    with pytest.raises(connections.Unavailable, match="isn't set up"):
        ask(infra)
    connections.configure(None, None)
    assert run(infra, lambda p: connections.connected(p, LEADS, workspace_id=None)) is (
        False
    )


# -----------------------------------------------------------------------------
# Every day
# -----------------------------------------------------------------------------
def test_the_daily_check_tells_administrators_once(infra, world):
    add(infra)
    use(infra)

    def work():
        """Both jobs of a day."""
        for job in (connections._check_all, connections._ending_keys):
            run(infra, lambda p: job(jobs.Work(p, 1, 1)), max_size=5)

    def told():
        return rows(
            infra, "SELECT title, body, roles FROM nettrades_notification ORDER BY 1"
        )

    work()
    assert told() == []
    del world.systems.by_host["erp.example.org"]
    work()
    work()
    assert told() == [
        ("Our ERP doesn't answer", "the system can't be reached", ["admin"])
    ]
    execute(
        infra, "UPDATE nettrades_connection SET key_ends_on = current_date + 14,"
        " status = 'failed'",
    )  # fmt: skip
    work()
    assert [t for t, _, _ in told()] == [
        "Our ERP doesn't answer",
        "The credential of Our ERP ends in 14 days",
    ]


# -----------------------------------------------------------------------------
# The API
# -----------------------------------------------------------------------------
def test_the_routes_and_who_may_use_them(coordinator):
    client, dsn, ada, world = coordinator
    ops, _ = sign_in(client, dsn, "ops", "operator")
    aud, _ = sign_in(client, dsn, "aud", "auditor")
    mia, _ = sign_in(client, dsn, "mia", "member")
    r = client.post("/connections", headers=ada, json=NEW)
    assert r.status_code == 201, r.text
    assert "READER00" not in r.text
    for path, method, body, may in (
        ("/connections", "GET", None, (ada, ops, aud, SERVICE)),
        ("/connections/erp/test", "POST", None, (ada, ops, SERVICE)),
        ("/connections/erp", "PUT", USE, (ada, SERVICE)),
    ):
        for headers in (ada, ops, aud, mia, SERVICE):
            r = client.request(method, path, headers=headers, json=body)
            assert r.status_code == (200 if headers in may else 403), (path, r.text)
    for headers in (ops, aud, mia):
        assert client.post("/connections", headers=headers, json=NEW).status_code == 403
        r = client.put("/connections/erp/access", headers=headers, json={})
        assert r.status_code == 403
        assert client.delete("/connections/erp", headers=headers).status_code == 403

    found = client.get("/connections", headers=ada).json()
    assert found["may_test"] and found["workspace_names"] == {}
    assert (
        found["may_change"]
        and not found["problem"]
        and found["kinds"]
        == [
            "odoo",
            "postgresql",
            "web-brave",
            "web-searxng",
        ]
    )
    assert found["capabilities"][LEADS]["about"] == "Leads and opportunities"
    assert found["connections"][0]["capabilities"] == [LEADS]
    for headers, may in ((ops, (False, True)), (aud, (False, False))):
        found = client.get("/connections", headers=headers).json()
        assert (found["may_change"], found["may_test"]) == may

    for body, status in (
        (NEW, 409),
        (NEW | {"name": "b", "api_key": "wrongwrong"}, 422),
        (NEW | {"name": "b", "password": "READER00"}, 422),
        ([NEW], 422),
    ):
        r = client.post("/connections", headers=ada, json=body)
        assert r.status_code == status, r.text
        assert "READER00" not in r.text and "wrongwrong" not in r.text
    r = client.post("/connections", headers=ada, content=b"x" * 100_001)
    assert r.status_code == 413
    assert client.put("/connections/none", headers=ada, json=USE).status_code == 404
    world.up = False
    found = client.get("/connections", headers=ada).json()
    assert found["connections"] and "can't be reached" in found["problem"]
    assert client.post("/connections/erp/test", headers=ada).status_code == 503
    assert client.get("/ready").status_code == 200
    assert client.delete("/connections/erp", headers=ada).status_code == 204
    assert world.secrets() == []
