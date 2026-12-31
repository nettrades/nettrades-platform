# =============================================================================
# FILE: src/core/projects.py
# PURPOSE:
#   Projects inside a workspace (#281): a few people who work on something
#   together, with instructions for the model, documents of their own, and the
#   chats that each of them has about it.
#
#   WHO SEES ONE. Its members, and nobody else: not the rest of the workspace,
#   not an administrator, not a service and not an application key. That holds
#   for its documents too. The database keeps to it by itself (migration 0070):
#   a file with a project_id is shown only when the transaction names one of the
#   project's members. Whoever leaves the workspace leaves its projects in the
#   same moment.
#
#   A CHAT STAYS PRIVATE. It is in a project, so the project's instructions and
#   documents count for it, but only the person who writes it can read it.
#
#   MEMBER OR MANAGER. Every member asks, reads and adds documents. A manager
#   also changes the project, says who is in it, and can delete it. A project
#   always keeps at least one manager. When the last one has left the
#   organisation, an administrator can name another one, or delete the project.
#   Until then they see its name and nothing of what is in it.
#
#   IN AN ANSWER. The chat that a question belongs to says which project it is
#   in. A question without a chat can name one:
#
#       "nettrades": {"project": "prj_..."}
#
#   The model gets the project's instructions in its system message, and the
#   passages of the project's documents that have to do with the question. The
#   documents of the workspace are searched only when the question asks for them
#   as well. Everything is done with the rights of the person who asks, looked
#   at for each question.
#
#   ENCRYPTED. The name, what it is about and the instructions, with a key of
#   the project's own that comes from the files' key.
#
#   DELETED. Its documents go as files do, and nobody finds them from then on.
#   The chats stay with the people they belong to.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import contextlib
import json
import os
from dataclasses import dataclass
from typing import Any, Optional

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

import file_store
import files
import grounding
import tenancy

MAX_NAME, MAX_ABOUT = 80, 300
MAX_INSTRUCTIONS = 20_000
MAX_MINE = 200  # projects of a person in one workspace
MAX_MEMBERS = 500
MAX_LIST = 100
MAX_PEOPLE = 20  # that a search for a new member shows
MANAGER, MEMBER = "manager", "member"
ROLES = (MANAGER, MEMBER)
_NONCE = 12


class Invalid(ValueError):
    """What is asked for is not valid. The message is safe to show."""


class NotFound(LookupError):
    """There is no such project for this person here."""


class NotAllowed(PermissionError):
    """Only a manager of the project may do this."""


class Conflict(RuntimeError):
    """It was changed in the meantime, there is no room, or it would be left
    without a manager."""


# -----------------------------------------------------------------------------
# What a project says
# -----------------------------------------------------------------------------
def _text(value: Any, what: str, most: int, least: int = 0) -> str:
    if not isinstance(value, str):
        raise Invalid(f"{what} must be a text")
    value = value.strip()
    if what == "name":  # it stands in lists, so it is one line
        value = " ".join(value.split())
    if "\0" in value or not least <= len(value) <= most:
        raise Invalid(f"{what} has {least} to {most:,} characters")
    return value


def checked(asked: dict) -> dict:
    """What a person wrote about a project, checked."""
    return {
        "name": _text(asked.get("name"), "name", MAX_NAME, 1),
        "about": _text(asked.get("about") or "", "about", MAX_ABOUT),
        "instructions": _text(
            asked.get("instructions") or "", "instructions", MAX_INSTRUCTIONS
        ),
    }


def _role(value: Any) -> str:
    if value not in ROLES:
        raise Invalid("role must be one of: " + ", ".join(ROLES))
    return value


class _Seal:
    """Encrypts what one project says, and opens it again. The text opens only
    in the project that it was written for."""

    def __init__(self, data_key: bytes, project_id: str):
        self._place = project_id.encode()
        self._cipher = AESGCM(file_store.derived(data_key, f"project {project_id}"))

    def seal(self, said: dict) -> bytes:
        nonce, text = os.urandom(_NONCE), json.dumps(said).encode()
        return nonce + self._cipher.encrypt(nonce, text, self._place)

    def open(self, sealed: bytes) -> dict:
        nonce, text = bytes(sealed[:_NONCE]), bytes(sealed[_NONCE:])
        try:
            return json.loads(self._cipher.decrypt(nonce, text, self._place))
        except InvalidTag:
            raise file_store.Damaged("a stored project is damaged") from None


