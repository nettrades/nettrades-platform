# =============================================================================
# FILE: src/core/identity/people.py
# PURPOSE:
#   The people of the organisation, for the screens of an administrator:
#
#       found = await people.find(pool, "ada")      # Ada Lovelace, ada@...
#       await people.set_roles(pool, who, ["admin"], by_owner=True, changed_by=me)
#       await people.close(pool, who, reason="left", by_owner=True, changed_by=me)
#       await people.reopen(pool, who, by_owner=True, changed_by=me)
#
#   Finding is by the start of any word of the name, or of the address the
#   person was invited with (the indexes of migration 0028).
#
#   Two rules hold for every change, whoever asks:
#     - only an owner changes what concerns an owner (NotAllowed);
#     - there is always an owner who can sign in (LastOwner). Changes to people
#       wait for each other, so two at once can't remove the last two.
#
#   Closing counts at once: the Coordinator refuses the person's next request.
#   identity/accounts.py ends the sign-in at Keycloak too, in a job that is
#   queued in the same transaction, so it happens also when Keycloak or this
#   service stops in between.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import contextlib
import re
from typing import Iterable, Optional

from psycopg.rows import dict_row

import jobs
import tenancy

MAX_FOUND = 50
END_SIGNIN = "identity.end_signin"  # the job (accounts.py)

_WORD = re.compile(r"[^\W_]+")

# The names and the addresses are searched apart, so that each uses its index.
# A search takes at most MANY: a letter that half of the people share
# would otherwise mean sorting them all. {who} is further conditions on p.
MANY = 2000
_FOUND = (
    "WITH found AS (SELECT principal_id FROM ("
    "(SELECT principal_id FROM nettrades_principal p WHERE kind = 'user'"
    " AND %(words)s <> ''"
    " AND to_tsvector('simple', display_name) @@ to_tsquery('simple', %(words)s)"
    " {who} LIMIT %(many)s)"
    " UNION (SELECT p.principal_id FROM nettrades_invitation i"
    " JOIN nettrades_principal p ON p.principal_id = i.accepted_by"
    " WHERE i.accepted_by IS NOT NULL AND i.email LIKE %(address)s"
    " {who} LIMIT %(many)s)) AS each_way LIMIT %(many)s)"
    " SELECT principal_id, (SELECT count(*) >= %(many)s FROM found) AS many"
    " FROM found JOIN nettrades_principal p USING (principal_id) WHERE true"
)
_ALL = (
    "SELECT principal_id, false AS many FROM nettrades_principal p"
    " WHERE kind = 'user' {who}"
)
_NAME = 'lower(display_name) COLLATE "C"'
_EMAIL = (
    "(SELECT email FROM nettrades_invitation i WHERE i.accepted_by = p.principal_id"
    " ORDER BY i.accepted_at DESC LIMIT 1) AS email"
)
_PERSON = (
    f"SELECT p.principal_id, p.display_name AS name, {_EMAIL},"
    " ARRAY(SELECT r.role FROM nettrades_tenant_role r"
    " WHERE r.principal_id = p.principal_id ORDER BY r.role) AS roles,"
    " p.created_at, p.disabled_at, p.disabled_by, p.disabled_reason,"
    " (SELECT e.started_at FROM nettrades_erasure e"
    " WHERE e.principal_id = p.principal_id) AS erased_at,"
    " (SELECT s.occurred_at FROM nettrades_signin_event s"
    " WHERE s.principal_id = p.principal_id AND s.outcome <> 'refused'"
    " ORDER BY s.occurred_at DESC LIMIT 1) AS last_signin_at"
)
ERASED = "the data of this person are being deleted, or are gone"


class NotAllowed(tenancy.TenancyError):
    """Only an owner may do this."""


class NotNow(tenancy.TenancyError):
    """The account is not in the state for this."""


class LastOwner(tenancy.TenancyError):
    """The organisation would have no owner who can sign in."""


