# =============================================================================
# FILE: src/core/jobs.py
# PURPOSE:
#   Background work of the Coordinator (#273; ADR-029, ADR-043), on the tables
#   of migration 0023: regular jobs, and work that a request starts.
#
#       @jobs.job("notifications.prune", "Deletes old notifications",
#                 every=24 * 3600)
#       async def prune(work: jobs.Work) -> None: ...
#
#       await jobs.enqueue(cur, "files.scan", {"file_id": "fil_..."}, key="fil_...")
#
#   One queue for both. The schedule puts a run into the queue when a job is
#   due; enqueue() puts one there with the caller's transaction, so the work is
#   done if and only if that transaction is committed (the outbox of ADR-029).
#
#   ONCE, ON ANY REPLICA. Every replica has a Runner. They share the work
#   through row locks in PostgreSQL (FOR UPDATE SKIP LOCKED): two never take
#   the same run, and none waits for another. A runner has a lease on what it
#   does and renews it. When it is gone, the lease ends and another runner
#   takes the run. So a run can start twice after a crash: a job must give the
#   same result when it is done again.
#
#   A runner that can't renew its leases stops its work before they end, so
#   that two never work on one run; and it can finish only a run that it still
#   has.
#
#   A NEW VERSION beside the old one, during an upgrade: a runner takes only
#   the jobs that its own version knows.
#
#   MANY RUNS. A runner takes several with one statement and asks again at
#   once while there is more. There is no NOTIFY per run: it would make every
#   commit in the database wait for one lock. A run that this process queued
#   starts at once; for others the wait is up to POLL_SECONDS.
#   NETTRADES_JOB_SLOTS says how many runs one replica does at a time (default
#   4; 0: none, for replicas that only answer requests). More replicas do more.
#
#   WHAT GOES WRONG. A run that fails is tried again, later each time, up to
#   its number of attempts. Then the administrators get a notification: for the
#   first failure in a row only, and at most one an hour for a job. A regular job stays on and runs again when it is
#   next due: a database that was away for a while must not end the clean-up
#   for good. Only the kind of an error is kept; a job that wants to say more
#   raises JobFailed, whose text is shown to administrators.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import asyncio
import json
import logging
import os
import random
import re
import secrets
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Optional

from prometheus_client import Counter, Histogram
from psycopg.rows import dict_row

import notifications
import working_hours

_logger = logging.getLogger(__name__)

POLL_SECONDS = 1.0
LEASE_SECONDS = 60.0
STOP_SECONDS = 5.0  # Docker waits 10 before it kills
RETRY_MAX_SECONDS = 3600
QUIET_WAIT = 24 * 3600  # a big job waits no longer for the end of the working hours
MIN_EVERY, MAX_EVERY = 10, 365 * 24 * 3600
PAYLOAD_MAX = 60_000
MAX_LIST = 200
_NAME = re.compile(r"^[a-z][a-z0-9_.]{2,63}$")

RUNS = Counter(
    "nettrades_job_runs", "Runs of background jobs that ended", ["job", "result"]
)
DURATION = Histogram(
    "nettrades_job_duration_seconds",
    "How long a run of a background job took",
    ["job"],
    buckets=(0.01, 0.1, 1, 10, 60, 600, 3600),
)


class JobError(Exception):
    """Base class; the message is safe to show."""


class Invalid(JobError):
    """A value is not valid (422)."""


class NotFound(JobError):
    """No such job (404)."""


class JobFailed(Exception):
    """Raised by a job. The text is kept and shown to administrators, so it
    holds no secret and nothing that a person wrote."""


# -----------------------------------------------------------------------------
# The jobs that this version knows
# -----------------------------------------------------------------------------
@dataclass(frozen=True)
class Work:
    """One run, as the job sees it."""

    pool: Any
    run_id: int
    attempt: int
    payload: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Job:
    name: str
    about: str
    run: Callable[[Work], Awaitable[None]]
    every: Optional[int]
    timeout: float
    attempts: int
    wait_first: bool = False
    quiet: bool = False


_jobs: dict[str, Job] = {}


