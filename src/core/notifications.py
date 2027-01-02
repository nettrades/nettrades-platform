# =============================================================================
# FILE: src/core/notifications.py
# PURPOSE:
#   The Coordinator's notifications, in nettrades_infra (issue #266, ADR-043
#   decision 1; migration 0016). Odoo's user.notification is not used.
#
#   A notification has one audience:
#     - principal_id: one person or service account;
#     - workspace_id: every member of that workspace;
#     - roles: every principal holding one of those tenant roles. NODEs,
#       clusters, the operational mode and providers belong to the whole
#       Coordinator, so their notifications go to admin and operator.
#
#   An owner is told what every role is told, as an owner may do what every
#   role may.
#
#   notify()      writes one. Given a cursor it writes inside the caller's
#                 transaction, so the notification and the change it reports
#                 commit or roll back together; given a pool it uses its own.
#                 Titles and bodies are cut to their limits and stripped of
#                 control characters: producers pass IDs and names, never a
#                 secret, a prompt or an answer.
#   list_for()    what one principal may see: its own, its workspaces' (each
#                 read under tenancy.workspace_scope, so Row-Level Security
#                 decides), and its roles'. Disabled principals see nothing.
#   unread()      how many of them are new, in one short query: pages ask often.
#   mark_read(), mark_all_read()
#                 one read row per principal: a workspace or role
#                 notification read by one member stays unread for the rest.
#   follow()      somebody who is told of each new one, inside its transaction:
#                 mail.py sends them by e-mail. This module doesn't know it.
#   prune()       deletes old notifications; retention.py calls it daily.
#
#   NODE health: watch_node_health(monitor) registers, once, the callbacks
#   that tell admins and operators when a NODE goes offline, and when a NODE
#   that was reported offline is back. A NODE coming up at the Coordinator's
#   start is not reported.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import datetime as dt
import logging
import re
from typing import Any, Awaitable, Callable, Iterable, Optional

from psycopg.rows import dict_row

import tenancy

_logger = logging.getLogger(__name__)

KINDS = (
    "node_offline",
    "node_online",
    "failover",
    "mode_changed",
    "provider_failed",
    "invitation_accepted",
    "security",
    "job_failed",
    "review_asked",
    "review_answered",
    "review_unanswered",
    "key_ending",
    "fairness_failed",
    "connection",
    "update",
    "conversation_rules",
    "alert",
    "alert_over",
    "join_asked",
    "training",
)
SEVERITIES = ("info", "warning", "critical")
OPERATORS = ("admin", "operator")
MAX_LIST = 200
# More than this many new ones aren't counted: "99+" says enough.
MAX_COUNTED = 100
_LINK = re.compile(r"^/[A-Za-z0-9/_.~?=&%-]{0,199}$")
# Control characters. A title is one line, so it loses line breaks and tabs
# too; a body keeps its line breaks.
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_CONTROL_LINE = re.compile(r"[\x00-\x1f\x7f]")

_pool = None
_watching = False
_reported_offline: set[str] = set()


_followers: list[Callable[[Any, str], Awaitable[None]]] = []


def follow(fn: Callable[[Any, str], Awaitable[None]]) -> None:
    """fn(cur, notification_id) is called for each new notification. What it
    writes is committed with the notification, or not at all."""
    _followers.append(fn)


class NotificationError(Exception):
    """Base class; the message is safe to show."""


class Invalid(NotificationError):
    """A value is not valid (422)."""


class NotFound(NotificationError):
    """No such notification for this principal (404)."""


def configure(pool) -> None:
    """The pool the NODE health callbacks write with (app.py lifespan)."""
    global _pool
    _pool = pool


def _text(
    value: Any, limit: int, what: str, *, required: bool, one_line: bool = True
) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise Invalid(f"{what} must be text")
    value = (_CONTROL_LINE if one_line else _CONTROL).sub(" ", value).strip()[:limit]
    if required and not value:
        raise Invalid(f"{what} must not be empty")
    return value


