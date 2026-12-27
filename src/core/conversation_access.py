# =============================================================================
# FILE: src/core/conversation_access.py
# PURPOSE:
#   Reading other people's conversations (#622), for an audit or a legal matter.
#   No role includes it, also not that of an administrator. An administrator
#   gives an ACCESS to one person:
#
#     who reads       one person, who signs in as always
#     what            the conversations of some people, of some workspaces, or
#                     what both have in common, and of a time if days are named
#     why             a reason, which administrators and auditors see
#     until when      at most MAX_DAYS. An administrator can end it sooner
#     may_download    whether the reader may also take a copy
#
#   Who has another administrator beside them can't give it to themselves. All
#   administrators and auditors are told of a new one.
#
#   EVERY LOOK IS RECORDED BEFORE ANYTHING IS SHOWN: in the same transaction
#   that reads it. If it can't be recorded, nothing is shown. The record has who
#   looked, with which access, and at which conversation, not what is in it.
#
#   What is shown is what the organisation keeps: also what its person took off
#   their list. What the rules let go already isn't shown, even if the job that
#   removes it hasn't come to it yet.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import datetime as dt
import json
from typing import Any, AsyncIterator, Iterable, Optional

from psycopg.rows import dict_row

import conversation_rules
import conversations
import notifications
import tenancy
from conversation_rules import HELD, Invalid, NotFound, _exist, _line, _record

MAX_DAYS = 90
MAX_NAMED = 100  # people or workspaces of one access
MAX_LIST = 50
MAX_MESSAGES = 100
_GONE = "there is no such access, or its time is over"
_NO_CONVERSATION = "this access has no such conversation"


# -----------------------------------------------------------------------------
# Giving and ending it
# -----------------------------------------------------------------------------
async def give(
    pool,
    *,
    reader: str,
    reason: str,
    days: int,
    changed_by: str,
    giver: Optional[str] = None,
    people: Iterable[str] = (),
    workspaces: Iterable[str] = (),
    first_day: Optional[dt.date] = None,
    last_day: Optional[dt.date] = None,
    may_download: bool = False,
) -> str:
    """giver: the person who gives it, if it is one."""
    reason = _line(reason, "the reason", 2000)
    if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= MAX_DAYS:
        raise Invalid(f"an access lasts 1 to {MAX_DAYS} days")
    people, workspaces = conversation_rules.checked_scope(
        people, workspaces, first_day, last_day
    )
    if max(len(people), len(workspaces)) > MAX_NAMED:
        raise Invalid(f"an access names at most {MAX_NAMED} people or workspaces")
    if not people and not workspaces:
        raise Invalid("say whose conversations: people, workspaces or both")
    try:
        tenancy._check_id(reader, "prn", "reader")
    except tenancy.Invalid as e:
        raise Invalid(str(e)) from None
    access_id = tenancy.new_id("acs")
    async with pool.connection() as conn, conn.transaction():
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                "SELECT display_name FROM nettrades_principal WHERE principal_id = %s"
                " AND kind = 'user' AND disabled_at IS NULL",
                (reader,),
            )
            found = await cur.fetchone()
            if found is None:
                raise Invalid("the reader must be a person with an open account")
            if reader == giver:
                await cur.execute(
                    "SELECT EXISTS (SELECT 1 FROM nettrades_tenant_role r"
                    " JOIN nettrades_principal p ON p.principal_id = r.principal_id"
                    " WHERE r.role IN ('owner', 'admin') AND p.kind = 'user'"
                    " AND p.disabled_at IS NULL AND p.principal_id <> %s) AS other",
                    (giver,),
                )
                if (await cur.fetchone())["other"]:
                    raise Invalid("another administrator has to give you this access")
            await _exist(cur, "nettrades_principal", "principal_id", people, "person")
            await _exist(
                cur, "nettrades_workspace", "workspace_id", workspaces, "workspace"
            )
            await cur.execute(
                "INSERT INTO nettrades_conversation_access (access_id, reader, reason,"
                " people, workspaces, first_day, last_day, may_download, given_by,"
                " ends_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s,"
                " now() + make_interval(days => %s)) RETURNING ends_at",
                (access_id, reader, reason, people, workspaces, first_day, last_day,
                 may_download, changed_by, days),
            )  # fmt: skip
            ends_at = (await cur.fetchone())["ends_at"]
            detail = {
                "reader": reader,
                "people": people,
                "workspaces": workspaces,
                "first_day": first_day and first_day.isoformat(),
                "last_day": last_day and last_day.isoformat(),
                "may_download": may_download,
                "ends_at": ends_at.isoformat(),
            }
            await _record(cur, "give_access", access_id, detail, changed_by)
            until = f"{ends_at:%d %B %Y}"
            await notifications.notify(
                cur,
                kind="security",
                severity="warning",
                title=f"{found['display_name']} may read other people's"
                f" conversations until {until}",
                body="An administrator gave this access. Every reading is recorded.",
                link=conversation_rules.LINK,
                roles=["admin", "auditor"],
            )
            await notifications.notify(
                cur,
                kind="security",
                title=f"You may read some conversations until {until}",
                body="Every reading is recorded.",
                link="/reading",
                principal_id=reader,
            )
    return access_id


