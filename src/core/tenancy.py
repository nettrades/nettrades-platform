# =============================================================================
# FILE: src/core/tenancy.py
# PURPOSE:
#   The Coordinator's tenant, workspaces, principals, roles and memberships
#   (issue #29; ADR-028, ADR-034 decision 7, ADR-044), on the tables of
#   migration 0007.
#
#   - One Coordinator is one tenant. ensure_tenant() creates it, with its
#     default workspace, at first start; later calls return it unchanged.
#   - A principal is a user or a service account, keyed by NETTRADES' own ID.
#     Identities from Keycloak (or another issuer) map to it by (issuer,
#     subject); Keycloak's IDs are never used as keys. No password is kept.
#   - Tenant roles are ADR-034's seven; workspace roles are admin and member.
#   - Every change writes a row to nettrades_tenancy_change in the same
#     transaction. A change that fails writes nothing.
#   - workspace_scope() limits one transaction to one workspace through
#     Row-Level Security (role nettrades_workspace_scope and the setting
#     nettrades.workspace_id). Outside it the application's own role applies.
#
#   IDs are a prefix and a ULID (Crockford base32, time first), so they sort
#   by creation time: tnt_..., wsp_..., prn_...
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import contextlib
import json
import logging
import re
import secrets
import time
from typing import Any, Iterable, Optional

import psycopg
from psycopg.rows import dict_row

_logger = logging.getLogger(__name__)

TENANT_ROLES = (
    "owner",
    "admin",
    "operator",
    "developer",
    "reviewer",
    "member",
    "auditor",
)
WORKSPACE_ROLES = ("admin", "member")
KINDS = ("user", "service_account")
SERVICE_ACCOUNT_NAME_MAX = 100
SCOPED_ROLE = "nettrades_workspace_scope"
# inv: invitations (#261); key: application keys (#179); wgp: WireGuard peers (#265);
# ntf: notifications (#266); fil, fky: files and their keys (#274);
# fld, rev: subjects and items of the expert loop (#238); cnv: conversations (#643);
# chg: changes in business systems (#293);
# prj: projects in a workspace (#281)
PREFIXES = (
    "tnt",
    "wfr",
    "wsp",
    "prn",
    "inv",
    "key",
    "wgp",
    "ntf",
    "fil",
    "fky",
    "fld",
    "rev",
    "fst",
    "cnv",
    "hld",
    "acs",
    "mem",
    "ast",
    "chg",
    "jrq",
    "prj",
    "grp",
)
DEFAULT_WORKSPACE_NAME = "Default"

_CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_ID = re.compile(
    r"^(tnt|wsp|prn|inv|key|wgp|ntf|fil|fky|fld|rev|fst|cnv|hld|acs|mem|ast|grp|chg|jrq|prj)_[0-9A-HJKMNP-TV-Z]{26}$"
)


# -----------------------------------------------------------------------------
# Errors
# -----------------------------------------------------------------------------
class TenancyError(Exception):
    """Base class; the message is safe to show."""


class Invalid(TenancyError):
    """A value is not valid."""


class NotFound(TenancyError):
    """The tenant, workspace or principal does not exist."""


class Exists(TenancyError):
    """The identity is already linked to a principal."""


# -----------------------------------------------------------------------------
# IDs
# -----------------------------------------------------------------------------
def new_id(prefix: str) -> str:
    """A new ID: prefix, '_', and a ULID (48-bit milliseconds, 80 random bits)."""
    if prefix not in PREFIXES:
        raise ValueError(f"unknown ID prefix {prefix!r}")
    value = (int(time.time() * 1000) << 80) | secrets.randbits(80)
    chars = []
    for _ in range(26):
        chars.append(_CROCKFORD[value & 31])
        value >>= 5
    return f"{prefix}_{''.join(reversed(chars))}"


def is_id(value: Any, prefix: str) -> bool:
    return (
        isinstance(value, str)
        and _ID.fullmatch(value) is not None
        and value.startswith(prefix + "_")
    )


def _check_id(value: Any, prefix: str, what: str) -> str:
    if not is_id(value, prefix):
        raise Invalid(f"{what} is not a valid ID")
    return value


def _text(value: Any, what: str, limit: int = 200) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise Invalid(f"{what} must be text of 1 to {limit} characters")
    return value.strip()


