# =============================================================================
# FILE: src/core/identity/joining.py
# PURPOSE:
#   Joining by the organisation's own sign-in (#638, ADR-034 d): whom one
#   connected provider lets in (providers.py) can join without an invitation.
#   For each provider an administrator chooses:
#
#     nobody    at first: it takes an invitation
#     approved  whoever comes asks to join, and an administrator approves them
#     everyone  whoever comes has joined
#
#   WHAT IS ALWAYS SO:
#     - It counts only while the provider is on, and for who came through it: the
#       access token says so (leavers.CLAIM).
#     - It takes a provider of one organisation. One where anybody can have an
#       account is refused.
#     - Whoever joins is a member, in the default workspace, and nothing more.
#     - People are known by the permanent ID. The name and the address of the
#       provider are shown to the administrator, and decide nothing.
#     - An invitation comes first: it can give another role.
#
#   Administrators are told when the first request arrives, not of each one, as
#   a whole organisation can come on one morning. They decide on up to MOST at
#   once. Requests that nobody decides, and refused ones, are deleted after
#   KEEP_DAYS; whoever was refused can ask again then.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import logging
from typing import Optional
from urllib.parse import urlsplit

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

import jobs
import notifications
import tenancy
from identity import leavers, principals

_logger = logging.getLogger(__name__)

NOBODY, APPROVED, EVERYONE = "nobody", "approved", "everyone"
WHO = (NOBODY, APPROVED, EVERYONE)
PROVIDERS = {"own-entra": "entra", "own-google": "google", "own-oidc": "oidc"}
MOST = 100
KEEP_DAYS = 30

# Where anybody can make an account: the personal accounts of Microsoft, and
# well-known services.
_PERSONAL_TENANT = "9188040d-6c67-4b5b-b112-36a304b66dad"
_FOR_ANYBODY = {
    "accounts.google.com",
    "appleid.apple.com",
    "auth.openai.com",
    "github.com",
    "gitlab.com",
    "id.twitch.tv",
    "login.microsoftonline.com",
    "login.live.com",
    "slack.com",
    "www.facebook.com",
    "www.linkedin.com",
}


class Waits(principals.Refused):
    """They have asked to join, and an administrator decides."""

    def __init__(self):
        super().__init__(403, "waits_for_approval")


def _key(kind: str) -> str:
    return f"sign_in.{kind}.joining"


def for_anybody(kind: str, organisation: str) -> bool:
    """Whether anybody can have an account with this provider."""
    if kind == "entra":
        return organisation == _PERSONAL_TENANT
    return kind == "oidc" and urlsplit(organisation).hostname in _FOR_ANYBODY


# -----------------------------------------------------------------------------
# What an administrator chooses
# -----------------------------------------------------------------------------
async def chosen(pool) -> dict[str, str]:
    """Kind of provider -> who can join."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT key, value->>'who' FROM nettrades_setting WHERE key = ANY(%s)",
            ([_key(k) for k in PROVIDERS.values()],),
        )
        found = dict(await cur.fetchall())
    return {k: found.get(_key(k)) or NOBODY for k in PROVIDERS.values()}


async def choose(pool, kind: str, organisation: str, who: str, *, by: str) -> None:
    if who not in WHO:
        raise tenancy.Invalid("who is one of: " + ", ".join(WHO))
    if who != NOBODY and for_anybody(kind, organisation):
        raise tenancy.Invalid(
            "anybody can have an account there, so people need an invitation"
        )
    await _put(pool, kind, who, by)


async def forget(pool, kind: str, *, by: str) -> None:
    """The provider was removed: nobody joins with it, and who asked would be
    somebody else with the next one."""
    if (await chosen(pool))[kind] != NOBODY:
        await _put(pool, kind, NOBODY, by)
    async with pool.connection() as conn:
        await conn.execute(
            "DELETE FROM nettrades_join_request WHERE provider = %s", (kind,)
        )


async def _put(pool, kind: str, who: str, by: str) -> None:
    async with pool.connection() as conn, conn.transaction():
        cur = await conn.execute(
            "SELECT value FROM nettrades_setting WHERE key = %s FOR UPDATE",
            (_key(kind),),
        )
        row = await cur.fetchone()
        before, after = row[0] if row else {"who": NOBODY}, {"who": who}
        if before == after:
            return
        await conn.execute(
            "INSERT INTO nettrades_setting (key, value, changed_by) VALUES (%s, %s, %s)"
            " ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value,"
            " changed_by = EXCLUDED.changed_by, changed_at = now()",
            (_key(kind), Jsonb(after), by),
        )
        await conn.execute(
            "INSERT INTO nettrades_setting_change (key, previous, value, changed_by)"
            " VALUES (%s, %s, %s, %s)",
            (_key(kind), Jsonb(before), Jsonb(after), by),
        )


# -----------------------------------------------------------------------------
# Somebody arrives
# -----------------------------------------------------------------------------
async def principal_for_claims(pool, issuer: str, claims: dict) -> tuple[dict, bool]:
    """principals.principal_for_claims, and for whom it doesn't know: they join,
    or ask to (Waits), when an administrator allows it."""
    try:
        return await principals.principal_for_claims(pool, issuer, claims)
    except principals.Refused as r:
        if r.reason != "not_invited":
            raise
        kind = PROVIDERS.get(str(claims.get(leavers.CLAIM)))
        if kind is None or not await _arrive(pool, issuer, claims, kind):
            raise
    return await principals.principal_for_claims(pool, issuer, claims)


async def _arrive(pool, issuer: str, claims: dict, kind: str) -> bool:
    """True when they have joined, False when nobody can. Else Waits."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT j.value->>'who' FROM nettrades_setting j JOIN nettrades_setting s"
            " ON s.key = %s AND s.value->>'state' = 'on' WHERE j.key = %s",
            (f"sign_in.{kind}", _key(kind)),
        )
        row = await cur.fetchone()
    who = row[0] if row else NOBODY
    if who not in (APPROVED, EVERYONE):
        return False
    subject = principals.subject_of(issuer, claims)
    email = _address(claims)
    name = principals.display_name(claims, email or "Somebody without a name")
    if who == APPROVED:
        await _ask(pool, issuer, subject, kind, name, email)
        raise Waits()
    tenant = await tenancy.get_tenant(pool)
    by = f"sign_in.{kind}"
    try:
        async with pool.connection() as conn, conn.transaction():
            async with conn.cursor(row_factory=dict_row) as cur:
                await principals.add_member(
                    cur, tenant, issuer, subject, name, by=by, granted_by=by
                )
    except psycopg.errors.UniqueViolation:
        pass  # another request of theirs was first
    return True


