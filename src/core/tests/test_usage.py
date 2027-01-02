"""#272: how much the models are used.

Covered here, with a real database and the real app:
  - every request is counted once, also while others come in, when two add up
    at the same moment, and at the edge of a day (UTC);
  - the screen has the same numbers before and after they are added up;
  - what failed, and one request by its ID; never who asked;
  - who may see it; old sums are deleted as the administrator wants.
"""

from __future__ import annotations

import asyncio
import datetime as dt

import pytest

import engine_stats
import jobs
import settings
import test_application_keys as keys
import usage
from test_application_keys import SERVICE, execute, infra, rows, run, sign_in

base_coordinator = keys.coordinator
__all__ = ["infra"]  # the fixture
NOW = dt.datetime.now(dt.timezone.utc)
TODAY = NOW.date()


@pytest.fixture(autouse=True)
def the_time(monkeypatch):
    """NOW and TODAY when the test starts: in a long run of many tests, this
    file was read minutes before."""
    now = dt.datetime.now(dt.timezone.utc)
    monkeypatch.setitem(globals(), "NOW", now)
    monkeypatch.setitem(globals(), "TODAY", now.date())


@pytest.fixture
def coordinator(monkeypatch, base_coordinator):
    return base_coordinator


@pytest.fixture(autouse=True)
def the_test_does_the_work(monkeypatch):
    monkeypatch.setenv("NETTRADES_JOB_SLOTS", "0")


def asked(dsn, at, n=1, *, model="qwen", placement="local", provider=None, status="ok",
          workspace=None, tokens=(10, 20), ms=100, first=0, beside=None):  # fmt: skip
    execute(
        dsn,
        "INSERT INTO nettrades_inference_request (request_id, route, workspace_id,"
        " model, served_model, placement, provider, data_class, stream, status,"
        " http_status, prompt_tokens, completion_tokens, duration_ms, created_at,"
        " beside) SELECT 'req_' || md5(%s || i), 'chat.completions', %s, 'auto', %s, %s, %s,"
        " 'network', true, %s, 200, %s, %s, %s, %s, %s FROM generate_series(1, %s) i",
        f"{at}{model}{status}{first}{provider}{beside}", workspace, model, placement,
        provider, status, *tokens, ms, at, beside, n,
    )  # fmt: skip


def start_at(dsn, at):
    execute(dsn, "UPDATE nettrades_usage_counted SET until = %s", at)


def count(dsn):
    run(dsn, lambda p: usage._count(jobs.Work(p, 1, 1, {})))


def look(dsn, days=30):
    return run(dsn, lambda p: usage.overview(p, days))


def test_the_same_before_and_after_it_is_added_up(infra):
    ago = dt.timedelta
    start_at(infra, NOW - ago(days=3))
    asked(infra, NOW - ago(days=2), 5)
    asked(infra, NOW - ago(days=2), 2, status="engine_error", tokens=(None, None))
    asked(infra, NOW - ago(hours=30), 3, model="big", placement="cluster",
          provider="CLUSTER", ms=900)  # fmt: skip
    asked(infra, NOW - ago(seconds=20), 4, status="interrupted")
    asked(infra, NOW - ago(seconds=10), 1, model=None, placement=None,
          status="no_placement", tokens=(None, None))  # fmt: skip
    before = look(infra)
    count(infra)
    stored = rows(infra, "SELECT sum(requests) FROM nettrades_usage_day")
    assert stored == [(10,)]  # the last two minutes come later
    assert look(infra) == before
    count(infra)
    assert look(infra) == before

    total = before["total"]
    assert (total["requests"], total["failed"]) == (15, 3)
    assert (total["prompt_tokens"], total["completion_tokens"]) == (120, 240)
    assert total["average_ms"] == (5 * 100 + 3 * 900) // 8
    models = [(m["model"], m["requests"], m["failed"]) for m in before["models"]]
    assert models == [("qwen", 11, 2), ("big", 3, 0), ("", 1, 1)]
    engines = [(e["engine"], e["requests"]) for e in before["engines"]]
    assert engines == [("NODEs", 11), ("CLUSTER", 3), ("", 1)]
    assert sum(d["requests"] for d in before["by_day"]) == 15
    assert before["by_day"] == sorted(before["by_day"], key=lambda d: d["day"])
    assert look(infra, 1)["total"]["requests"] < 15


def test_nothing_yet(infra):
    found = look(infra)
    assert found["total"] is None and found["by_day"] == found["models"] == []


def test_the_edge_of_a_day(infra):
    midnight = dt.datetime.combine(TODAY, dt.time(), dt.timezone.utc)
    start_at(infra, midnight - dt.timedelta(days=2))
    edge = midnight - dt.timedelta(days=1)
    asked(infra, edge)
    asked(infra, edge - dt.timedelta(microseconds=1), 2)
    count(infra)
    found = [(d["day"], d["requests"]) for d in look(infra)["by_day"]]
    assert found == [
        (TODAY - dt.timedelta(days=2), 2),
        (TODAY - dt.timedelta(days=1), 1),
    ]