# -----------------------------------------------------------------------------
# Change records
# -----------------------------------------------------------------------------
async def _record(cur, action: str, target: str, detail: dict, changed_by: str) -> None:
    """Write one change record with the cursor's transaction."""
    await cur.execute(
        "INSERT INTO nettrades_tenancy_change (action, target, detail, changed_by)"
        " VALUES (%s, %s, %s, %s)",
        (action, target, json.dumps(detail), changed_by),
    )


# Other modules that change tenancy rows (identity.principals) record their
# changes in the same table and transaction.
record_change = _record


# -----------------------------------------------------------------------------
# Tenant and workspaces
# -----------------------------------------------------------------------------
_TENANT = (
    "SELECT t.tenant_id, t.name, t.created_at, w.workspace_id AS default_workspace_id"
    " FROM nettrades_tenant t"
    " LEFT JOIN nettrades_workspace w ON w.tenant_id = t.tenant_id AND w.is_default"
)


async def get_tenant(pool) -> dict:
    async with pool.connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(_TENANT)
            row = await cur.fetchone()
    if row is None:
        raise NotFound("this Coordinator has no tenant yet")
    return row


async def ensure_tenant(pool, *, name: str = "", changed_by: str = "system") -> dict:
    """The tenant, created with its default workspace if there is none.

    Safe to call at every start and from several processes at once: only one
    tenant row can exist, and a second caller finds the first one's.
    """
    if not isinstance(name, str) or len(name) > 200:
        raise Invalid("the tenant name must be text of at most 200 characters")
    async with pool.connection() as conn:
        async with conn.transaction():
            async with conn.cursor(row_factory=dict_row) as cur:
                tenant_id = new_id("tnt")
                await cur.execute(
                    "INSERT INTO nettrades_tenant (tenant_id, name) VALUES (%s, %s)"
                    " ON CONFLICT (singleton) DO NOTHING RETURNING tenant_id",
                    (tenant_id, name.strip()),
                )
                if await cur.fetchone() is not None:
                    workspace_id = new_id("wsp")
                    await cur.execute(
                        "INSERT INTO nettrades_workspace (workspace_id, tenant_id, name,"
                        " is_default) VALUES (%s, %s, %s, true)",
                        (workspace_id, tenant_id, DEFAULT_WORKSPACE_NAME),
                    )
                    await _record(
                        cur,
                        "create_tenant",
                        tenant_id,
                        {"name": name.strip(), "default_workspace_id": workspace_id},
                        changed_by,
                    )
                    _logger.warning(
                        "tenant %s created with default workspace %s",
                        tenant_id,
                        workspace_id,
                    )
    return await get_tenant(pool)


async def create_workspace(pool, name: str, *, changed_by: str) -> dict:
    name = _text(name, "the workspace name")
    tenant = await get_tenant(pool)
    workspace_id = new_id("wsp")
    try:
        async with pool.connection() as conn:
            async with conn.transaction():
                async with conn.cursor(row_factory=dict_row) as cur:
                    await cur.execute(
                        "INSERT INTO nettrades_workspace (workspace_id, tenant_id, name)"
                        " VALUES (%s, %s, %s)"
                        " RETURNING workspace_id, tenant_id, name, is_default, created_at",
                        (workspace_id, tenant["tenant_id"], name),
                    )
                    row = await cur.fetchone()
                    await _record(
                        cur,
                        "create_workspace",
                        workspace_id,
                        {"name": name},
                        changed_by,
                    )
    except psycopg.errors.UniqueViolation:
        raise Invalid(f"a workspace named {name!r} exists already") from None
    return row


# -----------------------------------------------------------------------------
# Principals and identities
# -----------------------------------------------------------------------------
async def create_principal(
    pool, kind: str, display_name: str, *, changed_by: str
) -> dict:
    if kind not in KINDS:
        raise Invalid(f"kind must be one of {', '.join(KINDS)}")
    display_name = _text(display_name, "the display name")
    tenant = await get_tenant(pool)
    principal_id = new_id("prn")
    async with pool.connection() as conn:
        async with conn.transaction():
            async with conn.cursor(row_factory=dict_row) as cur:
                await cur.execute(
                    "INSERT INTO nettrades_principal (principal_id, tenant_id, kind,"
                    " display_name) VALUES (%s, %s, %s, %s)"
                    " RETURNING principal_id, tenant_id, kind, display_name, created_at,"
                    " disabled_at",
                    (principal_id, tenant["tenant_id"], kind, display_name),
                )
                row = await cur.fetchone()
                await _record(
                    cur,
                    "create_principal",
                    principal_id,
                    {"kind": kind, "display_name": display_name},
                    changed_by,
                )
    return row


