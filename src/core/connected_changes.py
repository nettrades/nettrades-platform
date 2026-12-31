# -*- coding: utf-8 -*-
# =============================================================================
# FILE: src/core/connected_changes.py
# PURPOSE:
#   Changes in a connected business system that a model proposes and a person
#   approves, one by one (#293, ADR-049 decision 3): a new lead, another
#   deadline, a task in a project.
#
#       change = await propose(pool, "crm_leads_update", {"id": 7, ...},
#                              workspace_id=..., person="prn_...")
#       ...the person sees change["record"] and change["fields"]...
#       await approve(pool, change["change_id"], person="prn_...")
#
#   WHAT A PERSON CAN RELY ON
#     - Nothing is changed without their yes. No answer within WAIT is a no.
#     - What they see comes from the system and from the call: the record and
#       each field, before and after. No word of it is the model's description.
#     - A yes counts for this change, once. What is sent is what was kept when
#       it was proposed, so whoever approves can't send other values.
#     - When the record is another by then, nothing is done.
#     - It is their own access that is used when the connection asks as each
#       person. An administrator ticks every kind of change for a connection.
#
#   ONE STEP AFTER THE OTHER. The row goes from waiting to doing in one
#   statement, which only one request can win, and that is committed before the
#   system is asked. A business system can't take part in our transaction. So a
#   change is sent once at most and never again by itself. When its answer gets
#   lost, or this server stops meanwhile, the row says "unknown" and the person
#   is told to look.
#
#   THE RECORD. Who approved what kind of change, of which record and which
#   fields, and how it ended, is in nettrades_connection_change. The values are
#   only here, encrypted, for the person; they go after KEEP days.
#
#   The stop for all agents counts for both steps, and so does the mode.
#
#   WHY NO POLICY LANGUAGE YET. Every change needs a person, so there is nothing
#   that a rule could let through. Rules for changes without one, limits by
#   amount and a second person come with Cedar (ADR-049 decisions 2 to 4).
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
from __future__ import annotations

import contextlib
import datetime as dt
import json
import logging
import os
from typing import Any, Optional
from urllib.parse import urlsplit

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from psycopg.rows import dict_row

import agent_stop
import connected_tools
import connections
import file_store
import files
import jobs
import notifications
import settings
import tenancy

_logger = logging.getLogger(__name__)

KEEP = "connections.keep_changes_days"
WAIT_MINUTES = 15
# Longer than the gateway may take. After it nobody is at work on it any more.
STOPPED_MINUTES = 5
MOST_WAITING = 10  # of one person; more is a model that asks and asks
_NONCE = 12
_LAST = "chg_" + "Z" * 26  # after every ID, in any order of letters
_COLUMNS = (
    "change_id, workspace_id, connection, capability, key_id, sealed, state, said,"
    " record, asked_at, until, decided_at, ended_at"
)


class NotWaiting(Exception):
    """It was answered, or its time is over. The message is for the person."""


class TooMany(Exception):
    """As many as one person may have waiting."""


# -----------------------------------------------------------------------------
# What is kept
# -----------------------------------------------------------------------------
def _cipher(data_key: bytes, change_id: str) -> AESGCM:
    return AESGCM(file_store.derived(data_key, f"connected change {change_id}"))


def _seal(data_key: bytes, change_id: str, what: dict) -> bytes:
    nonce, text = os.urandom(_NONCE), json.dumps(what).encode()
    return nonce + _cipher(data_key, change_id).encrypt(nonce, text, None)


async def _open(pool, row: dict) -> dict:
    key = await files.current().key(pool, row["key_id"])
    nonce, text = bytes(row["sealed"][:_NONCE]), bytes(row["sealed"][_NONCE:])
    try:
        return json.loads(_cipher(key, row["change_id"]).decrypt(nonce, text, None))
    except InvalidTag:
        raise file_store.Damaged("a stored change is damaged") from None


