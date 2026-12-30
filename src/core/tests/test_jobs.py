"""#273: background jobs, once, on any replica.

Covered here, with a real database:
  - two runners on one database: every run is done exactly once, and a due
    job gets exactly one run;
  - a runner that is gone: another one takes the run when the lease has
    ended; a run that lost its lease is stopped and can't be finished;
  - a runner that stops gives its work back at once;
  - enqueue() belongs to the caller's transaction, and a key makes it once;
  - failures: tried again later, then failed; one notification, not one per
    failure; nothing of the error but its kind is kept;
  - a job of a newer version waits for a runner that knows it;
  - asking for work reads the small index, however long the history is;
  - the API: who may do what, and the change records.
"""

from __future__ import annotations

import asyncio
import json
import time

import pytest
from psycopg_pool import AsyncConnectionPool

import jobs
import schema_migrate as sm
import test_application_keys as keys
from test_application_keys import SERVICE, bearer, execute, new_key, rows, sign_in


@pytest.fixture
def with_runner(monkeypatch):
    """The application does the work of its queue, as on a real Coordinator.
    Named before `coordinator`, so that it is there when that one starts."""
    monkeypatch.setenv("NETTRADES_JOB_SLOTS", "4")


coordinator = keys.coordinator


@pytest.fixture
def infra(pg_database):
    dsn = pg_database()
    sm.migrate(dsn, keys.INFRA, log=lambda *_: None)
    return dsn


@pytest.fixture
def add(monkeypatch):
    """Registers jobs for one test, in place of the real ones."""
    monkeypatch.setattr(jobs, "_jobs", {})
    return jobs.job


def with_pool(dsn, fn, size=8):
    async def main():
        async with AsyncConnectionPool(dsn, min_size=2, max_size=size) as pool:
            return await fn(pool)

    return asyncio.run(asyncio.wait_for(main(), 60))


async def until(condition, seconds=20):
    end = time.monotonic() + seconds
    while True:
        found = condition()
        if asyncio.iscoroutine(found):
            found = await found
        if found:
            return found
        assert time.monotonic() < end, "it didn't happen in time"
        await asyncio.sleep(0.02)


async def put(pool, name, payload=None, **kw):
    async with pool.connection() as conn:
        async with conn.cursor() as cur:
            return await jobs.enqueue(cur, name, payload, **kw)


async def states(pool, name="test.job"):
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT state, attempt, error FROM nettrades_job_run WHERE job = %s"
            " ORDER BY run_id",
            (name,),
        )
        return await cur.fetchall()


def runner(pool, **kw):
    return jobs.Runner(pool, **{"poll": 0.05, **kw})


def test_two_replicas_do_every_run_exactly_once(infra, add):
    done = []

    @add("test.job", "")
    async def work(w):
        done.append(w.payload["n"])
        await asyncio.sleep(0.001)

    async def main(pool):
        async with pool.connection() as conn:
            async with conn.cursor() as cur:
                for n in range(400):
                    await jobs.enqueue(cur, "test.job", {"n": n})
        two = [runner(pool, slots=8), runner(pool, slots=8)]
        for r in two:
            await r.start()
        await until(lambda: len(done) >= 400)
        await asyncio.sleep(0.2)
        for r in two:
            await r.stop()
        assert {s[0] for s in await states(pool)} == {"done"}

    with_pool(infra, main, size=16)
    assert sorted(done) == list(range(400))


def test_a_due_job_runs_once_and_is_due_again_later(infra, add):
    done = []

    @add("test.job", "", every=3600)
    async def work(w):
        done.append(1)

    async def main(pool):
        several = [runner(pool) for _ in range(4)]
        for r in several:
            await r.start()
        await until(lambda: done)
        await asyncio.sleep(1.2)
        for r in several:
            await r.stop()

    with_pool(infra, main, size=16)
    assert len(done) == 1
    ((again,),) = rows(
        infra, "SELECT next_run_at - now() > interval '59 minutes' FROM nettrades_job"
    )
    assert again


