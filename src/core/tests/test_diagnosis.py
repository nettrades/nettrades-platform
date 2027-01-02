"""#891: the page "Diagnosis": what works, what doesn't, and what to do.

With a real database. What the programs of the server would report is written
into it here. Measured: the page with 1,000 connected systems and 1,000 NODEs.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import re
import time
from pathlib import Path

import pytest

import connections
import diagnosis
import jobs
import model_store
import placement
import service_desk
import test_application_keys as keys
import updates
from test_application_keys import SERVICE, execute, infra, rows, run, sign_in
from test_connections import NEW, World, add, use, world

coordinator = keys.coordinator
__all__ = ["infra", "world"]  # the fixtures

ROOT = Path(__file__).resolve().parents[3]
MINUTE = dt.timedelta(minutes=1)
SAYS_IT = "the other system said this"


def service(name, **changed):
    said = {"service": name, "state": "running", "health": "healthy", "code": 0}
    return said | {"may": [], "once": False, "image": f"example/{name}:1"} | changed


GOOD = [
    service("postgres"),
    service("keycloak"),
    service("grafana"),
    service("infra-migrate", state="exited", health="", once=True),
]


CHECKED = {"at": "2027-01-01T00:00:00+00:00", "complete": True, "passed": 45}
CHECKED["found"] = []
TOMORROW = "2100-01-01T02:00:00+00:00"


def server_comes(dsn, services=GOOD, made=None, next_at=TOMORROW, checks=CHECKED):
    """The three programs of the server bring their reports."""
    now = dt.datetime.now(dt.timezone.utc)
    report = service_desk.read_report(
        json.dumps({"services": services, "checks": checks}).encode()
    )
    run(dsn, lambda p: service_desk.exchange(p, report))
    made = [now - 60 * MINUTE] if made is None else made
    backups = {
        "key": "x",
        "running": None,
        "backups": [{"name": "b", "bytes": 1, "at": at.isoformat()} for at in made],
        "next_at": next_at,
    }
    execute(
        dsn,
        "UPDATE nettrades_backup SET report = %s, reported_at = now()",
        json.dumps(backups),
    )
    execute(dsn, "UPDATE nettrades_model_store SET report = '{}', reported_at = now()")


def found(dsn, pools=None):
    """{ID: the check}"""

    async def look(pool):
        return await diagnosis.page(pools or Pools(pool))

    return {c["id"]: c for c in run(dsn, look)["checks"]}


class Pools:
    """As db.Pools, with one database for both."""

    def __init__(self, infra, checkpoints=None):
        self.infra, self.checkpoints = infra, checkpoints or infra

    def named(self):
        return {"nettrades_infra": self.infra, "checkpoints": self.checkpoints}


async def know_the_jobs(pool):
    """As a replica does at its start."""
    await jobs.Runner(pool)._know_the_jobs()


@pytest.fixture(autouse=True)
def engine(monkeypatch):
    """This computer's own engine answers, unless a test says otherwise."""

    async def there():
        return True

    monkeypatch.setattr(placement, "nodes_there", there)
    monkeypatch.setenv("NETTRADES_LOCAL_MODELS", "gemma")


# -----------------------------------------------------------------------------
# The list
# -----------------------------------------------------------------------------
def test_the_list_is_complete_and_described():
    ids = [c.id for c in diagnosis.CHECKS]
    assert len(ids) == len(set(ids))
    page = (ROOT / "docs" / "developer" / "diagnosis.md").read_text()
    assert set(re.findall(r"^\| `([a-z._]+)` \|", page, re.M)) == set(ids)
    for check in diagnosis.CHECKS:
        assert check.title and check.means.endswith(".")
        assert set(check.needs) <= set(ids[: ids.index(check.id)]), check.id