async def end(pool, access_id: str, *, changed_by: str) -> None:
    """It ends at once."""
    async with pool.connection() as conn, conn.transaction():
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                "UPDATE nettrades_conversation_access SET ends_at = now(),"
                " ended_by = %s WHERE access_id = %s AND ends_at > now()"
                " RETURNING reader",
                (changed_by, access_id),
            )
            row = await cur.fetchone()
            if row is None:
                raise NotFound(_GONE)
            await _record(cur, "end_access", access_id, row, changed_by)


async def those_open(pool, reader: Optional[str] = None) -> list[dict]:
    """The accesses that count now, the last one first, with names: all, or
    those of one reader."""
    async with pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            "SELECT a.access_id, r.display_name AS reader, a.reason, a.first_day,"
            " a.last_day, a.may_download, a.given_by, a.given_at, a.ends_at,"
            " ARRAY(SELECT p.display_name FROM nettrades_principal p"
            " WHERE p.principal_id = ANY(a.people) ORDER BY 1) AS people,"
            " ARRAY(SELECT w.name FROM nettrades_workspace w"
            " WHERE w.workspace_id = ANY(a.workspaces) ORDER BY 1) AS workspaces"
            " FROM nettrades_conversation_access a"
            " JOIN nettrades_principal r ON r.principal_id = a.reader"
            " WHERE a.ends_at > now()"
            + ("" if reader is None else " AND a.reader = %s")
            + " ORDER BY a.given_at DESC, a.access_id",
            () if reader is None else (reader,),
        )
        return await cur.fetchall()


# -----------------------------------------------------------------------------
# Reading with it
# -----------------------------------------------------------------------------
async def _access(cur, access_id: str, reader: str) -> dict:
    await cur.execute(
        "SELECT * FROM nettrades_conversation_access"
        " WHERE access_id = %s AND reader = %s AND ends_at > now()",
        (access_id, reader),
    )
    row = await cur.fetchone()
    if row is None:
        raise NotFound(_GONE)
    return row


_COLUMNS = (
    "c.conversation_id, c.principal_id, c.workspace_id, c.key_id, c.title, c.agents,"
    " c.created_at, c.changed_at, c.deleted_at"
)
_NEWEST = "ORDER BY c.changed_at DESC, c.conversation_id DESC"


async def _found(
    cur,
    access: dict,
    *,
    limit: int,
    before: Optional[tuple] = None,
    one: Optional[tuple[str, str]] = None,
) -> tuple[list[dict], bool]:
    """(conversations, whether there are more), the last one first. before is
    a place in that order; one is (person, conversation)."""
    # What the access covers, as values: so PostgreSQL knows which index helps.
    where, args = ["c.last_number > 0"], []
    for condition, value in (
        ("c.principal_id = ANY(%s)", access["people"] or None),
        ("c.workspace_id = ANY(%s)", access["workspaces"] or None),
        ("c.changed_at >= %s::timestamp AT TIME ZONE 'UTC'", access["first_day"]),
        (
            "c.created_at < (%s::date + 1)::timestamp AT TIME ZONE 'UTC'",
            access["last_day"],
        ),
    ):
        if value is not None:
            where.append(condition)
            args.append(value)
    if before:
        where.append("(c.changed_at, c.conversation_id) < (%s, %s)")
        args += before
    if one:
        where.append("c.principal_id = %s AND c.conversation_id = %s")
        args += one
    if access["people"] or one:
        source = (
            f"SELECT {_COLUMNS} FROM nettrades_conversation c"
            f" WHERE {' AND '.join(where)} {_NEWEST} LIMIT %s"
        )
        args.append(limit + 1)
    else:
        # The newest of each part of the index that the clean-up has
        # (workspace, agents or not, deleted or not), then the newest of them.
        parts = " UNION ALL ".join(
            f"(SELECT {_COLUMNS} FROM nettrades_conversation c"
            " WHERE c.workspace_id = w.id AND c.agents = k.agents"
            f" AND c.deleted_at IS {state} AND {' AND '.join(where)}"
            f" {_NEWEST} LIMIT %s)"
            for state in ("NULL", "NOT NULL")
        )
        source = (
            "SELECT c.* FROM unnest(%s::text[]) w(id),"
            f" (VALUES (false), (true)) k(agents), LATERAL ({parts}) c"
            f" {_NEWEST} LIMIT %s"
        )
        part = [*args, limit + 1]
        args = [access["workspaces"], *part, *part, limit + 1]
    # Many short looks, each with an index. The planner would read whole tables
    # when one workspace has most of the rows.
    for off in ("jit", "enable_seqscan", "enable_bitmapscan"):
        await cur.execute(f"SET LOCAL {off} = off")
    await cur.execute(
        f"SELECT c.*, {HELD} AS held, p.display_name AS person, w.name AS workspace"
        f" FROM ({source}) c"
        " JOIN nettrades_principal p ON p.principal_id = c.principal_id"
        " JOIN nettrades_workspace w ON w.workspace_id = c.workspace_id"
        f" {_NEWEST}",
        args,
        prepare=False,
    )
    rows = await cur.fetchall()
    return rows[:limit], len(rows) > limit