@contextlib.asynccontextmanager
async def _mine(pool, person: str):
    """A transaction that sees only what was proposed to this person."""
    async with pool.connection() as conn, conn.transaction():
        async with tenancy.person_scope(conn, person):
            async with conn.cursor(row_factory=dict_row) as cur:
                yield cur


def _public(row: dict, kept: dict) -> dict:
    """A change as its person sees it. kept: what _open() gave."""
    now = dt.datetime.now(dt.timezone.utc)
    over = row["state"] == "waiting" and row["until"] <= now
    return {
        "change_id": row["change_id"],
        "title": kept["title"],
        "system": kept["system"],
        "address": kept["address"],
        "record": kept["seen"]["record"],
        "fields": kept["seen"]["fields"],
        "state": "expired" if over else row["state"],
        "said": row["said"],
        "record_id": row["record"],
        "asked_at": row["asked_at"],
        "until": row["until"],
        "ended_at": row["ended_at"],
    }


# -----------------------------------------------------------------------------
# To the system
# -----------------------------------------------------------------------------
async def _ask(
    pool,
    there: dict,
    capability: str,
    arguments: dict,
    seen: Optional[dict],
    *,
    workspace_id: str,
    person: str,
) -> dict:
    """What it would do; with seen, do it. Raises connections._Failed."""
    _, gateway = connections._ready()
    own = None
    if there["asks_as"] == "each":
        own = (await connections.own_accesses(pool, [there["name"]], person)).get(
            there["name"]
        )
        if own is None:
            raise connections.Refused(connections.NOT_YOURS)
    purpose = capability if seen is not None else f"{capability}.look"
    async with connections.to_system(
        pool, there, purpose, person, workspace_id
    ) as left:
        try:
            said = await gateway.change(there["name"], capability, arguments, own, seen)
        except connections._Failed as e:
            left.result = e.kind
            raise
        except connections.NoAnswer:
            left.result = "unknown" if seen is not None else "unavailable"
            raise
        except connections.Unavailable:
            left.result = "unavailable"
            raise
        left.records = 1
        return said


async def _there(pool, capability: str, workspace_id: str) -> list[dict]:
    if await agent_stop.in_force(pool):
        raise agent_stop.Stopped()
    return (await connections._fitting(pool, capability, workspace_id))[0]


# -----------------------------------------------------------------------------
# What a person does
# -----------------------------------------------------------------------------
async def propose(
    pool, tool: str, arguments: dict, *, workspace_id: str, person: str
) -> dict:
    """Ask the system what this change would do, and keep it for the person's
    answer. Raises connected_tools.NotAllowed and NoSuchTool,
    connections.Invalid when it can't be done so, connections.Refused,
    connections.Unavailable, TooMany and agent_stop.Stopped."""
    capability = await connected_tools.change_of(pool, tool, workspace_id)
    fitting = await _there(pool, capability, workspace_id)
    arguments = dict(arguments)
    system = arguments.pop("system", None)
    if system is not None:
        fitting = [c for c in fitting if c["title"] == system]
    if not fitting:
        raise connections.Invalid("there is no such system to change something in")
    if len(fitting) > 1:
        names = ", ".join(sorted({c["title"] for c in fitting}))
        raise connections.Invalid(f"more than one system can do this, name it: {names}")
    there = fitting[0]
    async with _mine(pool, person) as cur:
        await cur.execute(
            "SELECT count(*) AS n FROM nettrades_connected_change"
            " WHERE principal_id = %s AND state = 'waiting' AND until > now()",
            (person,),
        )
        if (await cur.fetchone())["n"] >= MOST_WAITING:
            raise TooMany(f"{MOST_WAITING} changes are waiting for an answer already")
    try:
        seen = await _ask(
            pool,
            there,
            capability,
            arguments,
            None,
            workspace_id=workspace_id,
            person=person,
        )
    except connections._Failed as e:
        wrong = connections.Invalid if e.kind == "invalid" else connections.Refused
        raise wrong(str(e)) from None
    can, _ = await connections.what_can_be_asked()
    kept = {
        "arguments": arguments,
        "seen": seen,
        "title": can["capabilities"].get(capability, {}).get("about", capability),
        "system": there["title"],
        "address": urlsplit(there["endpoint"]).hostname or "",
    }
    change_id = tenancy.new_id("chg")
    key_id, key = await files.current().key_in_use(pool)
    async with _mine(pool, person) as cur:
        await cur.execute(
            "INSERT INTO nettrades_connected_change (change_id, principal_id,"
            " workspace_id, connection, capability, key_id, sealed, until)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, now() + make_interval(mins => %s))"
            f" RETURNING {_COLUMNS}",
            (change_id, person, workspace_id, there["name"], capability, key_id)
            + (_seal(key, change_id, kept), WAIT_MINUTES),
        )
        row = await cur.fetchone()
    return _public(row, kept)


