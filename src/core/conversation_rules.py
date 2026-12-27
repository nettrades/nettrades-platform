# =============================================================================
# FILE: src/core/conversation_rules.py
# PURPOSE:
#   How long people's conversations are kept, who may delete them, and holds
#   (#622). The administrator decides; until then nothing is deleted by itself,
#   and people delete their own.
#
#   A RULE is for the whole organisation, for a workspace, for a kind (with
#   models, or with agents), or for a kind in a workspace:
#
#     keep_days      kept at least so long after the last message
#     delete_days    deleted so long after the last message; 0 is never
#     people_delete  yes:  what a person deletes is removed, as soon as
#                          keep_days allows it
#                    list: it leaves the person's list, and is kept as long as
#                          any other conversation
#                    no:   people can't delete
#
#   What a rule leaves out, a wider one says: a kind in a workspace, then the
#   workspace, then the kind, then the organisation. keep_days is different: the
#   longest of them counts, and it comes before delete_days.
#
#   A HOLD keeps what it covers, whatever the rules say: some people, some
#   workspaces, a time, or all of these together. When it is ended, it goes on
#   for GRACE_DAYS.
#
#   NOTHING IS DELETED BY MISTAKE:
#   - Every change of the rules is a new version. One by which more would be
#     deleted counts after GRACE_DAYS only. Until then a conversation is
#     deleted only if the version before AND the new one say so, so taking a
#     change back is one more change.
#   - Rules that can't be read delete nothing: load() raises.
#   - Whoever deletes reads the rules in the same transaction, after
#     lock_shared(). A change and a new hold wait for that transaction, and the
#     next one sees them.
#
#   conversations.py deletes.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Any, Iterable, Optional

from psycopg.errors import QueryCanceled
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

import notifications
import tenancy

GRACE_DAYS = 7
MAX_DAYS = 36500
MAX_RULES = 1000
MAX_COVERED = 1000  # people or workspaces of one hold
MAX_COUNTED = 100_000
LINK = "/admin?tab=conversations"
KINDS = ("models", "agents")
# The strictest is the last.
PEOPLE_DELETE = ("yes", "list", "no")
_RULE = (
    "workspace_id",
    "kind",
    "keep_days",
    "delete_days",
    "people_delete",
    "unrecorded",
)
_LOCK = "SELECT pg_advisory_xact_lock{}(hashtextextended('nettrades conversation rules', 0))"


class Invalid(ValueError):
    """What is asked for is not valid. The message is safe to show."""


class Conflict(Exception):
    """Somebody else changed it meanwhile."""


class NotFound(LookupError):
    """There is no such hold."""


# -----------------------------------------------------------------------------
# What the rules say
# -----------------------------------------------------------------------------
@dataclass(frozen=True)
class Said:
    """What counts for one kind of conversation in one workspace."""

    keep_days: int = 0
    delete_days: int = 0  # 0: never
    people_delete: str = "yes"
    unrecorded: bool = False  # whether a chat may be kept nowhere

    @property
    def visible(self) -> Optional[int]:
        """Days after the last message until it is removed; None: never."""
        return max(self.delete_days, self.keep_days) if self.delete_days else None

    @property
    def hidden(self) -> Optional[int]:
        """The same for one that its person deleted."""
        return self.keep_days if self.people_delete == "yes" else self.visible


def said(rules: Iterable[dict], workspace_id: Optional[str], kind: str) -> Said:
    """What one version of the rules says. workspace_id None: a workspace
    that no rule names."""
    found = {(r["workspace_id"], r["kind"]): r for r in rules}
    places = [(workspace_id, kind), (workspace_id, None), (None, kind), (None, None)]
    several = [found[p] for p in dict.fromkeys(places) if p in found]

    def first(name, otherwise):
        return next((r[name] for r in several if r[name] is not None), otherwise)

    return Said(
        max((r["keep_days"] or 0 for r in several), default=0),
        first("delete_days", 0),
        first("people_delete", "yes"),
        first("unrecorded", False),
    )


