# =============================================================================
# FILE: src/core/usage.py
# PURPOSE:
#   How much the models are used (#272), on the tables of migration 0036.
#
#   Every request has a record (inference_api.py, 0014). With many people that
#   is far too much to add up each time somebody opens the screen, so the job
#   usage.count adds it up by the day, every five minutes. overview() reads
#   those sums, and counts only what came after them. So the numbers are always
#   up to date, and a year costs the same to read with ten requests a day or
#   ten million.
#
#   ONCE. The sums and the moment up to which they go (nettrades_usage_counted)
#   change in one transaction. The job stays SETTLED_SECONDS behind now: a
#   record gets its time when its transaction begins, and is there a moment
#   later.
#
#   NO PEOPLE. Administrators see workspaces, models and engines. Who asked how
#   much is information about how people work, so it isn't here.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import datetime as dt
import re
from typing import Optional

from psycopg.rows import dict_row

import engine_stats
import jobs
import settings
from placement import NODES

EVERY = 300
SETTLED_SECONDS = 120
MAX_DAYS = 366
MOST_NAMED = 50  # rows of a table on the screen
MAX_FAILED = 100
_REQUEST_ID = re.compile(r"^req_[0-9a-f]{32}$")

# Answers that say how fast an engine is (engine_stats.usual_speeds()): complete,
# counted by the engine itself, and with nothing else to do beside them.
_ALONE = (
    "r.status = 'ok' AND r.beside = 0 AND NOT r.usage_estimated"
    f" AND r.completion_tokens >= {engine_stats.MIN_TOKENS}"
)

# The records of a time, added up. A request that no engine took counts without
# a model: anybody can ask for any name, and those would fill the table.
_SUMS = f"""
SELECT (r.created_at AT TIME ZONE 'UTC')::date AS day,
       coalesce(r.workspace_id, '') AS workspace_id,
       coalesce(r.served_model, CASE WHEN r.placement IS NOT NULL THEN r.model END, '')
           AS model,
       CASE WHEN r.placement = 'local' THEN '{NODES}' ELSE coalesce(r.provider, '') END
           AS engine,
       r.status, count(*) AS requests,
       coalesce(sum(r.prompt_tokens), 0) AS prompt_tokens,
       coalesce(sum(r.completion_tokens), 0) AS completion_tokens,
       coalesce(sum(r.duration_ms::bigint), 0) AS duration_ms,
       coalesce(sum(r.completion_tokens) FILTER (WHERE {_ALONE}), 0) AS alone_tokens,
       coalesce(sum(r.duration_ms::bigint - coalesce(r.first_token_ms, 0))
           FILTER (WHERE {_ALONE}), 0) AS alone_ms
  FROM nettrades_inference_request r
 WHERE r.created_at >= %(since)s
   AND r.created_at < %(until)s
 GROUP BY 1, 2, 3, 4, 5
"""
_ADD = f"""
INSERT INTO nettrades_usage_day AS d (day, workspace_id, model, engine, status,
    requests, prompt_tokens, completion_tokens, duration_ms, alone_tokens, alone_ms)
{_SUMS}
ON CONFLICT (day, workspace_id, model, engine, status) DO UPDATE SET
    requests = d.requests + excluded.requests,
    prompt_tokens = d.prompt_tokens + excluded.prompt_tokens,
    completion_tokens = d.completion_tokens + excluded.completion_tokens,
    duration_ms = d.duration_ms + excluded.duration_ms,
    alone_tokens = d.alone_tokens + excluded.alone_tokens,
    alone_ms = d.alone_ms + excluded.alone_ms
"""


async def count_once(pool) -> bool:
    """Add up the next hour at most. True when there is more to do."""
    async with pool.connection() as conn, conn.transaction():
        cur = await conn.execute(
            "SELECT until, now() - make_interval(secs => %s)"
            " FROM nettrades_usage_counted FOR UPDATE",
            (SETTLED_SECONDS,),
        )
        since, settled = await cur.fetchone()
        until = min(settled, since + dt.timedelta(hours=1))
        if until <= since:
            return False
        await conn.execute(_ADD, {"since": since, "until": until})
        await conn.execute("UPDATE nettrades_usage_counted SET until = %s", (until,))
        return until < settled


@jobs.job("usage.count", "Adds up how much the models are used", every=EVERY)
async def _count(work: jobs.Work) -> None:
    while await count_once(work.pool):
        pass


