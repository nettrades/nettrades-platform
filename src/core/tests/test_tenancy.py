"""#29: the Coordinator's tenancy tables and Row-Level Security.

One Coordinator is one tenant (ADR-028). People and services are principals,
keyed by NETTRADES' own ID, with an (issuer, subject) mapping to their
identities (ADR-034 decision 7); sign-in itself stays in Keycloak, so no table
holds a password. Workspaces divide the tenant (ADR-044).

Covered here:
  - migration 0007: the tables, their checks, one tenant, one default
    workspace, the seven tenant roles, no password columns;
  - tenancy.py: creating the tenant at first start (idempotent), workspaces,
    principals and identities, roles and memberships, disabling, resolving
    (issuer, subject), and a change record for each change;
  - Row-Level Security: inside workspace_scope() a session sees and changes
    only its own workspace's rows, and nothing without a workspace.

Database tests use the pg_database fixture (conftest.py).
"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

import psycopg
import pytest

import schema_migrate as sm
import tenancy

INFRA = (
    Path(__file__).resolve().parents[3]
    / "deploy"
    / "docker"
    / "migrations"
    / "nettrades_infra"
)
ROLES = {"owner", "admin", "operator", "developer", "reviewer", "member", "auditor"}
ISSUER = "https://coordinator.example/realms/nettrades"


@pytest.fixture
def infra(pg_database):
    dsn = pg_database()
    sm.migrate(dsn, INFRA, log=lambda *_: None)
    return dsn


def run(dsn, coro_fn):
    from psycopg_pool import AsyncConnectionPool

    async def main():
        pool = AsyncConnectionPool(dsn, min_size=1, max_size=3, open=False)
        await pool.open()
        try:
            return await coro_fn(pool)
        finally:
            await pool.close()

    return asyncio.run(main())


def rows(dsn, sql, *args):
    with psycopg.connect(dsn) as conn:
        return conn.execute(sql, args).fetchall()


# -----------------------------------------------------------------------------
# IDs
# -----------------------------------------------------------------------------
def test_ids_are_prefixed_ulids_and_sort_by_time():
    a = tenancy.new_id("tnt")
    b = tenancy.new_id("tnt")
    assert re.fullmatch(r"tnt_[0-9A-HJKMNP-TV-Z]{26}", a)
    assert a != b
    assert tenancy.new_id("wsp").startswith("wsp_")
    with pytest.raises(ValueError):
        tenancy.new_id("bad")


# -----------------------------------------------------------------------------
# Migration
# -----------------------------------------------------------------------------
def test_no_table_holds_a_password(infra):
    cols = rows(
        infra,
        "SELECT table_name, column_name FROM information_schema.columns"
        " WHERE table_schema = 'public'",
    )
    # Passwords stay in Keycloak. Other hashes (the NODE enrolment token) and
    # secret names in the audit log are not passwords.
    assert not [c for c in cols if re.search(r"pass|pwd", c[1])]
    names = {t for t, _ in cols}
    assert "nettrades_users" not in names and "nettrades_api_keys" not in names


def test_keycloak_ids_appear_only_in_the_identity_mapping(infra):
    cols = rows(
        infra,
        "SELECT table_name FROM information_schema.columns"
        " WHERE table_schema = 'public' AND column_name IN ('issuer', 'subject')",
    )
    # Somebody who asks to join has no principal yet, so their request has the
    # ID itself; it is gone when they are let in.
    assert {t for (t,) in cols} == {
        "nettrades_principal_identity",
        "nettrades_join_request",
    }


def test_only_one_tenant_and_one_default_workspace_can_exist(infra):
    run(infra, lambda pool: tenancy.ensure_tenant(pool, name="Org"))
    (tid,) = rows(infra, "SELECT tenant_id FROM nettrades_tenant")[0]
    with pytest.raises(psycopg.errors.UniqueViolation):
        with psycopg.connect(infra) as c:
            c.execute(
                "INSERT INTO nettrades_tenant (tenant_id, name) VALUES (%s, 'x')",
                (tenancy.new_id("tnt"),),
            )
    with pytest.raises(psycopg.errors.UniqueViolation):
        with psycopg.connect(infra) as c:
            c.execute(
                "INSERT INTO nettrades_workspace (workspace_id, tenant_id, name, is_default)"
                " VALUES (%s, %s, 'second default', true)",
                (tenancy.new_id("wsp"), tid),
            )


def test_a_role_outside_the_seven_is_refused_by_the_database(infra):
    async def go(pool):
        await tenancy.ensure_tenant(pool, name="Org")
        return await tenancy.create_principal(pool, "user", "Ada", changed_by="t")

    p = run(infra, go)
    for role in ROLES:
        with psycopg.connect(infra) as c:
            c.execute(
                "INSERT INTO nettrades_tenant_role (principal_id, role, granted_by)"
                " VALUES (%s, %s, 't')",
                (p["principal_id"], role),
            )
    with pytest.raises(psycopg.errors.CheckViolation):
        with psycopg.connect(infra) as c:
            c.execute(
                "INSERT INTO nettrades_tenant_role (principal_id, role, granted_by)"
                " VALUES (%s, 'superuser', 't')",
                (p["principal_id"],),
            )
    with pytest.raises(psycopg.errors.CheckViolation):
        with psycopg.connect(infra) as c:
            c.execute(
                "UPDATE nettrades_principal SET kind = 'robot' WHERE principal_id = %s",
                (p["principal_id"],),
            )


def test_the_migration_applies_on_top_of_0006_and_the_previous_release_still_works(
    pg_database, tmp_path
):
    dsn = pg_database()
    previous = tmp_path / "previous"
    previous.mkdir()
    for f in sorted(INFRA.glob("*.sql")):
        if f.name < "0007":
            (previous / f.name).write_text(f.read_text())
    sm.migrate(dsn, previous, log=lambda *_: None)
    sm.migrate(dsn, INFRA, log=lambda *_: None)
    # The previous release (without 0007) still starts: the runner accepts a
    # database that is ahead of it, as long as nothing it knows is pending.
    sm.migrate(dsn, previous, log=lambda *_: None)
    assert rows(dsn, "SELECT count(*) FROM nettrades_tenant") == [(0,)]


# -----------------------------------------------------------------------------
# tenancy.py
# -----------------------------------------------------------------------------
def test_first_start_creates_the_tenant_and_default_workspace_once(infra):
    async def go(pool):
        first = await tenancy.ensure_tenant(pool, name="Org")
        second = await tenancy.ensure_tenant(pool, name="Other name")
        both = await asyncio.gather(
            tenancy.ensure_tenant(pool), tenancy.ensure_tenant(pool)
        )
        return first, second, both

    first, second, both = run(infra, go)
    assert first["tenant_id"] == second["tenant_id"] == both[0]["tenant_id"]
    assert second["name"] == "Org"
    assert first["default_workspace_id"].startswith("wsp_")
    assert rows(infra, "SELECT count(*) FROM nettrades_workspace WHERE is_default") == [
        (1,)
    ]
    assert rows(infra, "SELECT action FROM nettrades_tenancy_change ORDER BY id") == [
        ("create_tenant",)
    ]


def test_principals_identities_roles_and_memberships(infra):
    async def go(pool):
        t = await tenancy.ensure_tenant(pool, name="Org")
        ws = await tenancy.create_workspace(pool, "Research", changed_by="admin")
        with pytest.raises(tenancy.Invalid):
            await tenancy.create_workspace(pool, "research", changed_by="admin")
        ada = await tenancy.create_principal(pool, "user", "Ada", changed_by="admin")
        bot = await tenancy.create_principal(
            pool, "service_account", "ci-bot", changed_by="admin"
        )
        await tenancy.link_identity(
            pool, ada["principal_id"], ISSUER, "kc-sub-1", changed_by="admin"
        )
        with pytest.raises(tenancy.Exists):
            await tenancy.link_identity(
                pool, bot["principal_id"], ISSUER, "kc-sub-1", changed_by="admin"
            )
        await tenancy.grant_role(
            pool, ada["principal_id"], "developer", changed_by="admin"
        )
        await tenancy.grant_role(
            pool, ada["principal_id"], "developer", changed_by="admin"
        )
        with pytest.raises(tenancy.Invalid):
            await tenancy.grant_role(
                pool, ada["principal_id"], "root", changed_by="admin"
            )
        await tenancy.add_member(
            pool, ws["workspace_id"], ada["principal_id"], "admin", changed_by="admin"
        )
        await tenancy.add_member(
            pool,
            t["default_workspace_id"],
            ada["principal_id"],
            "member",
            changed_by="admin",
        )
        with pytest.raises(tenancy.Invalid):
            await tenancy.add_member(
                pool,
                ws["workspace_id"],
                bot["principal_id"],
                "owner",
                changed_by="admin",
            )

        who = await tenancy.resolve(pool, ISSUER, "kc-sub-1")
        assert who["principal_id"] == ada["principal_id"]
        assert who["kind"] == "user" and who["disabled"] is False
        assert who["roles"] == ["developer"]
        assert who["workspaces"] == {
            ws["workspace_id"]: "admin",
            t["default_workspace_id"]: "member",
        }
        assert await tenancy.resolve(pool, ISSUER, "unknown") is None
        assert await tenancy.resolve(pool, "https://other-issuer", "kc-sub-1") is None

        await tenancy.remove_role(
            pool, ada["principal_id"], "developer", changed_by="admin"
        )
        await tenancy.remove_member(
            pool, ws["workspace_id"], ada["principal_id"], changed_by="admin"
        )
        who = await tenancy.resolve(pool, ISSUER, "kc-sub-1")
        assert who["roles"] == [] and list(who["workspaces"]) == [
            t["default_workspace_id"]
        ]
        with pytest.raises(tenancy.NotFound):
            await tenancy.grant_role(
                pool, "prn_" + "0" * 26, "member", changed_by="admin"
            )

    run(infra, go)
    actions = [
        a
        for (a,) in rows(
            infra, "SELECT action FROM nettrades_tenancy_change ORDER BY id"
        )
    ]
    assert actions == [
        "create_tenant",
        "create_workspace",
        "create_principal",
        "create_principal",
        "link_identity",
        "grant_role",
        "add_member",
        "add_member",
        "remove_role",
        "remove_member",
    ]


def test_disabling_a_principal_is_recorded_and_resolves_as_disabled(infra):
    async def go(pool):
        await tenancy.ensure_tenant(pool, name="Org")
        p = await tenancy.create_principal(
            pool, "service_account", "ci-bot", changed_by="a"
        )
        await tenancy.link_identity(
            pool, p["principal_id"], ISSUER, "svc-1", changed_by="a"
        )
        await tenancy.disable_principal(
            pool, p["principal_id"], reason="left", changed_by="a"
        )
        who = await tenancy.resolve(pool, ISSUER, "svc-1")
        assert who["disabled"] is True
        # Disabling twice keeps the first time and reason.
        await tenancy.disable_principal(
            pool, p["principal_id"], reason="again", changed_by="b"
        )
        return p

    p = run(infra, go)
    assert rows(
        infra,
        "SELECT disabled_reason, disabled_by FROM nettrades_principal"
        " WHERE principal_id = %s",
        p["principal_id"],
    ) == [("left", "a")]
    assert rows(
        infra,
        "SELECT count(*) FROM nettrades_tenancy_change"
        " WHERE action = 'disable_principal'",
    ) == [(1,)]


def test_a_failed_change_writes_no_record(infra):
    async def go(pool):
        await tenancy.ensure_tenant(pool, name="Org")
        with pytest.raises(tenancy.NotFound):
            await tenancy.add_member(
                pool, "wsp_" + "0" * 26, "prn_" + "0" * 26, "member", changed_by="a"
            )

    run(infra, go)
    assert rows(infra, "SELECT action FROM nettrades_tenancy_change") == [
        ("create_tenant",)
    ]


# -----------------------------------------------------------------------------
# Row-Level Security
# -----------------------------------------------------------------------------
def test_a_workspace_session_sees_and_changes_only_its_own_rows(infra):
    async def setup(pool):
        t = await tenancy.ensure_tenant(pool, name="Org")
        a = await tenancy.create_workspace(pool, "A", changed_by="t")
        b = await tenancy.create_workspace(pool, "B", changed_by="t")
        ada = await tenancy.create_principal(pool, "user", "Ada", changed_by="t")
        bob = await tenancy.create_principal(pool, "user", "Bob", changed_by="t")
        await tenancy.add_member(
            pool, a["workspace_id"], ada["principal_id"], "member", changed_by="t"
        )
        await tenancy.add_member(
            pool, b["workspace_id"], bob["principal_id"], "member", changed_by="t"
        )
        return t, a, b, ada, bob

    t, a, b, ada, bob = run(infra, setup)

    async def check(pool):
        async with pool.connection() as conn:
            async with conn.transaction():
                async with tenancy.workspace_scope(conn, a["workspace_id"]):
                    cur = await conn.execute(
                        "SELECT workspace_id, principal_id FROM nettrades_workspace_membership"
                    )
                    seen = await cur.fetchall()
                    cur = await conn.execute(
                        "SELECT workspace_id FROM nettrades_workspace"
                    )
                    workspaces = await cur.fetchall()
                    # Changing B's rows from A's scope touches nothing.
                    cur = await conn.execute(
                        "UPDATE nettrades_workspace_membership SET role = 'admin'"
                        " WHERE workspace_id = %s",
                        (b["workspace_id"],),
                    )
                    updated = cur.rowcount
                    cur = await conn.execute(
                        "DELETE FROM nettrades_workspace_membership WHERE workspace_id = %s",
                        (b["workspace_id"],),
                    )
                    deleted = cur.rowcount
                    # Writing a row into B from A's scope is refused.
                    with pytest.raises(psycopg.errors.InsufficientPrivilege):
                        async with conn.transaction():
                            await conn.execute(
                                "INSERT INTO nettrades_workspace_membership"
                                " (workspace_id, principal_id, role, granted_by)"
                                " VALUES (%s, %s, 'member', 'x')",
                                (b["workspace_id"], ada["principal_id"]),
                            )
        return seen, workspaces, updated, deleted

    seen, workspaces, updated, deleted = run(infra, check)
    assert seen == [(a["workspace_id"], ada["principal_id"])]
    assert workspaces == [(a["workspace_id"],)]
    assert updated == 0 and deleted == 0
    assert rows(
        infra,
        "SELECT role FROM nettrades_workspace_membership" " WHERE workspace_id = %s",
        b["workspace_id"],
    ) == [("member",)]


def test_without_a_workspace_the_scoped_role_sees_nothing(infra):
    async def setup(pool):
        await tenancy.ensure_tenant(pool, name="Org")
        ws = await tenancy.create_workspace(pool, "A", changed_by="t")
        p = await tenancy.create_principal(pool, "user", "Ada", changed_by="t")
        await tenancy.add_member(
            pool, ws["workspace_id"], p["principal_id"], "member", changed_by="t"
        )

    run(infra, setup)

    async def check(pool):
        async with pool.connection() as conn:
            async with conn.transaction():
                await conn.execute(f"SET LOCAL ROLE {tenancy.SCOPED_ROLE}")
                cur = await conn.execute(
                    "SELECT count(*) FROM nettrades_workspace_membership"
                )
                return (await cur.fetchone())[0]

    assert run(infra, check) == 0


def test_workspace_scope_needs_a_transaction_and_a_valid_id(infra):
    async def go(pool):
        async with pool.connection() as conn:
            with pytest.raises(tenancy.Invalid):
                async with conn.transaction():
                    async with tenancy.workspace_scope(conn, "not-an-id"):
                        pass
            with pytest.raises(tenancy.Invalid):
                async with tenancy.workspace_scope(conn, tenancy.new_id("wsp")):
                    pass

    run(infra, go)


def test_the_scope_ends_with_the_transaction(infra):
    async def go(pool):
        await tenancy.ensure_tenant(pool, name="Org")
        async with pool.connection() as conn:
            async with conn.transaction():
                async with tenancy.workspace_scope(conn, tenancy.new_id("wsp")):
                    pass
            cur = await conn.execute(
                "SELECT current_user, current_setting('nettrades.workspace_id', true)"
            )
            return await cur.fetchone()

    user, setting = run(infra, go)
    assert user != tenancy.SCOPED_ROLE
    assert setting in (None, "")