async def _opened(pool, rows: list[dict]) -> list[dict]:
    """Rows with key_id and sealed, with what they say instead."""
    store = files.current()
    keys = {i: await store.key(pool, i) for i in {r["key_id"] for r in rows}}
    return [
        {k: v for k, v in r.items() if k not in ("key_id", "sealed")}
        | _Seal(keys[r["key_id"]], r["project_id"]).open(r["sealed"])
        for r in rows
    ]


# -----------------------------------------------------------------------------
# The database
# -----------------------------------------------------------------------------
@contextlib.asynccontextmanager
async def _as_member(pool, principal_id: str, workspace_id: str):
    """A transaction in which the database shows what this person may see. For
    everything that only reads."""
    async with pool.connection() as conn, conn.transaction():
        async with tenancy.person_scope(conn, principal_id):
            async with tenancy.workspace_scope(conn, workspace_id):
                async with conn.cursor(row_factory=dict_row) as cur:
                    yield cur


@contextlib.asynccontextmanager
async def _changing(
    pool,
    principal_id: str,
    workspace_id: str,
    project_id: str,
    *,
    manager: bool = True,
    administrator: bool = False,
):
    """(cursor, project) for a change. Nobody else changes the project or its
    members until it is done.

    manager: only a manager may. administrator: the person administers the
    organisation, so they may also when no manager is left."""
    if not tenancy.is_id(project_id, "prj"):
        raise NotFound("no such project")
    async with pool.connection() as conn, conn.transaction():
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                "SELECT * FROM nettrades_project WHERE project_id = %s"
                " AND workspace_id = %s AND deleted_at IS NULL FOR UPDATE",
                (project_id, workspace_id),
            )
            project = await cur.fetchone()
            role = await _role_of(cur, project_id, principal_id)
            alone = (
                project is not None
                and administrator
                and not await _managers(cur, project_id)
            )
            # Whoever isn't in it doesn't learn that it exists.
            if project is None or (role is None and not alone):
                raise NotFound("no such project")
            if manager and role != MANAGER and not alone:
                raise NotAllowed("only a manager of the project can do this")
            yield cur, project


async def _role_of(cur, project_id: str, principal_id: str) -> Optional[str]:
    await cur.execute(
        "SELECT role FROM nettrades_project_member"
        " WHERE project_id = %s AND principal_id = %s",
        (project_id, principal_id),
    )
    row = await cur.fetchone()
    return row["role"] if row else None


# The managers who can still sign in. m is nettrades_project_member.
_MANAGES = (
    " FROM nettrades_project_member m JOIN nettrades_principal p USING (principal_id)"
    f" WHERE m.role = '{MANAGER}' AND p.disabled_at IS NULL AND m.project_id = "
)


async def _managers(cur, project_id: str, but: str = "") -> int:
    await cur.execute(
        f"SELECT count(*) AS n{_MANAGES}%s AND m.principal_id <> %s",
        (project_id, but),
    )
    return (await cur.fetchone())["n"]


async def _record(cur, action: str, project: dict, detail: dict, by: str) -> None:
    detail = {"workspace_id": project["workspace_id"]} | detail
    await cur.execute(
        "INSERT INTO nettrades_project_change (action, target, detail, changed_by)"
        " VALUES (%s, %s, %s, %s)",
        (action, project["project_id"], Jsonb(detail), by),
    )


async def _room_for(cur, workspace_id: str, principal_id: str) -> None:
    """Refuse when a person is in as many projects as one can be. One after the
    other, so that the limit holds."""
    await cur.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
        (f"projects {principal_id} {workspace_id}",),
    )
    await cur.execute(
        "SELECT count(*) AS n FROM nettrades_project_member"
        " WHERE workspace_id = %s AND principal_id = %s",
        (workspace_id, principal_id),
    )
    if (await cur.fetchone())["n"] >= MAX_MINE:
        raise Conflict(f"one person can be in {MAX_MINE} projects of a workspace")


async def _add(cur, project: dict, principal_id: str, role: str, by: str) -> None:
    await cur.execute(
        "INSERT INTO nettrades_project_member (project_id, workspace_id,"
        " principal_id, role, added_by) VALUES (%s, %s, %s, %s, %s)",
        (project["project_id"], project["workspace_id"], principal_id, role, by),
    )