@jobs.job(
    "usage.prune",
    "Deletes old sums of how much the models are used",
    every=24 * 3600,
    quiet=True,
)
async def _prune(work: jobs.Work) -> None:
    days = await settings.value(work.pool, "retention.usage_days")
    async with work.pool.connection() as conn:
        await conn.execute(
            "DELETE FROM nettrades_usage_day"
            " WHERE day < (now() AT TIME ZONE 'UTC')::date - %s::int",
            (days,),
        )


# One statement, so the sums and the moment up to which they go fit together.
_OVERVIEW = f"""
WITH counted AS (SELECT until FROM nettrades_usage_counted),
used AS (
    SELECT * FROM nettrades_usage_day
    UNION ALL
    SELECT * FROM (
        {_SUMS % {"since": "(SELECT until FROM counted)", "until": "'infinity'"}}
    ) new
)
SELECT day, model, workspace_id, engine,
       grouping(day, model, workspace_id, engine) AS kind,
       sum(requests)::bigint AS requests,
       coalesce(sum(requests) FILTER (WHERE status IN ('engine_error',
           'no_placement')), 0)::bigint AS failed,
       sum(prompt_tokens)::bigint AS prompt_tokens,
       sum(completion_tokens)::bigint AS completion_tokens,
       coalesce(sum(duration_ms) FILTER (WHERE status = 'ok')
           / nullif(sum(requests) FILTER (WHERE status = 'ok'), 0), 0)::bigint
           AS average_ms
  FROM used
 WHERE day > (now() AT TIME ZONE 'UTC')::date - %s::int
 GROUP BY GROUPING SETS ((day), (model), (workspace_id), (engine), ())
"""
# grouping() has a bit for each of the four that a row isn't about.
_KINDS = {7: "day", 11: "model", 13: "workspace_id", 14: "engine", 15: None}


async def overview(pool, days: int) -> dict:
    """The sums of the last days, today with them: in all, for each day that
    has any, and for the MOST_NAMED biggest models, workspaces and engines."""
    async with pool.connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        await cur.execute(_OVERVIEW, (days,))
        found: dict = {name: [] for name in _KINDS.values()}
        for row in await cur.fetchall():
            about = _KINDS[row.pop("kind")]
            what = {n: row.pop(n) for n in ("day", "model", "workspace_id", "engine")}
            found[about].append(({about: what[about]} if about else {}) | row)
        for name in ("model", "workspace_id", "engine"):
            found[name].sort(key=lambda r: (-r["requests"], r[name]))
            del found[name][MOST_NAMED:]
        await cur.execute(
            "SELECT workspace_id, name FROM nettrades_workspace"
            " WHERE workspace_id = ANY(%s)",
            ([r["workspace_id"] for r in found["workspace_id"]],),
        )
        names = {r["workspace_id"]: r["name"] for r in await cur.fetchall()}
        await cur.execute("SELECT (now() AT TIME ZONE 'UTC')::date AS today")
        today = (await cur.fetchone())["today"]
    for row in found["workspace_id"]:
        row["name"] = names.get(row["workspace_id"], "")
    total = found[None][0]
    return {
        "days": days,
        "today": today,
        "total": total if total["requests"] else None,
        "by_day": sorted(found["day"], key=lambda r: r["day"]),
        "models": found["model"],
        "workspaces": found["workspace_id"],
        "engines": found["engine"],
    }


_REQUEST = (
    "SELECT r.request_id, r.created_at, r.model, r.served_model, r.status,"
    " r.http_status, r.attempts, r.duration_ms, r.first_token_ms, r.stream,"
    f" CASE WHEN r.placement = 'local' THEN '{NODES}' ELSE r.provider END AS engine,"
    " w.name AS workspace_name FROM nettrades_inference_request r"
    " LEFT JOIN nettrades_workspace w USING (workspace_id)"
)


async def requests(
    pool,
    *,
    request_id: Optional[str] = None,
    before: Optional[dt.datetime] = None,
    limit: int = 20,
) -> list[dict]:
    """The request with this ID, or the last ones that failed, the newest
    first; before: only older than this. Never what was asked, nor by whom."""
    if request_id is not None and not _REQUEST_ID.match(request_id):
        return []
    async with pool.connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        if request_id is not None:
            await cur.execute(f"{_REQUEST} WHERE r.request_id = %s", (request_id,))
        else:
            await cur.execute(
                f"{_REQUEST} WHERE r.status <> 'ok'"
                " AND r.status IN ('engine_error', 'no_placement')"
                " AND r.created_at < coalesce(%s, 'infinity'::timestamptz)"
                " ORDER BY r.created_at DESC, r.id DESC LIMIT %s",
                (before, max(1, min(limit, MAX_FAILED))),
            )
        return await cur.fetchall()
