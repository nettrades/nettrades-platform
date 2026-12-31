# =============================================================================
# FILE: src/core/groups.py
# PURPOSE:
#   Groups for departments (#842, ADR-034): an administrator puts somebody into
#   "Accounts" once, and they get what Accounts opens. When they change the
#   department, one change takes the old and gives the new.
#
#       g = await groups.create(pool, "Accounts", changed_by=me)
#       await groups.opens(pool, g["group_id"], workspace, changed_by=me)
#       await groups.join(pool, g["group_id"], person, changed_by=me)
#       await groups.move(pool, person, {g["group_id"]}, changed_by=me)
#       await groups.access_of(pool, person)    # what, and why
#
#   - Rights add up. A group opens something, and none takes away what another
#     one, or the administrator directly, gives.
#   - A group makes people members of a workspace and never its administrators,
#     and it gives no role of the organisation.
#   - Whoever loses a workspace loses their application keys for it in the same
#     transaction, so that coming back later brings no old key back to life.
#
#   Who may use a workspace is the view nettrades_workspace_access.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

from typing import Iterable, Optional

import psycopg
from psycopg.rows import dict_row

import application_keys
import tenancy

MAX_FOUND = 50
# People are counted up to here, as in workspaces.py.
COUNT_MAX = 1000
# A person is in this many groups at most, and a group opens as many
# workspaces, so that a request never adds up very much.
MOST = 100
# How many people's keys one statement looks at.
PORTION = 1000

_NAME = 'lower(g.name) COLLATE "C"'
_SHOWN = (
    "SELECT g.group_id, g.name, g.created_at,"
    " (SELECT count(*) FROM (SELECT 1 FROM nettrades_group_member m"
    " JOIN nettrades_principal p USING (principal_id)"
    " WHERE m.group_id = g.group_id AND p.disabled_at IS NULL"
    f" LIMIT {COUNT_MAX + 1}) counted) AS people,"
    " COALESCE((SELECT json_agg(json_build_object('workspace_id', w.workspace_id,"
    " 'name', w.name, 'archived', w.archived_at IS NOT NULL) ORDER BY lower(w.name))"
    " FROM nettrades_group_workspace o JOIN nettrades_workspace w USING (workspace_id)"
    " WHERE o.group_id = g.group_id), '[]'::json) AS workspaces"
    " FROM nettrades_group g"
)


def _group(group_id: str) -> str:
    return tenancy._check_id(group_id, "grp", "group_id")


# -----------------------------------------------------------------------------
# The groups
# -----------------------------------------------------------------------------
async def find(
    pool, text: str = "", limit: int = 20, *, after: Optional[str] = None
) -> list[dict]:
    """Up to limit groups with text in their name, by name. after: the ID of
    the last one of the page before. people is at most COUNT_MAX + 1."""
    where = ["true"]
    text = text.strip().lower()[:200]
    if text:
        where.append("position(%(text)s IN lower(g.name)) > 0")
    if after is not None:
        _group(after)
        where.append(
            f"({_NAME}, g.group_id) > (SELECT {_NAME}, g.group_id"
            " FROM nettrades_group g WHERE g.group_id = %(after)s)"
        )
    async with pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            f"{_SHOWN} WHERE {' AND '.join(where)}"
            f" ORDER BY {_NAME}, g.group_id LIMIT %(limit)s",
            {
                "text": text,
                "after": after,
                "limit": max(1, min(limit, MAX_FOUND + 1)),
            },
            prepare=False,
        )
        return await cur.fetchall()


async def get(pool, group_id: str) -> dict:
    async with pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(f"{_SHOWN} WHERE g.group_id = %s", (_group(group_id),))
        row = await cur.fetchone()
    if row is None:
        raise tenancy.NotFound("no such group")
    return row


async def create(pool, name: str, *, changed_by: str) -> dict:
    """A group that opens nothing, with nobody in it."""
    name = tenancy._text(name, "the group name")
    group_id = tenancy.new_id("grp")
    tenant = await tenancy.get_tenant(pool)
    try:
        async with pool.connection() as conn, conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute(
                    "INSERT INTO nettrades_group (group_id, tenant_id, name,"
                    " created_by) VALUES (%s, %s, %s, %s)",
                    (group_id, tenant["tenant_id"], name, changed_by),
                )
                await tenancy.record_change(
                    cur, "create_group", group_id, {"name": name}, changed_by
                )
    except psycopg.errors.UniqueViolation:
        raise tenancy.Exists("another group has this name") from None
    return await get(pool, group_id)