def test_a_job_can_wait_before_its_first_run(infra, add):
    done = []

    @add("test.later", "", every=3600, wait_first=True)
    async def later(w):
        done.append("later")

    @add("test.now", "", every=3600)
    async def now(w):
        done.append("now")

    async def main(pool):
        # A restart doesn't make it wait again.
        for _ in range(2):
            r = runner(pool)
            await r.start()
            await until(lambda: done)
            await asyncio.sleep(1.2)
            await r.stop()
        assert done == ["now"]
        async with pool.connection() as conn:
            cur = await conn.execute(
                "SELECT next_run_at - now() BETWEEN interval '59 minutes'"
                " AND interval '1 hour' FROM nettrades_job WHERE name = 'test.later'"
            )
            assert await cur.fetchone() == (True,)
            await conn.execute("UPDATE nettrades_job SET next_run_at = now()")
        r = runner(pool)
        await r.start()
        await until(lambda: "later" in done)
        await r.stop()

    with_pool(infra, main)
    with pytest.raises(ValueError, match="wait_first"):
        jobs.job("test.none", "", wait_first=True)


def test_a_regular_job_never_overlaps_itself(infra, add):
    @add("test.job", "", every=10)
    async def work(w):
        await asyncio.sleep(1.5)

    async def main(pool):
        r = runner(pool)
        await r.start()

        async def running():
            return [s for s in await states(pool) if s[0] == "running"]

        await until(running)
        # Due again while it still runs, and asked for by an administrator.
        async with pool.connection() as conn:
            await conn.execute("UPDATE nettrades_job SET next_run_at = now()")
        assert await jobs.run_now(pool, "test.job") is False
        await asyncio.sleep(1.2)
        assert len(await states(pool)) == 1
        await r.stop()

    with_pool(infra, main)


def test_another_replica_takes_the_run_of_one_that_is_gone(infra, add):
    done = []

    @add("test.job", "")
    async def work(w):
        done.append(w.attempt)

    async def main(pool):
        await put(pool, "test.job")
        # Taken by a replica that then loses power.
        gone = runner(pool, lease=0.5)
        async with pool.connection() as conn:
            cur = await conn.execute(jobs._CLAIM, (["test.job"], 1, gone.owner, 0.5))
            assert len(await cur.fetchall()) == 1
        other = runner(pool)
        await other.start()
        await asyncio.sleep(0.2)
        assert done == []  # not before the lease has ended
        await until(lambda: done)
        await other.stop()
        assert [s[0] for s in await states(pool)] == ["done"]

    with_pool(infra, main)
    assert done == [2]


def test_a_run_whose_runner_dies_every_time_ends(infra, add):
    @add("test.job", "", attempts=2)
    async def work(w):
        raise AssertionError("never reached")

    async def main(pool):
        await runner(pool)._know_the_jobs()
        await put(pool, "test.job")
        for _ in range(2):
            async with pool.connection() as conn:
                await conn.execute(jobs._CLAIM, (["test.job"], 1, "gone", 0.0))
            await asyncio.sleep(0.01)
            await runner(pool)._housekeeping()
        assert await states(pool) == [("failed", 2, "its runner stopped")]

    with_pool(infra, main)


def test_a_run_that_lost_its_lease_is_stopped_and_not_finished(infra, add):
    told = []

    @add("test.job", "")
    async def work(w):
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            told.append("stopped")
            raise

    async def main(pool):
        r = runner(pool, lease=0.8)
        await r.start()
        await put(pool, "test.job")
        await until(lambda: r._running)
        async with pool.connection() as conn:
            await conn.execute(
                "UPDATE nettrades_job_run SET lease_owner = 'another',"
                " lease_until = now() + interval '1 hour'"
            )
        await until(lambda: told)
        await r.stop()
        assert (await states(pool))[0][0] == "running"  # it is the other one's

    with_pool(infra, main)


def test_the_lease_is_renewed_while_a_job_runs(infra, add):
    done = []

    @add("test.job", "")
    async def work(w):
        await asyncio.sleep(1.5)
        done.append(w.attempt)

    async def main(pool):
        two = [runner(pool, lease=0.6), runner(pool, lease=0.6)]
        await put(pool, "test.job")
        for r in two:
            await r.start()
        await until(lambda: done)
        for r in two:
            await r.stop()

    with_pool(infra, main)
    assert done == [1]


