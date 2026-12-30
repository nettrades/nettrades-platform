# =============================================================================
# FILE: src/core/workspaces.py
# PURPOSE:
#   The workspaces of the organisation, for the screens that manage them
#   (#272, ADR-044 decision 3): their names, who is in them, and putting one
#   away.
#
#       page = await workspaces.find(pool, "res")          # Research, ...
#       await workspaces.rename(pool, ws, "R&D", changed_by=me)
#       await workspaces.archive(pool, ws, changed_by=me)
#       await workspaces.restore(pool, ws, changed_by=me)
#
#   Members are added and removed with tenancy.add_member() and
#   remove_member(); who is in a workspace is people.find(workspace=...).
#
#   An archived workspace keeps everything that is in it, but nobody gets in:
#   not its members, and no application key. Bringing it back gives all of them
#   the access they had. The default workspace is never archived.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

from typing import Iterable, Optional

import psycopg
from psycopg.rows import dict_row

import tenancy

MAX_FOUND = 50
# Members are counted up to here: counting a million for a list takes too long.
COUNT_MAX = 1000

_NAME = 'lower(name) COLLATE "C"'
_SHOWN = (
    "SELECT w.workspace_id, w.name, w.is_default, w.created_at, w.archived_at,"
    " w.memory_allowed,"
    " (SELECT count(*) FROM (SELECT 1 FROM nettrades_workspace_membership m"
    " JOIN nettrades_principal p USING (principal_id)"
    " WHERE m.workspace_id = w.workspace_id AND p.kind = 'user'"
    f" AND p.disabled_at IS NULL LIMIT {COUNT_MAX + 1}) counted) AS members"
    " FROM nettrades_workspace w"
)


async def find(
    pool,
    text: str = "",
    limit: int = 20,
    *,
    archived: bool = False,
    after: Optional[str] = None,
    only: Optional[Iterable[str]] = None,
) -> list[dict]:
    """Up to limit workspaces with text in their name, by name; archived ones
    apart. after: the ID of the last one of the page before. only: nothing but
    these IDs. members is at most COUNT_MAX + 1."""
    where = [f"w.archived_at IS {'NOT NULL' if archived else 'NULL'}"]
    text = text.strip().lower()[:200]
    if text:
        where.append("position(%(text)s IN lower(w.name)) > 0")
    if only is not None:
        where.append("w.workspace_id = ANY(%(only)s)")
    if after is not None:
        tenancy._check_id(after, "wsp", "after")
        where.append(
            f"({_NAME}, workspace_id) > (SELECT {_NAME}, workspace_id"
            " FROM nettrades_workspace WHERE workspace_id = %(after)s)"
        )
    async with pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            f"{_SHOWN} WHERE {' AND '.join(where)}"
            f" ORDER BY {_NAME}, workspace_id LIMIT %(limit)s",
            {
                "text": text,
                "only": list(only) if only is not None else None,
                "after": after,
                "limit": max(1, min(limit, MAX_FOUND + 1)),
            },
            prepare=False,
        )
        return await cur.fetchall()


async def get(pool, workspace_id: str) -> dict:
    tenancy._check_id(workspace_id, "wsp", "workspace_id")
    async with pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(f"{_SHOWN} WHERE w.workspace_id = %s", (workspace_id,))
        row = await cur.fetchone()
    if row is None:
        raise tenancy.NotFound("no such workspace")
    return row


async def _change(
    pool, workspace_id: str, sql: str, args: tuple, action: str, changed_by: str
) -> None:
    """Runs sql, which returns the detail of the record, or no row when there
    is nothing to change."""
    tenancy._check_id(workspace_id, "wsp", "workspace_id")
    try:
        async with pool.connection() as conn, conn.transaction():
            async with conn.cursor(row_factory=dict_row) as cur:
                await cur.execute(sql, args)
                row = await cur.fetchone()
                if row is not None:
                    await tenancy.record_change(
                        cur, action, workspace_id, row, changed_by
                    )
    except psycopg.errors.UniqueViolation:
        raise tenancy.Invalid("another workspace has this name") from None


async def rename(pool, workspace_id: str, name: str, *, changed_by: str) -> None:
    name = tenancy._text(name, "the workspace name")
    await _change(
        pool,
        workspace_id,
        "UPDATE nettrades_workspace w SET name = %s FROM nettrades_workspace old"
        " WHERE w.workspace_id = %s AND old.workspace_id = w.workspace_id"
        " AND old.name <> %s RETURNING old.name AS previous, w.name AS now",
        (name, workspace_id, name),
        "rename_workspace",
        changed_by,
    )


async def archive(pool, workspace_id: str, *, changed_by: str) -> None:
    if (await get(pool, workspace_id))["is_default"]:
        raise tenancy.Invalid("the default workspace can't be archived")
    await _change(
        pool,
        workspace_id,
        "UPDATE nettrades_workspace SET archived_at = now()"
        " WHERE workspace_id = %s AND archived_at IS NULL AND NOT is_default"
        " RETURNING name",
        (workspace_id,),
        "archive_workspace",
        changed_by,
    )


async def restore(pool, workspace_id: str, *, changed_by: str) -> None:
    """Invalid when another workspace has taken the name meanwhile: give one of
    them another name first."""
    await _change(
        pool,
        workspace_id,
        "UPDATE nettrades_workspace SET archived_at = NULL"
        " WHERE workspace_id = %s AND archived_at IS NOT NULL RETURNING name",
        (workspace_id,),
        "restore_workspace",
        changed_by,
    )


async def allow_memory(
    pool, workspace_id: str, allowed: bool, *, changed_by: str
) -> None:
    """Whether the people of a workspace may have a memory there (memories.py).
    When it isn't allowed any more, what is there stays, unused."""
    await _change(
        pool,
        workspace_id,
        "UPDATE nettrades_workspace SET memory_allowed = %s"
        " WHERE workspace_id = %s AND memory_allowed <> %s"
        " RETURNING memory_allowed AS now",
        (allowed, workspace_id, allowed),
        "workspace_memory",
        changed_by,
    )