def _longest(days: Iterable[Optional[int]]) -> Optional[int]:
    days = list(days)
    return None if None in days else max(days)


class Rules:
    """The versions that count now: the last whose time has come, and those
    after it. A conversation is deleted only if all of them say so."""

    def __init__(self, versions: list[dict]):
        self.versions = versions or [{"version": 0, "rules": []}]

    def _all(self, workspace_id: Optional[str], kind: str) -> list[Said]:
        return [said(v["rules"], workspace_id, kind) for v in self.versions]

    def days(
        self, workspace_id: Optional[str], kind: str, hidden: bool
    ) -> Optional[int]:
        """Days after the last message until a conversation may be removed;
        None: never. hidden: its person deleted it."""
        return _longest(
            s.hidden if hidden else s.visible for s in self._all(workspace_id, kind)
        )

    def keep(self, workspace_id: str, kind: str) -> int:
        """Days after the last message for which a conversation is kept also
        when its person has the right to have it deleted (identity/erasure.py):
        "may delete" and "delete after" don't count for that."""
        return max(s.keep_days for s in self._all(workspace_id, kind))

    def days_anywhere(self, kind: str) -> Optional[int]:
        """The longest of all workspaces, for what belongs to none."""
        everywhere = _named(*(v["rules"] for v in self.versions))
        return _longest(self.days(w, kind, False) for w in everywhere)

    def for_people(self, workspace_id: Optional[str], kind: str) -> dict:
        """What a person is told, and what they may do."""
        every = self._all(workspace_id, kind)
        return {
            "keep_days": max(s.keep_days for s in every),
            "delete_days": _longest(s.visible for s in every),
            "people_delete": max(
                (s.people_delete for s in every), key=PEOPLE_DELETE.index
            ),
            "unrecorded": self.unrecorded(workspace_id, kind),
        }

    def unrecorded(self, workspace_id: Optional[str], kind: str) -> bool:
        """Whether people may ask without a conversation that is kept. It
        deletes nothing, so what was said last counts at once."""
        return said(self.versions[-1]["rules"], workspace_id, kind).unrecorded


def _named(*several: list[dict]) -> list[Optional[str]]:
    """The workspaces that rules name, and None for all others."""
    named = {r["workspace_id"] for rules in several for r in rules}
    return [None, *sorted(named - {None})]


def deletes_more(new: list[dict], old: list[dict]) -> bool:
    """Whether some conversation would be removed earlier by new than by old."""

    def less(a: Optional[int], b: Optional[int]) -> bool:
        return a is not None and (b is None or a < b)

    for workspace_id in _named(new, old):
        for kind in KINDS:
            n, o = said(new, workspace_id, kind), said(old, workspace_id, kind)
            if less(n.visible, o.visible) or less(n.hidden, o.hidden):
                return True
    return False


def _days(value: Any, what: str, least: int) -> Optional[int]:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise Invalid(f"{what} is a whole number of days")
    if not least <= value <= MAX_DAYS:
        raise Invalid(f"{what} is from {least} to {MAX_DAYS} days")
    return value


def checked(rules: Any) -> list[dict]:
    """The rules, checked and in a fixed order. Those that say nothing are
    left out."""
    if not isinstance(rules, list) or len(rules) > MAX_RULES:
        raise Invalid(f"rules is a list of at most {MAX_RULES}")
    found = {}
    for given in rules:
        if not isinstance(given, dict) or set(given) - set(_RULE):
            raise Invalid(f"a rule has {', '.join(_RULE)}")
        rule = {name: given.get(name) for name in _RULE}
        if rule["workspace_id"] is not None:
            try:
                tenancy._check_id(rule["workspace_id"], "wsp", "workspace_id")
            except tenancy.Invalid as e:
                raise Invalid(str(e)) from None
        if rule["kind"] is not None and rule["kind"] not in KINDS:
            raise Invalid(f"kind is one of {', '.join(KINDS)}")
        keep = _days(rule["keep_days"], "keep_days", 0)
        delete = _days(rule["delete_days"], "delete_days", 0)
        if keep and delete and delete < keep:
            raise Invalid("they can't be deleted before the time that they are kept")
        if (
            rule["people_delete"] is not None
            and rule["people_delete"] not in PEOPLE_DELETE
        ):
            raise Invalid(f"people_delete is one of {', '.join(PEOPLE_DELETE)}")
        if not isinstance(rule["unrecorded"], (bool, type(None))):
            raise Invalid("unrecorded is true or false")
        place = (rule["workspace_id"], rule["kind"])
        if place in found:
            raise Invalid("there are two rules for the same conversations")
        if any(rule[name] is not None for name in _RULE[2:]):
            found[place] = rule
    return [found[p] for p in sorted(found, key=lambda p: (p[0] or "", p[1] or ""))]


