# =============================================================================
# FILE: src/core/mail.py
# PURPOSE:
#   Notifications by e-mail, through the organisation's own mail server (#624).
#
#   OFF AT FIRST. An administrator enters the server; until then nothing is
#   queued and nothing leaves. The Connector Gateway speaks to the server
#   (adapters/smtp.py). The password is in OpenBao, where only the gateway can
#   read it: this service writes it and can't read it again. So another address
#   needs the password again. In 100% Sovereign AI only a server on the
#   organisation's own computers is used.
#
#   WHAT IS IN A MAIL. The title of the notification and a link to the platform.
#   Not its text, and nothing of a document or a conversation.
#
#   WHO GETS ONE. Whoever can see the notification, chose its kind, has an
#   account that is open, and hasn't read it on a page meanwhile. A mail waits
#   WAIT seconds, so somebody who is at the page isn't written to. The address
#   is the one of the person's invitation: the sign-in service confirmed it, or
#   an administrator gave the person a link for it.
#
#   NEVER TWICE. notify() queues one run for each notification, in its own
#   transaction. The run takes the people in portions. It writes a row of
#   nettrades_mail_sent for each, commits, and only then sends. What the server
#   has certainly not taken loses its row and is tried again; when nobody knows,
#   the row stays and the person sees the notification on the page.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import hashlib
import logging
import os
import re
from dataclasses import dataclass
from typing import Any, Optional
from urllib.parse import urlsplit

from psycopg.rows import dict_row

import connections
import jobs
import notifications
import operational_mode
import tenancy

_logger = logging.getLogger(__name__)

NAME = "nettrades-mail"  # of the access in OpenBao
JOB = "mail.send"
WAIT = 60  # seconds
PORTION = 50  # adapters/smtp.py takes no more at a time
PORTS = (25, 465, 587, 2525)
SECURITY = {"starttls": "smtp", "tls": "smtps"}  # the scheme for the gateway

_HOST = re.compile(r"[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?")
_ADDRESS = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@[A-Za-z0-9.-]{1,189}")


@dataclass(frozen=True)
class Kind:
    about: str
    roles: Optional[tuple]  # who gets them at all; None: everybody
    at_first: bool = True  # by e-mail, as long as a person hasn't chosen


_OPERATORS, _ADMINS = notifications.OPERATORS, ("admin",)
KINDS = {
    "review_asked": Kind("A colleague asks for my answer", None),
    "review_answered": Kind("An expert has answered my question", None),
    "key_ending": Kind("An API key ends soon", None),
    "security": Kind("Who may read what, and other matters of security", None),
    "review_unanswered": Kind("A question to the experts has no answer", _ADMINS),
    "alert": Kind("The monitoring found something wrong", _OPERATORS),
    "alert_over": Kind("An alert of the monitoring is over", _OPERATORS, False),
    "node_offline": Kind("A computer is offline", _OPERATORS),
    "node_online": Kind("A computer is back online", _OPERATORS, False),
    "failover": Kind("Another computer has taken over", _OPERATORS),
    "provider_failed": Kind("An inference provider failed its test", _OPERATORS),
    "job_failed": Kind("A background job failed", _OPERATORS),
    "mode_changed": Kind("The operational mode was changed", _OPERATORS),
    "connection": Kind("A business system doesn't answer, or its key ends", _ADMINS),
    "update": Kind("Updates of the Coordinator", _ADMINS),
    "fairness_failed": Kind("A model doesn't treat everybody alike", _ADMINS),
    "conversation_rules": Kind(
        "More conversations will be deleted", ("admin", "auditor")
    ),
    "join_asked": Kind("Somebody asks to join", _ADMINS),
    "training": Kind("The training of a model ended", _ADMINS),
    "invitation_accepted": Kind(
        "Somebody signed in for the first time", _ADMINS, False
    ),
}
AT_FIRST = [name for name, kind in KINDS.items() if kind.at_first]


def _none() -> connections.NotFound:
    return connections.NotFound("no mail server is set up")


# -----------------------------------------------------------------------------
# The mail server
# -----------------------------------------------------------------------------
_COLUMNS = (
    "host, port, security, username, place, sender, sender_name, enabled, status,"
    " last_test_at, last_test_error, last_test_step, changed_by, changed_at"
)


