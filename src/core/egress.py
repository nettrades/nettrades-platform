# =============================================================================
# FILE: src/core/egress.py
# PURPOSE:
#   The one way out of the Coordinator (#623, ADR-045 decision 8). Whatever it
#   sends to a place outside the organisation's own computing goes through here,
#   and is recorded in nettrades_egress_audit: when, for whom, where to, what
#   for, which data class and how much. Never what was in it.
#
#   FIRST THE RECORD, THEN THE REQUEST. leaving() stores the row before anything
#   is sent, and adds how it went afterwards. Without a record nothing leaves,
#   so an empty list means that nothing did. A row that stays "unfinished"
#   belongs to a request during which the service stopped.
#
#   THE MODE. A request to the outside is refused unless the operational mode
#   allows it. The router and the connections have asked before that; this is
#   for whoever forgets to.
#
#   WHERE THINGS GO
#     our own   loopback, private addresses, services of the installation and the
#               registered engines (operational_mode.destination_of_url): the
#               organisation's own computing. Not recorded.
#     "own"     a business system or a mail server that the administrator says is
#               the organisation's. Recorded, and allowed in every mode.
#     "outside" everything else. Recorded, and only in Cloud.
#
#   HOW IT IS USED
#     Every HTTP client of src/core is a Client. One for a service that comes
#     with the installation (Keycloak, OpenBao, the gateway) or for an enrolled
#     computer says so: Client(installation=True). Its address comes from the
#     installation and not from a person, so nothing is looked up or recorded.
#     With every other client, a request to the outside must
#     say what it is for:
#         with egress.because("inference", data_class="shareable", by=key_id):
#             await client.post(...)
#     What goes out through another program, such as the gateway to the business
#     systems, says so with leaving(). tests/test_egress.py finds clients that
#     are made without this module.
#
#   HOW MUCH, BY THE DAY. The job egress.count adds the rows up, like usage.py,
#   so a year of a busy organisation is read as fast as a quiet day.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import asyncio
import contextlib
import contextvars
import datetime as dt
import logging
import time
from dataclasses import dataclass
from typing import AsyncIterator, Iterator, Optional
from urllib.parse import urlsplit

import httpx
from psycopg.rows import dict_row

import jobs
import operational_mode
import settings

_logger = logging.getLogger(__name__)

OWN, OUTSIDE = "own", "outside"

EVERY = 300
# A row is added up once it can't change any more: no request takes this long.
SETTLED_SECONDS = 1800
MAX_DAYS = 366
MOST_NAMED = 100  # targets on the screen

_pool = None
_ending: set[asyncio.Task] = set()


class NotAllowed(httpx.ConnectError):
    """Nothing was sent. To the caller it is an address that can't be reached."""


@dataclass(frozen=True)
class Reason:
    """What a request is for."""

    purpose: str
    data_class: str = ""
    by: str = ""
    workspace_id: Optional[str] = None
    own: bool = False


_reason: contextvars.ContextVar[Optional[Reason]] = contextvars.ContextVar(
    "egress_reason", default=None
)


def configure(pool) -> None:
    """Give the module the nettrades_infra pool (app lifespan), or None."""
    global _pool
    _pool = pool


@contextlib.contextmanager
def because(purpose: str, **more) -> Iterator[None]:
    """What the requests inside are for: the fields of Reason."""
    before = _reason.set(Reason(purpose, **more))
    try:
        yield
    finally:
        _reason.reset(before)


# -----------------------------------------------------------------------------
# The record
# -----------------------------------------------------------------------------
@dataclass
class Left:
    """One row, while its request goes on. The caller fills in what it knows."""

    result: str = "unfinished"
    records: Optional[int] = None
    sent: Optional[int] = None
    received: Optional[int] = None


async def _begin(pool, address: tuple, why: Reason, connection: Optional[str]):
    host, port, protocol = address
    async with pool.connection() as conn:
        cur = await conn.execute(
            "INSERT INTO nettrades_egress_audit (destination, port, protocol,"
            " initiated_by, workspace_id, connection, purpose, data_class, place,"
            " mode, result) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s,"
            " 'unfinished') RETURNING id, initiated_at",
            (host[:255], port, protocol, why.by[:255] or None, why.workspace_id)
            + (connection, why.purpose, why.data_class or None)
            + (OWN if why.own else OUTSIDE, operational_mode.cached_mode()),
        )
        return await cur.fetchone()


async def _finish(pool, key, left: Left, since: float) -> None:
    try:
        async with pool.connection() as conn:
            await conn.execute(
                "UPDATE nettrades_egress_audit SET result = %s, failed = %s,"
                " records = %s, bytes_sent = %s, bytes_received = %s, duration_ms = %s"
                " WHERE id = %s AND initiated_at = %s",
                (left.result, left.result != "ok", left.records, left.sent)
                + (left.received, round((time.monotonic() - since) * 1000), *key),
            )
    except Exception as e:  # the row is there and says "unfinished"
        _logger.error("the end of a request isn't recorded: %s", type(e).__name__)