# -----------------------------------------------------------------------------
# Looking at projects
# -----------------------------------------------------------------------------
_COLUMNS = "p.project_id, p.key_id, p.sealed, p.version, p.created_at, p.changed_at"


async def page(
    pool,
    principal_id: str,
    workspace_id: str,
    *,
    limit: int = 50,
    before: Optional[str] = None,
) -> tuple[list[dict], Optional[str]]:
    """(projects, next): those that the person is in, the newest first, each
    with their role. next goes into before for the next page."""
    if before is not None and not tenancy.is_id(before, "prj"):
        raise Invalid("before must be the next of an earlier page")
    async with _as_member(pool, principal_id, workspace_id) as cur:
        await cur.execute(
            f"SELECT {_COLUMNS}, m.role FROM nettrades_project_member m"
            " JOIN nettrades_project p USING (project_id)"
            " WHERE m.workspace_id = %s AND m.principal_id = %s"
            + (" AND m.project_id < %s" if before else "")
            + " ORDER BY m.project_id DESC LIMIT %s",
            [workspace_id, principal_id, *([before] if before else []), limit + 1],
            prepare=False,
        )
        rows = await cur.fetchall()
    found = await _opened(pool, rows[:limit])
    for project in found:
        project.pop("instructions")  # long, and no list shows them
    return found, found[-1]["project_id"] if len(rows) > limit else None


async def get(pool, principal_id: str, workspace_id: str, project_id: str) -> dict:
    """One project with everything that it says, for one of its members."""
    async with _as_member(pool, principal_id, workspace_id) as cur:
        await cur.execute(
            f"SELECT {_COLUMNS}, m.role FROM nettrades_project p"
            " JOIN nettrades_project_member m USING (project_id)"
            " WHERE p.project_id = %s AND m.principal_id = %s"
            " AND p.deleted_at IS NULL",
            (project_id, principal_id),
        )
        row = await cur.fetchone()
    if row is None:
        raise NotFound("no such project")
    return (await _opened(pool, [row]))[0]


async def must_be_in(
    pool, principal_id: str, workspace_id: str, project_id: str
) -> str:
    """The role of this person in the project; NotFound when they aren't in it."""
    async with _as_member(pool, principal_id, workspace_id) as cur:
        role = await _role_of(cur, project_id, principal_id)
    if role is None:
        raise NotFound("no such project")
    return role


async def members(
    pool, principal_id: str, workspace_id: str, project_id: str
) -> list[dict]:
    """Who is in it, for its members: the managers first, then by name. closed:
    their account is closed, so they can't sign in."""
    await must_be_in(pool, principal_id, workspace_id, project_id)
    async with pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            "SELECT m.principal_id, p.display_name AS name, m.role, m.added_at,"
            " p.disabled_at IS NOT NULL AS closed FROM nettrades_project_member m"
            " JOIN nettrades_principal p USING (principal_id)"
            " WHERE m.project_id = %s"
            " ORDER BY m.role = 'manager' DESC, lower(p.display_name), 1",
            (project_id,),
        )
        return await cur.fetchall()


async def people(
    pool, principal_id: str, workspace_id: str, project_id: str, text: str
) -> list[dict]:
    """People of the workspace with this text in their name who aren't in the
    project yet, for the manager who wants to add one."""
    role = await must_be_in(pool, principal_id, workspace_id, project_id)
    if role != MANAGER:
        raise NotAllowed("only a manager of the project can add people")
    async with pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            "SELECT p.principal_id, p.display_name AS name"
            " FROM nettrades_workspace_membership w"
            " JOIN nettrades_principal p USING (principal_id)"
            " WHERE w.workspace_id = %s AND p.kind = 'user'"
            " AND p.disabled_at IS NULL"
            " AND position(lower(%s) IN lower(p.display_name)) > 0"
            " AND NOT EXISTS (SELECT 1 FROM nettrades_project_member m"
            " WHERE m.project_id = %s AND m.principal_id = p.principal_id)"
            " ORDER BY lower(p.display_name), 1 LIMIT %s",
            (workspace_id, text.strip(), project_id, MAX_PEOPLE),
        )
        return await cur.fetchall()