def job(
    name: str,
    about: str,
    *,
    every: Optional[int] = None,
    timeout: float = 600,
    attempts: int = 3,
    wait_first: bool = False,
    quiet: bool = False,
):
    """Register an async function as a job. every: seconds between two runs of
    a regular job; without it, only enqueue() starts the job. wait_first: in a
    new installation the first run is after that time, not at once. quiet: a big
    one, which waits until the organisation's working hours are over
    (working_hours.py), QUIET_WAIT at most."""
    if not _NAME.match(name) or name in _jobs:
        raise ValueError(f"bad or repeated job name {name!r}")
    if every is not None and not MIN_EVERY <= every <= MAX_EVERY:
        raise ValueError(f"every must be {MIN_EVERY} to {MAX_EVERY} seconds")

    if wait_first and every is None:
        raise ValueError("wait_first is for regular jobs")
    if quiet and every is None:
        raise ValueError("quiet is for regular jobs")

    def register(fn):
        _jobs[name] = Job(name, about, fn, every, timeout, attempts, wait_first, quiet)
        return fn

    return register


def _regular() -> dict[str, Job]:
    return {n: j for n, j in _jobs.items() if j.every is not None}


# -----------------------------------------------------------------------------
# Asking for work
# -----------------------------------------------------------------------------
_wake: set[asyncio.Event] = set()


def _wake_runners() -> None:
    for event in _wake:
        event.set()


async def enqueue(
    cur,
    name: str,
    payload: Optional[dict] = None,
    *,
    key: Optional[str] = None,
    delay_seconds: float = 0,
) -> Optional[int]:
    """Queue a run with the caller's cursor, in its transaction. key makes it
    idempotent: with a key that this job has had before, nothing is queued and
    the answer is None. Returns the run's ID otherwise.

    The payload holds IDs, not content: it stays in the history."""
    known = _jobs.get(name)
    if known is None:
        raise Invalid(f"no job {name!r}")
    text = json.dumps(payload or {})
    if len(text) > PAYLOAD_MAX:
        raise Invalid(f"the payload is over {PAYLOAD_MAX} characters")
    if key is not None and not 1 <= len(key) <= 200:
        raise Invalid("the key must have 1 to 200 characters")
    await cur.execute(
        "INSERT INTO nettrades_job_run (job, payload, dedupe_key, max_attempts,"
        " run_after) VALUES (%s, %s, %s, %s, now() + make_interval(secs => %s))"
        " ON CONFLICT (job, dedupe_key) WHERE dedupe_key IS NOT NULL DO NOTHING"
        " RETURNING run_id",
        (name, text, key, known.attempts, delay_seconds),
    )
    row = await cur.fetchone()
    if row is None:
        return None
    _wake_runners()  # it looks again shortly, if this isn't committed yet
    return row["run_id"] if isinstance(row, dict) else row[0]


# -----------------------------------------------------------------------------
# The statements of a runner
# -----------------------------------------------------------------------------
# Jobs that are due get a run and their next time, in one statement. A job
# whose last run hasn't ended gets no second one. The next time counts from
# now: after a long stop there is one run, not all that were missed. A held one
# waits, but not for ever: some organisations work day and night.
_SCHEDULE = """
WITH due AS (
    SELECT j.name, COALESCE(j.every_seconds, d.every) AS every, d.attempts
      FROM nettrades_job j
      JOIN unnest(%s::text[], %s::int[], %s::int[], %s::bool[])
           AS d(name, every, attempts, held)
        ON d.name = j.name
     WHERE j.enabled AND j.next_run_at <= now()
       AND (NOT d.held OR j.next_run_at <= now() - make_interval(secs => %s))
       FOR UPDATE OF j SKIP LOCKED
), moved AS (
    UPDATE nettrades_job j
       SET next_run_at = now() + make_interval(secs => due.every)
      FROM due WHERE j.name = due.name
 RETURNING j.name, due.attempts
)
INSERT INTO nettrades_job_run (job, scheduled, max_attempts)
SELECT name, TRUE, attempts FROM moved
ON CONFLICT (job) WHERE scheduled AND state IN ('queued', 'running') DO NOTHING
"""

