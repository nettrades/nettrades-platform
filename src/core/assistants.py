# =============================================================================
# FILE: src/core/assistants.py
# PURPOSE:
#   Assistants that people build without code (#288, ADR-042): instructions,
#   questions to begin with, a model, and documents to answer from.
#
#   WHO SEES ONE. An assistant is in one workspace. Its owner can keep it, or
#   share it with the workspace; then its people can use it and read what is in
#   it. Only the owner changes it. An administrator can also delete a shared
#   one. The database keeps to this by itself (migration 0061).
#
#   FOR EVERYBODY. An administrator can offer a shared one to the whole
#   organisation (offer): one version of it, the one that they looked at. It is
#   what people in other workspaces see and use. When its owner changes it, its
#   own workspace has the new version at once and the others keep the offered
#   one, until an administrator offers the new one. One that answers from chosen
#   documents can't be offered: people elsewhere can't read them.
#
#   VERSIONS. A version is never changed. Each change makes a new one, and going
#   back to an old one makes a new one with the same content, so the numbers
#   only go up and an answer always says which version gave it. Somebody who
#   changes an assistant says which version they had before them; if there is a
#   newer one, nothing is lost: they are told.
#
#   IN AN ANSWER. A question to POST /v1/chat/completions can bring
#
#       "nettrades": {"assistant": "ast_..."}
#
#   The model gets the instructions in its system message, before what the
#   person has written there. The assistant's model is asked, if it names one,
#   and its documents are searched, if it has any and the question doesn't
#   name others. Everything is done with the rights of the person who asks: what
#   they can't read, their assistant can't either. It has no tools.
#
#   CHECKS (assistant_checks.py). An assistant can have questions that every new
#   version answers first. Such a version waits, and the one before it goes on
#   answering, until all its checks have passed (checked_once). An answer to a
#   check is made with the rights of the owner, so only the owner sees it.
#
#   A WORKFLOW (#977) is an assistant with steps: workflow_format.py says what
#   they are, and workflow_runs.py does them. Everything above holds for it too,
#   except that it isn't asked in a chat, and that a new version waits until its
#   owner publishes it. A list has the one kind or the other.
#
#   ENCRYPTED, each version with a key of its own that comes from the files' key.
#   What a list shows (the card) is apart from the instructions, so a list opens
#   no long texts.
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

import assistant_checks
import file_store
import files
import grounding
import tenancy
import workflow_format

MAX_NAME, MAX_ABOUT = 80, 300
MAX_INSTRUCTIONS = 20_000
MAX_STARTERS, MAX_STARTER = 6, 200
MAX_MODEL = 200
MAX_FILES = 100
MAX_OWN = 200  # of a person in one workspace
MAX_VERSIONS = 1000
MAX_LIST = 100
SHARED = ("private", "workspace")
_NONCE = 12


class Invalid(ValueError):
    """What is asked for is not valid. The message is safe to show."""


class NotFound(LookupError):
    """There is no such assistant for this person here."""


class NotYours(PermissionError):
    """Only somebody else may do this."""


class Conflict(RuntimeError):
    """It has been changed in the meantime, or there is no room."""


# -----------------------------------------------------------------------------
# What an assistant is
# -----------------------------------------------------------------------------
def _text(value: Any, what: str, most: int, least: int = 0) -> str:
    if not isinstance(value, str):
        raise Invalid(f"{what} must be a text")
    value = value.strip()
    if "\0" in value or not least <= len(value) <= most:
        raise Invalid(f"{what} has {least} to {most:,} characters")
    return value


def _line(value: Any, what: str, most: int, least: int = 0) -> str:
    return _text(" ".join(value.split()) if isinstance(value, str) else value, what, most, least)  # fmt: skip