async def rename(pool, group_id: str, name: str, *, changed_by: str) -> None:
    name = tenancy._text(name, "the group name")
    try:
        async with pool.connection() as conn, conn.transaction():
            async with conn.cursor() as cur:
                previous = await _hold(cur, group_id)
                if previous == name:
                    return
                await cur.execute(
                    "UPDATE nettrades_group SET name = %s WHERE group_id = %s",
                    (name, group_id),
                )
                detail = {"previous": previous, "now": name}
                await tenancy.record_change(
                    cur, "rename_group", group_id, detail, changed_by
                )
    except psycopg.errors.UniqueViolation:
        raise tenancy.Exists("another group has this name") from None


async def delete(pool, group_id: str, *, changed_by: str) -> None:
    """The group goes, and what it opened closes for its people."""
    async with pool.connection() as conn, conn.transaction():
        async with conn.cursor() as cur:
            name = await _hold(cur, group_id)
            people, workspaces = await _people(cur, group_id), await _open(
                cur, group_id
            )
            await cur.execute(
                "DELETE FROM nettrades_group WHERE group_id = %s", (group_id,)
            )
            detail = {"name": name, "people": len(people), "workspaces": workspaces}
            await tenancy.record_change(
                cur, "delete_group", group_id, detail, changed_by
            )
            await _end_keys(cur, people, workspaces, changed_by)


async def _hold(cur, group_id: str) -> str:
    """The name of the group, which nobody else changes until this ends."""
    await cur.execute(
        "SELECT name FROM nettrades_group WHERE group_id = %s FOR UPDATE",
        (_group(group_id),),
    )
    row = await cur.fetchone()
    if row is None:
        raise tenancy.NotFound("no such group")
    return row[0]


async def _people(cur, group_id: str) -> list[str]:
    await cur.execute(
        "SELECT principal_id FROM nettrades_group_member WHERE group_id = %s",
        (group_id,),
    )
    return [p for (p,) in await cur.fetchall()]


async def _open(cur, group_id: str) -> list[str]:
    await cur.execute(
        "SELECT workspace_id FROM nettrades_group_workspace WHERE group_id = %s"
        " ORDER BY workspace_id",
        (group_id,),
    )
    return [w for (w,) in await cur.fetchall()]


async def _end_keys(
    cur, people: list[str], workspaces: list[str], changed_by: str
) -> None:
    """Revokes the keys that these people have for workspaces they can't use
    any more, one portion of people after the other."""
    for i in range(0, len(people) if workspaces else 0, PORTION):
        await cur.execute(
            "SELECT DISTINCT k.principal_id, k.workspace_id"
            " FROM nettrades_application_key k WHERE k.revoked_at IS NULL"
            " AND k.principal_id = ANY(%s) AND k.workspace_id = ANY(%s)"
            " AND NOT EXISTS (SELECT 1 FROM nettrades_workspace_access a"
            " WHERE a.principal_id = k.principal_id"
            " AND a.workspace_id = k.workspace_id)",
            (people[i : i + PORTION], workspaces),
        )
        for principal_id, workspace_id in await cur.fetchall():
            await application_keys.revoke_for_principal(
                cur,
                principal_id,
                reason="owner left the workspace",
                changed_by=changed_by,
                workspace_id=workspace_id,
            )


# -----------------------------------------------------------------------------
# Who is in them
# -----------------------------------------------------------------------------
async def _groups_of(cur, principal_id: str) -> set[str]:
    """The groups of a person, whose others wait until this ends."""
    tenancy._check_id(principal_id, "prn", "principal_id")
    await cur.execute(
        "SELECT kind FROM nettrades_principal WHERE principal_id = %s FOR UPDATE",
        (principal_id,),
    )
    row = await cur.fetchone()
    if row is None or row[0] != "user":
        raise tenancy.NotFound("no such person")
    await cur.execute(
        "SELECT group_id FROM nettrades_group_member WHERE principal_id = %s",
        (principal_id,),
    )
    return {g for (g,) in await cur.fetchall()}


async def move(pool, principal_id: str, to: Iterable[str], *, changed_by: str) -> None:
    """The person is in these groups and no others, in one step."""
    want = {_group(g) for g in to}
    async with pool.connection() as conn, conn.transaction():
        async with conn.cursor() as cur:
            have = await _groups_of(cur, principal_id)
            await _set(cur, principal_id, have, want, changed_by)


async def join(pool, group_id: str, principal_id: str, *, changed_by: str) -> None:
    async with pool.connection() as conn, conn.transaction():
        async with conn.cursor() as cur:
            have = await _groups_of(cur, principal_id)
            await _set(cur, principal_id, have, have | {_group(group_id)}, changed_by)


async def leave(pool, group_id: str, principal_id: str, *, changed_by: str) -> None:
    async with pool.connection() as conn, conn.transaction():
        async with conn.cursor() as cur:
            have = await _groups_of(cur, principal_id)
            await _set(cur, principal_id, have, have - {_group(group_id)}, changed_by)