async def _read(cur, *, lock: bool = False) -> Optional[dict]:
    await cur.execute(
        f"SELECT {_COLUMNS} FROM nettrades_mail_server{' FOR UPDATE' if lock else ''}"
    )
    return await cur.fetchone()


async def server(pool) -> Optional[dict]:
    """The server as it is set up, never its password. None: there is none."""
    async with pool.connection() as conn:
        return await _read(conn.cursor(row_factory=dict_row))


def _address(value: Any, what: str) -> str:
    if not isinstance(value, str) or not _ADDRESS.fullmatch(value.strip()):
        raise connections.Invalid(f"{what} must be an e-mail address")
    return value.strip()


def _sender(spec: dict) -> dict:
    if not isinstance(spec.get("enabled"), bool):
        raise connections.Invalid("enabled must be true or false")
    name = connections._text(
        spec.get("sender_name") or "", "sender_name", 100, empty=True
    )
    return {
        "sender": _address(spec.get("sender"), "sender"),
        "sender_name": name,
        "enabled": spec["enabled"],
    }


def _access(spec: dict) -> dict:
    """The address with the password, as the gateway takes it."""
    host, port = spec.get("host"), spec.get("port")
    if not isinstance(host, str) or not _HOST.fullmatch(host.strip()):
        raise connections.Invalid("host must be the name of the mail server")
    if type(port) is not int or port not in PORTS:
        raise connections.Invalid(f"port must be one of {', '.join(map(str, PORTS))}")
    if spec.get("security") not in SECURITY:
        raise connections.Invalid(f"security must be one of {', '.join(SECURITY)}")
    password = spec.get("password") or ""
    if not isinstance(password, str) or len(password) > 4096:
        raise connections.Invalid("password must be a text of up to 4096 characters")
    user = connections._text(spec.get("username") or "", "username", 320, empty=True)
    if bool(user) != bool(password):
        raise connections.Invalid("give a user name and a password, or neither")
    return {
        "kind": "smtp",
        "endpoint": f"{SECURITY[spec['security']]}://{host.strip().lower()}:{port}",
        "user": user,
        "api_key": password,
        "ca": connections.certificate(spec.get("ca")),
    }


def _rules(row: dict) -> dict:
    return {k: row[k] for k in ("enabled", "sender", "sender_name")}


async def connect(pool, spec: Any, *, changed_by: str) -> dict:
    """Enter the mail server, or another one or another password. It is tried
    first, and the one from before stays in use when that fails."""
    store, gateway = connections._ready()
    if not isinstance(spec, dict):
        raise connections.Invalid("the mail server must be an object")
    access, sender = _access(spec), _sender(spec)
    place = spec.get("place")
    if place not in connections.PLACES:
        raise connections.Invalid(
            f"place must be one of {', '.join(connections.PLACES)}"
        )
    await connections._allowed_place(pool, place)
    await connections._tried(pool, store, gateway, access, place, changed_by)
    await store.put(NAME, "access", access)
    await store.put(NAME, "rules", sender)
    at = urlsplit(access["endpoint"])
    async with pool.connection() as conn, conn.transaction():
        cur = conn.cursor(row_factory=dict_row)
        await cur.execute(
            "INSERT INTO nettrades_mail_server (host, port, security, username, place,"
            " sender, sender_name, enabled, last_test_at, changed_by)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, now(), %s)"
            " ON CONFLICT (only_one) DO UPDATE SET host = excluded.host,"
            " port = excluded.port, security = excluded.security,"
            " username = excluded.username, place = excluded.place,"
            " sender = excluded.sender, sender_name = excluded.sender_name,"
            " enabled = excluded.enabled, status = 'ok', last_test_error = '',"
            " last_test_step = '', last_test_at = now(), changed_by = excluded.changed_by,"
            f" changed_at = now() RETURNING {_COLUMNS}",
            (at.hostname, at.port, spec["security"], access["user"], place)
            + (sender["sender"], sender["sender_name"], sender["enabled"], changed_by),
        )
        row = await cur.fetchone()
        detail = {k: row[k] for k in ("host", "port", "security", "place")}
        await connections._record(
            cur, "mail_server", NAME, detail | _rules(row), changed_by
        )
    return row


