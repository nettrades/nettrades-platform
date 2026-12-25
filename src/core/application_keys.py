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
#     - Scopes: inference, models:read, agents, review. Administration is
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
#   Revoking: the owner or an administrator revokes a key at any time. When
#   an owner is disabled (tenancy.disable_principal) or leaves a workspace
#   (tenancy.remove_member), the keys concerned are revoked in the same
#   transaction. Revoking cannot be undone; a new key is made instead.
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
import json
import logging
import re
import secrets
from dataclasses import dataclass
from typing import Any, Optional

from psycopg.rows import dict_row

import tenancy

_logger = logging.getLogger(__name__)

PREFIX = "ntk_c_"
SCOPES = ("inference", "models:read", "agents", "review")
MAX_NAME = 100
MAX_DAYS = 3650  # ten years
MAX_PER_MINUTE = 1_000_000
MAX_PER_DAY = 100_000_000

_KEY = re.compile(r"^ntk_c_[A-Za-z0-9_-]{43}$")

# Columns a list or a lookup returns: never the hash, never the counters'
# internals beyond what an owner needs.
_PUBLIC = (
    "k.key_id, k.name, k.last4, k.principal_id, k.workspace_id, k.scopes,"
    " k.expires_at, k.quota_per_minute, k.quota_per_day, k.total_requests,"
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

    def __init__(self, which: str, retry_after: int):
        super().__init__(f"the key's quota per {which} is used up")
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
    per_minute = _optional_int(quota_per_minute, "quota_per_minute", MAX_PER_MINUTE)
    per_day = _optional_int(quota_per_day, "quota_per_day", MAX_PER_DAY)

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
                    " quota_per_day, created_by)"
                    " VALUES (%s, %s, %s, %s, %s, %s, %s,"
                    " CASE WHEN %s::int IS NULL THEN NULL"
                    "      ELSE now() + make_interval(days => %s::int) END,"
                    " %s, %s, %s)"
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


async def list_keys(pool, *, principal_id: Optional[str] = None) -> list[dict]:
    """Every key, or only one principal's; newest first. Never the hash."""
    where, args = "", ()
    if principal_id is not None:
        where, args = " WHERE k.principal_id = %s", (principal_id,)
    async with pool.connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                f"SELECT {_PUBLIC} FROM nettrades_application_key k{where}"
                " ORDER BY k.created_at DESC, k.key_id DESC",
                args,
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


def _seconds_left(now: dt.datetime, which: str) -> int:
    if which == "minute":
        end = now.replace(second=0, microsecond=0) + dt.timedelta(minutes=1)
    else:
        now = now.astimezone(dt.timezone.utc)
        end = now.replace(hour=0, minute=0, second=0, microsecond=0) + dt.timedelta(
            days=1
        )
    return max(1, int((end - now).total_seconds() + 0.999))


async def authenticate(pool, presented: Any, scope: str) -> KeyCaller:
    """The KeyCaller for a presented key and a route's scope, or Refused /
    OverQuota. The request is counted against the key's quotas."""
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
                if scope not in row["scopes"]:
                    raise Refused(403, f"this key does not have the {scope} scope")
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