_CLAIM = """
WITH next AS MATERIALIZED (
    SELECT run_id FROM nettrades_job_run
     WHERE state = 'queued' AND run_after <= now() AND job = ANY(%s::text[])
     ORDER BY run_after, run_id LIMIT %s FOR UPDATE SKIP LOCKED
)
UPDATE nettrades_job_run r
   SET state = 'running', attempt = attempt + 1, started_at = now(),
       lease_owner = %s, lease_until = now() + make_interval(secs => %s)
  FROM next WHERE r.run_id = next.run_id
RETURNING r.run_id, r.job, r.scheduled, r.attempt, r.max_attempts, r.payload
"""

# Runs whose runner is gone: back into the queue, or failed after the last
# attempt.
_TAKE_BACK = """
WITH gone AS MATERIALIZED (
    SELECT run_id FROM nettrades_job_run
     WHERE state = 'running' AND lease_until < now()
     ORDER BY lease_until LIMIT 500 FOR UPDATE SKIP LOCKED
)
UPDATE nettrades_job_run r
   SET state = CASE WHEN attempt < max_attempts THEN 'queued' ELSE 'failed' END,
       finished_at = CASE WHEN attempt < max_attempts THEN NULL ELSE now() END,
       run_after = now(), lease_owner = NULL, lease_until = NULL,
       error = 'its runner stopped'
  FROM gone WHERE r.run_id = gone.run_id
RETURNING r.job, r.scheduled, r.state, r.error
"""

_RENEW = """
UPDATE nettrades_job_run SET lease_until = now() + make_interval(secs => %s)
 WHERE run_id = ANY(%s::bigint[]) AND state = 'running' AND lease_owner = %s
RETURNING run_id
"""

# Only by the runner that still has the run.
_END = """
UPDATE nettrades_job_run
   SET state = %(state)s, error = %(error)s, lease_owner = NULL, lease_until = NULL,
       attempt = attempt - %(give_back)s,
       run_after = now() + make_interval(secs => %(wait)s),
       finished_at = CASE WHEN %(state)s = 'queued' THEN NULL ELSE now() END
 WHERE run_id = %(run_id)s AND state = 'running' AND lease_owner = %(owner)s
RETURNING job, scheduled, state, error
"""


def slots_from_env() -> int:
    raw = os.environ.get("NETTRADES_JOB_SLOTS", "").strip() or "4"
    if not raw.isdigit() or int(raw) > 100:
        raise RuntimeError("NETTRADES_JOB_SLOTS must be a whole number from 0 to 100")
    return int(raw)


def retry_wait(attempt: int) -> float:
    """Seconds before the next attempt: 10, 20, 40 ... up to an hour, moved by
    up to a quarter so that runs that failed together don't return together."""
    return min(RETRY_MAX_SECONDS, 10 * 2 ** (attempt - 1)) * random.uniform(0.75, 1.25)