def checked(asked: dict) -> dict:
    """The definition of an assistant, checked."""
    starters = asked.get("starters") or []
    if not isinstance(starters, list) or len(starters) > MAX_STARTERS:
        raise Invalid(f"starters is a list of at most {MAX_STARTERS} questions")
    model = asked.get("model")
    documents = asked.get("documents")
    if documents is not None:
        try:
            documents = grounding.taken_from({grounding.FIELD: {"documents": documents}})  # fmt: skip
        except grounding.Invalid as e:
            raise Invalid(str(e).replace(f"{grounding.FIELD}.", "")) from None
        named = documents["file_ids"]
        if named is not None:
            documents["file_ids"] = named = list(dict.fromkeys(named))
            if not 1 <= len(named) <= MAX_FILES:
                raise Invalid(f"documents names 1 to {MAX_FILES} documents, or none")
    try:
        checks = assistant_checks.checked(asked.get("checks") or [], bool(documents))
    except assistant_checks.Invalid as e:
        raise Invalid(str(e)) from None
    workflow = asked.get("workflow")
    if workflow is not None:
        if documents is not None or checks or starters or model is not None:
            raise Invalid("a workflow has its documents and models in its steps")
        try:
            workflow = workflow_format.checked(workflow)
        except workflow_format.Invalid as e:
            raise Invalid(str(e)) from None
    return {
        "name": _line(asked.get("name"), "name", MAX_NAME, 1),
        "about": _line(asked.get("about") or "", "about", MAX_ABOUT),
        "starters": [_line(s, "a starter", MAX_STARTER, 1) for s in starters],
        "model": None if model is None else _line(model, "model", MAX_MODEL, 1),
        "instructions": _text(
            asked.get("instructions") or "",
            "instructions",
            MAX_INSTRUCTIONS,
            1 if workflow is None else 0,
        ),
        "documents": documents,
        "checks": checks,
        "workflow": workflow,
    }


def _shared(value: Any) -> str:
    if value not in SHARED:
        raise Invalid("shared must be one of: " + ", ".join(SHARED))
    return value


_CARD = ("name", "about", "starters", "model")


class Seal:
    """What encrypts the parts of one thing, and opens them again. A text opens
    only in its own place: place names the thing, such as a version of an
    assistant or a run of a workflow."""

    def __init__(self, data_key: bytes, place: str):
        self._cipher = AESGCM(file_store.derived(data_key, place))

    def seal(self, part: str, value: dict) -> bytes:
        nonce, text = os.urandom(_NONCE), json.dumps(value).encode()
        return nonce + self._cipher.encrypt(nonce, text, part.encode())

    def open(self, part: str, sealed: bytes) -> dict:
        nonce, text = bytes(sealed[:_NONCE]), bytes(sealed[_NONCE:])
        try:
            return json.loads(self._cipher.decrypt(nonce, text, part.encode()))
        except InvalidTag:
            raise file_store.Damaged("a stored assistant is damaged") from None


def _seal(data_key: bytes, assistant_id: str, version: int) -> Seal:
    return Seal(data_key, f"assistant {assistant_id} {version}")


# -----------------------------------------------------------------------------
# The database
# -----------------------------------------------------------------------------
@contextlib.asynccontextmanager
async def inside(pool, principal_id: str, workspace_id: str):
    async with pool.connection() as conn, conn.transaction():
        async with tenancy.person_scope(conn, principal_id):
            async with tenancy.workspace_scope(conn, workspace_id):
                async with conn.cursor(row_factory=dict_row) as cur:
                    yield cur


async def _record(cur, action: str, target: str, detail: dict, by: str) -> None:
    await cur.execute(
        "INSERT INTO nettrades_assistant_change (action, target, detail, changed_by)"
        " VALUES (%s, %s, %s, %s)",
        (action, target, Jsonb(detail), by),
    )


async def _keys(pool, rows: list[dict]) -> dict[str, bytes]:
    store = files.current()
    return {i: await store.key(pool, i) for i in {r["key_id"] for r in rows}}


async def _row(cur, assistant_id: str, lock: str = "") -> dict:
    await cur.execute(
        "SELECT assistant_id, workspace_id, owner, shared, offered, version, steps, created_at,"
        f" changed_at FROM nettrades_assistant WHERE assistant_id = %s{lock}",
        (assistant_id,),
    )
    row = await cur.fetchone()
    if row is None:
        raise NotFound("no such assistant")
    return row


async def _own(cur, assistant_id: str, principal_id: str) -> dict:
    """A person's own assistant, which nobody else changes meanwhile."""
    row = await _row(cur, assistant_id, " FOR UPDATE")
    if row["owner"] != principal_id:
        raise NotYours("only its owner can change this assistant")
    return row