# -----------------------------------------------------------------------------
# What the checks say
# -----------------------------------------------------------------------------
def test_a_new_installation(infra):
    """Nobody has reported yet: that isn't known, and nothing is shown as bad
    that an administrator just hasn't set up."""
    said = {i: c["outcome"] for i, c in found(infra).items()}
    assert said == {
        "coordinator.database": "works",
        "coordinator.conversations": "works",
        "models": "works",
        "server.programs": "not_known",
        "server.services": "not_known",
        "server.installation": "not_known",
        "server.backups": "not_known",
        "server.updates": "not_used",
        "coordinator.jobs": "works",
        "nodes": "not_used",
        "connections": "not_used",
        "mail": "not_used",
        "mail.forgot_password": "not_used",
        "monitoring.alerts": "works",
    }


def test_everything_works(infra):
    server_comes(infra)
    said = found(infra)
    assert {c["outcome"] for c in said.values()} == {"works", "not_used"}
    assert said["server.services"]["text"] == "All 4 are as they should be."
    assert said["models"]["text"] == "gemma can answer."


def test_services(infra):
    server_comes(infra, [*GOOD, service("asr", health="unhealthy")])
    asr = found(infra)["server.services"]
    assert (asr["outcome"], asr["text"]) == ("limited", "1 of 5 need you.")
    assert [i["title"] for i in asr["items"]] == ["asr"]
    assert "button" not in asr["items"][0]  # the server offers nothing for it
    # Without the sign-in nobody can work. What fails is named first.
    server_comes(
        infra,
        [
            service("asr", state="exited", health="", code=0),
            service("keycloak", state="exited", health="", code=137),
        ],
    )
    services = found(infra)["server.services"]
    assert services["outcome"] == "fails"
    assert [(i["title"], i["text"]) for i in services["items"]] == [
        ("keycloak", "It ended with an error (code 137)."),
        ("asr", "It isn't started."),
    ]
    # What the server offers has a button, but nobody is led to stop anything.
    server_comes(
        infra,
        [
            service("asr", state="exited", code=137, may=["start"]),
            service("grafana", health="unhealthy", may=["stop", "restart"]),
            service("keycloak", health="starting", may=["restart"]),
        ],
    )
    buttons = {
        i["title"]: i.get("button") for i in found(infra)["server.services"]["items"]
    }
    assert buttons == {
        "asr": {"do": "start", "name": "asr"},
        "grafana": {"do": "restart", "name": "grafana"},
        "keycloak": None,
    }
    # One that starts is no fault of the core.
    server_comes(infra, [service("keycloak", health="starting")])
    assert found(infra)["server.services"]["outcome"] == "limited"


def test_the_server_is_silent(infra):
    """One cause, one line: how the services are, nobody knows then."""
    server_comes(infra, [service("keycloak", state="exited", code=1)])
    for table in ("service_desk", "backup", "model_store"):
        execute(
            infra,
            f"UPDATE nettrades_{table} SET reported_at = now() - interval '1 h'",
        )
    said = found(infra)
    programs = said["server.programs"]
    assert programs["outcome"] == "fails" and "systemctl" in programs["todo"]
    for left in ("server.services", "server.backups"):
        assert said[left]["outcome"] == "not_known"
        assert said[left]["because"] == "server.programs"
        assert said[left]["items"] == []
    # It says when it was looked at, and not that it was now.
    at = dt.datetime.fromisoformat(programs["at"])
    assert dt.datetime.now(dt.timezone.utc) - at > 59 * MINUTE


def test_one_program_is_silent(infra):
    server_comes(infra)
    execute(
        infra,
        "UPDATE nettrades_service_desk SET reported_at = now() - interval '1 h'",
    )
    said = found(infra)
    assert said["server.programs"]["outcome"] == "limited"
    assert [i["title"] for i in said["server.programs"]["items"]] == ["Services"]
    services = said["server.services"]
    assert (services["outcome"], services["because"]) == ("not_known", None)
    assert said["server.backups"]["outcome"] == "works"


def test_a_long_backup_is_not_silence(infra):
    server_comes(infra)
    execute(
        infra,
        "UPDATE nettrades_backup SET reported_at = now() - interval '2 h',"
        """ report = report || '{"running": {"what": "run", "since": "x"}}'""",
    )
    assert found(infra)["server.programs"]["outcome"] == "works"