async def find(
    pool,
    text: str = "",
    limit: int = 20,
    *,
    role: Optional[str] = None,
    closed: bool = False,
    after: Optional[str] = None,
    workspace: Optional[str] = None,
    role_in: Optional[str] = None,
    group: Optional[str] = None,
) -> list[dict]:
    """Up to limit people, by name; "" gives the first ones. Active people, or
    with closed those whose account is closed. role: only who holds it. after:
    the ID of the last person of the page before. "many" in a row says that the
    text fits more people than a search looks at, so a longer one is needed.

    workspace: only its members. "workspace_role" in a row is what the person is
    in that workspace, or in the workspace role_in, or None. group: only who is
    in this group (groups.py)."""
    for one in (workspace, role_in):
        if one is not None:
            tenancy._check_id(one, "wsp", "workspace_id")
    text = text.strip().lower()[:200]
    limit = max(1, min(limit, MAX_FOUND + 1))
    # Only letters and digits get into the question: "ada:* & lov:*".
    words = " & ".join(f"{w}:*" for w in _WORD.findall(text))
    address = re.sub(r"([\\%_])", r"\\\1", text) + "%"
    who = f"AND p.disabled_at IS {'NOT NULL' if closed else 'NULL'}"
    if closed:
        # Nobody whose data are gone.
        who += (
            " AND NOT EXISTS (SELECT 1 FROM nettrades_erasure e WHERE"
            " e.principal_id = p.principal_id AND e.finished_at IS NOT NULL)"
        )
    if role is not None:
        if role not in tenancy.TENANT_ROLES:
            raise tenancy.Invalid("no such role")
        who += (
            " AND EXISTS (SELECT 1 FROM nettrades_tenant_role r"
            " WHERE r.principal_id = p.principal_id AND r.role = %(role)s)"
        )
    if workspace is not None:
        who += (
            " AND EXISTS (SELECT 1 FROM nettrades_workspace_access m"
            " WHERE m.principal_id = p.principal_id"
            " AND m.workspace_id = %(workspace)s)"
        )
    if group is not None:
        who += (
            " AND EXISTS (SELECT 1 FROM nettrades_group_member g"
            " WHERE g.principal_id = p.principal_id AND g.group_id = %(group)s)"
        )
    picked = (_FOUND if text else _ALL).format(who=who)
    if after is not None:
        tenancy._check_id(after, "prn", "after")
        picked += (
            f" AND ({_NAME}, principal_id) > (SELECT {_NAME}, principal_id"
            " FROM nettrades_principal WHERE principal_id = %(after)s)"
        )
    order = f" ORDER BY {_NAME}, principal_id"
    async with pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            f"WITH picked AS ({picked}{order} LIMIT %(limit)s)"
            f" {_PERSON}, picked.many,"
            " (SELECT m.role FROM nettrades_workspace_access m"
            " WHERE m.principal_id = p.principal_id"
            " AND m.workspace_id = %(workspace)s) AS workspace_role"
            f" FROM picked JOIN nettrades_principal p USING (principal_id)"
            f"{order}",
            {
                "words": words,
                "address": address,
                "limit": limit,
                "role": role,
                "after": after,
                "many": MANY,
                "workspace": workspace or role_in,
                "group": group,
            },
            prepare=False,
        )
        return await cur.fetchall()


async def get(pool, principal_id: str) -> dict:
    """The person; NotFound also for the ID of a service account."""
    tenancy._check_id(principal_id, "prn", "principal_id")
    async with pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            f"{_PERSON} FROM nettrades_principal p"
            " WHERE p.principal_id = %s AND p.kind = 'user'",
            (principal_id,),
        )
        row = await cur.fetchone()
    if row is None:
        raise tenancy.NotFound("no such person")
    return row


async def by_subject(pool, issuer: str, subject: str) -> Optional[str]:
    """Whose sign-in this is: the principal ID, or None."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT principal_id FROM nettrades_principal_identity"
            " WHERE issuer = %s AND subject = %s",
            (issuer, subject),
        )
        row = await cur.fetchone()
    return row[0] if row else None


async def subject_of(pool, issuer: str, principal_id: str) -> Optional[str]:
    """The person's ID at the sign-in service, or None."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT subject FROM nettrades_principal_identity"
            " WHERE issuer = %s AND principal_id = %s",
            (issuer, principal_id),
        )
        row = await cur.fetchone()
    return row[0] if row else None


# -----------------------------------------------------------------------------
# Changes
# -----------------------------------------------------------------------------
def check_owner(roles: Iterable[str], by_owner: bool) -> None:
    if "owner" in roles and not by_owner:
        raise NotAllowed("only an owner may change this")