def test_without_the_database_work_stops_before_its_lease_ends(infra, add):
    stopped = []

    @add("test.job", "")
    async def work(w):
        try:
            await asyncio.sleep(30)
        finally:
            stopped.append(time.monotonic())

    async def main(pool):
        r = runner(pool, lease=2.0)
        await r.start()
        await put(pool, "test.job")
        await until(lambda: r._running)
        began = time.monotonic()

        class Away:
            def connection(self):
                raise ConnectionError

        r.pool = Away()
        await until(lambda: stopped)
        assert stopped[0] - began < 2.0
        await r.stop()

    with_pool(infra, main)


def test_a_replica_that_stops_gives_its_work_back_at_once(infra, add):
    @add("test.job", "")
    async def work(w):
        await asyncio.sleep(30)

    async def main(pool):
        r = runner(pool)
        await r.start()
        await put(pool, "test.job")
        await until(lambda: r._running)
        await r.stop(wait=0.05)
        # The attempt doesn't count: the job did nothing wrong.
        assert await states(pool) == [("queued", 0, "its runner stopped")]

    with_pool(infra, main)


def test_the_run_belongs_to_the_callers_transaction(infra, add):
    @add("test.job", "")
    async def work(w):
        pass

    async def main(pool):
        with pytest.raises(RuntimeError):
            async with pool.connection() as conn:
                async with conn.cursor() as cur:
                    await jobs.enqueue(cur, "test.job")
                    raise RuntimeError("the request failed")
        assert await states(pool) == []

    with_pool(infra, main)


def test_a_key_makes_one_run_also_after_it_is_done(infra, add):
    done = []

    @add("test.job", "")
    async def work(w):
        done.append(1)

    async def main(pool):
        r = runner(pool)
        await r.start()
        first = await asyncio.gather(
            *(put(pool, "test.job", key="order-7") for _ in range(6))
        )
        assert len([i for i in first if i is not None]) == 1
        await until(lambda: done)
        assert await put(pool, "test.job", key="order-7") is None
        assert await put(pool, "test.job", key="order-8") is not None
        await until(lambda: len(done) == 2)
        await r.stop()

    with_pool(infra, main)


def test_bad_requests_for_work_are_refused(infra, add):
    @add("test.job", "")
    async def work(w):
        pass

    async def main(pool):
        for name, payload, key in (
            ("test.other", {}, None),
            ("test.job", {"x": "y" * jobs.PAYLOAD_MAX}, None),
            ("test.job", {}, "k" * 201),
            ("test.job", {}, ""),
        ):
            with pytest.raises(jobs.Invalid):
                await put(pool, name, payload, key=key)

    with_pool(infra, main)


def test_a_failure_is_tried_again_later_and_says_only_its_kind(infra, add, caplog):
    @add("test.job", "", attempts=2)
    async def work(w):
        raise ValueError("password=hunter2")

    async def main(pool):
        r = runner(pool)
        await r.start()
        await put(pool, "test.job")

        async def failed_once():
            return [s for s in await states(pool) if s == ("queued", 1, "ValueError")]

        await until(failed_once)
        async with pool.connection() as conn:
            cur = await conn.execute(
                "SELECT run_after - now() > interval '5 s' FROM nettrades_job_run"
            )
            assert (await cur.fetchone())[0]
            await conn.execute("UPDATE nettrades_job_run SET run_after = now()")

        async def failed():
            return [s for s in await states(pool) if s == ("failed", 2, "ValueError")]

        await until(failed)
        await r.stop()

    with_pool(infra, main)
    assert "hunter2" not in caplog.text
    ((title, body),) = rows(infra, "SELECT title, body FROM nettrades_notification")
    assert "test.job" in title and "hunter2" not in body


