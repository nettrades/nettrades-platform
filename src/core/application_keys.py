# =============================================================================
# FILE: src/core/application_keys.py
# PURPOSE:
#   Application keys for the Coordinator's public API (issue #179; ADR-044
#   decisions 1, 3 and 5), on the tables of migration 0013.
#
#   A script, a service or another application calls the Coordinator's public
#   routes with a key of its own, in place of the shared service key:
#
#     - A key is "ntk_c_" + base64url(32 random bytes), 49 characters. "ntk_"
#       is ADR-044's prefix; "c_" says the Coordinator issued it, so people
#       and secret scanners can tell it from a NODE key ("ntk_" alone, #178).
#       No key works at both: a NODE never accepts this form, and the
#       Coordinator accepts only this form.
#     - The key is returned once, by create(), and never stored or logged.
#       The database keeps its SHA-256 hash and its last 4 characters.
#     - Each key has one owner (a principal: a user, or a service account for
#       machines), one workspace, its scopes, an optional expiry and optional
#       request quotas per minute and per day (UTC).
#     - Scopes: inference, models:read, agents, review, mcp (the MCP server,
#       mcp_server.py) and documents:read (its search). Administration is
#       never one of them: administration routes refuse every application
#       key (identity.access and middleware.auth).
#
#   authenticate() decides, for one request, in this order:
#     1. the key must have the right form and be known, not revoked, not
#        expired; its owner must be enabled and still a member of the key's
#        workspace, and the workspace not archived. Any of these failing is
#        Refused(401), with no hint which one, so a caller cannot probe keys;
#     2. the route's scope must be among the key's scopes, else Refused(403);
#     3. the quotas: one UPDATE checks both windows and counts the request,
#        so two requests at once can't both take the last one. Over a quota
#        is OverQuota, with the seconds until that window ends (429 and
#        Retry-After).
#
#   A website that has visitors of its own asks with one key and names each
#   visitor in a header (VISITOR_HEADER in identity/access.py). Its key can have
#   a limit for each visitor, next to that for all of them (#843). Such a key is
#   refused without a visitor, so a website that forgets the name is noticed at
#   once. The name is kept as an HMAC that only the key itself can make.
#
#   Revoking: the owner or an administrator revokes a key at any time. When
#   an owner is disabled (tenancy.disable_principal) or leaves a workspace
#   (tenancy.remove_member), the keys concerned are revoked in the same
#   transaction. Revoking cannot be undone; a new key is made instead.
#
#   An administrator decides for how long a key may last (setting
#   keys.max_days) and whether people make keys for themselves
#   (keys.people_may_make). A key that is made without an end gets the longest
#   time allowed. Before a key ends, the job keys.ending tells its owner, or the
#   administrators when the owner is a service account.
#
#   Every change writes one row to nettrades_application_key_change in the
#   same transaction. No change record holds the key or its hash.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import hmac
import json
import logging
import re
import secrets
from dataclasses import dataclass
from typing import Any, Optional

from psycopg.rows import dict_row

import jobs
import notifications
import settings
import tenancy
from identity import leavers

_logger = logging.getLogger(__name__)

PREFIX = "ntk_c_"
SCOPES = ("inference", "models:read", "agents", "review", "mcp", "documents:read")
MAX_NAME = 100
MAX_DAYS = 3650  # ten years
MAX_PER_MINUTE = 1_000_000
MAX_PER_DAY = 100_000_000
MAX_FOUND = 100
# A search takes at most so many keys of each index.
MANY = 2000
# An owner is told so many days before the end, or for a key that lasts only
# some days, when a quarter of its time is left.
WARN_DAYS = 14

_KEY = re.compile(r"^ntk_c_[A-Za-z0-9_-]{43}$")
_VISITOR = re.compile(r"[!-~]{1,200}")
# The list of models is the same for every visitor, so a website may ask for it
# without one. Answers to reviews come from its own staff.
WITHOUT_VISITOR = ("models:read", "review")