def test_backups(infra):
    now = dt.datetime.now(dt.timezone.utc)
    server_comes(infra, made=[])
    assert found(infra)["server.backups"]["text"] == "There is none yet."
    server_comes(infra, made=[now - dt.timedelta(days=3)])
    old = found(infra)["server.backups"]
    assert (old["outcome"], old["text"]) == (
        "limited",
        "The last one is more than a day old.",
    )
    server_comes(infra, next_at=None)
    assert "no timer" in found(infra)["server.backups"]["text"]


def test_the_engine_is_away(infra, monkeypatch):
    async def away():
        return False

    monkeypatch.setattr(placement, "nodes_there", away)
    models = found(infra)["models"]
    assert (models["outcome"], models["text"]) == ("fails", "None can answer now.")
    assert models["items"][0]["title"] == "This computer's own engine"
    # Another one that answers: it works, and somebody should look.
    others = placement.engines()
    others["engines"].append(
        {
            "engine": "rack",
            "kind": "vllm",
            "models": ["big"],
            "usable": True,
            "why_not": None,
        }
    )
    monkeypatch.setattr(placement, "engines", lambda: others)
    models = found(infra)["models"]
    assert (models["outcome"], models["text"]) == ("limited", "big can answer.")


def test_no_model_at_all(infra, monkeypatch):
    monkeypatch.setattr(placement, "without_local_engine", lambda: True)
    models = found(infra)["models"]
    assert (models["outcome"], models["text"]) == ("fails", "There is no model yet.")


def test_nodes_that_are_switched_off_are_no_fault(infra):
    execute(
        infra,
        "INSERT INTO nettrades_rpc_node (node_key, hostname, state, last_heartbeat)"
        " SELECT 'n' || i, 'pc', 'active', now() - make_interval(mins => i * 2)"
        " FROM generate_series(0, 3) i",
    )
    nodes = found(infra)["nodes"]
    assert nodes["outcome"] == "works"
    assert nodes["text"].startswith("2 of 4 computers answer.")
    execute(
        infra, "UPDATE nettrades_rpc_node SET last_heartbeat = now() - interval '1 d'"
    )
    assert found(infra)["nodes"]["outcome"] == "limited"


def test_the_installation(infra):
    def checks(*found, **more):
        said = {"at": "2027-01-01T00:00:00+00:00", "complete": True, "passed": 40}
        outcomes = [dict(zip(("outcome", "text", "todo"), f)) for f in found]
        server_comes(infra, checks=said | {"found": outcomes} | more)
        return found_here()

    def found_here():
        return found(infra)["server.installation"]

    server_comes(infra, checks=None)  # by a program that is older, or hasn't looked yet
    assert found_here()["outcome"] == "not_known"
    good = checks(("warn", "a file is made later", ""))
    assert (good["outcome"], good["text"]) == ("works", "40 checks passed.")
    assert (good["items"], good["at"]) == ([], "2027-01-01T00:00:00+00:00")
    # A service that is away is named once, under Services.
    bad = checks(
        ("fail", "grafana container is not running", "start it"),
        ("fail", "OpenBao is sealed (or unreachable)", "scripts/init-openbao.sh"),
        ("unknown", "whether a container runs", ""),
    )
    assert (bad["outcome"], bad["text"]) == ("fails", "1 check failed, and 40 passed.")
    assert [(i["text"], i["todo"]) for i in bad["items"]] == [
        (
            "OpenBao is sealed (or unreachable)",
            "On the server: scripts/init-openbao.sh",
        ),
        ("Not known: whether a container runs", ""),
    ]
    assert checks(("unknown", "x", ""))["outcome"] == "not_known"
    assert checks(complete=False, passed=3)["outcome"] == "not_known"


