"""#778: the services of the server, for the Coordinator's administrator.

The program on the server is tested in test_service_console.py. Here: which
orders are taken and which are refused with the reason, who may see and who may
change, and what is recorded.
"""

from __future__ import annotations

import json

import pytest

import server_orders
import service_desk
import test_application_keys as keys
from test_application_keys import SERVICE, execute, infra, rows, run, sign_in

coordinator = keys.coordinator
__all__ = ["infra"]  # the fixture


def service(name, *may, **changed):
    said = {"service": name, "state": "running", "health": "", "may": list(may)}
    return said | changed


SERVICES = [
    service("grafana", "restart", "stop"),
    service("postgres", "restart"),
    service("asr", "start", state="exited"),
    service("infra-migrate", state="exited"),
]


RESULT = {"what": "restart", "service": "grafana"}


def come(dsn, **changed):
    said = {"services": SERVICES, "result": None} | changed
    raw = service_desk.read_report(json.dumps(said).encode())
    return run(dsn, lambda p: service_desk.exchange(p, raw))["order"]


@pytest.fixture
def console(coordinator):
    client, dsn = coordinator
    come(dsn)
    return client, dsn, sign_in(client, dsn, "ada", "admin")[0]


def order(console, what, name):
    client, _, admin = console
    body = {"what": what, "service": name}
    return client.post("/service-desk/orders", headers=admin, json=body)


def refused(console, what, name):
    r = order(console, what, name)
    assert r.status_code == 409, r.text
    return r.json()["detail"]


def test_before_the_server_came(coordinator):
    client, dsn = coordinator
    admin = sign_in(client, dsn, "ada", "admin")[0]
    seen = client.get("/service-desk", headers=admin).json()
    assert (seen["server"], seen["silent"], seen["services"]) == (False, False, [])
    assert "hasn't come yet" in refused((client, dsn, admin), "restart", "grafana")


def test_from_the_order_to_the_result(console):
    client, dsn, admin = console
    r = order(console, "restart", "grafana")
    assert r.status_code == 202, r.text
    asked = r.json()["asked"]
    assert (asked["what"], asked["service"]) == ("restart", "grafana")
    assert "an order already" in refused(console, "stop", "grafana")
    given = come(dsn)
    assert (given["what"], given["service"]) == ("restart", "grafana")
    # It stays until the server says how it went, also when that takes long.
    assert come(dsn)["id"] == given["id"]
    assert come(dsn, result={"id": "of another", "ok": True})["id"] == given["id"]
    assert come(dsn, result={**given, "ok": True}) is None
    seen = client.get("/service-desk", headers=admin).json()
    assert seen["asked"] is None and seen["result"]["ok"]
    assert [s["service"] for s in seen["services"]][0] == "grafana"
    assert order(console, "stop", "grafana").status_code == 202


def test_what_is_not_possible_is_refused_with_the_reason(console):
    assert "nobody could start it" in refused(console, "stop", "postgres")
    assert "can't be asked to start now" in refused(console, "start", "grafana")
    assert "can't be asked to stop now" in refused(console, "stop", "asr")
    assert "can't be asked to restart" in refused(console, "restart", "infra-migrate")


@pytest.mark.parametrize(
    "body",
    [
        {"what": "rm", "service": "grafana"},
        {"what": "restart"},
        {"what": "restart", "service": ""},
        {"what": "restart", "service": "elsewhere"},
        {"what": "restart", "service": "grafana; id"},
        {"what": "restart", "service": "--help"},
        {"what": "restart", "service": "x" * 101},
        {"what": "restart", "service": ["grafana"]},
        {"what": "restart", "service": "grafana", "with": "x"},
        {"service": "grafana"},
    ],
)
def test_what_is_no_order(console, body):
    client, dsn, admin = console
    r = client.post("/service-desk/orders", headers=admin, json=body)
    assert r.status_code == 422, r.text
    assert come(dsn) is None


