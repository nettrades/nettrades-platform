"""Map a checked access token to a principal; invitations (#261, ADR-034).

identity.tokens checks the token. This module answers who it is:

  principal_for_claims(pool, issuer, claims)
      (issuer, sub) already linked  -> that principal (401 if disabled)
      not linked, and the token's verified e-mail address has an open
      invitation                    -> in one transaction: a new principal,
                                       its identity, the invited tenant role,
                                       membership of the default workspace,
                                       the invitation marked used, and a
                                       change record for each
      otherwise                     -> 403; whom an administrator lets join
                                       without one is in joining.py

  join(pool, issuer, claims, secret)
      the invitation that the secret of a personal link names, for somebody
      who signs in with the organisation's own accounts (#638). The e-mail
      address of the sign-in decides nothing, and such an invitation can be
      used in no other way.

Only standard claims are read: sub, email, email_verified and name.
Authorisation uses NETTRADES' own tables, never Keycloak's roles.

Sign-in events go to nettrades_signin_event with the principal ID and a
short reason. No token and no claim is stored there: Keycloak's IDs stay in
nettrades_principal_identity only (#29). The caller logs the subject of a
refused identity in the service log.
"""

from __future__ import annotations

import hashlib
import logging
import re
import secrets
from typing import Any, Optional

import psycopg
from psycopg.rows import dict_row

import notifications
import tenancy

_logger = logging.getLogger(__name__)

INVITATION_DAYS = 7
MAX_INVITATION_DAYS = 90
SIGNIN_OUTCOMES = ("signed_in", "first_signin", "refused")

# A plain check, not full RFC 5322: one @, no spaces, a dot in the domain.
_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]+$")

_INVITATION_COLUMNS = (
    "invitation_id, email, role, invited_by, created_at, expires_at,"
    " accepted_at, accepted_by, revoked_at, revoked_by,"
    " link_hash IS NOT NULL AS by_link"
)

_LINK = re.compile(r"^nti_[A-Za-z0-9_-]{43}$")


class Refused(Exception):
    """The token is valid but does not grant access. status is 401 (no such
    principal any more) or 403 (not invited); reason is a short code that is
    safe to log and record."""

    def __init__(self, status: int, reason: str):
        super().__init__(reason)
        self.status = status
        self.reason = reason


def normalise_email(value: Any) -> str:
    if not isinstance(value, str):
        raise tenancy.Invalid("the e-mail address must be text")
    email = value.strip().lower()
    if len(email) > 320 or not _EMAIL.match(email):
        raise tenancy.Invalid("the e-mail address is not valid")
    return email


# -----------------------------------------------------------------------------
# Invitations
# -----------------------------------------------------------------------------
def new_link() -> str:
    """The secret of a personal link. Only its hash is kept."""
    return f"nti_{secrets.token_urlsafe(32)}"


def _hash(link: str) -> str:
    return hashlib.sha256(link.encode()).hexdigest()


async def create_invitation(
    pool,
    email: Any,
    role: str,
    *,
    invited_by: str,
    days: int = INVITATION_DAYS,
    link: Optional[str] = None,
) -> dict:
    """Invite an address with a tenant role. An open invitation for the same
    address is revoked in the same transaction, so the newest one counts.
    link: from new_link(); the invitation is then used with it only."""
    email = normalise_email(email)
    if role not in tenancy.TENANT_ROLES:
        raise tenancy.Invalid(f"role must be one of {', '.join(tenancy.TENANT_ROLES)}")
    if not isinstance(days, int) or not 1 <= days <= MAX_INVITATION_DAYS:
        raise tenancy.Invalid(f"days must be 1 to {MAX_INVITATION_DAYS}")
    invited_by = tenancy._text(invited_by, "invited_by")
    invitation_id = tenancy.new_id("inv")
    async with pool.connection() as conn:
        async with conn.transaction():
            async with conn.cursor(row_factory=dict_row) as cur:
                await cur.execute(
                    "UPDATE nettrades_invitation SET revoked_at = now(), revoked_by = %s"
                    " WHERE email = %s AND accepted_at IS NULL AND revoked_at IS NULL"
                    " RETURNING invitation_id",
                    (invited_by, email),
                )
                for old in await cur.fetchall():
                    await tenancy.record_change(
                        cur,
                        "revoke_invitation",
                        old["invitation_id"],
                        {"replaced_by": invitation_id},
                        invited_by,
                    )
                await cur.execute(
                    "INSERT INTO nettrades_invitation (invitation_id, email, role,"
                    " invited_by, expires_at, link_hash) VALUES (%s, %s, %s, %s,"
                    " now() + make_interval(days => %s), %s)"
                    f" RETURNING {_INVITATION_COLUMNS}",
                    (
                        invitation_id,
                        email,
                        role,
                        invited_by,
                        days,
                        _hash(link) if link else None,
                    ),
                )
                row = await cur.fetchone()
                await tenancy.record_change(
                    cur,
                    "create_invitation",
                    invitation_id,
                    # The address is with the invitation, and can be deleted.
                    {"role": role, "days": days},
                    invited_by,
                )
    return row