async def change(pool, spec: Any, *, changed_by: str) -> dict:
    """The sender, and whether mails are sent. That needs no password."""
    store, _ = connections._ready()
    if not isinstance(spec, dict):
        raise connections.Invalid("the change must be an object")
    new = _sender(spec)
    if await server(pool) is None:
        raise _none()
    await store.put(NAME, "rules", new)
    async with pool.connection() as conn, conn.transaction():
        cur = conn.cursor(row_factory=dict_row)
        old = await _read(cur, lock=True)
        if old is None:
            raise _none()
        await cur.execute(
            "UPDATE nettrades_mail_server SET sender = %s, sender_name = %s,"
            " enabled = %s, changed_by = %s, changed_at = now()"
            f" RETURNING {_COLUMNS}",
            (new["sender"], new["sender_name"], new["enabled"], changed_by),
        )
        row = await cur.fetchone()
        differs = {k: v for k, v in new.items() if old[k] != v}
        if differs:
            await connections._record(cur, "mail_change", NAME, differs, changed_by)
    return row


async def remove(pool, *, changed_by: str) -> None:
    """Forget the server and its password."""
    store, _ = connections._ready()
    async with pool.connection() as conn, conn.transaction():
        cur = conn.cursor(row_factory=dict_row)
        await cur.execute("DELETE FROM nettrades_mail_server")
        if not cur.rowcount:
            raise _none()
        await connections._record(cur, "mail_remove", NAME, {}, changed_by)
    await connections._forget(store, NAME)


# -----------------------------------------------------------------------------
# What a person wants by e-mail
# -----------------------------------------------------------------------------
_EMAIL = (
    "(SELECT i.email FROM nettrades_invitation i WHERE i.accepted_by ="
    " {who} ORDER BY i.accepted_at DESC LIMIT 1)"
)


async def address_of(pool, principal_id: str) -> Optional[str]:
    async with pool.connection() as conn:
        cur = await conn.execute(
            f"SELECT {_EMAIL.format(who='%s')} AS email", (principal_id,)
        )
        return (await cur.fetchone())[0]


async def choice(pool, principal_id: str, roles) -> dict:
    """{"on": whether mails are sent at all, "address", "kinds": [{"kind",
    "about", "wanted"}]}: only the kinds that somebody with these roles gets."""
    row = await server(pool)
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT kinds FROM nettrades_mail_choice WHERE principal_id = %s",
            (principal_id,),
        )
        found = await cur.fetchone()
    wanted = found[0] if found else AT_FIRST
    mine = {"owner"} & set(roles)
    return {
        "on": bool(row and row["enabled"]),
        "address": await address_of(pool, principal_id),
        "kinds": [
            {"kind": name, "about": kind.about, "wanted": name in wanted}
            for name, kind in KINDS.items()
            if kind.roles is None or mine or set(kind.roles) & set(roles)
        ],
    }


async def choose(pool, principal_id: str, kinds: Any) -> None:
    if not isinstance(kinds, list) or any(k not in KINDS for k in kinds):
        raise connections.Invalid(f"kinds must be some of {', '.join(KINDS)}")
    async with pool.connection() as conn:
        await conn.execute(
            "INSERT INTO nettrades_mail_choice (principal_id, kinds) VALUES (%s, %s)"
            " ON CONFLICT (principal_id) DO UPDATE SET kinds = excluded.kinds,"
            " changed_at = now()",
            (principal_id, sorted(set(kinds))),
        )


# -----------------------------------------------------------------------------
# Sending
# -----------------------------------------------------------------------------
def _web() -> str:
    return os.environ.get("NETTRADES_WEB_URL", "").strip().rstrip("/")


def _mail(mail_id: str, to: str, title: str, link: Optional[str]) -> dict:
    """What is sent. The text of a notification can hold more than its title,
    so it is read on the platform."""
    lines = [title, ""]
    if _web():
        lines += [f"Read more: {_web()}{link or '/chat'}", ""]
    lines += [
        "--",
        "NETTRADES sent this because you get this kind of notification by e-mail.",
        "You choose which ones under the bell, on every page.",
    ]
    return {"id": mail_id, "to": to, "subject": title, "text": "\n".join(lines) + "\n"}