async def _must_be_there(cur, documents: Optional[dict]) -> None:
    named = (documents or {}).get("file_ids")
    if not named:
        return
    await cur.execute(
        # Of the workspace: a project's documents are for its members only, and
        # an assistant can be shared with others.
        "SELECT count(*) AS n FROM nettrades_file"
        " WHERE file_id = ANY(%s) AND state = 'ready' AND project_id IS NULL",
        (named,),
    )
    if (await cur.fetchone())["n"] != len(named):
        raise Invalid("documents names a document that isn't in this workspace")


async def _newest(cur, assistant_id: str) -> int:
    """The number of the last version, whether it is in use or not."""
    await cur.execute(
        "SELECT max(version) AS n FROM nettrades_assistant_version"
        " WHERE assistant_id = %s",
        (assistant_id,),
    )
    return (await cur.fetchone())["n"]


async def _version(
    cur, assistant_id, version, key_id, key, definition, by, *, counts=True
) -> None:
    seal = _seal(key, assistant_id, version)
    card = {k: definition[k] for k in _CARD}
    rest = {k: v for k, v in definition.items() if k not in _CARD}
    await cur.execute(
        "INSERT INTO nettrades_assistant_version (assistant_id, version, key_id,"
        " card, definition, made_by, counts) VALUES (%s, %s, %s, %s, %s, %s, %s)",
        (
            assistant_id,
            version,
            key_id,
            seal.seal("card", card),
            seal.seal("definition", rest),
            by,
            counts,
        ),
    )


# -----------------------------------------------------------------------------
# What a person does
# -----------------------------------------------------------------------------
async def page(
    pool,
    principal_id: str,
    workspace_id: str,
    *,
    limit: int = 50,
    before: Optional[str] = None,
    workflows: bool = False,
) -> tuple[list[dict], Optional[str]]:
    """(assistants, next): the person's own, the shared ones and those for
    everybody, the newest first, and what names the next page. here: whether it
    belongs to this workspace; if not, the version is the offered one.
    workflows: those with steps, instead of those that answer in a chat."""
    if before is not None and not tenancy.is_id(before, "ast"):
        raise Invalid("before must be the next of an earlier page")
    # Each of the three parts has an index that ends after one page.
    part = (
        "(SELECT assistant_id, owner, shared, offered, changed_at,"
        " workspace_id = %(ws)s AS here,"
        " CASE WHEN workspace_id = %(ws)s THEN version ELSE offered END AS version"
        " FROM nettrades_assistant WHERE steps = %(steps)s AND {which}"
        + (" AND assistant_id < %(before)s" if before else "")
        + " ORDER BY assistant_id DESC LIMIT %(limit)s)"
    )
    parts = " UNION ".join(
        part.format(which=w)
        for w in (
            "workspace_id = %(ws)s AND shared = 'workspace'",
            "workspace_id = %(ws)s AND owner = %(me)s",
            "offered IS NOT NULL",
        )
    )
    async with inside(pool, principal_id, workspace_id) as cur:
        await cur.execute(
            "SELECT a.*, v.key_id, v.card, (SELECT max(n.version)"
            " FROM nettrades_assistant_version n"
            " WHERE n.assistant_id = a.assistant_id) AS latest"
            f" FROM ({parts}) a"
            " JOIN nettrades_assistant_version v USING (assistant_id, version)"
            " ORDER BY a.assistant_id DESC LIMIT %(limit)s",
            {
                "ws": workspace_id,
                "me": principal_id,
                "before": before,
                "steps": workflows,
                "limit": limit + 1,
            },
            prepare=False,
        )
        rows = await cur.fetchall()
    found, keys = rows[:limit], await _keys(pool, rows[:limit])
    for r in found:
        seal = _seal(keys[r.pop("key_id")], r["assistant_id"], r["version"])
        r |= seal.open("card", r.pop("card"))
        r["mine"] = r["owner"] == principal_id
    names = await tenancy.names_of(pool, {r["owner"] for r in found})
    for r in found:
        r["owner_name"] = names.get(r["owner"], "")
    return found, found[-1]["assistant_id"] if len(rows) > limit else None