# Columns a list or a lookup returns: never the hash, never the counters'
# internals beyond what an owner needs.
_PUBLIC = (
    "k.key_id, k.name, k.last4, k.principal_id, k.workspace_id, k.scopes,"
    " k.expires_at, k.quota_per_minute, k.quota_per_day, k.visitor_per_minute,"
    " k.visitor_per_day, k.total_requests,"
    " k.last_used_at, k.created_by, k.created_at, k.revoked_at, k.revoked_by,"
    " k.revoked_reason"
)


# -----------------------------------------------------------------------------
# Errors
# -----------------------------------------------------------------------------
class ApplicationKeyError(Exception):
    """Base class; the message is safe to show."""


class Invalid(ApplicationKeyError):
    """A value is not valid (422)."""


class NotFound(ApplicationKeyError):
    """No such key, principal or workspace (404)."""


class Refused(ApplicationKeyError):
    """The key may not be used for this request. status is 401 or 403."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class OverQuota(ApplicationKeyError):
    """A quota is used up; retry_after is the seconds until it resets."""

    def __init__(self, which: str, retry_after: int, whose: str = "key"):
        super().__init__(f"the {whose}'s quota per {which} is used up")
        self.which = which
        self.retry_after = retry_after


# -----------------------------------------------------------------------------
# The key itself
# -----------------------------------------------------------------------------
def new_key() -> str:
    """A new key: PREFIX and base64url of 32 random bytes, no padding."""
    raw = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=")
    return PREFIX + raw.decode("ascii")


def looks_like_key(value: Any) -> bool:
    """True when value starts like a Coordinator application key. Used to
    route a presented credential: the full check is authenticate()."""
    return isinstance(value, str) and value.startswith(PREFIX)


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode("ascii")).hexdigest()


@dataclass(frozen=True)
class KeyCaller:
    """Who a valid key speaks for, for one request."""

    key_id: str
    principal_id: str
    workspace_id: str
    scopes: tuple


# -----------------------------------------------------------------------------
# Checks
# -----------------------------------------------------------------------------
def _name(value: Any) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > MAX_NAME:
        raise Invalid(f"the name must be text of 1 to {MAX_NAME} characters")
    return value.strip()


def _scopes(value: Any) -> list:
    if not isinstance(value, (list, tuple)) or not value:
        raise Invalid(f"scopes must be a list of one or more of {', '.join(SCOPES)}")
    out = []
    for s in value:
        if s not in SCOPES:
            raise Invalid(f"unknown scope {s!r}; scopes are {', '.join(SCOPES)}")
        if s not in out:
            out.append(s)
    return out


def _optional_int(value: Any, what: str, high: int) -> Optional[int]:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= high:
        raise Invalid(f"{what} must be a whole number from 1 to {high}, or empty")
    return value


# -----------------------------------------------------------------------------
# Change records
# -----------------------------------------------------------------------------
async def _record(cur, key_id: str, action: str, detail: dict, changed_by: str):
    await cur.execute(
        "INSERT INTO nettrades_application_key_change (key_id, action, detail,"
        " changed_by) VALUES (%s, %s, %s, %s)",
        (key_id, action, json.dumps(detail), changed_by),
    )


# -----------------------------------------------------------------------------
# Create, list, revoke
# -----------------------------------------------------------------------------
async def create(
    pool,
    *,
    principal_id: str,
    workspace_id: Optional[str],
    name: Any,
    scopes: Any,
    expires_in_days: Any = None,
    quota_per_minute: Any = None,
    quota_per_day: Any = None,
    visitor_per_minute: Any = None,
    visitor_per_day: Any = None,
    created_by: str,
) -> tuple[str, dict]:
    """Make a key. Returns (the key, its record). The key is not kept: the
    caller shows it once.

    workspace_id None means the tenant's default workspace. The owner must
    be enabled and a member of the workspace, which must not be archived.
    """
    principal_id = tenancy._check_id(principal_id, "prn", "principal_id")
    if workspace_id is not None:
        workspace_id = tenancy._check_id(workspace_id, "wsp", "workspace_id")
    name = _name(name)
    scopes = _scopes(scopes)
    days = _optional_int(expires_in_days, "expires_in_days", MAX_DAYS)
    longest = await settings.value(pool, "keys.max_days")
    if longest and (days or 0) > longest:
        raise Invalid(f"a key may last {longest} days at most here")
    days = days or longest or None
    per_minute = _optional_int(quota_per_minute, "quota_per_minute", MAX_PER_MINUTE)
    per_day = _optional_int(quota_per_day, "quota_per_day", MAX_PER_DAY)
    each_minute = _optional_int(
        visitor_per_minute, "visitor_per_minute", MAX_PER_MINUTE
    )
    each_day = _optional_int(visitor_per_day, "visitor_per_day", MAX_PER_DAY)

    key = new_key()
    key_id = tenancy.new_id("key")
    async with pool.connection() as conn:
        async with conn.transaction():
            async with conn.cursor(row_factory=dict_row) as cur:
                if workspace_id is None:
                    await cur.execute(
                        "SELECT workspace_id FROM nettrades_workspace WHERE is_default"
                    )
                    row = await cur.fetchone()
                    if row is None:
                        raise NotFound("this Coordinator has no default workspace yet")
                    workspace_id = row["workspace_id"]
                await cur.execute(
                    "SELECT p.disabled_at, w.archived_at, m.principal_id AS member"
                    " FROM nettrades_principal p"
                    " CROSS JOIN nettrades_workspace w"
                    " LEFT JOIN nettrades_workspace_membership m"
                    "   ON m.workspace_id = w.workspace_id"
                    "  AND m.principal_id = p.principal_id"
                    " WHERE p.principal_id = %s AND w.workspace_id = %s",
                    (principal_id, workspace_id),
                )
                row = await cur.fetchone()
                if row is None:
                    raise NotFound("no such principal or workspace")
                if row["disabled_at"] is not None:
                    raise Invalid("the owner is disabled")
                if row["archived_at"] is not None:
                    raise Invalid("the workspace is archived")
                if row["member"] is None:
                    raise Invalid("the owner is not a member of the workspace")
                await cur.execute(
                    "INSERT INTO nettrades_application_key (key_id, key_hash, last4, name,"
                    " principal_id, workspace_id, scopes, expires_at, quota_per_minute,"
                    " quota_per_day, visitor_per_minute, visitor_per_day, created_by)"
                    " VALUES (%s, %s, %s, %s, %s, %s, %s,"
                    " CASE WHEN %s::int IS NULL THEN NULL"
                    "      ELSE now() + make_interval(days => %s::int) END,"
                    " %s, %s, %s, %s, %s)"
                    f" RETURNING {_PUBLIC.replace('k.', '')}",
                    (
                        key_id,
                        hash_key(key),
                        key[-4:],
                        name,
                        principal_id,
                        workspace_id,
                        scopes,
                        days,
                        days,
                        per_minute,
                        per_day,
                        each_minute,
                        each_day,
                        created_by,
                    ),
                )
                record = await cur.fetchone()
                await _record(
                    cur,
                    key_id,
                    "create",
                    {
                        "name": name,
                        "principal_id": principal_id,
                        "workspace_id": workspace_id,
                        "scopes": scopes,
                        "expires_in_days": days,
                        "quota_per_minute": per_minute,
                        "quota_per_day": per_day,
                        "visitor_per_minute": each_minute,
                        "visitor_per_day": each_day,
                    },
                    created_by,
                )
    _logger.info(
        "application key %s (…%s) created for %s by %s",
        key_id,
        key[-4:],
        principal_id,
        created_by,
    )
    return key, record


_WORD = re.compile(r"[^\W_]+")
_IN_USE = "k.revoked_at IS NULL AND (k.expires_at IS NULL OR k.expires_at > now())"
_BY_OWNER = (
    "SELECT k.key_id FROM nettrades_principal p"
    " JOIN nettrades_application_key k USING (principal_id)"
    " WHERE to_tsvector('simple', p.display_name) @@ to_tsquery('simple', %(words)s)"
    " AND p.kind = '{kind}' {who} LIMIT %(many)s"
)
_FOUND = (
    "WITH found AS ((SELECT k.key_id FROM nettrades_application_key k"
    " WHERE to_tsvector('simple', k.name) @@ to_tsquery('simple', %(words)s) {who}"
    " LIMIT %(many)s) UNION (SELECT k.key_id FROM nettrades_application_key k"
    " WHERE k.last4 = %(text)s {who} LIMIT %(many)s)"
    f" UNION ({_BY_OWNER.replace('{kind}', 'user')})"
    f" UNION ({_BY_OWNER.replace('{kind}', 'service_account')}))"
    " SELECT key_id, (SELECT count(*) >= %(many)s FROM found) AS many"
    " FROM found k WHERE true"
)
# Those that ended by a revocation and those that ended by their date: each has
# its own index.
_ENDED = (
    "SELECT key_id, false AS many FROM ((SELECT k.key_id FROM nettrades_application_key k"
    " WHERE k.revoked_at IS NOT NULL {who} {after} ORDER BY k.key_id DESC"
    " LIMIT %(limit)s) UNION ALL (SELECT k.key_id FROM nettrades_application_key k"
    " WHERE k.revoked_at IS NULL AND k.expires_at <= now() {who} {after}"
    " ORDER BY k.key_id DESC LIMIT %(limit)s)) k WHERE true"
)


async def find(
    pool,
    text: str = "",
    limit: int = 50,
    *,
    principal_id: Optional[str] = None,
    ended: bool = False,
    after: Optional[str] = None,
) -> list[dict]:
    """Up to limit keys, the newest first: those in use, or with ended those
    that are revoked or past their end. text: the start of any word of the
    key's name or its owner's, or the last four characters. principal_id: only
    this owner's. after: the ID of the last key of the page before. With the
    names of the owner and the workspace; never the hash. "many" in a row says
    that the text fits more keys than a search looks at, so that a longer one is
    needed."""
    text = text.strip()[:200]
    words = " & ".join(f"{w}:*" for w in _WORD.findall(text.lower()))
    who, page = "", ""
    if principal_id is not None:
        tenancy._check_id(principal_id, "prn", "principal_id")
        who = "AND k.principal_id = %(owner)s"
    if after is not None:
        tenancy._check_id(after, "key", "after")
        page = "AND k.key_id < %(after)s"
    if text:
        state = f"{who} AND {'NOT ' if ended else ''}({_IN_USE})"
        # Without a word in it, only the last four characters are looked at.
        picked = _FOUND.format(who=state)
    elif ended:
        picked = _ENDED.format(who=who, after=page)
    else:
        picked = (
            "SELECT k.key_id, false AS many FROM nettrades_application_key k"
            f" WHERE {_IN_USE} {who}"
        )
    async with pool.connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                f"WITH picked AS ({picked} {page} ORDER BY k.key_id DESC"
                f" LIMIT %(limit)s) SELECT {_PUBLIC}, p.display_name AS owner_name,"
                " p.kind AS owner_kind, w.name AS workspace_name,"
                " w.archived_at IS NOT NULL AS workspace_archived,"
                f" ({_IN_USE}) AS in_use, picked.many"
                " FROM picked JOIN nettrades_application_key k USING (key_id)"
                " JOIN nettrades_principal p ON p.principal_id = k.principal_id"
                " JOIN nettrades_workspace w ON w.workspace_id = k.workspace_id"
                " ORDER BY k.key_id DESC",
                {
                    "text": text,
                    "words": words,
                    "many": MANY,
                    "owner": principal_id,
                    "after": after,
                    "limit": max(1, min(limit, MAX_FOUND + 1)),
                },
                prepare=False,
            )
            return await cur.fetchall()


async def get(pool, key_id: str) -> dict:
    key_id = tenancy._check_id(key_id, "key", "key_id")
    async with pool.connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                f"SELECT {_PUBLIC} FROM nettrades_application_key k WHERE k.key_id = %s",
                (key_id,),
            )
            row = await cur.fetchone()
    if row is None:
        raise NotFound(f"no application key {key_id}")
    return row


async def revoke(
    pool,
    key_id: str,
    *,
    reason: Any = "",
    changed_by: str,
    owner: Optional[str] = None,
) -> dict:
    """Revoke one key. With owner set, only that principal's key may be
    revoked (a key of someone else's is NotFound, so nobody learns its ID
    exists). Revoking a revoked key changes nothing and records nothing."""
    key_id = tenancy._check_id(key_id, "key", "key_id")
    if not isinstance(reason, str) or len(reason) > 500:
        raise Invalid("the reason must be text of at most 500 characters")
    async with pool.connection() as conn:
        async with conn.transaction():
            async with conn.cursor(row_factory=dict_row) as cur:
                await cur.execute(
                    "SELECT principal_id, revoked_at FROM nettrades_application_key"
                    " WHERE key_id = %s FOR UPDATE",
                    (key_id,),
                )
                row = await cur.fetchone()
                if row is None or (owner is not None and row["principal_id"] != owner):
                    raise NotFound(f"no application key {key_id}")
                if row["revoked_at"] is None:
                    await cur.execute(
                        "UPDATE nettrades_application_key SET revoked_at = now(),"
                        " revoked_by = %s, revoked_reason = %s WHERE key_id = %s",
                        (changed_by, reason.strip(), key_id),
                    )
                    await _record(
                        cur, key_id, "revoke", {"reason": reason.strip()}, changed_by
                    )
                    _logger.warning(
                        "application key %s revoked by %s", key_id, changed_by
                    )
    return await get(pool, key_id)


async def revoke_for_principal(
    cur,
    principal_id: str,
    *,
    reason: str,
    changed_by: str,
    workspace_id: Optional[str] = None,
) -> int:
    """Revoke a principal's open keys (in one workspace, or all), with the
    caller's cursor and transaction. Used by tenancy when an owner is
    disabled or leaves a workspace. Returns how many were revoked."""
    sql = (
        "UPDATE nettrades_application_key SET revoked_at = now(), revoked_by = %s,"
        " revoked_reason = %s WHERE principal_id = %s AND revoked_at IS NULL"
    )
    args: tuple = (changed_by, reason, principal_id)
    if workspace_id is not None:
        sql += " AND workspace_id = %s"
        args += (workspace_id,)
    await cur.execute(sql + " RETURNING key_id", args)
    revoked = [
        r[0] if not isinstance(r, dict) else r["key_id"] for r in await cur.fetchall()
    ]
    for key_id in revoked:
        await _record(cur, key_id, "revoke", {"reason": reason}, changed_by)
    if revoked:
        _logger.warning(
            "%d application key(s) of %s revoked: %s",
            len(revoked),
            principal_id,
            reason,
        )
    return len(revoked)


# -----------------------------------------------------------------------------
# Before a key ends
# -----------------------------------------------------------------------------
_WARN = f"""
UPDATE nettrades_application_key k SET warned_at = now()
FROM nettrades_principal p
WHERE p.principal_id = k.principal_id AND k.key_id IN (
    SELECT key_id FROM nettrades_application_key
    WHERE revoked_at IS NULL AND warned_at IS NULL AND expires_at > now()
      AND expires_at < now() + interval '{WARN_DAYS} days'
      AND expires_at < now() + (expires_at - created_at) / 4
    ORDER BY expires_at LIMIT 500 FOR UPDATE SKIP LOCKED)