class Runner:
    """Does the work of the queue in this process, until stop()."""

    def __init__(self, pool, *, slots: int = 4, poll=POLL_SECONDS, lease=LEASE_SECONDS):
        self.pool, self.slots = pool, slots
        self.poll, self.lease = poll, lease
        self.owner = f"{os.uname().nodename[:60]}:{os.getpid()}:{secrets.token_hex(4)}"
        self._running: dict[int, asyncio.Task] = {}
        self._event = asyncio.Event()
        self._tasks: list[asyncio.Task] = []
        self._stopping = self._known = False

    async def start(self) -> None:
        # The service answers requests also while the queue can't be read; the
        # runner goes on trying (_housekeeping).
        try:
            await self._know_the_jobs()
        except Exception as e:
            _logger.error("job queue not read: %s", type(e).__name__)
        _wake.add(self._event)
        if self.slots:
            self._tasks = [
                asyncio.create_task(self._look_for_work()),
                asyncio.create_task(self._keep_the_leases()),
            ]
        _logger.info("job runner %s: %d at a time", self.owner, self.slots)

    async def stop(self, wait: float = STOP_SECONDS) -> None:
        """Take nothing new, let what runs finish for a moment, and give the
        rest back to the queue for another replica."""
        self._stopping = True
        _wake.discard(self._event)
        if self._tasks:
            self._tasks[0].cancel()
        await asyncio.gather(*self._tasks[:1], return_exceptions=True)
        if self._running:
            await asyncio.wait(list(self._running.values()), timeout=wait)
        for task in self._running.values():
            task.cancel()
        await asyncio.gather(*self._running.values(), return_exceptions=True)
        for task in self._tasks[1:]:
            task.cancel()
        await asyncio.gather(*self._tasks[1:], return_exceptions=True)

    async def _know_the_jobs(self) -> None:
        """A row for each job that has none; a regular one is due at once, or
        after its first interval (wait_first)."""
        names = sorted(_jobs)
        waits = [_jobs[n].every if _jobs[n].wait_first else 0 for n in names]
        async with self.pool.connection() as conn:
            await conn.execute(
                "INSERT INTO nettrades_job (name, next_run_at)"
                " SELECT name, now() + make_interval(secs => wait)"
                " FROM unnest(%s::text[], %s::int[]) AS j(name, wait)"
                " ON CONFLICT DO NOTHING",
                (names, waits),
            )
        self._known = True

    # -- taking runs ---------------------------------------------------------
    async def _look_for_work(self) -> None:
        schedule_at = 0.0
        while True:
            more = False
            try:
                if time.monotonic() >= schedule_at:
                    schedule_at = time.monotonic() + max(self.poll, 1.0)
                    await self._housekeeping()
                more = await self._take()
            except Exception as e:
                _logger.error("job queue not read: %s", type(e).__name__)
            if more:
                continue
            # Not all replicas at the same moment.
            pause = self.poll * random.uniform(0.75, 1.25)
            try:
                await asyncio.wait_for(self._event.wait(), pause)
                await asyncio.sleep(0.02)  # for the commit of who queued it
            except asyncio.TimeoutError:
                pass
            self._event.clear()

    async def _housekeeping(self) -> None:
        if not self._known:
            await self._know_the_jobs()
        regular = _regular().values()
        try:
            held = not await working_hours.quiet_now(self.pool)
        except Exception as e:
            # The jobs matter more than the hours.
            _logger.error("working hours not read: %s", type(e).__name__)
            held = False
        async with self.pool.connection() as conn:
            async with conn.cursor(row_factory=dict_row) as cur:
                await cur.execute(
                    _SCHEDULE,
                    (
                        [j.name for j in regular],
                        [j.every for j in regular],
                        [j.attempts for j in regular],
                        [held and j.quiet for j in regular],
                        QUIET_WAIT,
                    ),
                )
                await cur.execute(_TAKE_BACK)
                # In the same order everywhere, so that two replicas that do
                # this never wait for each other's rows.
                for run in sorted(await cur.fetchall(), key=lambda r: r["job"]):
                    await _note_the_end(cur, run)

    async def _take(self) -> bool:
        """Take runs for the free slots. True when there may be more now."""
        free = self.slots - len(self._running)
        if free <= 0 or self._stopping:
            return False
        async with self.pool.connection() as conn:
            async with conn.cursor(row_factory=dict_row) as cur:
                await cur.execute(_CLAIM, (sorted(_jobs), free, self.owner, self.lease))
                runs = await cur.fetchall()
        for run in runs:
            task = asyncio.create_task(self._do(run))
            self._running[run["run_id"]] = task
            task.add_done_callback(lambda _, i=run["run_id"]: self._ended(i))
        return len(runs) == free and len(self._running) < self.slots

    def _ended(self, run_id: int) -> None:
        self._running.pop(run_id, None)
        self._event.set()  # a slot is free: look at once

    async def _do(self, run: dict) -> None:
        known, started = _jobs[run["job"]], time.monotonic()
        state, error, wait, give_back = "done", None, 0.0, 0
        try:
            work = Work(self.pool, run["run_id"], run["attempt"], run["payload"])
            await asyncio.wait_for(known.run(work), known.timeout)
        except asyncio.CancelledError:
            # This replica stops, or has lost the lease: not the job's fault,
            # so the attempt doesn't count.
            state, error, give_back = "queued", "its runner stopped", 1
        except JobFailed as e:
            state, error = "failed", str(e)[:500]
        except asyncio.TimeoutError:
            state, error = "failed", f"not done after {known.timeout:g} seconds"
        except Exception as e:
            state, error = "failed", type(e).__name__
        if state == "failed":
            _logger.error(
                "job %s, run %d, attempt %d of %d: %s",
                run["job"],
                run["run_id"],
                run["attempt"],
                run["max_attempts"],
                error,
            )
            if run["attempt"] < run["max_attempts"]:
                state, wait = "queued", retry_wait(run["attempt"])
        DURATION.labels(run["job"]).observe(time.monotonic() - started)
        end = {
            "state": state,
            "error": error,
            "wait": wait,
            "give_back": give_back,
            "run_id": run["run_id"],
            "owner": self.owner,
        }
        try:
            # Also while this task is being cancelled, so that another replica
            # can go on at once. If it fails, the lease ends by itself.
            await asyncio.shield(self._write_the_end(end))
        except Exception as e:
            _logger.error("end of run %d not written: %s", run["run_id"], type(e))

    async def _write_the_end(self, end: dict) -> None:
        async with self.pool.connection() as conn:
            async with conn.cursor(row_factory=dict_row) as cur:
                await cur.execute(_END, end)
                run = await cur.fetchone()
                if run is not None:
                    await _note_the_end(cur, run)

    # -- keeping them --------------------------------------------------------
    async def _keep_the_leases(self) -> None:
        renewed = time.monotonic()
        while True:
            await asyncio.sleep(self.lease / 4)
            ids = list(self._running)
            if not ids:
                renewed = time.monotonic()
                continue
            began = time.monotonic()
            try:
                async with asyncio.timeout(self.lease / 4):
                    async with self.pool.connection() as conn:
                        cur = await conn.execute(_RENEW, (self.lease, ids, self.owner))
                        kept = {r[0] for r in await cur.fetchall()}
                renewed = began
                lost = [i for i in ids if i not in kept]
            except Exception as e:
                _logger.warning("job leases not renewed: %s", type(e).__name__)
                # Stop before the leases end, with a quarter to spare.
                late = time.monotonic() - renewed > self.lease * 0.5
                lost = ids if late else []
            for run_id in lost:
                task = self._running.get(run_id)
                if task is not None:
                    _logger.error("run %d stopped: its lease is lost", run_id)
                    task.cancel()