async def _finished(pool, key, left: Left, since: float) -> None:
    """Also when the caller has gone away and its task is being cancelled."""
    task = asyncio.create_task(_finish(pool, key, left, since))
    _ending.add(task)
    task.add_done_callback(_ending.discard)
    await asyncio.shield(task)


@contextlib.asynccontextmanager
async def leaving(
    pool, host: str, port: int, protocol: str, why: Reason, *, connection: str = ""
) -> AsyncIterator[Left]:
    """Around what sends something out. Raises, and nothing is sent, when it
    can't be recorded. An error inside counts as "failed", unless the caller has
    said more."""
    key = await _begin(pool, (host, port, protocol), why, connection or None)
    since, left = time.monotonic(), Left()
    try:
        yield left
        if left.result == "unfinished":
            left.result = "ok"
    except BaseException:
        if left.result == "unfinished":
            left.result = "failed"
        raise
    finally:
        await _finished(pool, key, left, since)


# -----------------------------------------------------------------------------
# The HTTP client
# -----------------------------------------------------------------------------
class _Counted(httpx.AsyncByteStream):
    """The body of an answer. Its end is the end of the request."""

    def __init__(self, stream, end, left: Left):
        self._stream, self._end, self._left = stream, end, left

    async def __aiter__(self):
        try:
            async for chunk in self._stream:
                self._left.received = (self._left.received or 0) + len(chunk)
                yield chunk
        except Exception:
            self._left.result = "failed"
            raise

    async def aclose(self) -> None:
        end, self._end = self._end, None
        try:
            await self._stream.aclose()
        finally:
            if end is not None:
                await end()


async def _mode_allows() -> bool:
    # The mode of a moment ago can say no by mistake, so it is read again. It
    # says yes for a few seconds at most after a change (CACHE_SECONDS).
    for mode in (operational_mode.cached_mode, operational_mode.refresh):
        now = mode()
        now = await now if asyncio.iscoroutine(now) else now
        if operational_mode.allows(now, operational_mode.EXTERNAL):
            return True
    return False


class Client(httpx.AsyncClient):
    """httpx.AsyncClient that lets nothing out without a record. It follows no
    redirects: a request goes where it was allowed to go."""

    def __init__(self, *, installation: bool = False, **more):
        super().__init__(**more)
        self._installation = installation

    async def send(self, request: httpx.Request, *, stream: bool = False, **more):
        more["follow_redirects"] = False
        url = str(request.url)
        inside = operational_mode.destination_of_url(url) == operational_mode.LOCAL
        if self._installation or inside:
            return await super().send(request, stream=stream, **more)
        why = _reason.get()
        if why is None:
            raise NotAllowed("nobody has said what this request is for")
        if not why.own and not await _mode_allows():
            raise NotAllowed("the operational mode allows nothing to leave")
        if _pool is None:
            raise NotAllowed("there is no database to record the request in")
        parts = urlsplit(url)
        address = (
            parts.hostname or "",
            parts.port or (443 if parts.scheme == "https" else 80),
            parts.scheme,
        )
        try:
            key = await _begin(_pool, address, why, None)
        except Exception as e:
            _logger.error("a request isn't recorded: %s", type(e).__name__)
            raise NotAllowed("the request can't be recorded, so it wasn't sent") from e
        since = time.monotonic()
        length = request.headers.get("content-length", "")
        left = Left(sent=int(length) if length.isdigit() else None)

        async def end():
            if left.result == "unfinished":
                left.result = "ok"
            await _finished(_pool, key, left, since)

        try:
            response = await super().send(request, stream=True, **more)
        except BaseException:
            left.result = "failed"
            await end()
            raise
        if response.status_code >= 400:
            left.result = f"http_{response.status_code}"
        response.stream = _Counted(response.stream, end, left)
        if not stream:
            try:
                await response.aread()
            finally:
                await response.aclose()
        return response


async def stop() -> None:
    """The service stops: the ends of the last requests are stored."""
    if _ending:
        await asyncio.wait(set(_ending), timeout=5)