async def get(
    pool,
    principal_id: str,
    workspace_id: str,
    assistant_id: str,
    version: Optional[int] = None,
) -> dict:
    """One assistant with everything in it, as it is now or in a version. latest
    is the last version, and in_use the one that answers. In another workspace
    than its own there is only the version that is offered to everybody."""
    async with inside(pool, principal_id, workspace_id) as cur:
        row = await _row(cur, assistant_id)
        here = row["workspace_id"] == workspace_id
        in_use = row["version"] if here else row["offered"]
        latest = await _newest(cur, assistant_id)
        await cur.execute(
            "SELECT version, key_id, card, definition, made_at, counts"
            " FROM nettrades_assistant_version WHERE assistant_id = %s"
            " AND version = %s",
            (assistant_id, version or in_use),
        )
        kept = await cur.fetchone()
        if kept is None:
            raise NotFound("no such version")
        # None for somebody who only uses it: the policy of the table.
        await cur.execute(
            "SELECT number, good AS passed, outcome, checked_at FROM nettrades_assistant_check"
            " WHERE assistant_id = %s AND version = %s ORDER BY number",
            (assistant_id, kept["version"]),
        )
        outcomes = await cur.fetchall()
    key = (await _keys(pool, [kept]))[kept["key_id"]]
    seal = _seal(key, assistant_id, kept["version"])
    return (
        row
        # A version from before there were any.
        | {"checks": [], "workflow": None}
        | seal.open("card", kept["card"])
        | seal.open("definition", kept["definition"])
        | {
            "version": kept["version"],
            "latest": latest,
            "in_use": in_use,
            "here": here,
            "counts": kept["counts"],
            "outcomes": [
                seal.open(_place_of(o["number"]), o.pop("outcome")) | o
                for o in outcomes
            ],
            "made_at": kept["made_at"],
            "mine": row["owner"] == principal_id,
        }
    )


def _place_of(number: int) -> str:
    return f"check {number}"


async def versions(
    pool, principal_id: str, workspace_id: str, assistant_id: str
) -> list[dict]:
    """Which versions there are, the newest first."""
    async with inside(pool, principal_id, workspace_id) as cur:
        await _row(cur, assistant_id)
        await cur.execute(
            "SELECT version, made_by, made_at, counts FROM nettrades_assistant_version"
            " WHERE assistant_id = %s ORDER BY version DESC",
            (assistant_id,),
        )
        return await cur.fetchall()


async def saved_as_file(
    pool, principal_id: str, workspace_id: str, assistant: dict, *, by: str
) -> None:
    """The record says who took which version away as a file."""
    async with inside(pool, principal_id, workspace_id) as cur:
        detail = {"workspace_id": workspace_id, "version": assistant["version"]}
        await _record(cur, "save_as_file", assistant["assistant_id"], detail, by)


async def create(
    pool,
    principal_id: str,
    workspace_id: str,
    asked: dict,
    shared: str,
    *,
    by: str,
    from_file: Optional[dict] = None,
) -> str:
    """A new assistant. Returns its ID. from_file: what the record says of the
    file that it comes from."""
    definition, shared = checked(asked), _shared(shared)
    key_id, key = await files.current().key_in_use(pool)
    assistant_id = tenancy.new_id("ast")
    async with inside(pool, principal_id, workspace_id) as cur:
        # One after the other, so that the limit holds.
        await cur.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
            (f"assistants {principal_id} {workspace_id}",),
        )
        await cur.execute(
            "SELECT count(*) AS n FROM nettrades_assistant"
            " WHERE owner = %s AND workspace_id = %s",
            (principal_id, workspace_id),
        )
        if (await cur.fetchone())["n"] >= MAX_OWN:
            raise Conflict(f"you have {MAX_OWN} assistants here: delete one first")
        await _must_be_there(cur, definition["documents"])
        await cur.execute(
            "INSERT INTO nettrades_assistant (assistant_id, workspace_id, owner,"
            " shared, steps) VALUES (%s, %s, %s, %s, %s)",
            (
                assistant_id,
                workspace_id,
                principal_id,
                shared,
                definition["workflow"] is not None,
            ),
        )
        await _version(cur, assistant_id, 1, key_id, key, definition, principal_id)
        detail = {"workspace_id": workspace_id, "shared": shared, "version": 1}
        if from_file is not None:
            detail["file"] = from_file
        action = "create" if from_file is None else "add_from_file"
        await _record(cur, action, assistant_id, detail, by)
    return assistant_id