def test_many_failures_make_one_notification(infra, add):
    fails = [True]

    @add("test.job", "", attempts=1)
    async def work(w):
        if fails[0]:
            raise jobs.JobFailed("the scanner isn't there")

    async def main(pool):
        r = runner(pool, slots=8)
        await r.start()

        async def all_ended():
            return all(s[0] in ("done", "failed") for s in await states(pool))

        for fail in (True, False, True):  # it fails, works, and fails again
            fails[0] = fail
            for _ in range(20):
                await put(pool, "test.job")
            await until(all_ended)
        await r.stop()

    with_pool(infra, main)
    assert rows(infra, "SELECT count(*), min(body) FROM nettrades_notification") == [
        (1, "Reason: the scanner isn't there. A regular job runs again when it is due.")
    ]


def test_a_job_that_takes_too_long_is_stopped(infra, add):
    @add("test.job", "", timeout=0.1, attempts=1)
    async def work(w):
        await asyncio.sleep(30)

    async def main(pool):
        r = runner(pool)
        await r.start()
        await put(pool, "test.job")

        async def failed():
            return await states(pool) == [("failed", 1, "not done after 0.1 seconds")]

        await until(failed)
        await r.stop()

    with_pool(infra, main)


def test_a_job_of_a_newer_version_waits_for_a_runner_that_knows_it(infra, add):
    @add("test.job", "")
    async def work(w):
        pass

    execute(infra, "INSERT INTO nettrades_job_run (job) VALUES ('newer.job')")

    async def main(pool):
        r = runner(pool)
        await r.start()
        await asyncio.sleep(0.5)
        await r.stop()
        assert await states(pool, "newer.job") == [("queued", 0, None)]

    with_pool(infra, main)


def test_the_runner_starts_before_the_database_is_ready(infra, add):
    """The service answers requests; the runner goes on trying."""
    done = []

    @add("test.job", "", every=3600)
    async def work(w):
        done.append(1)

    execute(infra, "ALTER TABLE nettrades_job RENAME TO away")

    async def main(pool):
        r = runner(pool)
        await r.start()
        await asyncio.sleep(0.3)
        assert not done
        async with pool.connection() as conn:
            await conn.execute("ALTER TABLE away RENAME TO nettrades_job")
        await until(lambda: done)
        await r.stop()

    with_pool(infra, main)


def test_a_replica_without_slots_does_no_work(infra, add):
    @add("test.job", "", every=10)
    async def work(w):
        raise AssertionError("never")

    async def main(pool):
        r = runner(pool, slots=0)
        await r.start()
        await put(pool, "test.job")
        await asyncio.sleep(0.4)
        await r.stop()
        assert await states(pool) == [("queued", 0, None)]

    with_pool(infra, main)


def test_a_long_history_costs_nothing(infra, add):
    """Asking for work reads the index of what waits, not the history."""
    execute(
        infra,
        "INSERT INTO nettrades_job_run (job, state, finished_at)"
        " SELECT 'test.job', 'done', now() FROM generate_series(1, 200000)",
    )
    execute(
        infra,
        "INSERT INTO nettrades_job_run (job) SELECT 'test.job'"
        " FROM generate_series(1, 2000)",
    )
    execute(infra, "ANALYZE nettrades_job_run")
    plan = rows(
        infra,
        "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + jobs._CLAIM,
        ["test.job"],
        4,
        "me",
        60,
    )[0][0]
    text = json.dumps(plan)
    assert "nettrades_job_run_waiting" in text and "Seq Scan" not in text
    root = plan[0]["Plan"]
    assert root["Shared Hit Blocks"] + root["Shared Read Blocks"] < 200


def test_old_runs_are_deleted_in_portions(infra):
    execute(
        infra,
        "INSERT INTO nettrades_job_run (job, state, finished_at) SELECT 'test.job',"
        " 'done', now() - make_interval(days => n %% 60) FROM generate_series(1, 600) n",
    )
    sql = (
        "DELETE FROM nettrades_job_run WHERE run_id IN (SELECT run_id"
        " FROM nettrades_job_run WHERE finished_at < now() - make_interval(days => %s)"
        " LIMIT %s)"
    )

    async def main(pool):
        return await jobs.delete_in_portions(pool, sql, (30,), portion=50)

    assert with_pool(infra, main) == 300
    assert rows(infra, "SELECT count(*) FROM nettrades_job_run") == [(300,)]