def _mail_id(notification_id: str, principal_id: str) -> str:
    """The same for the same mail. It doesn't tell who a person is."""
    who = hashlib.sha256(f"{notification_id} {principal_id}".encode()).hexdigest()
    return f"{notification_id}.{who[:24]}"


def _leaving(pool, row: dict, purpose: str, by: str):
    """Around what goes to the mail server."""
    endpoint = f"smtp://{row['host']}:{row['port']}"
    there = {"name": NAME, "endpoint": endpoint, "place": row["place"]}
    return connections.to_system(pool, there, purpose, by)


async def _how_it_is(pool, error: str, step: str = "") -> None:
    """Whether the server works, for the screen."""
    async with pool.connection() as conn:
        await conn.execute(
            "UPDATE nettrades_mail_server SET status = %(status)s,"
            " last_test_error = %(error)s, last_test_step = %(step)s,"
            " last_test_at = now() WHERE status <> %(status)s"
            " OR last_test_error <> %(error)s OR last_test_step <> %(step)s",
            {"status": "failed" if error else "ok", "error": error, "step": step},
        )


async def test(pool, principal_id: Optional[str], *, changed_by: str) -> dict:
    """Send a message to the person who asks, and to nobody else."""
    store, gateway = connections._ready()
    row = await server(pool)
    if row is None:
        raise _none()
    to = principal_id and await address_of(pool, principal_id)
    if not to:
        raise connections.Refused("there is no e-mail address of yours to send it to")
    if not row["enabled"]:
        raise connections.Refused("e-mail is switched off")
    await connections._allowed_place(pool, row["place"])
    await store.put(NAME, "rules", _rules(row))
    mail_id = _mail_id(tenancy.new_id("ntf"), principal_id)
    mail = _mail(mail_id, to, "A test message from NETTRADES", None)
    error = step = ""
    async with _leaving(pool, row, "mail.test", changed_by) as left:
        left.records = 1
        try:
            said = (await gateway.send(NAME, [mail])).get(mail_id)
            if said != "sent":
                error = {
                    "refused": f"the mail server doesn't take mails for {to}",
                    "later": "the mail server asks to try again later",
                }.get(said, "the connection broke; look whether the message has come")
        except connections._Failed as e:
            error, step = str(e), e.step
        if error:
            left.result = "failed"
    await _how_it_is(pool, error, step)
    return {"to": to, "error": error}


async def _queue(cur, notification_id: str) -> None:
    """Called by notify(), in its transaction. Without a mail server it is one
    look at a table with one row."""
    await cur.execute("SELECT 1 FROM nettrades_mail_server WHERE enabled")
    if await cur.fetchone() is not None:
        await jobs.enqueue(
            cur,
            JOB,
            {"notification_id": notification_id},
            key=notification_id,
            delay_seconds=WAIT,
        )


notifications.follow(_queue)

# Who can see it: one person, the members of a workspace, or those with one of
# the roles; an owner has every role. A step reads the next PORTION of them after
# {after} from an index, however many there are, and claims those who want it.
_CLAIM = f"""
WITH n AS MATERIALIZED (
    SELECT * FROM nettrades_notification WHERE notification_id = %(id)s
), next AS MATERIALIZED (
    SELECT principal_id FROM (
        (SELECT principal_id FROM n WHERE principal_id > %(after)s)
        UNION ALL
        (SELECT m.principal_id FROM nettrades_workspace_access m
          WHERE (SELECT workspace_id IS NOT NULL FROM n)
            AND m.workspace_id = (SELECT workspace_id FROM n)
            AND m.principal_id > %(after)s
          ORDER BY m.principal_id LIMIT %(portion)s)
        UNION ALL
        (SELECT DISTINCT r.principal_id FROM n
          CROSS JOIN unnest(CASE WHEN n.roles IS NOT NULL
                            THEN n.roles || ARRAY['owner'] END) AS one(role)
          CROSS JOIN LATERAL (SELECT t.principal_id FROM nettrades_tenant_role t
               WHERE t.role = one.role AND t.principal_id > %(after)s
               ORDER BY t.principal_id LIMIT %(portion)s) r
          ORDER BY r.principal_id LIMIT %(portion)s)) audience
), chosen AS (
    SELECT p.principal_id, {_EMAIL.format(who='p.principal_id')} AS email
      FROM next JOIN nettrades_principal p USING (principal_id)
      LEFT JOIN nettrades_mail_choice c USING (principal_id)
     WHERE p.disabled_at IS NULL AND p.kind = 'user'
       AND %(kind)s = ANY(coalesce(c.kinds, %(at_first)s::text[]))
       AND NOT EXISTS (SELECT 1 FROM nettrades_notification_read d
            WHERE d.notification_id = %(id)s AND d.principal_id = p.principal_id)
), claimed AS (
    INSERT INTO nettrades_mail_sent (notification_id, principal_id)
    SELECT %(id)s, principal_id FROM chosen WHERE email IS NOT NULL
    ON CONFLICT DO NOTHING RETURNING principal_id
)
SELECT next.principal_id, chosen.email, claimed.principal_id IS NOT NULL AS mine
  FROM next LEFT JOIN chosen USING (principal_id)
       LEFT JOIN claimed USING (principal_id) ORDER BY next.principal_id
"""