async def _taken(cur, change_id: str, person: str, state: str) -> dict:
    """The change, which waited and now has this state. Only one can do it."""
    await cur.execute(
        "UPDATE nettrades_connected_change SET state = %s, decided_at = now(),"
        " ended_at = CASE WHEN %s = 'refused' THEN now() END"
        " WHERE change_id = %s AND principal_id = %s"
        " AND state = 'waiting' AND until > now()"
        f" RETURNING {_COLUMNS}",
        (state, state, change_id, person),
    )
    row = await cur.fetchone()
    if row is None:
        raise NotWaiting("this change isn't waiting for an answer any more")
    return row


def _detail(row: dict, kept: dict, **more) -> dict:
    """What the record of changes says: which fields, and never their values."""
    record = row["record"] or (kept["seen"]["record"] or {}).get("id")
    return {
        "change": row["change_id"],
        "what": row["capability"],
        "workspace_id": row["workspace_id"],
        "record": None if record is None else str(record),
        "fields": [f["name"] for f in kept["seen"]["fields"]],
    } | more


async def refuse(pool, change_id: str, *, person: str) -> dict:
    async with _mine(pool, person) as cur:
        row = await _taken(cur, change_id, person, "refused")
    return _public(row, await _open(pool, row))


async def approve(pool, change_id: str, *, person: str) -> dict:
    """The person's yes: make the change, and say what became of it. Raises
    NotWaiting, connections.Refused when it isn't allowed any more, and
    agent_stop.Stopped; then it goes on waiting."""
    async with _mine(pool, person) as cur:
        await cur.execute(
            f"SELECT {_COLUMNS} FROM nettrades_connected_change WHERE change_id = %s",
            (change_id,),
        )
        row = await cur.fetchone()
    if row is None:
        raise NotWaiting("there is no such change")
    kept = await _open(pool, row)
    if not await connected_tools.allowed(pool):
        raise connected_tools.NotAllowed
    # An administrator can have changed the connection since it was proposed.
    fitting = await _there(pool, row["capability"], row["workspace_id"])
    there = next((c for c in fitting if c["name"] == row["connection"]), None)
    address = there and (urlsplit(there["endpoint"]).hostname or "")
    if there is None or address != kept["address"]:
        raise connections.Refused("this change isn't allowed any more")

    # The yes, committed before the system is asked.
    async with pool.connection() as conn, conn.transaction():
        cur = conn.cursor(row_factory=dict_row)
        row = await _taken(cur, change_id, person, "doing")
        await connections._record(
            cur, "approved_change", row["connection"], _detail(row, kept), person
        )
    state, said, record = "unknown", "", None
    try:
        done = await _ask(
            pool,
            there,
            row["capability"],
            kept["arguments"],
            kept["seen"],
            workspace_id=row["workspace_id"],
            person=person,
        )
        state, record = "done", str(done["id"])
    except connections._Failed as e:
        state, said = ("unknown" if e.kind == "unknown" else "failed"), str(e)
    except connections.NoAnswer:
        said = _LOOK
    except connections.ConnectionProblem as e:  # it never left
        state, said = "failed", str(e)
    except Exception as e:
        _logger.error("a change in %s: %s", there["name"], type(e).__name__)
        said = _LOOK
    return _public(await _ended(pool, row, kept, state, said, record), kept)