async def without_manager(pool, workspace_id: str) -> list[dict]:
    """The projects that nobody manages any more, for an administrator: the name
    and how many are in it, nothing else."""
    async with pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            "SELECT j.project_id, j.key_id, j.sealed, j.created_at,"
            " (SELECT count(*) FROM nettrades_project_member m"
            " WHERE m.project_id = j.project_id) AS members"
            " FROM nettrades_project j WHERE j.workspace_id = %s"
            " AND j.deleted_at IS NULL"
            f" AND NOT EXISTS (SELECT 1{_MANAGES}j.project_id)"
            " ORDER BY j.project_id DESC LIMIT %s",
            (workspace_id, MAX_LIST),
        )
        rows = await cur.fetchall()
    keep = ("project_id", "name", "created_at", "members")
    return [{k: p[k] for k in keep} for p in await _opened(pool, rows)]


# -----------------------------------------------------------------------------
# Changing projects
# -----------------------------------------------------------------------------
async def create(
    pool, principal_id: str, workspace_id: str, asked: dict, *, by: str
) -> str:
    """A new project. Whoever makes it manages it. Returns its ID."""
    said = checked(asked)
    key_id, key = await files.current().key_in_use(pool)
    project = {"project_id": tenancy.new_id("prj"), "workspace_id": workspace_id}
    async with pool.connection() as conn, conn.transaction():
        async with conn.cursor(row_factory=dict_row) as cur:
            await _room_for(cur, workspace_id, principal_id)
            await cur.execute(
                "INSERT INTO nettrades_project (project_id, workspace_id, key_id,"
                " sealed, created_by) VALUES (%s, %s, %s, %s, %s)",
                (
                    project["project_id"],
                    workspace_id,
                    key_id,
                    _Seal(key, project["project_id"]).seal(said),
                    principal_id,
                ),
            )
            await _add(cur, project, principal_id, MANAGER, by)
            await _record(cur, "create", project, {}, by)
    return project["project_id"]


async def change(
    pool,
    principal_id: str,
    workspace_id: str,
    project_id: str,
    asked: dict,
    version: int,
    *,
    by: str,
) -> int:
    """What it says, all of it. version: the one that the person had before
    them. Returns the new number."""
    said = checked(asked)
    key_id, key = await files.current().key_in_use(pool)
    sealed = _Seal(key, project_id).seal(said)
    async with _changing(pool, principal_id, workspace_id, project_id) as at:
        cur, project = at
        if project["version"] != version:
            raise Conflict("somebody changed this project in the meantime")
        await cur.execute(
            "UPDATE nettrades_project SET key_id = %s, sealed = %s,"
            " version = version + 1, changed_at = now() WHERE project_id = %s",
            (key_id, sealed, project_id),
        )
        await _record(cur, "change", project, {"version": version + 1}, by)
    return version + 1


async def put_member(
    pool,
    principal_id: str,
    workspace_id: str,
    project_id: str,
    who: str,
    role: str,
    *,
    administrator: bool,
    by: str,
) -> None:
    """Add somebody of the workspace, or give them another role. An
    administrator can do it only for a project that nobody manages."""
    role = _role(role)
    async with _changing(
        pool, principal_id, workspace_id, project_id, administrator=administrator
    ) as (cur, project):
        had = await _role_of(cur, project_id, who)
        if had == role:
            return
        if had is not None:
            if had == MANAGER and not await _managers(cur, project_id, but=who):
                raise Conflict("a project needs a manager: name another one first")
            await cur.execute(
                "UPDATE nettrades_project_member SET role = %s"
                " WHERE project_id = %s AND principal_id = %s",
                (role, project_id, who),
            )
        else:
            await cur.execute(
                "SELECT 1 FROM nettrades_workspace_membership w"
                " JOIN nettrades_principal p USING (principal_id)"
                " WHERE w.workspace_id = %s AND w.principal_id = %s"
                " AND p.kind = 'user' AND p.disabled_at IS NULL FOR SHARE OF w",
                (workspace_id, who),
            )
            if await cur.fetchone() is None:
                raise Invalid("only people of this workspace can be in its projects")
            await cur.execute(
                "SELECT count(*) AS n FROM nettrades_project_member"
                " WHERE project_id = %s",
                (project_id,),
            )
            if (await cur.fetchone())["n"] >= MAX_MEMBERS:
                raise Conflict(f"a project has at most {MAX_MEMBERS} members")
            await _room_for(cur, workspace_id, who)
            await _add(cur, project, who, role, by)
        detail = {"principal_id": who, "role": role, "previous": had}
        await _record(cur, "put_member", project, detail, by)