# -----------------------------------------------------------------------------
# By the day
# -----------------------------------------------------------------------------
_SUMS = """
SELECT (e.initiated_at AT TIME ZONE 'UTC')::date AS day, e.destination,
       coalesce(e.place, 'outside') AS place, coalesce(e.purpose, '') AS purpose,
       coalesce(e.data_class, '') AS data_class, count(*) AS requests,
       count(*) FILTER (WHERE e.failed) AS failed,
       coalesce(sum(e.bytes_sent), 0)::bigint AS bytes_sent,
       coalesce(sum(e.bytes_received), 0)::bigint AS bytes_received
  FROM nettrades_egress_audit e
 WHERE e.initiated_at >= %(since)s AND e.initiated_at < %(until)s
 GROUP BY 1, 2, 3, 4, 5
"""
_ADD = f"""
INSERT INTO nettrades_egress_day AS d (day, destination, place, purpose, data_class,
    requests, failed, bytes_sent, bytes_received)
{_SUMS}
ON CONFLICT (day, destination, place, purpose, data_class) DO UPDATE SET
    requests = d.requests + excluded.requests,
    failed = d.failed + excluded.failed,
    bytes_sent = d.bytes_sent + excluded.bytes_sent,
    bytes_received = d.bytes_received + excluded.bytes_received
"""


async def count_once(pool) -> bool:
    """Add up the next hour at most. True when there is more to do."""
    async with pool.connection() as conn, conn.transaction():
        cur = await conn.execute(
            "SELECT until, now() - make_interval(secs => %s)"
            " FROM nettrades_egress_counted FOR UPDATE",
            (SETTLED_SECONDS,),
        )
        since, settled = await cur.fetchone()
        until = min(settled, since + dt.timedelta(hours=1))
        if until <= since:
            return False
        await conn.execute(_ADD, {"since": since, "until": until})
        await conn.execute("UPDATE nettrades_egress_counted SET until = %s", (until,))
        return until < settled


@jobs.job("egress.count", "Adds up what has left the organisation", every=EVERY)
async def _count(work: jobs.Work) -> None:
    while await count_once(work.pool):
        pass


@jobs.job(
    "egress.prune", "Deletes old sums of what has left the organisation", every=86400
)
async def _prune(work: jobs.Work) -> None:
    days = await settings.value(work.pool, "retention.egress_days")
    async with work.pool.connection() as conn:
        await conn.execute(
            "DELETE FROM nettrades_egress_day"
            " WHERE day < (now() AT TIME ZONE 'UTC')::date - %s::int",
            (days,),
        )


# One statement, so the sums and the moment up to which they go fit together.
_BY_DAY = f"""
WITH counted AS (SELECT until FROM nettrades_egress_counted)
SELECT day, destination, place, purpose, data_class, sum(requests)::bigint AS requests,
       sum(failed)::bigint AS failed, sum(bytes_sent)::bigint AS bytes_sent,
       sum(bytes_received)::bigint AS bytes_received
  FROM (SELECT * FROM nettrades_egress_day UNION ALL SELECT * FROM (
        {_SUMS % {"since": "(SELECT until FROM counted)", "until": "'infinity'"}}) new
       ) every_day
 WHERE day > (now() AT TIME ZONE 'UTC')::date - %(days)s::int
 GROUP BY 1, 2, 3, 4, 5
"""


async def by_day(pool, days: int) -> AsyncIterator[dict]:
    """What left on each of the last days, today with it, for each target and
    purpose, the newest day first. For the export: any number of rows."""
    async with pool.connection() as conn, conn.transaction():
        async with conn.cursor("egress", row_factory=dict_row) as cur:
            await cur.execute(
                f"{_BY_DAY} ORDER BY day DESC, destination, purpose, data_class, place",
                {"days": days},
            )
            async for row in cur:
                yield row


async def overview(pool, days: int) -> dict:
    """The targets of the last days, those outside first, and what the mode is."""
    async with pool.connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        await cur.execute(
            f"SELECT destination, place, purpose, data_class,"
            " sum(requests)::bigint AS requests, sum(failed)::bigint AS failed,"
            " sum(bytes_sent)::bigint AS bytes_sent,"
            " sum(bytes_received)::bigint AS bytes_received, max(day) AS last_day,"
            " count(*) OVER () AS targets, (sum(sum(requests)) FILTER"
            " (WHERE place = 'outside') OVER ())::bigint AS outside"
            f" FROM ({_BY_DAY}) d GROUP BY 1, 2, 3, 4"
            " ORDER BY place = 'own', requests DESC, destination, purpose LIMIT %(most)s",
            {"days": days, "most": MOST_NAMED},
        )
        rows = await cur.fetchall()
        mode = (await operational_mode.read(pool))["mode"]
    first = rows[0] if rows else {"targets": 0, "outside": 0}
    more, outside = first["targets"] - len(rows), first["outside"] or 0
    for row in rows:
        del row["targets"], row["outside"]
    return {
        "days": days,
        "mode": operational_mode.describe(mode),
        "outside": outside,
        "targets": rows,
        "more": more,
    }