def _checked(kind, severity, title, body, link, principal_id, workspace_id, roles):
    if kind not in KINDS:
        raise Invalid(f"kind must be one of {', '.join(KINDS)}")
    if severity not in SEVERITIES:
        raise Invalid(f"severity must be one of {', '.join(SEVERITIES)}")
    if link is not None and (
        not isinstance(link, str)
        or not _LINK.match(link)
        or link.startswith("//")
        or ".." in link
    ):
        raise Invalid(
            "link must be a page of the Coordinator, such as /admin?tab=nodes"
        )
    audiences = [a for a in (principal_id, workspace_id, roles) if a is not None]
    if len(audiences) != 1:
        raise Invalid("name exactly one of principal_id, workspace_id and roles")
    if principal_id is not None:
        principal_id = tenancy._check_id(principal_id, "prn", "principal_id")
    if workspace_id is not None:
        workspace_id = tenancy._check_id(workspace_id, "wsp", "workspace_id")
    if roles is not None:
        roles = sorted(set(roles)) if isinstance(roles, (list, tuple, set)) else None
        if not roles or any(r not in tenancy.TENANT_ROLES for r in roles):
            raise Invalid(
                f"roles must be tenant roles: {', '.join(tenancy.TENANT_ROLES)}"
            )
    return (
        _text(title, 200, "title", required=True),
        _text(body, 4000, "body", required=False, one_line=False),
        principal_id,
        workspace_id,
        roles,
    )


_INSERT = (
    "INSERT INTO nettrades_notification (notification_id, principal_id,"
    " workspace_id, roles, kind, severity, title, body, link)"
    " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)"
)


async def _write(cur, notification_id: str, args: tuple) -> None:
    await cur.execute(_INSERT, args)
    for tell in _followers:
        await tell(cur, notification_id)


async def notify(
    target,
    *,
    kind: str,
    title: str,
    body: str = "",
    severity: str = "info",
    link: Optional[str] = None,
    principal_id: Optional[str] = None,
    workspace_id: Optional[str] = None,
    roles: Optional[Iterable[str]] = None,
) -> str:
    """Write one notification; target is a cursor (the caller's transaction)
    or a pool. Returns its ID."""
    title, body, principal_id, workspace_id, roles = _checked(
        kind,
        severity,
        title,
        body,
        link,
        principal_id,
        workspace_id,
        list(roles) if roles is not None else None,
    )
    notification_id = tenancy.new_id("ntf")
    args = (
        notification_id,
        principal_id,
        workspace_id,
        roles,
        kind,
        severity,
        title,
        body,
        link,
    )
    if hasattr(target, "fetchone"):  # a cursor: the caller's transaction
        await _write(target, notification_id, args)
    else:
        async with target.connection() as conn, conn.transaction():
            async with conn.cursor() as cur:
                await _write(cur, notification_id, args)
    _logger.info("notification %s (%s) written", notification_id, kind)
    return notification_id


# -----------------------------------------------------------------------------
# Reading
# -----------------------------------------------------------------------------
_COLUMNS = (
    "n.notification_id, n.kind, n.severity, n.title, n.body, n.link,"
    " n.created_at, n.principal_id, n.workspace_id, n.roles"
)


def public(row: dict) -> dict:
    out = {
        k: (v.isoformat() if isinstance(v, dt.datetime) else v) for k, v in row.items()
    }
    out["read"] = row.get("read_at") is not None
    return out


async def _membership(cur, principal_id: str):
    await cur.execute(
        "SELECT disabled_at FROM nettrades_principal WHERE principal_id = %s",
        (principal_id,),
    )
    p = await cur.fetchone()
    if p is None or p["disabled_at"] is not None:
        return None, [], []
    await cur.execute(
        "SELECT workspace_id FROM nettrades_workspace_access"
        " WHERE principal_id = %s ORDER BY workspace_id",
        (principal_id,),
    )
    workspaces = [r["workspace_id"] for r in await cur.fetchall()]
    await cur.execute(
        "SELECT role FROM nettrades_tenant_role WHERE principal_id = %s",
        (principal_id,),
    )
    roles = sorted(r["role"] for r in await cur.fetchall())
    return p, workspaces, list(tenancy.TENANT_ROLES) if "owner" in roles else roles