async def remove_member(
    pool,
    principal_id: str,
    workspace_id: str,
    project_id: str,
    who: str,
    *,
    by: str,
) -> None:
    """Take somebody out, or leave. What they added stays in the project."""
    async with _changing(
        pool, principal_id, workspace_id, project_id, manager=who != principal_id
    ) as (cur, project):
        had = await _role_of(cur, project_id, who)
        if had is None:
            raise NotFound("this person isn't in the project")
        if had == MANAGER and not await _managers(cur, project_id, but=who):
            raise Conflict(
                "a project needs a manager: name another one first, or delete it"
            )
        await cur.execute(
            "DELETE FROM nettrades_project_member"
            " WHERE project_id = %s AND principal_id = %s",
            (project_id, who),
        )
        detail = {"principal_id": who, "previous": had}
        await _record(cur, "remove_member", project, detail, by)


async def delete(
    pool,
    principal_id: str,
    workspace_id: str,
    project_id: str,
    *,
    administrator: bool,
    by: str,
) -> None:
    """It is gone for everybody, with its documents. Chats that were in it stay
    with the people they belong to."""
    async with _changing(
        pool, principal_id, workspace_id, project_id, administrator=administrator
    ) as (cur, project):
        await _delete(cur, project, by)


async def _delete(cur, project: dict, by: str) -> None:
    project_id = project["project_id"]
    gone = await files.delete_those_of(cur, project_id, by=by)
    await cur.execute(
        "DELETE FROM nettrades_project_member WHERE project_id = %s", (project_id,)
    )
    # The row stays, without what it said: its files need it until the clean-up
    # has removed them, and so does the record.
    await cur.execute(
        "UPDATE nettrades_project SET deleted_at = now(), sealed = NULL"
        " WHERE project_id = %s",
        (project_id,),
    )
    await _record(cur, "delete", project, {"files": gone}, by)


async def delete_alone(conn, principal_id: str, *, by: str) -> int:
    """The projects that nobody but this person is in, when the person's data are
    deleted (identity/erasure.py), in its transaction. Returns how many."""
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            "SELECT p.* FROM nettrades_project_member m"
            " JOIN nettrades_project p USING (project_id)"
            " WHERE m.principal_id = %s AND NOT EXISTS (SELECT 1"
            " FROM nettrades_project_member o WHERE o.project_id = m.project_id"
            " AND o.principal_id <> m.principal_id) FOR UPDATE OF p",
            (principal_id,),
        )
        alone = await cur.fetchall()
        for project in alone:
            await _delete(cur, project, by)
    return len(alone)


# -----------------------------------------------------------------------------
# In an answer
# -----------------------------------------------------------------------------
@dataclass(frozen=True)
class Asked:
    """The project that a question is asked in, as it is now."""

    project_id: str
    name: str
    instructions: str
    files: tuple[str, ...]  # its documents that can be searched

    def public(self) -> dict:
        return {"id": self.project_id, "name": self.name}

    def put_into(self, body: dict) -> None:
        """Its instructions, into a checked body, before all others."""
        if self.instructions:
            body["messages"] = grounding.with_instructions(
                body["messages"], self.instructions
            )


def taken_from(body: dict) -> Optional[str]:
    """Which project a request names. It leaves the body."""
    more = body.get(grounding.FIELD)
    if not isinstance(more, dict) or "project" not in more:
        return None
    named = more.pop("project")
    if not more:
        del body[grounding.FIELD]
    if named is None:
        return None
    if not tenancy.is_id(named, "prj"):
        raise Invalid(f"'{grounding.FIELD}.project' must be the ID of a project")
    return named


async def of(pool, principal_id: str, workspace_id: str, project_id: str) -> Asked:
    """The project that this person asks in."""
    try:
        now = await get(pool, principal_id, workspace_id, project_id)
    except NotFound:
        raise NotFound(
            "this chat is in a project that you can't open. Take the chat out of"
            " the project to go on with it, or ask a manager of the project"
        ) from None
    async with _as_member(pool, principal_id, workspace_id) as cur:
        await cur.execute(
            "SELECT file_id FROM nettrades_document"
            " WHERE project_id = %s AND state = 'ready' ORDER BY file_id",
            (project_id,),
        )
        found = tuple(r["file_id"] for r in await cur.fetchall())
    return Asked(project_id, now["name"], now["instructions"], found)