# What a list of service accounts shows of one. %s is a further condition.
_SERVICE_ACCOUNTS = (
    "SELECT p.principal_id, p.display_name AS name, p.created_at, p.disabled_at,"
    " p.disabled_by, p.disabled_reason, COALESCE((SELECT"
    " json_agg(json_build_object('workspace_id', w.workspace_id, 'name', w.name,"
    " 'role', m.role) ORDER BY lower(w.name))"
    " FROM nettrades_workspace_membership m"
    " JOIN nettrades_workspace w ON w.workspace_id = m.workspace_id"
    " WHERE m.principal_id = p.principal_id AND w.archived_at IS NULL),"
    " '[]'::json) AS workspaces"
    " FROM nettrades_principal p WHERE p.kind = 'service_account'"
)


async def find_service_accounts(
    pool,
    text: str = "",
    limit: int = 50,
    *,
    disabled: bool = False,
    after: Optional[str] = None,
) -> list[dict]:
    """Up to limit service accounts with text in their name and their
    workspaces, the newest first; disabled ones apart. after: the ID of the last
    one of the page before."""
    where = f" AND p.disabled_at IS {'NOT NULL' if disabled else 'NULL'}"
    text = text.strip().lower()[:200]
    if text:
        where += " AND position(%(text)s IN lower(p.display_name)) > 0"
    if after is not None:
        _check_id(after, "prn", "after")
        where += " AND p.principal_id < %(after)s"
    async with pool.connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                _SERVICE_ACCOUNTS
                + where
                + " ORDER BY p.principal_id DESC LIMIT %(limit)s",
                {"text": text, "after": after, "limit": max(1, min(limit, 101))},
                prepare=False,
            )
            return await cur.fetchall()


async def get_service_account(pool, principal_id: str) -> dict:
    """One service account. A person's ID is NotFound, like an unknown one."""
    principal_id = _check_id(principal_id, "prn", "principal_id")
    async with pool.connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                _SERVICE_ACCOUNTS + " AND p.principal_id = %s", (principal_id,)
            )
            row = await cur.fetchone()
    if row is None:
        raise NotFound(f"no service account {principal_id}")
    return row


async def create_service_account(
    pool, name: str, *, workspace_ids: Optional[list] = None, changed_by: str
) -> dict:
    """Make a service account that is a member of the workspaces (None: the
    default one), in one transaction: with all of them, or not at all. It
    holds no tenant role, so it can use the public API with an application
    key and administer nothing."""
    name = _text(name, "the name", SERVICE_ACCOUNT_NAME_MAX)
    if not name.isprintable():
        raise Invalid("the name must be one line of text")
    tenant = await get_tenant(pool)
    if workspace_ids is None:
        workspace_ids = [tenant["default_workspace_id"]]
    # Each once, in the order given.
    wanted = list(
        dict.fromkeys(_check_id(w, "wsp", "workspace_id") for w in workspace_ids)
    )
    if not wanted:
        raise Invalid("a service account needs at least one workspace")
    principal_id = new_id("prn")
    async with pool.connection() as conn:
        async with conn.transaction():
            async with conn.cursor(row_factory=dict_row) as cur:
                # The rows are locked, so that none is archived meanwhile.
                await cur.execute(
                    "SELECT workspace_id, archived_at FROM nettrades_workspace"
                    " WHERE workspace_id = ANY(%s) FOR SHARE",
                    (wanted,),
                )
                found = {r["workspace_id"]: r for r in await cur.fetchall()}
                for w in wanted:
                    if w not in found:
                        raise NotFound(f"no workspace {w}")
                    if found[w]["archived_at"] is not None:
                        raise Invalid(f"the workspace {w} is archived")
                await cur.execute(
                    "INSERT INTO nettrades_principal (principal_id, tenant_id, kind,"
                    " display_name) VALUES (%s, %s, 'service_account', %s)",
                    (principal_id, tenant["tenant_id"], name),
                )
                await _record(
                    cur,
                    "create_principal",
                    principal_id,
                    {"kind": "service_account", "display_name": name},
                    changed_by,
                )
                for w in wanted:
                    await cur.execute(
                        "INSERT INTO nettrades_workspace_membership (workspace_id,"
                        " principal_id, role, granted_by)"
                        " VALUES (%s, %s, 'member', %s)",
                        (w, principal_id, changed_by),
                    )
                    await _record(
                        cur,
                        "add_member",
                        principal_id,
                        {"workspace_id": w, "role": "member"},
                        changed_by,
                    )
    _logger.info("service account %s created by %s", principal_id, changed_by)
    return await get_service_account(pool, principal_id)