def _address(claims: dict) -> str:
    try:
        return principals.normalise_email(claims.get("email"))
    except tenancy.Invalid:
        return ""


async def _ask(pool, issuer, subject, kind, name, email) -> None:
    """Write the request down once. A refused one stays refused."""
    async with pool.connection() as conn, conn.transaction():
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                "INSERT INTO nettrades_join_request (request_id, issuer, subject,"
                " provider, display_name, email) VALUES (%s, %s, %s, %s, %s, %s)"
                " ON CONFLICT (issuer, subject) DO NOTHING RETURNING request_id",
                (tenancy.new_id("jrq"), issuer, subject, kind, name, email),
            )
            new = await cur.fetchone()
            if new is None:
                return
            await cur.execute(
                "SELECT 1 FROM nettrades_join_request WHERE refused_at IS NULL"
                " AND request_id <> %s LIMIT 1",
                (new["request_id"],),
            )
            if await cur.fetchone() is None:
                await notifications.notify(
                    cur,
                    kind="join_asked",
                    title="Somebody asks to join",
                    body="They signed in with your organisation's own sign-in."
                    " Others may follow: the list has everybody who waits.",
                    link="/admin?tab=people",
                    roles=("admin",),
                )


# -----------------------------------------------------------------------------
# An administrator decides
# -----------------------------------------------------------------------------
async def waiting(pool, *, limit: int, after: Optional[str] = None) -> list[dict]:
    """Who waits, the longest first. after: the ID of the last one of the page
    before."""
    beyond = ""
    if after is not None:
        after = tenancy._check_id(after, "jrq", "after")
        beyond = (
            " AND (asked_at, request_id) > (SELECT asked_at, request_id"
            " FROM nettrades_join_request WHERE request_id = %(after)s)"
        )
    async with pool.connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                "SELECT request_id, provider, display_name, email, asked_at"
                f" FROM nettrades_join_request WHERE refused_at IS NULL{beyond}"
                " ORDER BY asked_at, request_id LIMIT %(limit)s",
                {"after": after, "limit": limit},
            )
            return await cur.fetchall()


async def decide(pool, request_ids: list[str], approve: bool, *, by: str) -> int:
    """Let them join, or refuse them; all of them or none. Gives how many: one
    that somebody else has decided on doesn't count."""
    ids = sorted({tenancy._check_id(i, "jrq", "request_ids") for i in request_ids})
    if not 1 <= len(ids) <= MOST:
        raise tenancy.Invalid(f"1 to {MOST} requests at once")
    tenant = await tenancy.get_tenant(pool)
    async with pool.connection() as conn, conn.transaction():
        async with conn.cursor(row_factory=dict_row) as cur:
            # In one order, so that two administrators don't wait for each other.
            await cur.execute(
                "SELECT request_id, issuer, subject, display_name"
                " FROM nettrades_join_request WHERE request_id = ANY(%s)"
                " AND refused_at IS NULL ORDER BY request_id FOR UPDATE",
                (ids,),
            )
            found = await cur.fetchall()
            for r in found:
                if not approve:
                    await tenancy.record_change(
                        cur, "refuse_join", r["request_id"], {}, by
                    )
                    continue
                await cur.execute(
                    "SELECT 1 FROM nettrades_principal_identity"
                    " WHERE issuer = %s AND subject = %s",
                    (r["issuer"], r["subject"]),
                )
                if await cur.fetchone() is None:  # no invitation meanwhile
                    await principals.add_member(
                        cur,
                        tenant,
                        r["issuer"],
                        r["subject"],
                        r["display_name"],
                        by=by,
                        granted_by=by,
                    )
            here = [r["request_id"] for r in found]
            if approve:
                await cur.execute(
                    "DELETE FROM nettrades_join_request WHERE request_id = ANY(%s)",
                    (here,),
                )
            else:
                await cur.execute(
                    "UPDATE nettrades_join_request SET refused_at = now(),"
                    " refused_by = %s WHERE request_id = ANY(%s)",
                    (by, here),
                )
    return len(here)


@jobs.job(
    "identity.join_requests",
    "Deletes old requests to join with the organisation's own sign-in",
    every=24 * 3600,
)
async def _tidy(work: jobs.Work) -> None:
    async with work.pool.connection() as conn:
        for since in ("refused_at", "asked_at"):
            waits = " AND refused_at IS NULL" if since == "asked_at" else ""
            await conn.execute(
                "DELETE FROM nettrades_join_request WHERE"
                f" {since} < now() - make_interval(days => %s){waits}",
                (KEEP_DAYS,),
            )
