"""#623: one way out, and a record of everything that takes it.

Covered here, with a real database:
  - a request to the outside has its row before it is sent, and how it went
    and how much it was afterwards, also when the reader stops in the middle;
  - without a record, without a reason, or in a mode that doesn't allow it,
    nothing is sent;
  - what stays on the organisation's own computers isn't recorded, and in 100%
    Sovereign AI the list of what went outside stays empty;
  - the sums by day are the same before and after they are added up;
  - the screen and the export, and who may see them;
  - every client of src/core goes through egress.py.
"""

from __future__ import annotations

import ast
import asyncio
import csv
import datetime as dt
import io
from pathlib import Path

import httpx
import pytest

import egress
import jobs
import operational_mode
import test_application_keys as keys
from test_application_keys import SERVICE, execute, infra, rows, run, sign_in

base_coordinator = keys.coordinator
__all__ = ["infra"]  # the fixture
CORE = Path(__file__).resolve().parents[1]
OUT = "https://api.example.org/v1/chat"


@pytest.fixture
def coordinator(monkeypatch, base_coordinator):
    return base_coordinator


@pytest.fixture(autouse=True)
def nothing_stays_set():
    yield
    egress.configure(None)
    operational_mode.configure(None)
    operational_mode.reset_cache()


class World:
    """The outside: what came there, and what the record said meanwhile."""

    def __init__(self, dsn):
        self.dsn, self.asked, self.status, self.breaks = dsn, [], 200, False
        self.recorded_first = []

    async def __call__(self, request):
        self.asked.append(str(request.url))
        self.recorded_first += rows(
            self.dsn, "SELECT result FROM nettrades_egress_audit"
        )

        async def body():
            yield b"first,"
            if self.breaks:
                raise httpx.ReadError("the connection broke")
            yield b"second"

        return httpx.Response(self.status, content=body())


@pytest.fixture
def world(infra):
    return World(infra)


def send(world, work, mode="cloud", *, pool=True):
    """Runs work(client) in this mode, as the running service would."""

    async def go(p):
        execute(world.dsn, "UPDATE nettrades_operational_mode SET mode = %s", mode)
        operational_mode.configure(p)
        operational_mode.reset_cache()
        egress.configure(p if pool else None)
        async with egress.Client(transport=httpx.MockTransport(world)) as client:
            try:
                return await work(client)
            finally:
                await egress.stop()

    return run(world.dsn, go)


def record(dsn):
    return rows(
        dsn,
        "SELECT destination, port, protocol, purpose, data_class, place, mode, result,"
        " failed, bytes_sent, bytes_received, initiated_by"
        " FROM nettrades_egress_audit ORDER BY id",
    )


async def _ask(client, url=OUT, **more):
    with egress.because("inference", data_class="shareable", by="prn_1", **more):
        return await client.post(url, content=b"hello")


# -----------------------------------------------------------------------------
# One request
# -----------------------------------------------------------------------------
def test_the_record_comes_before_the_request(infra, world):
    assert send(world, _ask).text == "first,second"
    assert world.recorded_first == [("unfinished",)]
    assert record(infra) == [
        ("api.example.org", 443, "https", "inference", "shareable", "outside", "cloud")
        + ("ok", False, 5, 12, "prn_1")
    ]


def test_an_answer_that_is_read_while_it_comes(infra, world):
    async def stream(client):
        request = client.build_request("POST", OUT, content=b"hello")
        with egress.because("inference"):
            response = await client.send(request, stream=True)
        got = b""
        async for chunk in response.aiter_bytes():
            assert record(infra)[0][7] == "unfinished"
            got += chunk
        await response.aclose()
        await response.aclose()  # a second time changes nothing
        return got

    assert send(world, stream) == b"first,second"
    assert [r[7:11] for r in record(infra)] == [("ok", False, 5, 12)]