# -----------------------------------------------------------------------------
# The database
# -----------------------------------------------------------------------------
async def lock_shared(cur) -> None:
    """Before load(), in the transaction that deletes."""
    await cur.execute(_LOCK.format("_shared"))


async def load(cur) -> Rules:
    """The rules as they are now. Raises when they can't be read, or when a
    newer version of NETTRADES wrote something that this one doesn't know."""
    await cur.execute(
        "SELECT version, rules, changed_by, changed_at, counts_from,"
        " counts_from <= now() AS counts FROM nettrades_conversation_rules"
        " WHERE version >= coalesce((SELECT max(version)"
        " FROM nettrades_conversation_rules WHERE counts_from <= now()), 0)"
        " ORDER BY version"
    )
    names = [c.name for c in cur.description]
    rows = [
        r if isinstance(r, dict) else dict(zip(names, r)) for r in await cur.fetchall()
    ]
    for row in rows:
        row["rules"] = checked(row["rules"])
    if rows and not rows[0]["counts"]:
        rows.insert(0, {"version": 0, "rules": []})
    return Rules(rows)


async def current(pool) -> Rules:
    async with pool.connection() as conn, conn.cursor() as cur:
        return await load(cur)


async def for_nodes(pool) -> dict:
    """The rule for the chats that are saved on NODEs (#644), and whether
    nothing may be removed there now. Raises when it can't be read.

    A NODE doesn't know people or workspaces. So the rules of the whole
    organisation count for it, and a hold that covers everybody."""
    async with pool.connection() as conn, conn.cursor() as cur:
        said_now = (await load(cur)).for_people(None, "models")
        await cur.execute(
            "SELECT EXISTS (SELECT 1 FROM nettrades_conversation_hold h"
            f" WHERE {_ACTIVE} AND h.people = '{{}}' AND h.workspaces = '{{}}')"
        )
        found = await cur.fetchone()
    held = next(iter(found.values())) if isinstance(found, dict) else found[0]
    return said_now | {"delete_days": said_now["delete_days"] or 0, "hold": held}


async def _record(cur, action: str, target: str, detail: dict, by: str) -> None:
    await cur.execute(
        "INSERT INTO nettrades_conversation_change (action, target, detail,"
        " changed_by) VALUES (%s, %s, %s, %s)",
        (action, target, Jsonb(detail), by),
    )


async def _exist(cur, table: str, column: str, ids: Iterable[str], what: str) -> None:
    ids = sorted(set(ids))
    if not ids:
        return
    await cur.execute(
        f"SELECT count(*) AS n FROM {table} WHERE {column} = ANY(%s)", (ids,)
    )
    if (await cur.fetchone())["n"] != len(ids):
        raise Invalid(f"there is no such {what}")