def test_the_page_waits_for_the_server_until_it_has_looked(infra):
    async def checking(pool):
        return (await diagnosis.page(Pools(pool)))["checking"]

    server_comes(infra)
    assert run(infra, checking) is False
    run(infra, service_desk.ask_for_checks)
    assert run(infra, checking) is True
    server_comes(infra)  # still with the old ones
    assert run(infra, checking) is True
    server_comes(infra, checks=CHECKED | {"at": "2027-01-01T00:00:00.500+00:00"})
    assert run(infra, checking) is False


def test_a_connected_system_says_what_to_do(infra, world):
    add(infra)
    use(infra)
    assert found(infra)["connections"]["outcome"] == "works"
    execute(
        infra,
        "UPDATE nettrades_connection SET status = 'failed', last_test_step = 'port',"
        " last_test_error = %s",
        SAYS_IT,
    )
    said = found(infra)["connections"]
    (item,) = said["items"]
    assert said["outcome"] == "fails"
    assert item["text"] == "The connection is refused on this port."
    assert "Check the port" in item["todo"]
    assert item["button"]["do"] == "test"
    assert SAYS_IT not in json.dumps(said)
    # One that is switched off is nobody's fault.
    execute(infra, "UPDATE nettrades_connection SET enabled = false")
    assert found(infra)["connections"]["outcome"] == "not_used"


def test_jobs(infra):
    run(infra, know_the_jobs)
    assert found(infra)["coordinator.jobs"]["outcome"] == "works"
    execute(
        infra,
        "UPDATE nettrades_job SET failures = 2 WHERE name = 'connections.check'",
    )
    said = found(infra)["coordinator.jobs"]
    assert said["outcome"] == "limited"
    assert said["items"] == [
        {
            "title": "Tests the connected business systems",
            "text": "connections.check",
            "button": {"do": "run", "name": "connections.check"},
        }
    ]
    execute(infra, "UPDATE nettrades_job SET next_run_at = now() - interval '1 h'")
    assert found(infra)["coordinator.jobs"]["outcome"] == "fails"


def test_updates(infra):
    report = {
        "installed": "1.2.0",
        "fixed": [],
        "policy": {},
        "history": [
            {"at": "2027-01-01T02:00:00Z", "result": "went back", "to": "1.3.0"}
        ],
        "next": {"version": "2.0.0", "changes": []},
    }

    def come():
        read = updates.read_report(json.dumps(report).encode())
        run(infra, lambda p: updates.exchange(p, read))
        return found(infra)["server.updates"]

    assert come()["outcome"] == "limited"
    report["history"][0]["result"] = "needs help"
    assert come()["outcome"] == "fails"
    report["history"][0]["result"] = "installed"
    said = come()
    assert said["outcome"] == "works"
    assert said["text"].endswith("Version 2.0.0 waits for you, under Updates.")
    execute(infra, "UPDATE nettrades_update SET reported_at = now() - interval '2 h'")
    assert found(infra)["server.updates"]["outcome"] == "fails"


def test_alerts(infra, monkeypatch):
    execute(
        infra,
        "INSERT INTO nettrades_alert (name, told, title, told_at)"
        " VALUES ('Disk', '{a}', 'The disk is nearly full', now())",
    )
    said = found(infra)["monitoring.alerts"]
    assert (said["outcome"], said["text"]) == ("limited", "1 alert at the moment.")
    monkeypatch.setenv("NETTRADES_MODULES", "models")
    assert found(infra)["monitoring.alerts"]["outcome"] == "not_used"


# -----------------------------------------------------------------------------
# When looking itself goes wrong
# -----------------------------------------------------------------------------
def test_the_database_is_away(infra):
    """One line says it, and the answer still comes, and soon."""

    async def look(pool):
        await pool.close()
        return await diagnosis.page(Pools(pool))

    began = time.monotonic()
    page = run(infra, look)
    assert time.monotonic() - began < 5
    first, *others = page["checks"]
    assert (first["id"], first["outcome"]) == ("coordinator.database", "fails")
    assert "nettrades doctor" in first["todo"]
    assert {(c["outcome"], c["because"]) for c in others} == {
        ("not_known", "coordinator.database")
    }


