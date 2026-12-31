# =============================================================================
# FILE: src/core/agent_memory.py
# PURPOSE:
#   Removes what the agents remember of their runs (#622). LangGraph keeps the
#   state of a run in the database `checkpoints`, so it can go on after a fault
#   (ADR-003).
#
#   - A PERSON'S QUESTION: the run is removed as soon as it is answered
#     (routes/threads.py), because the text is in the conversation, or nowhere
#     if the chat has no record. The names of these runs begin with ONCE. If the
#     process stops before the end of one, the job here removes it a day later.
#   - A PROGRAM'S CONVERSATION (POST /invoke with a thread_id): it goes on for as
#     long as the program likes. The organisation's rules for conversations with
#     agents count for it too (conversation_rules.py). It isn't known whose it
#     is or where it belongs, so the longest time of all workspaces counts, and
#     while there is any hold nothing is removed.
#
#   The last checkpoint of a run says when it was used: its ID begins with the
#   time (UUID version 6), so the oldest are found with an index.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import datetime as dt
import uuid
from typing import Optional

import conversation_rules
import jobs

ONCE = "once-"
ONCE_DAYS = 1
BATCH = 200
_TABLES = ("checkpoint_writes", "checkpoint_blobs", "checkpoints")
_EPOCH = dt.datetime(1582, 10, 15, tzinfo=dt.timezone.utc)  # where UUIDs begin
_checkpoints = None


async def configure(pool) -> None:
    """pool: that of the database `checkpoints`, or None. Makes the index over
    the first checkpoint of each run, while runs are being stored."""
    global _checkpoints
    _checkpoints = pool
    if pool is not None:
        async with pool.connection() as conn:
            await conn.execute(
                "CREATE INDEX CONCURRENTLY IF NOT EXISTS nettrades_checkpoints_begun"
                ' ON checkpoints ((checkpoint_id COLLATE "C"), thread_id)'
                " WHERE parent_checkpoint_id IS NULL AND checkpoint_ns = ''"
            )


def once() -> str:
    """The name of a run that is removed when it is done."""
    return ONCE + str(uuid.uuid4())


def first_id(at: dt.datetime) -> str:
    """What the ID of every checkpoint since then is greater than."""
    ticks = (at - _EPOCH) // dt.timedelta(microseconds=1) * 10
    digits = f"{ticks:015x}"
    return f"{digits[:8]}-{digits[8:12]}-6{digits[12:]}"


@jobs.job(
    "agents.forget",
    "Removes what the agents remember of old runs, as the rules for conversations"
    " allow",
    every=24 * 3600,
    timeout=6 * 3600,
    quiet=True,
)
async def _forget(work: jobs.Work) -> None:
    await forget(work.pool)


async def forget(pool) -> int:
    """Returns how many runs are gone."""
    if _checkpoints is None:
        raise RuntimeError("the database of the agents' runs is not open")
    return await _remove(pool, True) + await _remove(pool, False)


async def _days(cur, is_once: bool) -> Optional[int]:
    """How long they are kept now; None: for ever."""
    if is_once:
        return ONCE_DAYS
    await conversation_rules.lock_shared(cur)
    if await conversation_rules.any_hold(cur):
        return None
    return (await conversation_rules.load(cur)).days_anywhere("agents")


async def _remove(pool, is_once: bool) -> int:
    gone, after = 0, ("", "")
    try:
        while True:
            # A change of the rules and a new hold wait for the end of this.
            async with pool.connection() as conn, conn.transaction():
                days = await _days(conn.cursor(), is_once)
                if days is None:
                    return gone
                until = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)
                last, removed = await _portion(first_id(until), is_once, after)
            gone += removed
            if last is None:
                return gone
            after = last
    finally:
        if gone and not is_once:
            async with pool.connection() as conn:
                await conversation_rules._record(
                    conn, "forget", "agents", {"runs": gone}, "system"
                )


async def _portion(until: str, is_once: bool, after: tuple) -> tuple:
    """Remove those of the next BATCH that weren't used since. Returns where
    to go on, or None at the end, and how many are gone."""
    async with _checkpoints.connection() as conn, conn.transaction():
        cur = await conn.execute(
            'SELECT c.checkpoint_id COLLATE "C" AS begun, c.thread_id,'
            " NOT EXISTS (SELECT 1 FROM checkpoints n"
            " WHERE n.thread_id = c.thread_id"
            ' AND n.checkpoint_id COLLATE "C" >= %(until)s) AS unused'
            " FROM checkpoints c"
            " WHERE c.parent_checkpoint_id IS NULL AND c.checkpoint_ns = ''"
            ' AND c.checkpoint_id COLLATE "C" < %(until)s'
            ' AND (c.checkpoint_id COLLATE "C", c.thread_id) > (%(id)s, %(thread)s)'
            f" AND c.thread_id {'' if is_once else 'NOT '}LIKE %(once)s"
            ' ORDER BY c.checkpoint_id COLLATE "C", c.thread_id LIMIT %(most)s',
            {
                "until": until,
                "id": after[0],
                "thread": after[1],
                "once": ONCE + "%",
                "most": BATCH,
            },
        )
        found = await cur.fetchall()
        old = [r["thread_id"] for r in found if r["unused"]]
        if old:
            for table in _TABLES:
                await conn.execute(
                    f"DELETE FROM {table} WHERE thread_id = ANY(%s)", (old,)
                )
    if len(found) < BATCH:
        return None, len(old)
    return (found[-1]["begun"], found[-1]["thread_id"]), len(old)