async def change(pool, rules: Any, *, version: int, changed_by: str) -> None:
    """Store new rules. version is the one that the administrator saw."""
    rules = checked(rules)
    async with pool.connection() as conn, conn.transaction():
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(_LOCK.format(""))
            now = await load(cur)
            last = now.versions[-1]
            if last["version"] != version:
                raise Conflict("somebody else changed the rules. Look at them again")
            if last["rules"] == rules:
                return
            named = [r["workspace_id"] for r in rules if r["workspace_id"]]
            await _exist(cur, "nettrades_workspace", "workspace_id", named, "workspace")
            waits = deletes_more(rules, now.versions[0]["rules"])
            # One that waits already, and deletes as much, keeps its day.
            since = None
            for v in now.versions[1:]:
                if waits and not deletes_more(rules, v["rules"]):
                    since = v["counts_from"]
                    break
            await cur.execute(
                "INSERT INTO nettrades_conversation_rules (rules, changed_by,"
                " counts_from) VALUES (%s, %s, coalesce(%s, now()"
                " + make_interval(days => %s))) RETURNING version, counts_from",
                (Jsonb(rules), changed_by, since, GRACE_DAYS if waits else 0),
            )
            row = await cur.fetchone()
            detail = {
                "previous": last["rules"],
                "now": rules,
                "counts_from": row["counts_from"].isoformat(),
            }
            await _record(cur, "rules", "organisation", detail, changed_by)
            if waits:
                await notifications.notify(
                    cur,
                    kind="conversation_rules",
                    severity="warning",
                    title="More conversations will be deleted from "
                    f"{row['counts_from']:%d %B %Y} on",
                    body="The rules for keeping conversations were changed. Until"
                    " then nothing more is deleted, and an administrator can take"
                    " the change back.",
                    link=LINK,
                    roles=["admin", "auditor"],
                )


PAST_HOLDS = 50  # how many that have ended are shown

# What a hold covers. The days are those of UTC.
_ACTIVE = "(h.ends_at IS NULL OR h.ends_at > now())"
_HOLDS = (
    " FROM nettrades_conversation_hold h"
    f" WHERE {_ACTIVE}"
    " AND (h.people = '{}' OR c.principal_id = ANY(h.people))"
    " AND (h.workspaces = '{}' OR c.workspace_id = ANY(h.workspaces))"
    " AND (h.first_day IS NULL OR c.changed_at >= h.first_day::timestamp AT TIME ZONE 'UTC')"
    " AND (h.last_day IS NULL OR c.created_at"
    " < (h.last_day + 1)::timestamp AT TIME ZONE 'UTC')"
)
# Both for a row c with principal_id, workspace_id, created_at and changed_at.
HELD = f"EXISTS (SELECT 1{_HOLDS})"
HOLDS_OF = f"ARRAY(SELECT h.name{_HOLDS} ORDER BY 1)"


async def more_deleted(pool, rules: Any) -> dict:
    """{"conversations", "more"}: how many are old enough today that these
    rules would delete them, and the ones that count now would not. more:
    there are more than that; with 0, it took too long to count them."""
    rules = checked(rules)
    try:
        return await _count_more(pool, rules)
    except QueryCanceled:
        return {"conversations": 0, "more": True}


async def _count_more(pool, rules: list[dict]) -> dict:
    async with pool.connection() as conn, conn.transaction():
        async with conn.cursor() as cur:
            await cur.execute("SET LOCAL statement_timeout = '15s'")
            # Many short looks, each with the index. The planner would read a
            # table for each of them when one workspace has most of the rows.
            await cur.execute("SET LOCAL jit = off")
            await cur.execute("SET LOCAL enable_seqscan = off")
            now = (await load(cur)).versions[0]["rules"]
            workspaces, agents, hidden, after, before = [], [], [], [], []
            for workspace_id in _named(rules, now):
                for kind in KINDS:
                    new = said(rules, workspace_id, kind)
                    old = said(now, workspace_id, kind)
                    for deleted, n, o in (
                        (False, new.visible, old.visible),
                        (True, new.hidden, old.hidden),
                    ):
                        if n is None or (o is not None and o <= n):
                            continue
                        workspaces.append(workspace_id)
                        agents.append(kind == "agents")
                        hidden.append(deleted)
                        after.append(n)
                        before.append(o)
            if not workspaces:
                return {"conversations": 0, "more": False}
            await cur.execute(
                "SELECT count(*) FROM (SELECT 1 FROM"
                " unnest(%s::text[], %s::bool[], %s::bool[], %s::int[], %s::int[])"
                " AS a(workspace_id, agents, hidden, after, before)"
                " JOIN nettrades_workspace w ON w.workspace_id = a.workspace_id"
                " OR (a.workspace_id IS NULL AND w.workspace_id <> ALL(%s::text[]))"
                " CROSS JOIN LATERAL (SELECT 1 FROM nettrades_conversation c"
                " WHERE NOT a.hidden AND c.deleted_at IS NULL"
                " AND c.workspace_id = w.workspace_id AND c.agents = a.agents"
                " AND c.changed_at <= now() - make_interval(days => a.after)"
                " AND (a.before IS NULL"
                " OR c.changed_at > now() - make_interval(days => a.before))"
                f" AND NOT {HELD} UNION ALL SELECT 1 FROM nettrades_conversation c"
                " WHERE a.hidden AND c.deleted_at IS NOT NULL"
                " AND c.workspace_id = w.workspace_id AND c.agents = a.agents"
                " AND c.changed_at <= now() - make_interval(days => a.after)"
                " AND (a.before IS NULL"
                " OR c.changed_at > now() - make_interval(days => a.before))"
                f" AND NOT {HELD}) f LIMIT %s) found",
                (
                    workspaces,
                    agents,
                    hidden,
                    after,
                    before,
                    [w for w in _named(rules, now) if w],
                    MAX_COUNTED + 1,
                ),
                prepare=False,
            )
            n = (await cur.fetchone())[0]
    return {"conversations": min(n, MAX_COUNTED), "more": n > MAX_COUNTED}