def test_two_that_add_up_at_once_count_everything_once(infra):
    start = NOW - dt.timedelta(hours=9)
    start_at(infra, start)
    for hour in range(8):
        asked(infra, start + dt.timedelta(hours=hour, minutes=7), 50, first=hour)

    async def both(pool):
        work = jobs.Work(pool, 1, 1, {})
        await asyncio.gather(*(usage._count(work) for _ in range(4)))

    run(infra, both, max_size=6)
    assert rows(infra, "SELECT sum(requests) FROM nettrades_usage_day") == [(400,)]
    assert look(infra)["total"]["requests"] == 400


def test_old_sums_are_deleted(infra):
    for days in (29, 31):
        execute(
            infra,
            "INSERT INTO nettrades_usage_day VALUES (%s, '', 'm', '', 'ok', 1, 1, 1, 1)",
            TODAY - dt.timedelta(days=days),
        )

    async def prune(pool):
        await usage._prune(jobs.Work(pool, 1, 1, {}))

    run(infra, prune)
    assert rows(infra, "SELECT count(*) FROM nettrades_usage_day") == [(2,)]
    key = "retention.usage_days"
    run(infra, lambda p: settings.change(p, key, 30, changed_by="test"))
    run(infra, prune)
    assert rows(infra, "SELECT count(*) FROM nettrades_usage_day") == [(1,)]


def test_the_screen_and_who_may_see_it(coordinator):
    client, dsn = coordinator
    ada, _ = sign_in(client, dsn, "ada", "admin")
    ops, _ = sign_in(client, dsn, "ops", "operator")
    mia, _ = sign_in(client, dsn, "mia", "member")
    default = client.get("/identity/me", headers=ada).json()["default_workspace_id"]
    start_at(dsn, NOW - dt.timedelta(hours=2))
    asked(dsn, NOW - dt.timedelta(hours=1), 2, workspace=default)
    asked(dsn, NOW - dt.timedelta(minutes=50), status="engine_error", workspace=default)
    asked(dsn, NOW - dt.timedelta(minutes=40), status="interrupted")
    asked(dsn, NOW - dt.timedelta(minutes=30), status="no_placement", placement=None)

    for headers, status in ((ada, 200), (ops, 200), (SERVICE, 200), (mia, 403)):
        for path in ("/usage", "/usage/requests"):
            assert client.get(path, headers=headers).status_code == status
    found = client.get("/usage?days=7", headers=ada).json()
    assert found["total"]["requests"] == 5
    names = {w["workspace_id"]: w["name"] for w in found["workspaces"]}
    assert names == {default: "Default", "": ""}
    for days in ("0", "367", "x"):
        assert client.get(f"/usage?days={days}", headers=ada).status_code == 422

    def requests(**params):
        r = client.get("/usage/requests", headers=ada, params=params)
        assert r.status_code == 200, r.text
        return r.json()["requests"]

    failed = requests()
    assert [f["status"] for f in failed] == ["no_placement", "engine_error"]
    assert failed[1]["workspace_name"] == "Default" and failed[1]["engine"] == "NODEs"
    assert not {k for k in failed[0] if "principal" in k or "key" in k}
    older = requests(before=failed[0]["created_at"])
    assert [f["status"] for f in older] == ["engine_error"]
    assert requests(request_id=failed[1]["request_id"]) == [failed[1]]
    assert requests(request_id="x") == requests(request_id="req_" + "0" * 32) == []
    r = client.get("/usage/requests?before=2026-01-01T00:00:00", headers=ada)
    assert r.status_code == 422


# --- the usual speed of an engine (#966) -------------------------------------


def usual(dsn):
    return run(dsn, engine_stats.usual_speeds)


def test_the_usual_speed_is_that_of_answers_with_nothing_beside_them(infra):
    now = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=2)
    start_at(infra, now - dt.timedelta(minutes=30))
    gpu = dict(placement="provider", provider="gpu", tokens=(10, 100))
    asked(infra, now, 5, ms=1000, beside=0, **gpu)
    # It has most of the work, so it is slower for each of them. That isn't its speed.
    asked(infra, now, 50, ms=4000, beside=3, **gpu)
    asked(infra, now, 5, ms=9000, beside=None, **gpu)  # from before the update
    asked(infra, now, 5, ms=9000, beside=0, status="interrupted", **gpu)
    # Too little to say anything about it.
    asked(infra, now, 1, ms=90, beside=0, tokens=(10, 100))
    assert usual(infra) == {}
    count(infra)
    assert usual(infra) == {("gpu", "qwen"): 10.0}


def test_an_engine_without_work_for_a_week_is_tried_like_a_new_one(infra):
    old = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=engine_stats.USUAL_DAYS)
    execute(
        infra,
        "INSERT INTO nettrades_usage_day (day, model, engine, status, requests,"
        " prompt_tokens, completion_tokens, duration_ms, alone_tokens, alone_ms)"
        " SELECT d, 'm', 'dc', 'ok', 1, 1, 900, 9000, 900, 9000"
        " FROM unnest(%s::date[]) d",
        [old.date()],
    )
    assert usual(infra) == {}
    execute(infra, "UPDATE nettrades_usage_day SET day = day + 1")
    assert usual(infra) == {("dc", "m"): 10.0}