def test_an_order_is_taken_back_or_forgotten(console):
    client, dsn, admin = console
    assert client.delete("/service-desk/orders", headers=admin).status_code == 409
    order(console, "start", "asr")
    r = client.delete("/service-desk/orders", headers=admin)
    assert r.status_code == 200 and r.json()["asked"] is None
    assert come(dsn) is None
    order(console, "start", "asr")
    execute(dsn, "UPDATE nettrades_service_desk SET asked_at = now() - interval '2 d'")
    assert come(dsn) is None
    assert client.get("/service-desk", headers=admin).json()["asked"] is None


def test_it_says_when_the_server_is_silent(console):
    client, dsn, admin = console
    execute(
        dsn,
        "UPDATE nettrades_service_desk SET reported_at = now() - interval '20 min'",
    )
    seen = client.get("/service-desk", headers=admin).json()
    assert seen["silent"] and len(seen["services"]) == len(SERVICES)


def test_who_may_see_who_may_change_and_what_is_recorded(console):
    client, dsn, admin = console
    for role, sees in (("operator", 200), ("auditor", 200), ("member", 403)):
        who = sign_in(client, dsn, role, role)[0]
        r = client.get("/service-desk", headers=who)
        assert r.status_code == sees, role
        assert sees == 403 or r.json()["may_change"] is False
        body = {"what": "restart", "service": "grafana"}
        r = client.post("/service-desk/orders", headers=who, json=body)
        assert r.status_code == 403, role
        assert client.delete("/service-desk/orders", headers=who).status_code == 403
    assert client.get("/service-desk").status_code == 401
    assert client.get("/service-desk", headers=SERVICE).json()["may_change"]
    order(console, "restart", "grafana")
    client.delete("/service-desk/orders", headers=admin)
    said = rows(
        dsn,
        "SELECT action, target FROM nettrades_audit WHERE domain = 'service'"
        " ORDER BY id",
    )
    assert [tuple(r) for r in said] == [
        ("restart", "grafana"),
        ("take_back", "grafana"),
    ]


def test_the_record_says_for_which_check_and_how_it_went(console):
    """An order from the page Diagnosis (#892)."""
    client, dsn, admin = console
    body = {"what": "restart", "service": "grafana", "check": "server.services"}
    r = client.post("/service-desk/orders", headers=admin, json=body)
    assert r.status_code == 202, r.text
    given = come(dsn)
    come(dsn, result={"id": given["id"], "ok": False, "code": "docker"} | RESULT)
    # The same answer once more changes nothing.
    come(dsn, result={"id": given["id"], "ok": False, "code": "docker"} | RESULT)
    said = rows(
        dsn,
        "SELECT action, target, detail, changed_by FROM nettrades_service_desk_change"
        " ORDER BY id",
    )
    why = {"check": "server.services"}
    went = why | {"what": "restart", "why": "docker"}
    assert [tuple(r)[:3] for r in said] == [
        ("restart", "grafana", why),
        ("not_done", "grafana", went),
    ]
    assert said[0][3] == said[1][3]
    for wrong in ("Server", "a b", "x" * 61, "<img>", 1):
        r = client.post(
            "/service-desk/orders", headers=admin, json=body | {"check": wrong}
        )
        assert r.status_code == 422, wrong


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"[]",
        b"{}",
        b'{"services": [{"service": "x"}]}',
        b'{"services": [{"service": 1, "state": "", "health": "", "may": []}]}',
        b'{"services": [{"service": "x", "state": "", "health": "", "may": "stop"}]}',
        b'{"services": [], "result": {}}',
        b'{"services": [], "checks": {}}',
        b'{"services": [], "checks": {"at": "2026-01-01", "complete": true,'
        b' "passed": 1, "found": []}}',
        b'{"services": [], "checks": {"at": "2026-01-01T00:00:00+00:00",'
        b' "complete": true, "passed": 1, "found": [{"outcome": "x"}]}}',
        b" " * (server_orders.MAX_REPORT + 1),
    ],
)
def test_what_is_no_report(raw):
    with pytest.raises(service_desk.Invalid):
        service_desk.read_report(raw)