async def change(
    pool,
    principal_id: str,
    workspace_id: str,
    assistant_id: str,
    asked: dict,
    version: int,
    *,
    by: str,
    back_to: Optional[int] = None,
    was_in_use: bool = False,
) -> dict:
    """A new version. version: the last one, which the person had before them.
    With checks it waits for them, except when the person goes back to a version
    that has been in use. A workflow waits until it is published (publish).
    Returns its number, and which one is in use."""
    definition = checked(asked)
    key_id, key = await files.current().key_in_use(pool)
    steps = definition["workflow"] is not None
    counts = was_in_use or not (definition["checks"] or steps)
    async with inside(pool, principal_id, workspace_id) as cur:
        row = await _own(cur, assistant_id, principal_id)
        if row["steps"] != steps:
            raise Invalid("an assistant stays one, and a workflow too: make a new one")
        if await _newest(cur, assistant_id) != version:
            raise Conflict("somebody changed this assistant in the meantime")
        if version >= MAX_VERSIONS:
            raise Conflict(f"an assistant has at most {MAX_VERSIONS} versions")
        # An old version comes back as it was, also when a document of it is
        # gone: that one is not found any more, and the others are.
        if back_to is None:
            await _must_be_there(cur, definition["documents"])
        new = version + 1
        await _version(
            cur,
            assistant_id,
            new,
            key_id,
            key,
            definition,
            principal_id,
            counts=counts,
        )
        if counts:
            await _use(cur, assistant_id, new)
        detail = {"workspace_id": workspace_id, "version": new}
        if not counts and not steps:
            detail["waits_for_checks"] = len(definition["checks"])
        if back_to is not None:
            detail["back_to"] = back_to
        action = "change" if back_to is None else "go_back"
        await _record(cur, action, assistant_id, detail, by)
    return {"version": new, "in_use": new if counts else row["version"]}


async def publish(
    pool, principal_id: str, workspace_id: str, assistant_id: str, version: int, *, by
) -> None:
    """From now on this version of a workflow runs when somebody begins it. Runs
    that have begun keep theirs. For its owner; it can be an earlier version."""
    one = await get(pool, principal_id, workspace_id, assistant_id, version)
    if one["workflow"] is None:
        raise Invalid("only a workflow is published")
    async with inside(pool, principal_id, workspace_id) as cur:
        row = await _own(cur, assistant_id, principal_id)
        if row["version"] == version:
            return
        await cur.execute(
            "UPDATE nettrades_assistant_version SET counts = true"
            " WHERE assistant_id = %s AND version = %s",
            (assistant_id, version),
        )
        await _use(cur, assistant_id, version)
        detail = {"workspace_id": workspace_id, "version": version}
        detail["instead_of"] = row["version"]
        await _record(cur, "publish", assistant_id, detail, by)


async def _use(cur, assistant_id: str, version: int) -> None:
    """From now on this version answers."""
    await cur.execute(
        "UPDATE nettrades_assistant SET version = %s, changed_at = now()"
        " WHERE assistant_id = %s",
        (version, assistant_id),
    )


async def check_of(
    pool,
    principal_id: str,
    workspace_id: str,
    assistant_id: str,
    version: int,
    number: int,
) -> tuple[dict, dict]:
    """(the assistant in this version, one check of it), for its owner."""
    one = await get(pool, principal_id, workspace_id, assistant_id, version)
    if not one["mine"] or not one["here"]:
        raise NotYours(
            "only its owner can run the checks of this assistant, in its own workspace"
        )
    if not 1 <= number <= len(one["checks"]):
        raise NotFound("no such check")
    return one, one["checks"][number - 1]