async def _set(cur, who: str, have: set, want: set, changed_by: str) -> None:
    if len(want) > MOST:
        raise tenancy.Invalid(f"a person can be in {MOST} groups at most")
    # In the order of their IDs, so that two changes never wait for each other.
    for g in sorted(have | want):
        if (g in have) == (g in want):
            continue
        await _hold(cur, g)
        if g in want:
            await cur.execute(
                "INSERT INTO nettrades_group_member (principal_id, group_id, added_by)"
                " VALUES (%s, %s, %s)",
                (who, g, changed_by),
            )
        else:
            await cur.execute(
                "DELETE FROM nettrades_group_member"
                " WHERE principal_id = %s AND group_id = %s",
                (who, g),
            )
        action = "join_group" if g in want else "leave_group"
        await tenancy.record_change(cur, action, who, {"group_id": g}, changed_by)
    # After all of it: another group may open the same.
    for g in sorted(have - want):
        await _end_keys(cur, [who], await _open(cur, g), changed_by)


# -----------------------------------------------------------------------------
# What they open
# -----------------------------------------------------------------------------
async def opens(pool, group_id: str, workspace_id: str, *, changed_by: str) -> None:
    """The people of the group are members of the workspace too."""
    tenancy._check_id(workspace_id, "wsp", "workspace_id")
    async with pool.connection() as conn, conn.transaction():
        async with conn.cursor() as cur:
            await _hold(cur, group_id)
            have = await _open(cur, group_id)
            if workspace_id in have:
                return
            if len(have) >= MOST:
                raise tenancy.Invalid(f"a group opens {MOST} workspaces at most")
            await cur.execute(
                "SELECT archived_at FROM nettrades_workspace"
                " WHERE workspace_id = %s FOR SHARE",
                (workspace_id,),
            )
            row = await cur.fetchone()
            if row is None:
                raise tenancy.NotFound("no such workspace")
            if row[0] is not None:
                raise tenancy.Invalid("this workspace is archived")
            await cur.execute(
                "INSERT INTO nettrades_group_workspace (group_id, workspace_id,"
                " opened_by) VALUES (%s, %s, %s)",
                (group_id, workspace_id, changed_by),
            )
            detail = {"workspace_id": workspace_id}
            await tenancy.record_change(
                cur, "group_opens", group_id, detail, changed_by
            )


async def closes(pool, group_id: str, workspace_id: str, *, changed_by: str) -> None:
    """The group doesn't open the workspace any more. Whoever is in it in
    another way stays."""
    tenancy._check_id(workspace_id, "wsp", "workspace_id")
    async with pool.connection() as conn, conn.transaction():
        async with conn.cursor() as cur:
            await _hold(cur, group_id)
            await cur.execute(
                "DELETE FROM nettrades_group_workspace"
                " WHERE group_id = %s AND workspace_id = %s",
                (group_id, workspace_id),
            )
            if not cur.rowcount:
                return
            detail = {"workspace_id": workspace_id}
            await tenancy.record_change(
                cur, "group_closes", group_id, detail, changed_by
            )
            people = await _people(cur, group_id)
            await _end_keys(cur, people, [workspace_id], changed_by)


async def access_of(pool, principal_id: str) -> dict:
    """What a person can open, and where each right comes from: "directly", and
    the names of the groups."""
    tenancy._check_id(principal_id, "prn", "principal_id")
    async with pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            "SELECT group_id, name FROM nettrades_group_member"
            " JOIN nettrades_group g USING (group_id) WHERE principal_id = %s"
            f" ORDER BY {_NAME}",
            (principal_id,),
        )
        mine = await cur.fetchall()
        await cur.execute(
            "SELECT a.workspace_id, w.name, a.role,"
            " EXISTS (SELECT 1 FROM nettrades_workspace_membership d"
            " WHERE d.principal_id = a.principal_id"
            " AND d.workspace_id = a.workspace_id) AS directly,"
            " ARRAY(SELECT g.name FROM nettrades_group_member m"
            " JOIN nettrades_group_workspace o USING (group_id)"
            " JOIN nettrades_group g USING (group_id)"
            " WHERE m.principal_id = a.principal_id"
            f" AND o.workspace_id = a.workspace_id ORDER BY {_NAME}) AS groups"
            " FROM nettrades_workspace_access a"
            " JOIN nettrades_workspace w USING (workspace_id)"
            " WHERE a.principal_id = %s AND w.archived_at IS NULL"
            ' ORDER BY lower(w.name) COLLATE "C"',
            (principal_id,),
        )
        return {"groups": mine, "workspaces": await cur.fetchall()}