def test_the_reader_goes_away_in_the_middle(infra, world):
    async def leave(client):
        async def read():
            request = client.build_request("POST", OUT)
            with egress.because("inference"):
                response = await client.send(request, stream=True)
            try:
                async for _ in response.aiter_bytes():
                    await asyncio.sleep(60)
            finally:
                await response.aclose()

        task = asyncio.create_task(read())
        await asyncio.sleep(0.2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    send(world, leave)
    assert [r[7:11] for r in record(infra)] == [("ok", False, 0, 6)]


def test_a_refusal_and_a_broken_connection(infra, world):
    world.status = 503
    assert send(world, _ask).status_code == 503
    world.status, world.breaks = 200, True
    with pytest.raises(httpx.ReadError):
        send(world, _ask)
    assert [r[7:9] for r in record(infra)] == [("http_503", True), ("failed", True)]


@pytest.mark.parametrize("mode", ["sovereign", "hybrid"])
def test_the_mode_keeps_everything_inside(infra, world, mode):
    with pytest.raises(egress.NotAllowed, match="mode"):
        send(world, _ask, mode)
    assert world.asked == [] and record(infra) == []


def test_without_a_reason_or_a_database_nothing_leaves(infra, world):
    with pytest.raises(egress.NotAllowed, match="what this request is for"):
        send(world, lambda c: c.get(OUT))
    with pytest.raises(egress.NotAllowed, match="no database"):
        send(world, _ask, pool=False)
    execute(infra, "ALTER TABLE nettrades_egress_audit RENAME TO away")
    with pytest.raises(egress.NotAllowed, match="can't be recorded"):
        send(world, _ask)
    assert world.asked == []


def test_a_redirect_is_not_followed(infra, world):
    async def go(client):
        with egress.because("inference"):
            request = client.build_request("GET", OUT)
            return await client.send(request, follow_redirects=True)

    world.status = 302
    assert send(world, go).status_code == 302
    assert len(world.asked) == 1


def test_what_stays_inside_is_not_recorded(infra, world):
    async def inside(client):
        for address in ("http://llama-cpp:8080/v1", "http://192.168.1.7/v1"):
            assert (await client.get(address)).status_code == 200
        async with egress.Client(
            installation=True, transport=httpx.MockTransport(world)
        ) as ours:
            assert (await ours.get("https://id.example.org/certs")).status_code == 200

    send(world, inside, "sovereign")
    assert len(world.asked) == 3 and record(infra) == []


def test_an_engine_of_the_organisation_in_every_mode(infra, world):
    send(world, lambda c: _ask(c, own=True), "sovereign")
    assert [r[5:7] for r in record(infra)] == [("own", "sovereign")]


def test_what_another_program_sends_for_us(infra):
    async def go(pool):
        why = egress.Reason("crm.leads", by="prn_1", own=True)
        async with egress.leaving(pool, "erp.lan", 443, "https", why) as left:
            assert rows(infra, "SELECT result FROM nettrades_egress_audit") == [
                ("unfinished",)
            ]
            left.records = 7
        with pytest.raises(OSError):
            async with egress.leaving(pool, "erp.lan", 443, "https", why):
                raise OSError("away")

    run(infra, go)
    found = rows(
        infra, "SELECT result, records FROM nettrades_egress_audit ORDER BY id"
    )
    assert found == [("ok", 7), ("failed", None)]


# -----------------------------------------------------------------------------
# By the day
# -----------------------------------------------------------------------------
def left(dsn, at, n=1, *, to="api.example.org", place="outside", failed=False):
    execute(
        dsn,
        "INSERT INTO nettrades_egress_audit (destination, place, purpose, data_class,"
        " failed, bytes_sent, bytes_received, initiated_at, initiated_by)"
        " SELECT %s, %s, 'inference', 'shareable', %s, 10, 20, %s, 'prn_secret'"
        " FROM generate_series(1, %s)",
        to, place, failed, at, n,
    )  # fmt: skip


def look(dsn, days=30):
    return run(dsn, lambda p: egress.overview(p, days))


def by_day(dsn, days=30):
    async def read(pool):
        return [row async for row in egress.by_day(pool, days)]

    return run(dsn, read)


def test_the_same_before_and_after_it_is_added_up(infra):
    now, ago = dt.datetime.now(dt.timezone.utc), dt.timedelta
    execute(infra, "UPDATE nettrades_egress_counted SET until = %s", now - ago(days=3))
    earlier = now - ago(days=2)
    left(infra, earlier.replace(hour=5), 5)  # added up in two steps of the job
    left(infra, earlier.replace(hour=9), 2, failed=True)
    left(infra, now - ago(hours=30), 3, to="erp.example.org", place="own")
    left(infra, now, 4)
    before, days = look(infra), by_day(infra)
    run(infra, lambda p: egress._count(jobs.Work(p, 1, 1, {})))
    # Those of the last half hour can still change, so they come later.
    assert rows(infra, "SELECT sum(requests) FROM nettrades_egress_day") == [(10,)]
    assert look(infra) == before and by_day(infra) == days
    assert before["outside"] == 11 and before["more"] == 0
    first, second = before["targets"]
    assert (first["destination"], first["requests"], first["failed"]) == (
        ("api.example.org", 11, 2)
    )
    assert (first["bytes_sent"], first["bytes_received"]) == (110, 220)
    assert (second["destination"], second["place"]) == ("erp.example.org", "own")
    assert [d["day"] for d in days] == sorted((d["day"] for d in days), reverse=True)
    assert look(infra, 1)["outside"] == 4


def test_old_sums_are_deleted(infra):
    now = dt.datetime.now(dt.timezone.utc)
    left(infra, now)
    execute(
        infra,
        "INSERT INTO nettrades_egress_day SELECT current_date - 4000, 'x', 'own', '',"
        " '', 1, 0, 0, 0",
    )
    run(infra, lambda p: egress._prune(jobs.Work(p, 1, 1, {})))
    assert rows(infra, "SELECT count(*) FROM nettrades_egress_day") == [(0,)]


# -----------------------------------------------------------------------------
# The screen and the export
# -----------------------------------------------------------------------------
def test_who_may_see_it_and_what(coordinator):
    client, dsn = coordinator
    left(dsn, dt.datetime.now(dt.timezone.utc), 3)
    people = (("ada", "admin", 200), ("tom", "auditor", 200), ("ops", "operator", 403))
    for name, role, may in people:
        headers, _ = sign_in(client, dsn, name, role)
        for path in ("/egress", "/egress/export"):
            assert client.get(path, headers=headers).status_code == may, (role, path)
    answer = client.get("/egress", headers=SERVICE)
    assert answer.json()["outside"] == 3
    assert answer.json()["mode"]["mode"] == "sovereign"
    file = client.get("/egress/export?days=7", headers=SERVICE)
    assert 'filename="egress-7d.csv"' in file.headers["content-disposition"]
    (row,) = csv.DictReader(io.StringIO(file.text))
    assert (row["destination"], row["requests"]) == ("api.example.org", "3")
    for text in (answer.text, file.text):
        assert "prn_secret" not in text
    assert client.get("/egress?days=0", headers=SERVICE).status_code == 422


# -----------------------------------------------------------------------------
# Nothing goes around it
# -----------------------------------------------------------------------------
MAKERS = {
    "Client", "AsyncClient", "ClientSession", "urlopen", "open_connection",
    "create_connection", "HTTPConnection", "HTTPSConnection", "SMTP", "SMTP_SSL",
    "Session", "ChatOpenAI",
}  # fmt: skip
SHORTCUTS = {
    (module, name)
    for module in ("httpx", "requests")
    for name in ("get", "post", "put", "patch", "delete", "head", "request", "stream")
}
# What makes a connection of its own, and why that isn't a way out.
ELSEWHERE = {
    ("file_checks.py", "asyncio.open_connection"): "the virus scanner beside it",
    ("identity/keycloak_admin.py", "httpx.Client"): "Keycloak, for the set-up scripts",
    ("secret_provider.py", "hvac.Client"): "OpenBao, for the set-up scripts",
    ("tools/iot_tools.py", "mqtt.Client"): "the organisation's sensors; not started",
    ("placement.py", "ChatOpenAI"): "gets the client of egress.py",
    ("tools/llm_factory.py", "ChatOpenAI"): "gets the client of egress.py",
}
# The clients that are for a part of the installation or an enrolled computer.
INSTALLATION = {
    "alerts.py": 1,  # Alertmanager
    "cluster_engine.py": 2,  # the engine of the cluster
    "connections.py": 1,  # the gateway: to_system() is around what it sends
    "documents.py": 1,  # the document reader
    "embeddings.py": 1,  # the engine for passages
    "file_store.py": 1,  # OpenBao
    "identity/tokens.py": 1,  # Keycloak
    "inference_providers.py": 1,  # OpenBao
    "node_health.py": 1,  # enrolled NODEs
    "node_work.py": 1,  # enrolled NODEs that wait for a question
}


def _calls():
    for path in sorted(CORE.rglob("*.py")):
        name = path.relative_to(CORE).as_posix()
        if name.startswith("tests/"):
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call):
                yield name, ast.unparse(node.func), node