async def link_identity(
    pool, principal_id: str, issuer: str, subject: str, *, changed_by: str
) -> None:
    """Map (issuer, subject) to the principal. One identity, one principal."""
    principal_id = _check_id(principal_id, "prn", "principal_id")
    issuer = _text(issuer, "issuer", 500)
    subject = _text(subject, "subject", 255)
    try:
        async with pool.connection() as conn:
            async with conn.transaction():
                async with conn.cursor() as cur:
                    await cur.execute(
                        "INSERT INTO nettrades_principal_identity (issuer, subject,"
                        " principal_id) VALUES (%s, %s, %s)",
                        (issuer, subject, principal_id),
                    )
                    await _record(
                        cur,
                        "link_identity",
                        principal_id,
                        {"issuer": issuer, "subject": subject},
                        changed_by,
                    )
    except psycopg.errors.UniqueViolation:
        raise Exists("this identity is linked to a principal already") from None
    except psycopg.errors.ForeignKeyViolation:
        raise NotFound(f"no principal {principal_id}") from None


async def _load_principal(cur, where: str, args: tuple) -> Optional[dict]:
    """The principal matching where, with its roles and workspaces, or None."""
    await cur.execute(
        "SELECT p.principal_id, p.kind, p.display_name, p.disabled_at"
        f" FROM nettrades_principal p {where}",
        args,
    )
    p = await cur.fetchone()
    if p is None:
        return None
    await cur.execute(
        "SELECT role FROM nettrades_tenant_role WHERE principal_id = %s ORDER BY role",
        (p["principal_id"],),
    )
    roles = [r["role"] for r in await cur.fetchall()]
    await cur.execute(
        "SELECT m.workspace_id, m.role FROM nettrades_workspace_access m"
        " JOIN nettrades_workspace w ON w.workspace_id = m.workspace_id"
        " WHERE m.principal_id = %s AND w.archived_at IS NULL"
        " ORDER BY m.workspace_id",
        (p["principal_id"],),
    )
    workspaces = {r["workspace_id"]: r["role"] for r in await cur.fetchall()}
    return {
        "principal_id": p["principal_id"],
        "kind": p["kind"],
        "display_name": p["display_name"],
        "disabled": p["disabled_at"] is not None,
        "roles": roles,
        "workspaces": workspaces,
    }


async def resolve(pool, issuer: str, subject: str) -> Optional[dict]:
    """The principal for (issuer, subject), with its roles and workspaces, or
    None. A disabled principal is returned with disabled=True: the caller
    refuses it."""
    async with pool.connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            return await _load_principal(
                cur,
                "JOIN nettrades_principal_identity i ON i.principal_id = p.principal_id"
                " WHERE i.issuer = %s AND i.subject = %s",
                (issuer, subject),
            )


async def resolve_principal(pool, principal_id: str) -> Optional[dict]:
    """The principal by its ID, as resolve() returns it, or None."""
    async with pool.connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            return await _load_principal(
                cur, "WHERE p.principal_id = %s", (principal_id,)
            )