_OPEN = "accepted_at IS NULL AND revoked_at IS NULL AND expires_at > now()"


async def list_invitations(
    pool,
    *,
    include_closed: bool = False,
    limit: Optional[int] = None,
    after: Optional[str] = None,
) -> list[dict]:
    """Open invitations (not used, revoked or expired), newest first; with
    include_closed, every invitation. after: the ID of the last one of the
    page before."""
    where = ["true" if include_closed else _OPEN]
    if after is not None:
        after = tenancy._check_id(after, "inv", "after")
        where.append(
            "(created_at, invitation_id) < (SELECT created_at, invitation_id"
            " FROM nettrades_invitation WHERE invitation_id = %(after)s)"
        )
    async with pool.connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                f"SELECT {_INVITATION_COLUMNS} FROM nettrades_invitation"
                f" WHERE {' AND '.join(where)}"
                " ORDER BY created_at DESC, invitation_id DESC LIMIT %(limit)s",
                {"after": after, "limit": limit},
            )
            return await cur.fetchall()


async def open_invitation(pool, invitation_id: str) -> dict:
    """The invitation while it can still be used, else NotFound."""
    invitation_id = tenancy._check_id(invitation_id, "inv", "invitation_id")
    async with pool.connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                f"SELECT {_INVITATION_COLUMNS} FROM nettrades_invitation"
                f" WHERE invitation_id = %s AND {_OPEN}",
                (invitation_id,),
            )
            row = await cur.fetchone()
    if row is None:
        raise tenancy.NotFound("no open invitation")
    return row


async def revoke_invitation(pool, invitation_id: str, *, revoked_by: str) -> None:
    """Revoke an open invitation. NotFound if there is no open one."""
    invitation_id = tenancy._check_id(invitation_id, "inv", "invitation_id")
    revoked_by = tenancy._text(revoked_by, "revoked_by")
    async with pool.connection() as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute(
                    "UPDATE nettrades_invitation SET revoked_at = now(), revoked_by = %s"
                    " WHERE invitation_id = %s AND accepted_at IS NULL"
                    " AND revoked_at IS NULL RETURNING invitation_id",
                    (revoked_by, invitation_id),
                )
                if await cur.fetchone() is None:
                    raise tenancy.NotFound(f"no open invitation {invitation_id}")
                await tenancy.record_change(
                    cur, "revoke_invitation", invitation_id, {}, revoked_by
                )


async def replace_link(pool, invitation_id: str, *, changed_by: str) -> str:
    """A new link for an open invitation that is used with one; the one before
    stops working. NotFound when there is no such invitation."""
    invitation_id = tenancy._check_id(invitation_id, "inv", "invitation_id")
    link = new_link()
    async with pool.connection() as conn, conn.transaction():
        async with conn.cursor() as cur:
            await cur.execute(
                "UPDATE nettrades_invitation SET link_hash = %s WHERE invitation_id = %s"
                f" AND link_hash IS NOT NULL AND {_OPEN} RETURNING invitation_id",
                (_hash(link), invitation_id),
            )
            if await cur.fetchone() is None:
                raise tenancy.NotFound("no open invitation with a link")
            await tenancy.record_change(
                cur, "invitation_link", invitation_id, {}, changed_by
            )
    return link


# -----------------------------------------------------------------------------
# Claims -> principal
# -----------------------------------------------------------------------------
def display_name(claims: dict, email: str) -> str:
    name = claims.get("name")
    if isinstance(name, str) and name.strip():
        return name.strip()[:200]
    return email[:200]


async def add_member(
    cur,
    tenant: dict,
    issuer: str,
    subject: str,
    name: str,
    *,
    role: str = "member",
    by: str,
    granted_by: str,
) -> str:
    """Make a person who signs in with this identity, a member of the default
    workspace; each step is in the change record as made by by. Within the
    transaction of cur. UniqueViolation when somebody has the identity."""
    principal_id = tenancy.new_id("prn")
    workspace_id = tenant["default_workspace_id"]
    for statement, values, action, details in (
        (
            "INSERT INTO nettrades_principal (principal_id, tenant_id, kind,"
            " display_name) VALUES (%s, %s, 'user', %s)",
            (principal_id, tenant["tenant_id"], name),
            "create_principal",
            {"kind": "user", "display_name": name},
        ),
        (
            "INSERT INTO nettrades_principal_identity (issuer, subject,"
            " principal_id) VALUES (%s, %s, %s)",
            (issuer, subject, principal_id),
            "link_identity",
            {"issuer": issuer, "subject": subject},
        ),
        (
            "INSERT INTO nettrades_tenant_role (principal_id, role, granted_by)"
            " VALUES (%s, %s, %s)",
            (principal_id, role, granted_by),
            "grant_role",
            {"role": role},
        ),
        (
            "INSERT INTO nettrades_workspace_membership (workspace_id,"
            " principal_id, role, granted_by) VALUES (%s, %s, 'member', %s)",
            (workspace_id, principal_id, granted_by),
            "add_member",
            {"workspace_id": workspace_id, "role": "member"},
        ),
    ):
        await cur.execute(statement, values)
        await tenancy.record_change(cur, action, principal_id, details, by)
    # They don't wait for anybody any more (joining.py).
    await cur.execute(
        "DELETE FROM nettrades_join_request WHERE issuer = %s AND subject = %s",
        (issuer, subject),
    )
    return principal_id