async def _note_the_end(cur, run: dict) -> None:
    """After a run ended, in the same transaction: the count of failures in a
    row, the metric, and a notification at the first failure."""
    if run["state"] == "queued":
        return
    failed = run["state"] == "failed"
    RUNS.labels(run["job"], run["state"]).inc()
    # A run that worked changes nothing, unless the one before it failed.
    await cur.execute(
        "UPDATE nettrades_job SET failures = CASE WHEN %(failed)s THEN failures + 1"
        " ELSE 0 END, notified_at = CASE WHEN %(failed)s AND failures = 0"
        " AND COALESCE(notified_at < now() - interval '1 hour', TRUE)"
        " THEN now() ELSE notified_at END"
        " WHERE name = %(job)s AND (%(failed)s OR failures > 0)"
        " RETURNING failures = 1 AND notified_at = now() AS tell",
        {"failed": failed, "job": run["job"]},
    )
    row = await cur.fetchone()
    if failed and row is not None and row["tell"]:
        await notifications.notify(
            cur,
            kind="job_failed",
            severity="warning",
            title=f"The background job {run['job']} failed",
            body=f"Reason: {run['error']}. A regular job runs again when it is due.",
            link="/admin?tab=jobs",
            roles=notifications.OPERATORS,
        )


# -----------------------------------------------------------------------------
# For administrators
# -----------------------------------------------------------------------------
_SEEN = """
SELECT j.name, j.enabled, j.every_seconds, j.next_run_at, j.failures, j.changed_by,
       j.changed_at, r.state AS last_state, r.started_at AS last_started_at,
       r.finished_at AS last_finished_at, r.error AS last_error
  FROM nettrades_job j
  LEFT JOIN LATERAL (
       SELECT * FROM nettrades_job_run WHERE job = j.name
        ORDER BY run_id DESC LIMIT 1) r ON TRUE
 WHERE j.name = ANY(%s::text[]) ORDER BY j.name
"""