def test_every_connection_goes_through_egress():
    around, ours = set(), {}
    for name, called, node in _calls():
        module, _, last = called.rpartition(".")
        if called == "egress.Client":
            ours[name] = ours.get(name, 0) + any(
                k.arg == "installation" for k in node.keywords
            )
        elif name != "egress.py" and (last in MAKERS or (module, last) in SHORTCUTS):
            around.add((name, called))
            if called == "ChatOpenAI":
                given = {k.arg for k in node.keywords}
                assert "http_async_client" in given, name
    assert around == set(ELSEWHERE), "use egress.Client, or say here why not"
    assert {n: c for n, c in ours.items() if c} == INSTALLATION


def test_every_question_to_the_gateway_is_recorded():
    """The gateway contacts a system for call, test and send."""
    tree_of = {
        name: ast.parse((CORE / name).read_text(encoding="utf-8"))
        for name in ("connections.py", "mail.py")
    }
    found = 0
    for name, tree in tree_of.items():
        inside = set()
        for block in ast.walk(tree):
            if isinstance(block, ast.AsyncWith) and any(
                "to_system(" in ast.unparse(i) or "_leaving(" in ast.unparse(i)
                for i in block.items
            ):
                inside |= {id(n) for n in ast.walk(block)}
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and ast.unparse(node.func) in (
                "gateway.call", "gateway.test", "gateway.send",
            ):  # fmt: skip
                found += 1
                assert id(node) in inside, f"{name}:{node.lineno}"
    assert found == 5