async def checked_once(
    pool,
    principal_id: str,
    workspace_id: str,
    one: dict,
    number: int,
    answer: str,
    passages: int,
    *,
    by: str,
) -> dict:
    """Keeps how a check of a version went. When it was the last one to pass, and
    nobody has made a newer version, this version answers from now on."""
    assistant_id, version = one["assistant_id"], one["version"]
    wrong = assistant_checks.wrong_with(one["checks"][number - 1], answer, passages)
    outcome = {"wrong": wrong, "answer": answer[: assistant_checks.MAX_ANSWER]}
    async with inside(pool, principal_id, workspace_id) as cur:
        await cur.execute(
            "SELECT key_id FROM nettrades_assistant_version"
            " WHERE assistant_id = %s AND version = %s",
            (assistant_id, version),
        )
        kept = await cur.fetchone()
    if kept is None:
        raise NotFound("no such version")
    key = (await _keys(pool, [kept]))[kept["key_id"]]
    sealed = _seal(key, assistant_id, version).seal(_place_of(number), outcome)
    async with inside(pool, principal_id, workspace_id) as cur:
        # One after the other, so that the last of two at the same time sees both.
        row = await _own(cur, assistant_id, principal_id)
        await cur.execute(
            "INSERT INTO nettrades_assistant_check (assistant_id, version, number,"
            " good, outcome) VALUES (%s, %s, %s, %s, %s)"
            " ON CONFLICT (assistant_id, version, number) DO UPDATE SET"
            " good = excluded.good, outcome = excluded.outcome,"
            " checked_at = excluded.checked_at",
            (assistant_id, version, number, not wrong, sealed),
        )
        await cur.execute(
            "SELECT v.counts, (SELECT count(*) FROM nettrades_assistant_check c"
            " WHERE c.assistant_id = v.assistant_id AND c.version = v.version"
            " AND c.good) AS passed FROM nettrades_assistant_version v"
            " WHERE v.assistant_id = %s AND v.version = %s",
            (assistant_id, version),
        )
        now = await cur.fetchone()
        in_use = row["version"]
        if (
            not now["counts"]
            and now["passed"] == len(one["checks"])
            and await _newest(cur, assistant_id) == version
        ):
            await cur.execute(
                "UPDATE nettrades_assistant_version SET counts = true"
                " WHERE assistant_id = %s AND version = %s",
                (assistant_id, version),
            )
            await _use(cur, assistant_id, version)
            detail = {"workspace_id": workspace_id, "version": version}
            detail["checks"] = now["passed"]
            await _record(cur, "pass_checks", assistant_id, detail, by)
            in_use = version
    return {"number": number, "passed": not wrong, "in_use": in_use} | outcome


async def go_back(
    pool,
    principal_id: str,
    workspace_id: str,
    assistant_id: str,
    to: int,
    version: int,
    *,
    by: str,
) -> dict:
    """What it was in an earlier version, as a new one."""
    old = await get(pool, principal_id, workspace_id, assistant_id, to)
    return await change(
        pool,
        principal_id,
        workspace_id,
        assistant_id,
        old,
        version,
        by=by,
        back_to=to,
        was_in_use=old["counts"],
    )


async def share(
    pool, principal_id: str, workspace_id: str, assistant_id: str, shared: str, *, by
) -> None:
    """Who may use it, from now on. One that becomes private isn't for everybody
    any more either."""
    shared = _shared(shared)
    async with inside(pool, principal_id, workspace_id) as cur:
        row = await _own(cur, assistant_id, principal_id)
        if row["shared"] == shared:
            return
        await cur.execute(
            "UPDATE nettrades_assistant SET shared = %s, changed_at = now(),"
            " offered = CASE WHEN %s = 'workspace' THEN offered END"
            " WHERE assistant_id = %s",
            (shared, shared, assistant_id),
        )
        detail = {"workspace_id": workspace_id, "shared": shared}
        if row["offered"] is not None:
            detail["no_longer_offered"] = row["offered"]
        await _record(cur, "share", assistant_id, detail, by)