RETURNING k.name, k.last4, k.expires_at, k.principal_id, p.kind,
          p.display_name AS owner
"""


@jobs.job(
    "keys.ending",
    "Tells people before one of their API keys ends",
    every=6 * 3600,
)
async def _warn(work: jobs.Work) -> None:
    """Each key once. The mark and the notification are one transaction."""
    while True:
        async with work.pool.connection() as conn, conn.transaction():
            async with conn.cursor(row_factory=dict_row) as cur:
                await cur.execute(_WARN)
                ending = await cur.fetchall()
                for key in ending:
                    machine = key["kind"] == "service_account"
                    whose = f" of {key['owner']}" if machine else ""
                    await notifications.notify(
                        cur,
                        kind="key_ending",
                        severity="warning",
                        title=f"The API key “{key['name']}”{whose} ends on"
                        f" {key['expires_at']:%d %B %Y}",
                        body=f"It is the one that ends in {key['last4']}. Make a"
                        " new key and put it into the program that uses it before"
                        " that day.",
                        link="/admin?tab=keys" if machine else "/keys",
                        **(
                            {"roles": ["admin"]}
                            if machine
                            else {"principal_id": key["principal_id"]}
                        ),
                    )
        if not ending:
            return


# -----------------------------------------------------------------------------
# Checking a key for one request
# -----------------------------------------------------------------------------
_COUNT = """
UPDATE nettrades_application_key k SET
    minute_count = CASE WHEN k.minute_start = w.minute THEN k.minute_count + 1 ELSE 1 END,
    minute_start = w.minute,
    day_count    = CASE WHEN k.day_start = w.day THEN k.day_count + 1 ELSE 1 END,
    day_start    = w.day,
    total_requests = k.total_requests + 1,
    last_used_at = w.now