@contextlib.asynccontextmanager
async def changing(pool, principal_id: str, by_owner: bool):
    """(cursor, the person's roles, whether the account is closed), in a
    transaction that other changes to people wait for. NotNow for somebody
    whose data are being deleted, or are gone."""
    tenancy._check_id(principal_id, "prn", "principal_id")
    async with pool.connection() as conn, conn.transaction():
        async with conn.cursor() as cur:
            # A statement of its own: the next one then sees what the change
            # before this one did.
            await cur.execute(
                "SELECT pg_advisory_xact_lock(hashtext('nettrades_people'))"
            )
            await cur.execute(
                "SELECT disabled_at IS NOT NULL, ARRAY(SELECT role"
                " FROM nettrades_tenant_role r WHERE r.principal_id = p.principal_id)"
                " FROM nettrades_principal p WHERE principal_id = %s AND kind = 'user'",
                (principal_id,),
            )
            row = await cur.fetchone()
            if row is None:
                raise tenancy.NotFound("no such person")
            closed, roles = row
            check_owner(roles, by_owner)
            await cur.execute(
                "SELECT 1 FROM nettrades_erasure WHERE principal_id = %s",
                (principal_id,),
            )
            if await cur.fetchone():
                raise NotNow(ERASED)
            yield cur, set(roles), closed


async def _keep_an_owner(cur, principal_id: str) -> None:
    await cur.execute(
        "SELECT EXISTS (SELECT 1 FROM nettrades_tenant_role r"
        " JOIN nettrades_principal p USING (principal_id)"
        " WHERE r.role = 'owner' AND p.disabled_at IS NULL"
        " AND p.kind = 'user' AND p.principal_id <> %s)",
        (principal_id,),
    )
    if not (await cur.fetchone())[0]:
        raise LastOwner("this is the only owner: make another person owner first")


async def set_roles(
    pool, principal_id: str, roles: Iterable[str], *, by_owner: bool, changed_by: str
) -> None:
    """Give the person exactly these roles, at least one."""
    want = set(roles)
    if not want or not want <= set(tenancy.TENANT_ROLES):
        raise tenancy.Invalid(
            f"roles must be one or more of {', '.join(tenancy.TENANT_ROLES)}"
        )
    check_owner(want, by_owner)
    async with changing(pool, principal_id, by_owner) as (cur, have, _):
        if "owner" in have - want:
            await _keep_an_owner(cur, principal_id)
        for role in sorted(want - have):
            await cur.execute(
                "INSERT INTO nettrades_tenant_role (principal_id, role, granted_by)"
                " VALUES (%s, %s, %s)",
                (principal_id, role, changed_by),
            )
            await tenancy.record_change(
                cur, "grant_role", principal_id, {"role": role}, changed_by
            )
        for role in sorted(have - want):
            await cur.execute(
                "DELETE FROM nettrades_tenant_role WHERE principal_id = %s AND role = %s",
                (principal_id, role),
            )
            await tenancy.record_change(
                cur, "remove_role", principal_id, {"role": role}, changed_by
            )


async def close(
    pool,
    principal_id: str,
    *,
    reason: str,
    by_owner: bool,
    changed_by: str,
    issuer: str = "",
) -> None:
    """The person has no access any more, and their application keys are
    revoked. Closing it again changes nothing. issuer: the sign-in service
    whose account is closed too."""
    async with changing(pool, principal_id, by_owner) as (cur, roles, closed):
        if closed:
            return
        if "owner" in roles:
            await _keep_an_owner(cur, principal_id)
        await tenancy.disable_in(
            cur, principal_id, reason=reason, changed_by=changed_by
        )
        if issuer:
            # The caller closes the sign-in itself, now. This is the second
            # look, for when that did not work.
            what = {"issuer": issuer, "principal_id": principal_id}
            await jobs.enqueue(cur, END_SIGNIN, what, delay_seconds=15)


async def reopen(pool, principal_id: str, *, by_owner: bool, changed_by: str) -> None:
    """The person has access again, with the roles and the workspaces they had.
    Their application keys stay revoked."""
    async with changing(pool, principal_id, by_owner) as (cur, _, closed):
        if not closed:
            return
        await cur.execute(
            "UPDATE nettrades_principal SET disabled_at = NULL, disabled_by = NULL,"
            " disabled_reason = NULL WHERE principal_id = %s",
            (principal_id,),
        )
        await tenancy.record_change(
            cur, "enable_principal", principal_id, {}, changed_by
        )


async def record_first_password(
    pool, target: str, *, changed_by: str, detail: Optional[dict] = None
) -> None:
    """That somebody got a new first password. target: a principal, or an
    invitation. The password itself is recorded nowhere."""
    async with pool.connection() as conn, conn.transaction():
        async with conn.cursor() as cur:
            await tenancy.record_change(
                cur, "first_password", target, detail or {}, changed_by
            )