# -----------------------------------------------------------------------------
# Holds
# -----------------------------------------------------------------------------
def _line(value: Any, what: str, most: int) -> str:
    text = " ".join(value.split()) if isinstance(value, str) else ""
    if not 1 <= len(text) <= most:
        raise Invalid(f"{what} has 1 to {most} characters")
    return text


def checked_scope(people, workspaces, first_day, last_day) -> tuple[list, list]:
    """The people and the workspaces, each once and in order."""
    people, workspaces = sorted(set(people)), sorted(set(workspaces))
    try:
        for i in people:
            tenancy._check_id(i, "prn", "people")
        for i in workspaces:
            tenancy._check_id(i, "wsp", "workspaces")
    except tenancy.Invalid as e:
        raise Invalid(str(e)) from None
    if max(len(people), len(workspaces)) > MAX_COVERED:
        raise Invalid(f"at most {MAX_COVERED} people or workspaces can be named")
    if first_day and last_day and last_day < first_day:
        raise Invalid("the last day is before the first one")
    return people, workspaces


async def hold(
    pool,
    *,
    name: str,
    reason: str,
    changed_by: str,
    people: Iterable[str] = (),
    workspaces: Iterable[str] = (),
    first_day: Optional[dt.date] = None,
    last_day: Optional[dt.date] = None,
    everything: bool = False,
) -> str:
    """Keep what people, workspaces and the days have in common. It counts at
    once. everything: the caller means it when nothing is named."""
    name, reason = _line(name, "the name", 200), _line(reason, "the reason", 2000)
    people, workspaces = checked_scope(people, workspaces, first_day, last_day)
    if bool(people or workspaces or first_day or last_day) == everything:
        raise Invalid("say what is held: people, workspaces, days, or everything")
    hold_id = tenancy.new_id("hld")
    async with pool.connection() as conn, conn.transaction():
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(_LOCK.format(""))
            await _exist(cur, "nettrades_principal", "principal_id", people, "person")
            await _exist(
                cur, "nettrades_workspace", "workspace_id", workspaces, "workspace"
            )
            await cur.execute(
                "INSERT INTO nettrades_conversation_hold (hold_id, name, reason,"
                " people, workspaces, first_day, last_day, created_by)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    hold_id,
                    name,
                    reason,
                    people,
                    workspaces,
                    first_day,
                    last_day,
                    changed_by,
                ),
            )
            detail = {
                "name": name,
                "people": len(people),
                "workspaces": len(workspaces),
                "first_day": first_day and first_day.isoformat(),
                "last_day": last_day and last_day.isoformat(),
            }
            await _record(cur, "hold", hold_id, detail, changed_by)
    return hold_id