_LOOK = (
    "no answer came back, so it may have been made or not. Look in the system before"
    " you try it again"
)


async def _ended(pool, row, kept, state, said, record) -> dict:
    async with pool.connection() as conn, conn.transaction():
        cur = conn.cursor(row_factory=dict_row)
        await cur.execute(
            "UPDATE nettrades_connected_change SET state = %s, said = %s,"
            " record = %s, ended_at = now()"
            f" WHERE change_id = %s AND state = 'doing' RETURNING {_COLUMNS}",
            (state, said, record, row["change_id"]),
        )
        now = await cur.fetchone()
        if now is None:  # the job below was first
            await cur.execute(
                f"SELECT {_COLUMNS} FROM nettrades_connected_change"
                " WHERE change_id = %s",
                (row["change_id"],),
            )
            return await cur.fetchone()
        await connections._record(
            cur,
            "ended_change",
            row["connection"],
            _detail(now, kept, result=state),
            "system",
        )
    return now


async def page(
    pool, person: str, *, limit: int = 50, before: Optional[str] = None
) -> tuple[list[dict], Optional[str]]:
    """(changes, next): what was proposed to this person, the newest first."""
    if before is not None and not tenancy.is_id(before, "chg"):
        raise connections.Invalid("before must be the next of an earlier page")
    async with _mine(pool, person) as cur:
        await cur.execute(
            f"SELECT {_COLUMNS} FROM nettrades_connected_change"
            " WHERE principal_id = %s AND change_id < %s"
            " ORDER BY change_id DESC LIMIT %s",
            (person, before or _LAST, limit + 1),
        )
        rows = await cur.fetchall()
    more, rows = len(rows) > limit, rows[:limit]
    return (
        [_public(r, await _open(pool, r)) for r in rows],
        rows[-1]["change_id"] if more else None,
    )


# -----------------------------------------------------------------------------
# What is left
# -----------------------------------------------------------------------------
@jobs.job(
    "connections.changes",
    "Says so when it is unknown whether an approved change was made, and removes"
    " old proposals",
    every=600,
)
async def _tidy(work: jobs.Work) -> None:
    pool = work.pool
    async with pool.connection() as conn, conn.transaction():
        cur = conn.cursor(row_factory=dict_row)
        await cur.execute(
            "UPDATE nettrades_connected_change SET state = 'unknown', said = %s,"
            " ended_at = now() WHERE change_id IN (SELECT change_id"
            "  FROM nettrades_connected_change WHERE state = 'doing'"
            "  AND decided_at < now() - make_interval(mins => %s)"
            "  LIMIT 500 FOR UPDATE SKIP LOCKED)"
            f" RETURNING {_COLUMNS}, principal_id",
            (_LOOK, STOPPED_MINUTES),
        )
        for row in await cur.fetchall():
            detail: dict[str, Any] = {
                "change": row["change_id"],
                "what": row["capability"],
                "workspace_id": row["workspace_id"],
                "result": "unknown",
            }
            await connections._record(
                cur, "ended_change", row["connection"], detail, "system"
            )
            await notifications.notify(
                cur,
                kind="connection",
                severity="warning",
                title="Nobody knows whether a change you approved was made",
                body="The server stopped while it was at work on it. Look in the"
                " system before you try it again.",
                principal_id=row["principal_id"],
            )
    days = await settings.value(pool, KEEP)
    await jobs.delete_in_portions(
        pool,
        "DELETE FROM nettrades_connected_change WHERE change_id IN (SELECT change_id"
        " FROM nettrades_connected_change WHERE state <> 'doing'"
        " AND asked_at < now() - make_interval(days => %s) LIMIT %s)",
        (days,),
    )