def test_a_check_that_hangs_or_fails_is_not_known(infra, monkeypatch):
    async def hangs(here):
        await asyncio.sleep(60)

    async def fails(here):
        raise RuntimeError(SAYS_IT)

    changed = {"nodes": hangs, "mail": fails}
    checks = tuple(
        diagnosis.Check(c.id, c.title, c.means, changed.get(c.id, c.look), c.needs)
        for c in diagnosis.CHECKS
    )
    monkeypatch.setattr(diagnosis, "CHECKS", checks)
    monkeypatch.setattr(diagnosis, "SECONDS", 0.5)
    said = found(infra)
    assert (said["nodes"]["outcome"], said["nodes"]["text"]) == (
        "not_known",
        "It took too long to look.",
    )
    assert said["mail"]["outcome"] == "not_known"
    assert SAYS_IT not in json.dumps(said)
    assert said["coordinator.jobs"]["outcome"] == "works"


# -----------------------------------------------------------------------------
# Checking again
# -----------------------------------------------------------------------------
def test_the_systems_are_tested_once_however_many_ask(infra, world):
    add(infra)
    use(infra)
    add(infra, name="crm")
    use(infra, "crm")

    async def all_ask(pool):
        await know_the_jobs(pool)
        before = (await diagnosis.page(Pools(pool)))["checking"]
        asked = await asyncio.gather(*(diagnosis.check_again(pool) for _ in range(5)))
        return before, asked, (await diagnosis.page(Pools(pool)))["checking"]

    before, asked, after = run(infra, all_ask)
    assert (before, sorted(asked), after) == (False, [False] * 4 + [True], True)
    world.systems.by_host.clear()
    run(infra, lambda p: connections._check_all(jobs.Work(p, 1, 1)))
    assert found(infra)["connections"]["text"] == "2 of 2 systems didn't answer."


def test_the_part_that_asks_is_away(infra, world):
    """No connected system is at fault then, and what was known of them stays."""
    add(infra)
    use(infra)
    world.up = False
    with pytest.raises(jobs.JobFailed, match="Gateway"):
        run(infra, lambda p: connections._check_all(jobs.Work(p, 1, 1)))
    said = found(infra)["connections"]
    assert said["outcome"] == "fails" and said["items"] == []
    assert "connector-gateway" in said["todo"]
    assert rows(infra, "SELECT status FROM nettrades_connection") == [("ok",)]


def test_the_longest_untested_is_first(infra, world, monkeypatch):
    for name in ("one", "two", "three"):
        add(infra, name=name)
        use(infra, name)
    execute(infra, "UPDATE nettrades_connection SET last_test_at = now()")
    execute(
        infra,
        "UPDATE nettrades_connection SET last_test_at = now() - interval '1 d'"
        " WHERE name = 'two'",
    )
    tested, going = [], []

    async def test(pool, name):
        going.append(name)
        assert len(going) <= connections.TESTS_AT_ONCE
        await asyncio.sleep(0)
        tested.append(name)
        going.remove(name)

    monkeypatch.setattr(connections, "test", test)
    run(infra, lambda p: connections._check_all(jobs.Work(p, 1, 1)))
    assert tested == ["two", "one", "three"]


# -----------------------------------------------------------------------------
# The page
# -----------------------------------------------------------------------------
def test_who_may(coordinator):
    client, dsn = coordinator
    run(dsn, know_the_jobs)
    people = {r: sign_in(client, dsn, r, r)[0] for r in ("admin", "operator", "member")}
    assert client.get("/diagnosis", headers=people["member"]).status_code == 403
    seen = client.get("/diagnosis", headers=people["operator"]).json()
    assert seen["may_change"] is False and seen["details"] is None
    assert "technical" not in seen["checks"][0] and seen["versions"] is None
    for who, code in (("operator", 403), ("admin", 202)):
        r = client.post("/diagnosis/checks", headers=people[who])
        assert r.status_code == code, r.text
    assert r.json()["checking"] is True
    for who, code in (("operator", 403), ("admin", 200)):
        r = client.put("/diagnosis/details", headers=people[who], json={"on": True})
        assert r.status_code == code, r.text