async def overview(pool, *, name: Optional[str] = None) -> list[dict]:
    """The jobs with their settings and last run. every_seconds is null for a
    job that only requests start."""
    if name is not None and name not in _jobs:
        raise NotFound(f"no job {name!r}")
    async with pool.connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(_SEEN, ([name] if name else sorted(_jobs),))
            rows = await cur.fetchall()
    for row in rows:
        known = _jobs[row["name"]]
        row["about"] = known.about
        row["quiet"] = known.quiet
        row["default_every_seconds"] = known.every
        row["every_seconds"] = row["every_seconds"] or known.every
        if known.every is None:
            row["next_run_at"] = None
    return rows


async def runs(pool, name: str, *, limit: int = 50, before: Optional[int] = None):
    """The last runs of a job, the newest first; before: only older than this
    run's ID, for the next page. Never the payload."""
    if name not in _jobs:
        raise NotFound(f"no job {name!r}")
    async with pool.connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                "SELECT run_id, state, scheduled, attempt, max_attempts, created_at,"
                " started_at, finished_at, error FROM nettrades_job_run WHERE job = %s"
                " AND (%s::bigint IS NULL OR run_id < %s) ORDER BY run_id DESC LIMIT %s",
                (name, before, before, max(1, min(limit, MAX_LIST))),
            )
            return await cur.fetchall()


async def change(
    pool, name: str, *, enabled: bool, every_seconds: Optional[int], changed_by: str
) -> dict:
    """Switch a regular job on or off, and set its time between runs (None:
    the default). Writes a change record in the same transaction."""
    if name not in _regular():
        raise NotFound(f"no regular job {name!r}")
    if every_seconds is not None and not MIN_EVERY <= every_seconds <= MAX_EVERY:
        raise Invalid(f"every_seconds must be {MIN_EVERY} to {MAX_EVERY}")
    default = _jobs[name].every
    async with pool.connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                "SELECT enabled, every_seconds FROM nettrades_job WHERE name = %s"
                " FOR UPDATE",
                (name,),
            )
            old = await cur.fetchone()
            if old is None:
                raise NotFound(f"no regular job {name!r}")
            new = {"enabled": enabled, "every_seconds": every_seconds}
            if old != new:
                await cur.execute(
                    "UPDATE nettrades_job SET enabled = %s, every_seconds = %s,"
                    " next_run_at = LEAST(next_run_at,"
                    " now() + make_interval(secs => %s)), changed_by = %s,"
                    " changed_at = now() WHERE name = %s",
                    (
                        enabled,
                        every_seconds,
                        every_seconds or default,
                        changed_by,
                        name,
                    ),
                )
                await cur.execute(
                    "INSERT INTO nettrades_job_change (name, detail, changed_by)"
                    " VALUES (%s, %s, %s)",
                    (name, json.dumps({"before": old, "after": new}), changed_by),
                )
                _logger.warning("job %s changed by %s: %s", name, changed_by, new)
    return (await overview(pool, name=name))[0]


async def run_now(pool, name: str) -> bool:
    """Queue a run of a regular job now, also when it is switched off. False
    when one waits or runs already."""
    if name not in _regular():
        raise NotFound(f"no regular job {name!r}")
    async with pool.connection() as conn:
        cur = await conn.execute(
            "INSERT INTO nettrades_job_run (job, scheduled, max_attempts)"
            " VALUES (%s, TRUE, %s) ON CONFLICT (job)"
            " WHERE scheduled AND state IN ('queued', 'running') DO NOTHING",
            (name, _jobs[name].attempts),
        )
    _wake_runners()
    return cur.rowcount == 1


# -----------------------------------------------------------------------------
# The jobs of this module and of modules that are older than it
# -----------------------------------------------------------------------------
async def delete_in_portions(pool, sql: str, args: tuple, *, portion=5000) -> int:
    """Run a DELETE with "LIMIT %s" at its end until nothing is left, in short
    transactions: a long one would hold locks and keep dead rows."""
    total = 0
    while True:
        async with pool.connection() as conn:
            deleted = (await conn.execute(sql, (*args, portion))).rowcount
        total += deleted
        if deleted < portion:
            return total