@pytest.mark.parametrize("value, slots", [("", 4), ("0", 0), ("12", 12)])
def test_the_number_of_slots(monkeypatch, value, slots):
    monkeypatch.setenv("NETTRADES_JOB_SLOTS", value)
    assert jobs.slots_from_env() == slots


@pytest.mark.parametrize("value", ["-1", "many", "1000"])
def test_a_wrong_number_of_slots_stops_the_start(monkeypatch, value):
    monkeypatch.setenv("NETTRADES_JOB_SLOTS", value)
    with pytest.raises(RuntimeError, match="NETTRADES_JOB_SLOTS"):
        jobs.slots_from_env()


# -----------------------------------------------------------------------------
# The API, with the jobs of the app
# -----------------------------------------------------------------------------
NAME = "notifications.prune"


def _job(client, headers=SERVICE):
    return next(
        j for j in client.get("/jobs", headers=headers).json() if j["name"] == NAME
    )


def test_the_app_runs_its_jobs_and_shows_them(with_runner, coordinator):
    client, _ = coordinator
    end = time.monotonic() + 15
    while _job(client)["last_state"] != "done":
        assert time.monotonic() < end
        time.sleep(0.1)
    seen = _job(client)
    assert seen["enabled"] and seen["every_seconds"] == 24 * 3600
    assert seen["about"] and seen["next_run_at"] and seen["failures"] == 0
    runs = client.get(f"/jobs/{NAME}/runs", headers=SERVICE).json()
    assert [r["state"] for r in runs] == ["done"] and "payload" not in runs[0]
    older = {"before": runs[0]["run_id"]}
    assert client.get(f"/jobs/{NAME}/runs", headers=SERVICE, params=older).json() == []


def test_an_administrator_changes_a_job(with_runner, coordinator):
    client, dsn = coordinator
    admin, ada = sign_in(client, dsn, "ada", "admin")
    body = {"enabled": False, "every_seconds": 600}
    r = client.put(f"/jobs/{NAME}", headers=admin, json=body)
    assert r.status_code == 200, r.text
    assert (r.json()["enabled"], r.json()["every_seconds"]) == (False, 600)
    client.put(f"/jobs/{NAME}", headers=admin, json=body)  # the same: no record
    assert rows(
        dsn,
        "SELECT name, detail->'after'->>'enabled', changed_by FROM nettrades_job_change",
    ) == [(NAME, "false", ada)]
    # null is the default again.
    r = client.put(
        f"/jobs/{NAME}", headers=admin, json={"enabled": True, "every_seconds": None}
    )
    assert r.json()["every_seconds"] == 24 * 3600
    for bad in ({"enabled": True}, {**body, "every_seconds": 1}, {**body, "x": 1}):
        assert client.put(f"/jobs/{NAME}", headers=admin, json=bad).status_code == 422
    assert client.put("/jobs/no.such", headers=admin, json=body).status_code == 404


@pytest.mark.parametrize(
    "role, reads, runs, changes",
    [
        ("admin", 200, 202, 200),
        ("operator", 200, 202, 403),
        ("auditor", 200, 403, 403),
        ("member", 403, 403, 403),
    ],
)
def test_who_may_do_what(with_runner, coordinator, role, reads, runs, changes):
    client, dsn = coordinator
    h, _ = sign_in(client, dsn, "pat", role)
    end = time.monotonic() + 15
    while _job(client)["last_state"] != "done":
        assert time.monotonic() < end
        time.sleep(0.1)
    assert client.get("/jobs", headers=h).status_code == reads
    assert client.get(f"/jobs/{NAME}/runs", headers=h).status_code == reads
    assert client.post(f"/jobs/{NAME}/run", headers=h).status_code == runs
    body = {"enabled": True, "every_seconds": None}
    assert client.put(f"/jobs/{NAME}", headers=h, json=body).status_code == changes
    if role == "admin":
        key = bearer(new_key(client, h)["key"])
        assert client.get("/jobs", headers=key).status_code == 403
    assert client.get("/jobs").status_code == 401
    assert client.get("/jobs/no.such/runs", headers=SERVICE).status_code == 404
    assert client.post("/jobs/no.such/run", headers=SERVICE).status_code == 404