async def end_hold(
    pool, hold_id: str, *, changed_by: str, reason: str = "", goes_on: bool = False
) -> None:
    """End a hold, in GRACE_DAYS, for a reason. goes_on: it doesn't end after
    all."""
    if goes_on:
        change = "ends_at = NULL, ended_by = NULL, end_reason = NULL"
        where, args = "ends_at > now()", ()
    else:
        reason = _line(reason, "the reason", 2000)
        change = (
            "ends_at = now() + make_interval(days => %s), ended_by = %s,"
            " end_reason = %s"
        )
        where, args = "ends_at IS NULL", (GRACE_DAYS, changed_by, reason)
    async with pool.connection() as conn, conn.transaction():
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(_LOCK.format(""))
            await cur.execute(
                f"UPDATE nettrades_conversation_hold SET {change}"
                f" WHERE hold_id = %s AND {where} RETURNING name",
                (*args, hold_id),
            )
            row = await cur.fetchone()
            if row is None:
                raise NotFound("there is no such hold, or this was done already")
            action = "hold_goes_on" if goes_on else "end_hold"
            await _record(cur, action, hold_id, {"name": row["name"]}, changed_by)


async def any_hold(cur) -> bool:
    await cur.execute(
        f"SELECT 1 FROM nettrades_conversation_hold h WHERE {_ACTIVE} LIMIT 1"
    )
    return await cur.fetchone() is not None


async def _holds(cur, *, past: bool = False) -> list[dict]:
    """Those that count, the last one first, with the names of what they hold.
    past: the last ones that have ended."""
    which = f"{_ACTIVE} ORDER BY h.created_at DESC, h.hold_id"
    if past:
        which = f"NOT {_ACTIVE} ORDER BY h.ends_at DESC, h.hold_id LIMIT {PAST_HOLDS}"
    await cur.execute(
        "SELECT h.hold_id, h.name, h.reason, h.first_day, h.last_day, h.created_by,"
        " h.created_at, h.ends_at, h.ended_by, h.end_reason,"
        " ARRAY(SELECT coalesce(nullif(p.display_name, ''), p.principal_id)"
        " FROM nettrades_principal p WHERE p.principal_id = ANY(h.people)"
        " ORDER BY 1) AS people,"
        " ARRAY(SELECT w.name FROM nettrades_workspace w"
        " WHERE w.workspace_id = ANY(h.workspaces) ORDER BY 1) AS workspaces"
        f" FROM nettrades_conversation_hold h WHERE {which}"
    )
    return await cur.fetchall()


async def overview(pool) -> dict:
    """What the administrator's screen shows."""
    async with pool.connection() as conn, conn.transaction():
        async with conn.cursor(row_factory=dict_row) as cur:
            rules = await load(cur)
            holds = await _holds(cur)
            past = await _holds(cur, past=True)
            first, last = rules.versions[0], rules.versions[-1]
            named = [w for w in _named(first["rules"], last["rules"]) if w]
            await cur.execute(
                "SELECT workspace_id, name FROM nettrades_workspace"
                " WHERE workspace_id = ANY(%s)",
                (named,),
            )
            names = {r["workspace_id"]: r["name"] for r in await cur.fetchall()}
    chosen = said(last["rules"], None, "models"), said(last["rules"], None, "agents")
    decided = any(
        r["workspace_id"] is None and r["delete_days"] is not None
        for r in last["rules"]
    )
    return {
        "version": last["version"],
        "decided": decided,
        "grace_days": GRACE_DAYS,
        "rules": last["rules"],
        "changed_by": last.get("changed_by"),
        "changed_at": last.get("changed_at"),
        # Another set counts as long as this one waits.
        "waits_until": last["counts_from"] if first is not last else None,
        "until_then": first["rules"] if first is not last else None,
        "organisation": {
            kind: {"keep_days": s.keep_days, "delete_days": s.visible}
            for kind, s in zip(KINDS, chosen)
        },
        "workspaces": names,
        "holds": holds,
        "past_holds": past,
    }