def test_more_detail_ends_by_itself_and_is_recorded(coordinator):
    client, dsn = coordinator
    admin = sign_in(client, dsn, "ada", "admin")[0]

    def switch(on):
        r = client.put("/diagnosis/details", headers=admin, json={"on": on})
        assert r.status_code == 200, r.text
        return r.json()

    shown = switch(True)
    until = dt.datetime.fromisoformat(shown["details"]["until"])
    left = until - dt.datetime.now(dt.timezone.utc)
    assert 59 * MINUTE < left <= 60 * MINUTE
    assert shown["versions"]["postgres"].startswith("16")
    assert all(c["took_ms"] >= 0 and "technical" in c for c in shown["checks"])
    execute(dsn, "UPDATE nettrades_diagnosis SET details_until = now()")
    assert client.get("/diagnosis", headers=SERVICE).json()["details"] is None
    switch(False)  # has ended already: nothing to record
    switch(True)
    assert switch(False)["details"] is None
    said = rows(
        dsn,
        "SELECT action, target FROM nettrades_audit WHERE domain = 'diagnosis'"
        " ORDER BY id",
    )
    assert [tuple(r) for r in said] == [
        (action, "more detail") for action in ("show", "show", "hide")
    ]


@pytest.mark.parametrize("body", [{}, {"on": 1}, {"on": True, "hours": 5}])
def test_what_is_no_switch(coordinator, body):
    client, _ = coordinator
    r = client.put("/diagnosis/details", headers=SERVICE, json=body)
    assert r.status_code == 422


def test_no_secret_even_with_more_detail(coordinator, world, tmp_path):
    client, dsn = coordinator
    again = World(tmp_path)  # the start of the service has set up its own
    add(dsn)
    use(dsn)
    again.systems.by_host.clear()
    run(dsn, lambda p: connections._check_all(jobs.Work(p, 1, 1)))
    seen = client.put("/diagnosis/details", headers=SERVICE, json={"on": True})
    assert seen.json()["details"] and NEW["api_key"] not in seen.text


# -----------------------------------------------------------------------------
# How long it takes
# -----------------------------------------------------------------------------
def test_with_a_thousand_connections_and_nodes(infra, world):
    add(infra)
    use(infra)
    columns = ", ".join(
        r[0]
        for r in rows(
            infra,
            "SELECT column_name FROM information_schema.columns"
            " WHERE table_name = 'nettrades_connection'"
            " AND column_name NOT IN ('name', 'status')",
        )
    )
    execute(
        infra,
        f"INSERT INTO nettrades_connection (name, status, {columns})"
        f" SELECT 'erp-' || i, CASE WHEN i %% 2 = 0 THEN 'failed' ELSE 'ok' END,"
        f" {columns} FROM nettrades_connection, generate_series(1, 999) i",
    )
    execute(
        infra,
        "INSERT INTO nettrades_rpc_node (node_key, hostname, state, last_heartbeat)"
        " SELECT 'n' || i, 'pc', 'active', now() FROM generate_series(1, 1000) i",
    )
    server_comes(infra)

    async def measure(pool):
        took = []
        for _ in range(20):
            began = time.perf_counter()
            page = await diagnosis.page(Pools(pool))
            took.append((time.perf_counter() - began) * 1000)
        return page, sorted(took)

    page, took = run(infra, measure)
    said = {c["id"]: c for c in page["checks"]}
    assert said["connections"]["text"] == "499 of 1,000 systems didn't answer."
    assert len(said["connections"]["items"]) == diagnosis.SHOWN
    assert said["connections"]["more"] == 499 - diagnosis.SHOWN
    assert said["nodes"]["text"] == "1,000 computers, and all of them answer."
    size = len(json.dumps(page))
    print(f"\n{took[10]:.0f} ms in the middle, {took[-1]:.0f} at most, {size} bytes")
    assert took[10] < 500 and size < 50_000
