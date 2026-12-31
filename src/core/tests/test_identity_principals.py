"""#261: map a checked access token to a principal, and the invite list.

ADR-034 decision 7: NETTRADES keeps its own principal IDs and maps
(issuer, subject) to them. An identity that is not mapped yet may sign in
the first time only when an administrator has invited its verified e-mail
address; there is no automatic sign-up.

Covered here:
  - migration 0009: the invitation and sign-in tables, and their checks;
  - invitations: create, a second one for the same address replaces the
    first, revoke, list, expiry, and a change record for each;
  - principal_for_claims: a linked identity maps to its principal; a disabled
    principal is refused (401); an unknown identity without an invitation is
    refused (403), as is an unverified e-mail address; an invitation is
    used once, in one transaction: principal, identity, tenant role,
    default-workspace membership and the change records;
  - sign-in events: recorded with the principal ID, never a token.

Database tests use the pg_database fixture (conftest.py).
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import psycopg
import pytest

import schema_migrate as sm
import tenancy
from identity import principals

INFRA = (
    Path(__file__).resolve().parents[3]
    / "deploy"
    / "docker"
    / "migrations"
    / "nettrades_infra"
)
ISSUER = "https://id.coordinator.example/realms/nettrades"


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
            await tenancy.ensure_tenant(pool, name="Test")
            return await coro_fn(pool)
        finally:
            await pool.close()

    return asyncio.run(main())


def rows(dsn, sql, *args):
    with psycopg.connect(dsn) as conn:
        return conn.execute(sql, args).fetchall()


def claims(sub="kc-1", email="Ada@Example.org", verified=True, name="Ada L"):
    return {
        "iss": ISSUER,
        "sub": sub,
        "email": email,
        "email_verified": verified,
        "name": name,
    }


# -----------------------------------------------------------------------------
# Migration 0009
# -----------------------------------------------------------------------------
def test_migration_creates_the_tables_and_checks(infra):
    names = {
        r[0]
        for r in rows(
            infra, "SELECT tablename FROM pg_tables WHERE schemaname='public'"
        )
    }
    assert {"nettrades_invitation", "nettrades_signin_event"} <= names
    with pytest.raises(psycopg.errors.CheckViolation):
        rows(
            infra,
            "INSERT INTO nettrades_invitation (invitation_id, email, role, invited_by,"
            " expires_at) VALUES (%s, 'a@b.org', 'superuser', 'x', now() + interval '1 day')",
            tenancy.new_id("inv"),
        )
    with pytest.raises(psycopg.errors.CheckViolation):
        rows(
            infra,
            "INSERT INTO nettrades_invitation (invitation_id, email, role, invited_by,"
            " expires_at) VALUES (%s, 'A@B.org', 'member', 'x', now() + interval '1 day')",
            tenancy.new_id("inv"),
        )
    with pytest.raises(psycopg.errors.CheckViolation):
        rows(infra, "INSERT INTO nettrades_signin_event (outcome) VALUES ('maybe')")
    cols = {
        r[0]
        for r in rows(
            infra,
            "SELECT column_name FROM information_schema.columns WHERE table_name IN"
            " ('nettrades_invitation', 'nettrades_signin_event')",
        )
    }
    assert not any("token" in c or "pass" in c or "secret" in c for c in cols), cols


# -----------------------------------------------------------------------------
# Invitations
# -----------------------------------------------------------------------------
def test_create_replace_revoke_and_list_invitations(infra):
    async def go(pool):
        a = await principals.create_invitation(
            pool, " Ada@Example.org ", "admin", invited_by="op"
        )
        assert a["email"] == "ada@example.org" and a["role"] == "admin"
        assert a["invitation_id"].startswith("inv_")
        b = await principals.create_invitation(
            pool, "ada@example.org", "member", invited_by="op"
        )
        open_ = await principals.list_invitations(pool)
        assert [i["invitation_id"] for i in open_] == [b["invitation_id"]]
        await principals.revoke_invitation(pool, b["invitation_id"], revoked_by="op")
        assert await principals.list_invitations(pool) == []
        everything = await principals.list_invitations(pool, include_closed=True)
        assert len(everything) == 2
        with pytest.raises(tenancy.NotFound):
            await principals.revoke_invitation(
                pool, b["invitation_id"], revoked_by="op"
            )
        for bad in ("", "no-at-sign", "a@" + "b" * 400, None):
            with pytest.raises(tenancy.Invalid):
                await principals.create_invitation(pool, bad, "member", invited_by="op")
        with pytest.raises(tenancy.Invalid):
            await principals.create_invitation(pool, "x@y.org", "root", invited_by="op")
        with pytest.raises(tenancy.Invalid):
            await principals.create_invitation(
                pool, "x@y.org", "member", invited_by="op", days=0
            )

    run(infra, go)
    actions = [
        r[0]
        for r in rows(infra, "SELECT action FROM nettrades_tenancy_change ORDER BY id")
    ]
    assert actions.count("create_invitation") == 2
    assert actions.count("revoke_invitation") == 2  # replaced, then revoked


# -----------------------------------------------------------------------------
# Claims -> principal
# -----------------------------------------------------------------------------
def test_first_sign_in_with_an_invitation_creates_and_links_the_principal(infra):
    async def go(pool):
        await principals.create_invitation(
            pool, "ada@example.org", "operator", invited_by="op"
        )
        p, first = await principals.principal_for_claims(pool, ISSUER, claims())
        assert first is True
        assert p["roles"] == ["operator"] and p["display_name"] == "Ada L"
        tenant = await tenancy.get_tenant(pool)
        assert p["workspaces"] == {tenant["default_workspace_id"]: "member"}
        again, first = await principals.principal_for_claims(pool, ISSUER, claims())
        assert first is False and again["principal_id"] == p["principal_id"]
        # The invitation is used: another identity with the same address is refused.
        with pytest.raises(principals.Refused) as e:
            await principals.principal_for_claims(pool, ISSUER, claims(sub="kc-2"))
        assert e.value.status == 403
        return p

    p = run(infra, go)
    actions = [
        r[0]
        for r in rows(infra, "SELECT action FROM nettrades_tenancy_change ORDER BY id")
    ]
    for a in (
        "create_principal",
        "link_identity",
        "grant_role",
        "add_member",
        "accept_invitation",
    ):
        assert a in actions
    (accepted_by,) = rows(infra, "SELECT accepted_by FROM nettrades_invitation")[0]
    assert accepted_by == p["principal_id"]


@pytest.mark.parametrize(
    "c",
    [
        claims(verified=False),
        claims(verified="true"),
        claims(email=None),
        claims(email="someone-else@example.org"),
    ],
)
def test_without_a_matching_verified_invitation_first_sign_in_is_refused(infra, c):
    async def go(pool):
        await principals.create_invitation(
            pool, "ada@example.org", "member", invited_by="op"
        )
        with pytest.raises(principals.Refused) as e:
            await principals.principal_for_claims(pool, ISSUER, c)
        assert e.value.status == 403

    run(infra, go)
    assert rows(infra, "SELECT count(*) FROM nettrades_principal")[0][0] == 0


def test_an_expired_or_revoked_invitation_is_refused(infra):
    async def go(pool):
        inv = await principals.create_invitation(
            pool, "ada@example.org", "member", invited_by="op"
        )
        async with pool.connection() as conn:
            await conn.execute(
                "UPDATE nettrades_invitation SET created_at = now() - interval '9 days',"
                " expires_at = now() - interval '1 day' WHERE invitation_id = %s",
                (inv["invitation_id"],),
            )
        with pytest.raises(principals.Refused):
            await principals.principal_for_claims(pool, ISSUER, claims())
        inv = await principals.create_invitation(
            pool, "ada@example.org", "member", invited_by="op"
        )
        await principals.revoke_invitation(pool, inv["invitation_id"], revoked_by="op")
        with pytest.raises(principals.Refused):
            await principals.principal_for_claims(pool, ISSUER, claims())

    run(infra, go)


def test_a_link_is_used_once_by_whoever_has_it(infra):
    async def go(pool):
        link = principals.new_link()
        inv = await principals.create_invitation(
            pool, "ada@example.org", "admin", invited_by="op", link=link
        )
        # The address alone opens nothing, verified or not.
        with pytest.raises(principals.Refused):
            await principals.principal_for_claims(pool, ISSUER, claims())
        for bad in ("", "nti_", principals.new_link(), link + "x", None):
            with pytest.raises(principals.Refused) as e:
                await principals.join(pool, ISSUER, claims(), bad)
            assert (e.value.status, e.value.reason) == (403, "invitation_link")
        # Three at once, each somebody else: one of them.
        results = await asyncio.gather(
            *(
                principals.join(
                    pool, ISSUER, claims(f"kc-{n}", "x@other.org", False), link
                )
                for n in range(3)
            ),
            return_exceptions=True,
        )
        assert sorted(map(str, results)).count("True") == 1, results
        assert sum(isinstance(r, principals.Refused) for r in results) == 2
        return inv["invitation_id"]

    used = run(infra, go)
    ((by, link_hash),) = rows(
        infra,
        "SELECT accepted_by, link_hash FROM nettrades_invitation"
        " WHERE invitation_id = %s",
        used,
    )
    assert by.startswith("prn_") and len(link_hash) == 64
    assert rows(infra, "SELECT count(*) FROM nettrades_principal")[0][0] == 1


def test_a_link_ends_and_is_not_used_up_by_somebody_who_belongs_here(infra):
    async def go(pool):
        await principals.create_invitation(
            pool, "ada@example.org", "member", invited_by="op"
        )
        p, _ = await principals.principal_for_claims(pool, ISSUER, claims())
        link = principals.new_link()
        inv = await principals.create_invitation(
            pool, "ben@example.org", "owner", invited_by="op", link=link
        )
        assert await principals.join(pool, ISSUER, claims(), link) is False
        again, _ = await principals.principal_for_claims(pool, ISSUER, claims())
        assert again["roles"] == p["roles"] == ["member"]
        async with pool.connection() as conn:
            await conn.execute(
                "UPDATE nettrades_invitation SET created_at = now() - interval '9 days',"
                " expires_at = now() - interval '1 day' WHERE invitation_id = %s",
                (inv["invitation_id"],),
            )
        with pytest.raises(principals.Refused):
            await principals.join(pool, ISSUER, claims("kc-2"), link)
        with pytest.raises(tenancy.NotFound):
            await principals.replace_link(pool, inv["invitation_id"], changed_by="op")

    run(infra, go)


def test_a_disabled_principal_is_refused_with_401(infra):
    async def go(pool):
        await principals.create_invitation(
            pool, "ada@example.org", "member", invited_by="op"
        )
        p, _ = await principals.principal_for_claims(pool, ISSUER, claims())
        await tenancy.disable_principal(
            pool, p["principal_id"], reason="left", changed_by="op"
        )
        with pytest.raises(principals.Refused) as e:
            await principals.principal_for_claims(pool, ISSUER, claims())
        assert e.value.status == 401

    run(infra, go)


def test_an_identity_from_another_issuer_is_a_different_identity(infra):
    async def go(pool):
        await principals.create_invitation(
            pool, "ada@example.org", "member", invited_by="op"
        )
        await principals.principal_for_claims(pool, ISSUER, claims())
        with pytest.raises(principals.Refused):
            await principals.principal_for_claims(pool, ISSUER + "-other", claims())

    run(infra, go)


def test_concurrent_first_sign_ins_make_one_principal(infra):
    async def go(pool):
        await principals.create_invitation(
            pool, "ada@example.org", "member", invited_by="op"
        )
        results = await asyncio.gather(
            *(
                principals.principal_for_claims(pool, ISSUER, claims())
                for _ in range(3)
            ),
            return_exceptions=True,
        )
        ids = {r[0]["principal_id"] for r in results if not isinstance(r, Exception)}
        assert len(ids) == 1, results

    run(infra, go)
    assert rows(infra, "SELECT count(*) FROM nettrades_principal")[0][0] == 1


# -----------------------------------------------------------------------------
# Sign-in events
# -----------------------------------------------------------------------------
def test_sign_in_events_are_recorded_without_tokens(infra):
    pid = tenancy.new_id("prn")

    async def go(pool):
        await principals.record_signin(pool, "refused", reason="not_invited")
        await principals.record_signin(
            pool, "signed_in", principal_id=pid, client_ip="10.0.0.5"
        )
        with pytest.raises(ValueError):
            await principals.record_signin(pool, "maybe")

    run(infra, go)
    got = rows(
        infra,
        "SELECT outcome, reason, principal_id, client_ip FROM nettrades_signin_event ORDER BY id",
    )
    assert got == [
        ("refused", "not_invited", None, None),
        ("signed_in", "", pid, "10.0.0.5"),
    ]
