# -*- coding: utf-8 -*-
# =============================================================================
# FILE: src/core/own_access.py
# PURPOSE:
#   A person's own credential for a business system that is asked as each person
#   (#844, ADR-021). The system then answers with what this person may see
#   there, and the platform needs to know nothing about the rights in it.
#
#       await own_access.connect(pool, "erp", {"api_key": ...}, person="prn_...",
#                                workspaces=[...])
#
#   WHERE THINGS ARE. The credential is in OpenBao under a random name, where
#   the Coordinator can write and only the gateway can read. The table
#   nettrades_connection_access (migration 0065) says whose it is and for
#   which connection. connections.ask() looks there with the principal ID of
#   the person who asks, so nobody can name the credential of somebody else.
#
#   The credential is tried before it is kept, and goes only to the address
#   that it was given for: when an administrator changes that, people connect
#   again. When the new one doesn't work, the one from before stays in use.
#
#   What is no longer needed is forgotten in the vault first and in the table
#   after that, so a stop in between loses no name. A closed account can't ask
#   from that moment on; its credentials are forgotten within the hour.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
from __future__ import annotations

import logging
import secrets
from typing import Any, Iterable

from psycopg.errors import UniqueViolation
from psycopg.rows import dict_row

import connections
import jobs
import notifications

_logger = logging.getLogger(__name__)

AT_ONCE = 500  # credentials forgotten in one run

# The connections that somebody in these workspaces can connect themselves to.
_MINE = (
    " FROM nettrades_connection c LEFT JOIN nettrades_connection_access a"
    " ON a.connection = c.name AND a.principal_id = %(person)s"
    " WHERE c.asks_as = 'each' AND c.enabled"
    " AND (c.workspaces IS NULL OR c.workspaces && %(workspaces)s::text[])"
)


async def mine(pool, person: str, workspaces: Iterable[str]) -> list[dict]:
    """The systems that are asked as each person, and whether this one has
    connected themselves."""
    async with pool.connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        await cur.execute(
            "SELECT c.name, c.title, c.kind, c.endpoint, a.connected_at, a.key_ends_on,"
            " coalesce(a.endpoint <> c.endpoint, false) AS moved"
            f"{_MINE} ORDER BY c.title, c.name",
            {"person": person, "workspaces": list(workspaces)},
        )
        return await cur.fetchall()


async def connect(
    pool, name: str, spec: Any, *, person: str, workspaces: Iterable[str]
) -> None:
    """Keep this credential for this person, after trying it."""
    store, gateway = connections._ready()
    key = connections.credential(spec.get("api_key"))
    user = connections._text(spec.get("user") or "", "user", 200, empty=True)
    ends = connections._day(spec.get("key_ends_on"))
    async with pool.connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        await cur.execute(
            f"SELECT c.name, c.endpoint, c.place{_MINE} AND c.name = %(name)s",
            {"person": person, "workspaces": list(workspaces), "name": name},
        )
        there = await cur.fetchone()
    if there is None:
        raise connections.NotFound("there is no such system for you")
    await connections._allowed_place(pool, there["place"])
    # A name of its own for each credential: it is tried under the name that it
    # keeps, and nothing that is in use changes until the table says so.
    vault_name = connections.OWN + secrets.token_hex(16)
    access = {"endpoint": there["endpoint"], "api_key": key, "user": user}
    await store.put(vault_name, "access", access, new=True)
    try:
        async with connections.to_system(pool, there, "connection.test", person):
            await gateway.test(name, vault_name)
        async with pool.connection() as conn, conn.transaction():
            cur = conn.cursor()
            # The one from before is left to be forgotten.
            await cur.execute(
                "UPDATE nettrades_connection_access SET principal_id = NULL"
                " WHERE principal_id = %s AND connection = %s",
                (person, name),
            )
            await cur.execute(
                "INSERT INTO nettrades_connection_access (vault_name, connection,"
                " principal_id, endpoint, key_ends_on) VALUES (%s, %s, %s, %s, %s)",
                (vault_name, name, person, there["endpoint"], ends),
            )
            await connections._record(cur, "person_connect", name, {}, person)
    except Exception as e:
        await connections._forget(store, vault_name)
        if isinstance(e, connections._Failed):
            raise connections.Refused(str(e)) from None
        if isinstance(e, UniqueViolation):  # from two windows at once
            raise connections.Exists("you have just connected yourself") from None
        raise
    await forget_left(pool)


async def disconnect(pool, name: str, *, person: str) -> None:
    async with pool.connection() as conn, conn.transaction():
        cur = conn.cursor()
        await cur.execute(
            "UPDATE nettrades_connection_access SET principal_id = NULL"
            " WHERE principal_id = %s AND connection = %s",
            (person, name),
        )
        if not cur.rowcount:
            raise connections.NotFound("you aren't connected to this system")
        await connections._record(cur, "person_disconnect", name, {}, person)
    await forget_left(pool)


async def forget_left(pool) -> int:
    """Remove from the vault what belongs to nobody any more. Gives how many
    are still there because the vault doesn't answer."""
    store, _ = connections._ready()
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT vault_name FROM nettrades_connection_access"
            " WHERE connection IS NULL OR principal_id IS NULL LIMIT %s",
            (AT_ONCE,),
        )
        left = [name for (name,) in await cur.fetchall()]
    for done, vault_name in enumerate(left):
        try:
            await store.forget(vault_name)
        except connections.Unavailable:
            _logger.warning("the vault doesn't answer: %d to forget", len(left) - done)
            return len(left) - done
        async with pool.connection() as conn:
            await conn.execute(
                "DELETE FROM nettrades_connection_access WHERE vault_name = %s",
                (vault_name,),
            )
    return 0


@jobs.job(
    "connections.own_access",
    "Forgets people's credentials for business systems that belong to nobody any"
    " more, and those of closed accounts",
    every=3600,
)
async def _forget(work: jobs.Work) -> None:
    async with work.pool.connection() as conn:
        await conn.execute(
            "UPDATE nettrades_connection_access a SET principal_id = NULL"
            " FROM nettrades_principal p WHERE p.principal_id = a.principal_id"
            " AND p.disabled_at IS NOT NULL"
        )
    if connections._gateway is None:
        return
    if await forget_left(work.pool):
        raise jobs.JobFailed("the credential store does not answer")


async def tell_of_ending_keys(cur) -> None:
    """Once a day, from the check of the connections (connections.py)."""
    await cur.execute(
        "SELECT a.principal_id, c.title, a.key_ends_on - current_date AS days"
        " FROM nettrades_connection_access a"
        " JOIN nettrades_connection c ON c.name = a.connection AND c.enabled"
        " AND c.asks_as = 'each'"
        " JOIN nettrades_principal p ON p.principal_id = a.principal_id"
        " AND p.disabled_at IS NULL"
        " WHERE a.key_ends_on = ANY(SELECT current_date + d FROM unnest(%s::int[]) d)",
        (list(connections.WARN_DAYS),),
    )
    for a in await cur.fetchall():
        await notifications.notify(
            cur,
            kind="connection",
            severity="warning",
            title=f"Your access to {a['title']} ends in {a['days']} days",
            body="Make a new key in that system and give it here, or the AI can't"
            " look things up there for you.",
            link="/keys",
            principal_id=a["principal_id"],
        )