async def _settle(pool, notification_id: str, became: dict[str, str]) -> None:
    """became: {principal: sent, refused, later or unknown}"""
    by = {s: [w for w, b in became.items() if b == s] for s in set(became.values())}
    async with pool.connection() as conn, conn.transaction():
        for state in ("sent", "refused"):
            if by.get(state):
                await conn.execute(
                    "UPDATE nettrades_mail_sent SET state = %s, at = now()"
                    " WHERE notification_id = %s AND principal_id = ANY(%s)",
                    (state, notification_id, by[state]),
                )
        if by.get("later"):
            await conn.execute(
                "DELETE FROM nettrades_mail_sent WHERE notification_id = %s"
                " AND principal_id = ANY(%s) AND state = 'sending'",
                (notification_id, by["later"]),
            )


@jobs.job(JOB, "Sends a notification by e-mail", timeout=3600, attempts=8)
async def _send(work: jobs.Work) -> None:
    pool, notification_id = work.pool, work.payload["notification_id"]
    async with pool.connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        await cur.execute(
            "SELECT kind, title, link FROM nettrades_notification"
            " WHERE notification_id = %s",
            (notification_id,),
        )
        said, row = await cur.fetchone(), await _read(cur)
    if said is None or row is None or not row["enabled"]:
        return  # deleted, or switched off meanwhile
    try:
        await connections._allowed_place(pool, row["place"])
    except connections.Refused:
        return  # the mode has changed since the server was entered
    _, gateway = connections._ready()
    after, later = "", False
    while True:
        async with pool.connection() as conn, conn.transaction():
            cur = conn.cursor(row_factory=dict_row)
            await cur.execute(
                _CLAIM,
                {
                    "id": notification_id,
                    "kind": said["kind"],
                    "at_first": AT_FIRST,
                    "after": after,
                    "portion": PORTION,
                },
            )
            found = await cur.fetchall()
        if not found:
            break
        after = found[-1]["principal_id"]
        mine = {
            _mail_id(notification_id, p["principal_id"]): p for p in found if p["mine"]
        }
        if not mine:
            continue
        mails = [
            _mail(mail_id, p["email"], said["title"], said["link"])
            for mail_id, p in mine.items()
        ]
        error = step = ""
        async with _leaving(pool, row, JOB, "system") as left:
            left.records = len(mails)
            try:
                became = await gateway.send(NAME, mails)
            except connections.NoAnswer as e:
                became, error = {}, str(e)
            except (connections.Unavailable, connections._Failed) as e:
                became, error = dict.fromkeys(mine, "later"), str(e)
                step = getattr(e, "step", "")
            if error:
                left.result = "failed"
        became = {
            p["principal_id"]: became.get(mail_id, "unknown")
            for mail_id, p in mine.items()
        }
        await _settle(pool, notification_id, became)
        await _how_it_is(pool, error, step)
        if error:
            raise jobs.JobFailed(error)
        later = later or "later" in became.values()
    if later:
        raise jobs.JobFailed("the mail server asks to try some mails again later")