async def list_for(
    pool, principal_id: str, *, unread_only: bool = False, limit: int = 50
) -> list[dict]:
    """The notifications principal_id may see, newest first."""
    principal_id = tenancy._check_id(principal_id, "prn", "principal_id")
    if not isinstance(limit, int) or not 1 <= limit <= MAX_LIST:
        raise Invalid(f"limit must be from 1 to {MAX_LIST}")
    unread = " AND r.read_at IS NULL" if unread_only else ""
    read_join = (
        " LEFT JOIN nettrades_notification_read r ON r.notification_id ="
        " n.notification_id AND r.principal_id = %s"
    )
    found: list[dict] = []
    async with pool.connection() as conn:
        # Each block is its own transaction, so the workspace scope set by
        # SET LOCAL below ends with the workspace it was set for.
        async with conn.transaction():
            async with conn.cursor(row_factory=dict_row) as cur:
                p, workspaces, roles = await _membership(cur, principal_id)
                if p is None:
                    return []
                await cur.execute(
                    f"SELECT {_COLUMNS}, r.read_at FROM nettrades_notification n"
                    f"{read_join} WHERE (n.principal_id = %s OR n.roles && %s::text[])"
                    f"{unread} ORDER BY n.created_at DESC LIMIT %s",
                    (principal_id, principal_id, roles, limit),
                )
                found += await cur.fetchall()
        # A workspace's notifications are read under its scope, so Row-Level
        # Security decides what this principal's membership shows.
        for ws in workspaces:
            async with conn.transaction():
                async with tenancy.workspace_scope(conn, ws):
                    async with conn.cursor(row_factory=dict_row) as cur:
                        await cur.execute(
                            f"SELECT {_COLUMNS}, r.read_at FROM nettrades_notification n"
                            f"{read_join} WHERE n.workspace_id IS NOT NULL{unread}"
                            " ORDER BY n.created_at DESC LIMIT %s",
                            (principal_id, limit),
                        )
                        found += await cur.fetchall()
    found.sort(key=lambda r: (r["created_at"], r["notification_id"]), reverse=True)
    return found[:limit]


_UNREAD = """
WITH me AS (
    SELECT CASE WHEN bool_or(role = 'owner') THEN %(every)s::text[]
                ELSE coalesce(array_agg(role), '{}') END AS roles
      FROM nettrades_tenant_role WHERE principal_id = %(who)s)
SELECT count(*) FROM (
    (SELECT 1 FROM nettrades_notification n
      WHERE n.principal_id = %(who)s AND NOT {read} LIMIT %(most)s)
    UNION ALL
    (SELECT 1 FROM nettrades_notification n
      WHERE n.workspace_id IN (SELECT workspace_id
                FROM nettrades_workspace_access WHERE principal_id = %(who)s)
        AND NOT {read} LIMIT %(most)s)
    UNION ALL
    (SELECT 1 FROM nettrades_notification n
      WHERE n.roles && (SELECT roles FROM me) AND NOT {read} LIMIT %(most)s)) new
WHERE EXISTS (SELECT 1 FROM nettrades_principal
               WHERE principal_id = %(who)s AND disabled_at IS NULL)
""".replace(
    "{read}",
    "EXISTS (SELECT 1 FROM nettrades_notification_read r"
    " WHERE r.notification_id = n.notification_id AND r.principal_id = %(who)s)",
)


async def unread(pool, principal_id: str) -> int:
    """How many notifications are new to principal_id, up to MAX_COUNTED."""
    principal_id = tenancy._check_id(principal_id, "prn", "principal_id")
    async with pool.connection() as conn:
        cur = await conn.execute(
            _UNREAD,
            {
                "who": principal_id,
                "every": list(tenancy.TENANT_ROLES),
                "most": MAX_COUNTED,
            },
        )
        return min((await cur.fetchone())[0], MAX_COUNTED)


async def _visible(cur, principal_id: str, notification_id: str) -> bool:
    p, workspaces, roles = await _membership(cur, principal_id)
    if p is None:
        return False
    await cur.execute(
        "SELECT 1 FROM nettrades_notification WHERE notification_id = %s AND ("
        " principal_id = %s OR workspace_id = ANY(%s::text[]) OR roles && %s::text[])",
        (notification_id, principal_id, workspaces, roles),
    )
    return await cur.fetchone() is not None