async def offer(
    pool, principal_id: str, workspace_id: str, assistant_id: str, version: int, *, by
) -> None:
    """An administrator offers it to everybody. version: the one that they
    looked at, which has to be the one in use."""
    one = await get(pool, principal_id, workspace_id, assistant_id, version)
    if not one["here"]:
        raise NotYours("offer it in the workspace that it belongs to")
    steps = (one["workflow"] or {}).get("steps", [])
    searched = [one, *workflow_format.walk(steps)]
    if any((s.get("documents") or {}).get("file_ids") for s in searched):
        raise Invalid(
            "it answers from chosen documents of this workspace, which people"
            " elsewhere can't read"
        )
    async with inside(pool, principal_id, workspace_id) as cur:
        row = await _row(cur, assistant_id, " FOR UPDATE")
        if row["shared"] != "workspace":
            raise Invalid("share it with its workspace first")
        if row["version"] != version:
            raise Conflict("another version is in use by now: look at that one first")
        if row["offered"] == version:
            return
        await cur.execute(
            "UPDATE nettrades_assistant SET offered = %s WHERE assistant_id = %s",
            (version, assistant_id),
        )
        detail = {"workspace_id": workspace_id, "version": version}
        if row["offered"] is not None:
            detail["instead_of"] = row["offered"]
        await _record(cur, "offer", assistant_id, detail, by)


async def take_back(
    pool,
    principal_id: str,
    workspace_id: str,
    assistant_id: str,
    *,
    administrator: bool,
    by: str,
) -> None:
    """Only its own workspace has it from now on. Its owner can do it, and an
    administrator from every workspace."""
    async with inside(pool, principal_id, workspace_id) as cur:
        row = await _row(cur, assistant_id)
    if row["owner"] != principal_id and not administrator:
        raise NotYours("only its owner or an administrator can take it back")
    # The database lets it be changed only in the workspace that it belongs to.
    home = row["workspace_id"]
    async with inside(pool, principal_id, home) as cur:
        row = await _row(cur, assistant_id, " FOR UPDATE")
        if row["offered"] is None:
            return
        await cur.execute(
            "UPDATE nettrades_assistant SET offered = NULL WHERE assistant_id = %s",
            (assistant_id,),
        )
        detail = {"workspace_id": home, "version": row["offered"]}
        await _record(cur, "take_back", assistant_id, detail, by)


async def delete(
    pool,
    principal_id: str,
    workspace_id: str,
    assistant_id: str,
    *,
    administrator: bool,
    by: str,
) -> None:
    """It is gone, with all its versions. The conversations with it stay."""
    async with inside(pool, principal_id, workspace_id) as cur:
        row = await _row(cur, assistant_id, " FOR UPDATE")
        if row["owner"] != principal_id and not administrator:
            raise NotYours("only its owner or an administrator can delete it")
        await cur.execute(
            "DELETE FROM nettrades_assistant WHERE assistant_id = %s", (assistant_id,)
        )
        detail = {"workspace_id": workspace_id, "version": row["version"]}
        await _record(cur, "delete", assistant_id, detail, by)


# -----------------------------------------------------------------------------
# In an answer
# -----------------------------------------------------------------------------
@dataclass(frozen=True)
class Asked:
    """The assistant that a question is put to, in its version of now."""

    assistant_id: str
    version: int
    name: str
    instructions: str
    model: Optional[str]
    documents: Optional[dict]

    def public(self) -> dict:
        return {"id": self.assistant_id, "version": self.version, "name": self.name}

    def put_into(self, body: dict) -> None:
        """Its instructions and its model, into a checked body."""
        body["messages"] = grounding.with_instructions(
            body["messages"], self.instructions
        )
        if self.model is not None:
            body["model"] = self.model


def taken_from(body: dict) -> Optional[str]:
    """Which assistant a request names. It leaves the body."""
    more = body.get(grounding.FIELD)
    if not isinstance(more, dict) or "assistant" not in more:
        return None
    named = more.pop("assistant")
    if not more:
        del body[grounding.FIELD]
    if named is None:
        return None
    if not tenancy.is_id(named, "ast"):
        raise Invalid(f"'{grounding.FIELD}.assistant' must be the ID of an assistant")
    return named


async def of(
    pool,
    principal_id: str,
    workspace_id: str,
    assistant_id: str,
    version: Optional[int] = None,
) -> Asked:
    """An assistant that this person can use here. version: one that isn't in
    use, for its checks."""
    now = await get(pool, principal_id, workspace_id, assistant_id, version)
    if now["workflow"] is not None:
        raise Invalid("this is a workflow: begin a run of it instead")
    return Asked(
        now["assistant_id"],
        now["version"],
        now["name"],
        now["instructions"],
        now["model"],
        now["documents"],
    )