FROM (SELECT now() AS now,
             date_trunc('minute', now()) AS minute,
             date_trunc('day', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC' AS day) w
WHERE k.key_id = %s
  AND (k.quota_per_minute IS NULL OR k.minute_start IS DISTINCT FROM w.minute
       OR k.minute_count < k.quota_per_minute)
  AND (k.quota_per_day IS NULL OR k.day_start IS DISTINCT FROM w.day
       OR k.day_count < k.quota_per_day)
RETURNING k.key_id
"""


# The same for one visitor of a key, who may be new. A row comes back only when
# the visitor is within both limits, and only then is anything counted.
_COUNT_VISITOR = """
INSERT INTO nettrades_visitor AS v
       (key_id, visitor, minute_start, minute_count, day_start, day_count)
VALUES (%(key)s, %(visitor)s, %(minute)s, 1, %(day)s, 1)
ON CONFLICT (key_id, visitor) DO UPDATE SET
    minute_count = CASE WHEN v.minute_start = excluded.minute_start
                        THEN v.minute_count + 1 ELSE 1 END,
    minute_start = excluded.minute_start,
    day_count    = CASE WHEN v.day_start = excluded.day_start
                        THEN v.day_count + 1 ELSE 1 END,
    day_start    = excluded.day_start
WHERE (%(per_minute)s::int IS NULL OR v.minute_start <> excluded.minute_start
       OR v.minute_count < %(per_minute)s)
  AND (%(per_day)s::int IS NULL OR v.day_start <> excluded.day_start
       OR v.day_count < %(per_day)s)
RETURNING 1
"""


async def _count_visitor(cur, row: dict, presented: str, visitor: Any) -> None:
    """Counts the request for its visitor, or raises OverQuota or Invalid."""
    if not isinstance(visitor, str) or not _VISITOR.fullmatch(visitor):
        raise Invalid(
            "this key needs the header X-NETTRADES-Visitor: your own ID of the"
            " visitor who asks, 1 to 200 characters without spaces"
        )
    who = hmac.new(presented.encode("ascii"), visitor.encode("ascii"), "sha256")
    known = {"key": row["key_id"], "visitor": who.digest()}
    await cur.execute(
        _COUNT_VISITOR,
        {
            **known,
            "minute": row["this_minute"],
            "day": row["this_day"],
            "per_minute": row["visitor_per_minute"],
            "per_day": row["visitor_per_day"],
        },
    )
    if await cur.fetchone() is not None:
        return
    await cur.execute(
        "SELECT day_start = %(day)s AND day_count >= %(most)s AS day_full"
        " FROM nettrades_visitor WHERE key_id = %(key)s AND visitor = %(visitor)s",
        {**known, "day": row["this_day"], "most": row["visitor_per_day"]},
    )
    which = "day" if (await cur.fetchone())["day_full"] else "minute"
    raise OverQuota(which, _seconds_left(row["now"], which), "visitor")


@jobs.job("keys.visitors", "Forgets the visitors of the days before", every=3600)
async def _forget_visitors(work: jobs.Work) -> None:
    while True:
        async with work.pool.connection() as conn:
            gone = await conn.execute(
                "DELETE FROM nettrades_visitor WHERE (key_id, visitor) IN ("
                "SELECT key_id, visitor FROM nettrades_visitor WHERE day_start <"
                " date_trunc('day', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'"
                " LIMIT 5000 FOR UPDATE SKIP LOCKED)"
            )
        if gone.rowcount < 5000:
            return


def _seconds_left(now: dt.datetime, which: str) -> int:
    if which == "minute":
        end = now.replace(second=0, microsecond=0) + dt.timedelta(minutes=1)
    else:
        now = now.astimezone(dt.timezone.utc)
        end = now.replace(hour=0, minute=0, second=0, microsecond=0) + dt.timedelta(
            days=1
        )
    return max(1, int((end - now).total_seconds() + 0.999))


async def authenticate(
    pool, presented: Any, scope: str, visitor: Optional[str] = None
) -> KeyCaller:
    """The KeyCaller for a presented key and a route's scope, or Refused /
    OverQuota. The request is counted against the key's quotas, and against
    those of the visitor whom the caller names. Invalid: this key needs one."""
    if scope not in SCOPES:
        raise ValueError(f"unknown scope {scope!r}")
    if not isinstance(presented, str) or not _KEY.match(presented):
        raise Refused(401, "Unauthorized")
    async with pool.connection() as conn:
        async with conn.transaction():
            async with conn.cursor(row_factory=dict_row) as cur:
                await cur.execute(
                    "SELECT k.key_id, k.principal_id, k.workspace_id, k.scopes,"
                    " k.revoked_at, (k.expires_at IS NOT NULL AND k.expires_at <= now())"
                    " AS expired, p.disabled_at, w.archived_at,"
                    " m.principal_id AS member, k.quota_per_minute, k.minute_start,"
                    " k.minute_count, k.quota_per_day, k.day_start, k.day_count,"
                    " k.visitor_per_minute, k.visitor_per_day,"
                    " now() AS now, date_trunc('minute', now()) AS this_minute,"
                    " date_trunc('day', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'"
                    " AS this_day"
                    " FROM nettrades_application_key k"
                    " JOIN nettrades_principal p ON p.principal_id = k.principal_id"
                    " JOIN nettrades_workspace w ON w.workspace_id = k.workspace_id"
                    " LEFT JOIN nettrades_workspace_membership m"
                    "   ON m.workspace_id = k.workspace_id"
                    "  AND m.principal_id = k.principal_id"
                    " WHERE k.key_hash = %s",
                    (hash_key(presented),),
                )
                row = await cur.fetchone()
                if (
                    row is None
                    or row["revoked_at"] is not None
                    or row["expired"]
                    or row["disabled_at"] is not None
                    or row["archived_at"] is not None
                    or row["member"] is None
                ):
                    # Which of these it was goes to the log by key ID only;
                    # the caller gets one answer for all of them.
                    if row is not None:
                        _logger.info("application key %s refused", row["key_id"])
                    raise Refused(401, "Unauthorized")
                days = await leavers.keys_paused(conn, row["principal_id"])
                if days:
                    raise Refused(
                        403,
                        "this key is paused: its owner has not signed in for more"
                        f" than {days} days. It works again after they do",
                    )
                if scope not in row["scopes"]:
                    raise Refused(403, f"this key does not have the {scope} scope")
                # The visitor first: who is over their own limit takes nothing
                # from the others. When the key's is used up, this isn't counted.
                limited = row["visitor_per_minute"] or row["visitor_per_day"]
                if limited and scope not in WITHOUT_VISITOR:
                    await _count_visitor(cur, row, presented, visitor)
                await cur.execute(_COUNT, (row["key_id"],))
                if await cur.fetchone() is None:
                    # The day's quota, when used up, is the longer wait, so
                    # it is the one reported.
                    day_full = (
                        row["quota_per_day"] is not None
                        and row["day_start"] == row["this_day"]
                        and row["day_count"] >= row["quota_per_day"]
                    )
                    which = "day" if day_full else "minute"
                    raise OverQuota(which, _seconds_left(row["now"], which))
                return KeyCaller(
                    row["key_id"],
                    row["principal_id"],
                    row["workspace_id"],
                    tuple(row["scopes"]),
                )


def public(record: dict) -> dict:
    """A key's record as the API returns it: JSON-ready, never the hash."""
    out = {}
    for k, v in record.items():
        if k == "key_hash":
            continue
        out[k] = v.isoformat() if isinstance(v, dt.datetime) else v
    out["revoked"] = record.get("revoked_at") is not None
    return out