async def mark_read(pool, principal_id: str, notification_id: str) -> None:
    """Mark one notification read for this principal. Marking it again
    changes nothing. NotFound when the principal cannot see it."""
    principal_id = tenancy._check_id(principal_id, "prn", "principal_id")
    try:
        notification_id = tenancy._check_id(notification_id, "ntf", "notification_id")
    except tenancy.Invalid:
        raise NotFound("no such notification") from None
    async with pool.connection() as conn:
        async with conn.transaction():
            async with conn.cursor(row_factory=dict_row) as cur:
                if not await _visible(cur, principal_id, notification_id):
                    raise NotFound("no such notification")
                await cur.execute(
                    "INSERT INTO nettrades_notification_read (notification_id,"
                    " principal_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                    (notification_id, principal_id),
                )


async def mark_all_read(pool, principal_id: str) -> int:
    """Mark everything this principal can see read. Returns how many."""
    principal_id = tenancy._check_id(principal_id, "prn", "principal_id")
    async with pool.connection() as conn:
        async with conn.transaction():
            async with conn.cursor(row_factory=dict_row) as cur:
                p, workspaces, roles = await _membership(cur, principal_id)
                if p is None:
                    return 0
                await cur.execute(
                    "INSERT INTO nettrades_notification_read (notification_id,"
                    " principal_id) SELECT notification_id, %s"
                    " FROM nettrades_notification WHERE principal_id = %s"
                    " OR workspace_id = ANY(%s::text[]) OR roles && %s::text[]"
                    " ON CONFLICT DO NOTHING",
                    (principal_id, principal_id, workspaces, roles),
                )
                return cur.rowcount


async def prune(pool, *, days: int) -> int:
    """Delete notifications older than so many days, in short transactions,
    so that nobody waits however many there are. Returns how many."""
    deleted, portion = 0, 5000
    while True:
        async with pool.connection() as conn:
            cur = await conn.execute(
                "DELETE FROM nettrades_notification WHERE notification_id IN ("
                "SELECT notification_id FROM nettrades_notification"
                " WHERE created_at < now() - make_interval(days => %s) LIMIT %s)",
                (days, portion),
            )
        deleted += cur.rowcount
        if cur.rowcount < portion:
            break
    if deleted:
        _logger.info("%d notifications older than %d days deleted", deleted, days)
    return deleted


# -----------------------------------------------------------------------------
# NODE health
# -----------------------------------------------------------------------------
def _node_name(node) -> str:
    host = _text(getattr(node, "hostname", "") or "", 100, "hostname", required=False)
    return host or str(getattr(node, "node_id", "a NODE"))[:100]


async def node_offline(node) -> None:
    if _pool is None:
        return
    node_id = str(getattr(node, "node_id", ""))
    try:
        await notify(
            _pool,
            kind="node_offline",
            severity="warning",
            title=f"NODE {_node_name(node)} is offline",
            body=f"NODE {node_id[:100]} stopped answering its health checks.",
            link="/admin?tab=nodes",
            roles=OPERATORS,
        )
        _reported_offline.add(node_id)
    except Exception as e:  # a notification must never stop failover
        _logger.error("NODE offline notification not written: %s", type(e).__name__)


async def node_online(node) -> None:
    node_id = str(getattr(node, "node_id", ""))
    if _pool is None or node_id not in _reported_offline:
        return
    try:
        await notify(
            _pool,
            kind="node_online",
            title=f"NODE {_node_name(node)} is back online",
            body=f"NODE {node_id[:100]} answers its health checks again.",
            link="/admin?tab=nodes",
            roles=OPERATORS,
        )
        _reported_offline.discard(node_id)
    except Exception as e:
        _logger.error("NODE online notification not written: %s", type(e).__name__)


def watch_node_health(monitor) -> None:
    """Register the NODE health callbacks, once per process."""
    global _watching
    if _watching:
        return
    monitor.on_node_unhealthy(node_offline)
    monitor.on_node_healthy(node_online)
    _watching = True