async def workspace_names(pool, workspace_ids: Iterable[str]) -> dict[str, str]:
    """The names of these workspaces, by ID."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT workspace_id, name FROM nettrades_workspace"
            " WHERE workspace_id = ANY(%s) ORDER BY lower(name), workspace_id",
            (list(workspace_ids),),
        )
        return dict(await cur.fetchall())


async def names_of(pool, changed_by: Iterable[str]) -> dict[str, str]:
    """The names a screen shows for who made a change, by what the change
    records hold (access.Caller.changed_by): a person's display name, or the
    name that a service gave ("service:Ada"). For what was changed it knows
    people, the address of an invitation and the groups. "" when there is none to show.
    Reading names never fails: a screen without them is still useful."""
    names = {}
    for value in changed_by:
        kind, _, name = value.partition(":")
        names[value] = name if kind in ("service", "development") else ""
    people = [value for value in names if value.startswith("prn_")]
    invitations = [value for value in names if value.startswith("inv_")]
    groups = [value for value in names if value.startswith("grp_")]
    if people or invitations or groups:
        try:
            async with pool.connection() as conn:
                cur = await conn.execute(
                    "SELECT principal_id, display_name FROM nettrades_principal"
                    " WHERE principal_id = ANY(%s) UNION ALL"
                    " SELECT invitation_id, email FROM nettrades_invitation"
                    " WHERE invitation_id = ANY(%s) UNION ALL"
                    " SELECT group_id, name FROM nettrades_group"
                    " WHERE group_id = ANY(%s)",
                    (people, invitations, groups),
                )
                names.update(await cur.fetchall())
        except Exception as e:
            _logger.warning("The names of people can't be read: %s", type(e).__name__)
    return names


async def disable_principal(
    pool, principal_id: str, *, reason: str, changed_by: str
) -> None:
    """Disable the principal. Disabling it again keeps the first time and
    reason, and writes no second record."""
    principal_id = _check_id(principal_id, "prn", "principal_id")
    async with pool.connection() as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                await disable_in(
                    cur, principal_id, reason=reason, changed_by=changed_by
                )


async def disable_in(cur, principal_id: str, *, reason: str, changed_by: str) -> None:
    """disable_principal() in the transaction of the cursor."""
    reason = _text(reason, "the reason", 500)
    await cur.execute(
        "UPDATE nettrades_principal SET disabled_at = now(), disabled_by = %s,"
        " disabled_reason = %s WHERE principal_id = %s AND disabled_at IS NULL"
        " RETURNING principal_id",
        (changed_by, reason, principal_id),
    )
    if await cur.fetchone() is None:
        await cur.execute(
            "SELECT 1 FROM nettrades_principal WHERE principal_id = %s",
            (principal_id,),
        )
        if await cur.fetchone() is None:
            raise NotFound(f"no principal {principal_id}")
        return
    await _record(
        cur, "disable_principal", principal_id, {"reason": reason}, changed_by
    )
    # Its application keys stop with it, in the same transaction (#179): a key
    # never outlives its owner's access.
    import application_keys

    await application_keys.revoke_for_principal(
        cur, principal_id, reason="owner disabled", changed_by=changed_by
    )
    _logger.warning("principal %s disabled by %s", principal_id, changed_by)


# -----------------------------------------------------------------------------
# Roles and memberships
# -----------------------------------------------------------------------------
async def _change(
    pool,
    sql: str,
    args: tuple,
    action: str,
    target: str,
    detail: dict,
    changed_by: str,
    *,
    missing: str,
) -> None:
    """Run one change and its record; a foreign key failure is NotFound. A
    change that changes nothing (already granted, already removed) writes no
    record."""
    try:
        async with pool.connection() as conn:
            async with conn.transaction():
                async with conn.cursor() as cur:
                    await cur.execute(sql, args)
                    if cur.rowcount:
                        await _record(cur, action, target, detail, changed_by)
    except psycopg.errors.ForeignKeyViolation:
        raise NotFound(missing) from None


async def grant_role(pool, principal_id: str, role: str, *, changed_by: str) -> None:
    principal_id = _check_id(principal_id, "prn", "principal_id")
    if role not in TENANT_ROLES:
        raise Invalid(f"role must be one of {', '.join(TENANT_ROLES)}")
    await _change(
        pool,
        "INSERT INTO nettrades_tenant_role (principal_id, role, granted_by)"
        " VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
        (principal_id, role, changed_by),
        "grant_role",
        principal_id,
        {"role": role},
        changed_by,
        missing=f"no principal {principal_id}",
    )


async def remove_role(pool, principal_id: str, role: str, *, changed_by: str) -> None:
    principal_id = _check_id(principal_id, "prn", "principal_id")
    if role not in TENANT_ROLES:
        raise Invalid(f"role must be one of {', '.join(TENANT_ROLES)}")
    await _change(
        pool,
        "DELETE FROM nettrades_tenant_role WHERE principal_id = %s AND role = %s",
        (principal_id, role),
        "remove_role",
        principal_id,
        {"role": role},
        changed_by,
        missing=f"no principal {principal_id}",
    )


async def add_member(
    pool, workspace_id: str, principal_id: str, role: str, *, changed_by: str
) -> None:
    """Add the principal to the workspace, or change its workspace role."""
    workspace_id = _check_id(workspace_id, "wsp", "workspace_id")
    principal_id = _check_id(principal_id, "prn", "principal_id")
    if role not in WORKSPACE_ROLES:
        raise Invalid(f"workspace role must be one of {', '.join(WORKSPACE_ROLES)}")
    await _change(
        pool,
        "INSERT INTO nettrades_workspace_membership (workspace_id, principal_id, role,"
        " granted_by) VALUES (%s, %s, %s, %s)"
        " ON CONFLICT (workspace_id, principal_id) DO UPDATE SET role = EXCLUDED.role,"
        " granted_by = EXCLUDED.granted_by, granted_at = now()"
        " WHERE nettrades_workspace_membership.role <> EXCLUDED.role",
        (workspace_id, principal_id, role, changed_by),
        "add_member",
        principal_id,
        {"workspace_id": workspace_id, "role": role},
        changed_by,
        missing="no such workspace or principal",
    )


async def remove_member(
    pool, workspace_id: str, principal_id: str, *, changed_by: str
) -> None:
    """Remove the principal from the workspace. Its application keys for
    that workspace are revoked in the same transaction (#179), so adding it
    back later does not bring an old key back to life."""
    workspace_id = _check_id(workspace_id, "wsp", "workspace_id")
    principal_id = _check_id(principal_id, "prn", "principal_id")
    import application_keys

    async with pool.connection() as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute(
                    "DELETE FROM nettrades_workspace_membership"
                    " WHERE workspace_id = %s AND principal_id = %s",
                    (workspace_id, principal_id),
                )
                if cur.rowcount:
                    await _record(
                        cur,
                        "remove_member",
                        principal_id,
                        {"workspace_id": workspace_id},
                        changed_by,
                    )
                    # A group may still open the same workspace (groups.py).
                    await cur.execute(
                        "SELECT 1 FROM nettrades_workspace_access"
                        " WHERE workspace_id = %s AND principal_id = %s",
                        (workspace_id, principal_id),
                    )
                    if await cur.fetchone() is None:
                        await application_keys.revoke_for_principal(
                            cur,
                            principal_id,
                            reason="owner left the workspace",
                            changed_by=changed_by,
                            workspace_id=workspace_id,
                        )


# -----------------------------------------------------------------------------
# Row-Level Security
# -----------------------------------------------------------------------------
@contextlib.asynccontextmanager
async def workspace_scope(conn, workspace_id: str):
    """Limit the rest of the current transaction to one workspace.

    Switches to the role nettrades_workspace_scope and sets
    nettrades.workspace_id, both for this transaction only (SET LOCAL), so
    they end with it. Must be used inside conn.transaction().
    """
    workspace_id = _check_id(workspace_id, "wsp", "workspace_id")
    if conn.info.transaction_status != psycopg.pq.TransactionStatus.INTRANS:
        raise Invalid("workspace_scope() must be used inside a transaction")
    await conn.execute(f"SET LOCAL ROLE {SCOPED_ROLE}")
    await conn.execute(
        "SELECT set_config('nettrades.workspace_id', %s, true)", (workspace_id,)
    )
    yield conn


@contextlib.asynccontextmanager
async def person_scope(conn, principal_id: str):
    """Limit the rest of the current transaction to what belongs to one
    person, as workspace_scope() does it for a workspace. Nothing of any
    workspace is visible."""
    principal_id = _check_id(principal_id, "prn", "principal_id")
    if conn.info.transaction_status != psycopg.pq.TransactionStatus.INTRANS:
        raise Invalid("person_scope() must be used inside a transaction")
    await conn.execute(f"SET LOCAL ROLE {SCOPED_ROLE}")
    await conn.execute(
        "SELECT set_config('nettrades.principal_id', %s, true)", (principal_id,)
    )
    yield conn