async def _accept(
    pool,
    issuer: str,
    subject: str,
    claims: dict,
    *,
    email: Optional[str] = None,
    link: Optional[str] = None,
) -> bool:
    """Use the open invitation that link names, or else the one for email that
    has no link. Returns False when there is none. The invitation row is
    locked, so two first sign-ins at once use it only once."""
    which, value = (
        ("link_hash = %s", _hash(link))
        if link
        else ("link_hash IS NULL AND email = %s", email)
    )
    tenant = await tenancy.get_tenant(pool)
    async with pool.connection() as conn:
        async with conn.transaction():
            async with conn.cursor(row_factory=dict_row) as cur:
                await cur.execute(
                    "SELECT invitation_id, email, role, invited_by"
                    f" FROM nettrades_invitation WHERE {which} AND {_OPEN} FOR UPDATE",
                    (value,),
                )
                inv = await cur.fetchone()
                if inv is None:
                    return False
                # Changes are recorded as made by the invitation; the role and
                # membership as granted by whoever invited.
                by = inv["invitation_id"]
                granted_by = inv["invited_by"]
                name = display_name(claims, inv["email"])
                principal_id = await add_member(
                    cur,
                    tenant,
                    issuer,
                    subject,
                    name,
                    role=inv["role"],
                    by=by,
                    granted_by=granted_by,
                )
                await cur.execute(
                    "UPDATE nettrades_invitation SET accepted_at = now(), accepted_by = %s"
                    " WHERE invitation_id = %s",
                    (principal_id, inv["invitation_id"]),
                )
                await tenancy.record_change(
                    cur,
                    "accept_invitation",
                    inv["invitation_id"],
                    {"principal_id": principal_id},
                    by,
                )
                # The administrators learn who joined (#266).
                await notifications.notify(
                    cur,
                    kind="invitation_accepted",
                    title=f"{name} signed in for the first time",
                    body=f"Principal {principal_id}, role {inv['role']}.",
                    link="/admin?tab=people",
                    roles=("admin",),
                )
    _logger.info("invitation %s accepted by %s", inv["invitation_id"], principal_id)
    return True


def subject_of(issuer: str, claims: dict) -> str:
    subject = claims.get("sub")
    if (
        not isinstance(subject, str)
        or not subject
        or len(subject) > 255
        or len(issuer) > 500
    ):
        raise Refused(401, "bad_subject")
    return subject


async def join(pool, issuer: str, claims: dict, link: str) -> bool:
    """Use the invitation of a personal link for whoever signed in. False when
    they belong to the organisation already: the link stays unused. Refused
    when it was used, withdrawn or replaced, has ended, or never was one."""
    subject = subject_of(issuer, claims)
    if await tenancy.resolve(pool, issuer, subject):
        return False
    if not isinstance(link, str) or not _LINK.match(link):
        raise Refused(403, "invitation_link")
    try:
        accepted = await _accept(pool, issuer, subject, claims, link=link)
    except psycopg.errors.UniqueViolation:
        return False  # another request linked this identity first
    if not accepted:
        raise Refused(403, "invitation_link")
    return True


async def principal_for_claims(pool, issuer: str, claims: dict) -> tuple[dict, bool]:
    """(principal, first_sign_in) for checked claims, or Refused."""
    subject = subject_of(issuer, claims)
    p = await tenancy.resolve(pool, issuer, subject)
    if p is None:
        email = claims.get("email")
        if claims.get("email_verified") is not True or not isinstance(email, str):
            raise Refused(403, "not_invited")
        try:
            email = normalise_email(email)
        except tenancy.Invalid:
            raise Refused(403, "not_invited") from None
        try:
            accepted = await _accept(pool, issuer, subject, claims, email=email)
        except psycopg.errors.UniqueViolation:
            # Another request linked this identity first; use its principal.
            accepted = False
        p = await tenancy.resolve(pool, issuer, subject)
        if p is None:
            raise Refused(403, "not_invited")
        first = accepted
    else:
        first = False
    if p["disabled"]:
        raise Refused(401, "principal_disabled")
    return p, first


# -----------------------------------------------------------------------------
# Sign-in events
# -----------------------------------------------------------------------------
async def record_signin(
    pool,
    outcome: str,
    *,
    reason: str = "",
    principal_id: Optional[str] = None,
    client_ip: Optional[str] = None,
) -> None:
    if outcome not in SIGNIN_OUTCOMES:
        raise ValueError(f"outcome must be one of {', '.join(SIGNIN_OUTCOMES)}")
    async with pool.connection() as conn:
        await conn.execute(
            "INSERT INTO nettrades_signin_event (outcome, reason, principal_id,"
            " client_ip) VALUES (%s, %s, %s, %s)",
            (
                outcome,
                reason[:100],
                principal_id,
                client_ip[:64] if client_ip else None,
            ),
        )