async def _kept(cur, rows: list[dict]) -> list[dict]:
    """Without those that the rules let go."""
    rules = await conversation_rules.load(cur)
    now = dt.datetime.now(dt.timezone.utc)

    def is_kept(row: dict) -> bool:
        kind = "agents" if row["agents"] else "models"
        days = rules.days(row["workspace_id"], kind, row["deleted_at"] is not None)
        return (
            row["held"]
            or days is None
            or row["changed_at"] > now - dt.timedelta(days=days)
        )

    return [row for row in rows if is_kept(row)]


def _shown(row: dict, title: str) -> dict:
    """taken_off: its person doesn't see it any more."""
    keys = ("conversation_id", "principal_id", "person", "workspace", "agents")
    times = ("created_at", "changed_at")
    return {"title": title, "taken_off": row["deleted_at"] is not None} | {
        k: row[k] for k in keys + times
    }


async def _page(pool, access_id, reader, limit, before, action, detail):
    """One page, recorded: (rows, next)."""
    async with pool.connection() as conn, conn.transaction():
        async with conn.cursor(row_factory=dict_row) as cur:
            access = await _access(cur, access_id, reader)
            if action == "download_access" and not access["may_download"]:
                raise PermissionError("this access is for reading only")
            found, more = await _found(cur, access, limit=limit, before=before)
            rows = await _kept(cur, found)
            shown = {"conversations": [r["conversation_id"] for r in rows]}
            await _record(cur, action, access_id, detail | shown, reader)
    return rows, conversations._cursor(found[-1]) if more else None


async def page(
    pool,
    access_id: str,
    reader: str,
    *,
    limit: int = MAX_LIST,
    before: Optional[str] = None,
) -> tuple[list[dict], Optional[str]]:
    """(conversations, next): what this access is for, the last one first."""
    place = conversations._place(before) if before else None
    rows, following = await _page(
        pool, access_id, reader, limit, place, "list_access", {}
    )
    seals = await conversations._seals(pool, rows)
    return (
        [
            _shown(r, seals[r["conversation_id"]].open("title", r["title"]))
            for r in rows
        ],
        following,
    )


def _message(m: dict, stored: dict, seal) -> dict:
    """All that was said, with the names of the files instead of the files."""
    shown = conversations._for_the_screen(m, stored, seal, whole=True)
    if "content" in shown:
        shown["content"] = conversations.text_of(conversations._written(shown))
    return shown


async def read(
    pool,
    access_id: str,
    reader: str,
    principal_id: str,
    conversation_id: str,
    *,
    before: Optional[int] = None,
) -> dict:
    """One conversation with every message and every version of it, in the order
    in which they were written: the last ones, or those before a number."""
    async with pool.connection() as conn, conn.transaction():
        async with conn.cursor(row_factory=dict_row) as cur:
            access = await _access(cur, access_id, reader)
            one = (principal_id, conversation_id)
            found, _ = await _found(cur, access, limit=1, one=one)
            rows = await _kept(cur, found)
            if not rows:
                raise NotFound(_NO_CONVERSATION)
            known = await conversations._skeleton(cur, *one)
            numbers = [n for n in known if before is None or n < before]
            wanted = numbers[-MAX_MESSAGES:]
            stored = await conversations._said(cur, *one, wanted)
            detail = {"access": access_id, "person": principal_id}
            if wanted:
                detail["messages"] = [wanted[0], wanted[-1]]
            await _record(cur, "read_access", conversation_id, detail, reader)
    seal = (await conversations._seals(pool, rows))[conversation_id]
    return _shown(rows[0], seal.open("title", rows[0]["title"])) | {
        "messages": [_message(known[n], stored[n], seal) for n in wanted],
        "earlier": len(numbers) > len(wanted),
    }


async def download(pool, access_id: str, reader: str) -> AsyncIterator[bytes]:
    """A line of JSON for each conversation, with every message and the files.
    The access is looked at again for each page, so when it is ended, the rest
    isn't sent."""
    size = 20

    async def one(place):
        return await _page(pool, access_id, reader, size, place, "download_access", {})

    rows, following = await one(None)

    async def lines(rows, following):
        while True:
            seals = await conversations._seals(pool, rows)
            for row in rows:
                yield await _line_of(pool, row, seals[row["conversation_id"]])
            if not following:
                return
            rows, following = await one(conversations._place(following))

    return lines(rows, following)


async def _line_of(pool, row: dict, seal) -> bytes:
    which = row["principal_id"], row["conversation_id"]
    async with pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        known = await conversations._skeleton(cur, *which)
        stored = await conversations._said(cur, *which, list(known))
    whole = _shown(row, seal.open("title", row["title"])) | {
        "messages": [
            conversations._for_the_screen(m, stored[n], seal, whole=True)
            for n, m in known.items()
            if n in stored
        ]
    }
    return json.dumps(whole, ensure_ascii=False, default=str).encode() + b"\n"
