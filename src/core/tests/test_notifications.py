"""#266: the Coordinator's notifications, in nettrades_infra (migration
0016), not in Odoo.

Covered here:
  - the migration: exactly one audience, the kind, the link and Row-Level
    Security, forced; under tenancy.workspace_scope a transaction sees only
    its workspace's notifications;
  - notify(): bad values refused, control characters removed, text cut to
    its limits, inside the caller's transaction when given a cursor;
  - who sees what: a principal's own, its workspaces' and its roles'; a
    member of another workspace and a disabled principal see nothing;
  - reading is per principal: a workspace notification read by one member
    stays unread for the others; read-all; reading what one cannot see is
    "not found";
  - prune() deletes old notifications and their read rows;
  - the producers: a NODE going offline and back (admins and operators,
    not members; nothing for a NODE that was never reported offline), the
    operational mode changing, a provider failing its test without its
    error text, an invited person's first sign-in;
  - the API, against the real app with the Odoo URLs unreachable.
"""

from __future__ import annotations

import asyncio
import types

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient

import inference_providers
import notifications as nt
import operational_mode
import schema_migrate as sm
import tenancy
from identity import access, tokens
from tests.test_application_keys import (  # the same signed-in test setup
    AUDIENCE,
    INFRA,
    ISSUER,
    SERVICE,
    SERVICE_KEY,
    FakeJWKS,
    bearer,
    new_key,
    run,
    sign_in,
)


def rows(dsn, sql, *args):
    with psycopg.connect(dsn) as conn:
        return conn.execute(sql, args).fetchall()


def execute(dsn, sql, *args):
    with psycopg.connect(dsn) as conn:
        conn.execute(sql, args)


@pytest.fixture
def infra(pg_database, monkeypatch):
    monkeypatch.setattr(nt, "_reported_offline", set())
    dsn = pg_database()
    sm.migrate(dsn, INFRA, log=lambda *_: None)
    return dsn


def people(dsn):
    """A tenant; Ada (admin) and Mia (member) in the default workspace;
    Rex (member) in a second workspace only; Ola (operator), no workspace."""

    async def fn(pool):
        t = await tenancy.ensure_tenant(pool, changed_by="test")
        default = t["default_workspace_id"]
        other = (await tenancy.create_workspace(pool, "Research", changed_by="test"))[
            "workspace_id"
        ]
        out = {"default": default, "other": other}
        for who, role, ws in (
            ("ada", "admin", default),
            ("mia", "member", default),
            ("rex", "member", other),
            ("ola", "operator", None),
        ):
            pid = (await tenancy.create_principal(pool, "user", who, changed_by="t"))[
                "principal_id"
            ]
            await tenancy.grant_role(pool, pid, role, changed_by="t")
            if ws:
                await tenancy.add_member(pool, ws, pid, "member", changed_by="t")
            out[who] = pid
        return out

    return run(dsn, fn)


def notify(dsn, **kw):
    kw.setdefault("kind", "security")
    kw.setdefault("title", "Something to know")
    return run(dsn, lambda pool: nt.notify(pool, **kw))


def seen(dsn, principal_id, **kw):
    return [
        r["notification_id"]
        for r in run(dsn, lambda pool: nt.list_for(pool, principal_id, **kw))
    ]


# -----------------------------------------------------------------------------
# The migration
# -----------------------------------------------------------------------------
def test_the_migration_checks_and_forces_row_level_security(infra):
    p = people(infra)
    assert rows(
        infra,
        "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class"
        " WHERE relkind = 'r' AND relname LIKE 'nettrades_notification%%'"
        " ORDER BY relname",
    ) == [
        ("nettrades_notification", True, True),
        ("nettrades_notification_read", True, True),
    ]
    insert = (
        "INSERT INTO nettrades_notification (notification_id, principal_id,"
        " workspace_id, roles, kind, severity, title, link)"
        " VALUES (%s, %s, %s, %s, %s, 'info', 't', %s)"
    )
    bad = [
        (None, None, None, "security", None),  # no audience
        (p["ada"], p["default"], None, "security", None),  # two audiences
        (None, None, ["admin", "root"], "security", None),  # not a role
        (p["ada"], None, None, "lunch", None),  # not a kind
        (p["ada"], None, None, "security", "https://elsewhere.example"),
        (p["ada"], None, None, "security", "//elsewhere.example"),
        (p["ada"], None, None, "security", "/a/../b"),
    ]
    for args in bad:
        with pytest.raises(psycopg.errors.CheckViolation):
            execute(infra, insert, tenancy.new_id("ntf"), *args)


def test_under_a_workspace_scope_only_that_workspace_is_seen(infra):
    p = people(infra)
    mine = notify(infra, workspace_id=p["default"])
    notify(infra, workspace_id=p["other"])
    notify(infra, roles=["admin"])

    async def fn(pool):
        async with pool.connection() as conn:
            async with conn.transaction():
                async with tenancy.workspace_scope(conn, p["default"]):
                    cur = await conn.execute(
                        "SELECT notification_id FROM nettrades_notification"
                    )
                    return [r[0] for r in await cur.fetchall()]

    assert run(infra, fn) == [mine]


# -----------------------------------------------------------------------------
# notify()
# -----------------------------------------------------------------------------
def test_notify_refuses_bad_values_and_cleans_text(infra):
    p = people(infra)
    for kw in (
        {"principal_id": p["ada"], "kind": "lunch"},
        {"principal_id": p["ada"], "severity": "loud"},
        {"principal_id": p["ada"], "link": "https://elsewhere.example/x"},
        {"principal_id": p["ada"], "link": "//elsewhere.example"},
        {"principal_id": p["ada"], "link": "/a/../b"},
        {"principal_id": p["ada"], "title": "   "},
        {},
        {"principal_id": p["ada"], "roles": ["admin"]},
        {"roles": ["root"]},
        {"roles": []},
    ):
        with pytest.raises((nt.Invalid, tenancy.Invalid)):
            notify(infra, **kw)
    nid = notify(
        infra,
        principal_id=p["ada"],
        title="line one\nline two\x07" + "x" * 300,
        body="b" * 5000,
    )
    ((title, body),) = rows(
        infra,
        "SELECT title, body FROM nettrades_notification WHERE notification_id = %s",
        nid,
    )
    assert title.startswith("line one line two") and len(title) == 200
    assert "\x07" not in title and len(body) == 4000


def test_notify_with_a_cursor_rolls_back_with_the_caller(infra):
    p = people(infra)

    async def fn(pool):
        async with pool.connection() as conn:
            try:
                async with conn.transaction():
                    async with conn.cursor() as cur:
                        await nt.notify(
                            cur, kind="security", title="t", principal_id=p["ada"]
                        )
                        raise RuntimeError("the change failed")
            except RuntimeError:
                pass

    run(infra, fn)
    assert rows(infra, "SELECT count(*) FROM nettrades_notification") == [(0,)]


# -----------------------------------------------------------------------------
# Who sees what, and reading
# -----------------------------------------------------------------------------
def test_each_principal_sees_its_own_its_workspaces_and_its_roles(infra):
    p = people(infra)
    to_ada = notify(infra, principal_id=p["ada"])
    to_default = notify(infra, workspace_id=p["default"])
    to_other = notify(infra, workspace_id=p["other"])
    to_ops = notify(infra, roles=list(nt.OPERATORS))

    assert set(seen(infra, p["ada"])) == {to_ada, to_default, to_ops}
    assert set(seen(infra, p["mia"])) == {to_default}
    assert set(seen(infra, p["rex"])) == {to_other}
    assert set(seen(infra, p["ola"])) == {to_ops}
    assert seen(infra, p["ada"])[0] == to_ops  # newest first
    assert len(seen(infra, p["ada"], limit=1)) == 1

    execute(
        infra,
        "UPDATE nettrades_principal SET disabled_at = now() WHERE principal_id = %s",
        p["mia"],
    )
    assert seen(infra, p["mia"]) == []


def test_an_owner_is_told_what_every_role_is_told(infra):
    p = people(infra)
    to_ops = notify(infra, roles=["operator"])
    to_audit = notify(infra, roles=["auditor"])
    assert seen(infra, p["ada"]) == []  # an administrator is neither
    run(infra, lambda pool: tenancy.grant_role(pool, p["ada"], "owner", changed_by="t"))
    assert seen(infra, p["ada"]) == [to_audit, to_ops]
    assert unread(infra, p["ada"]) == 2
    run(infra, lambda pool: nt.mark_read(pool, p["ada"], to_ops))
    assert unread(infra, p["ada"]) == 1


def unread(dsn, principal_id):
    return run(dsn, lambda pool: nt.unread(pool, principal_id))


def test_how_many_are_new(infra, monkeypatch):
    p = people(infra)
    for kw in (
        {"principal_id": p["ada"]},
        {"principal_id": p["mia"]},
        {"workspace_id": p["default"]},
        {"workspace_id": p["other"]},
        {"roles": ["admin", "operator"]},
    ):
        notify(infra, **kw)
    for who in ("ada", "mia", "rex", "ola"):
        assert unread(infra, p[who]) == len(seen(infra, p[who])) > 0
    run(infra, lambda pool: nt.mark_all_read(pool, p["ada"]))
    assert (unread(infra, p["ada"]), unread(infra, p["mia"])) == (0, 2)
    # It counts up to a limit, so that it stays quick.
    monkeypatch.setattr(nt, "MAX_COUNTED", 1)
    assert unread(infra, p["mia"]) == 1
    execute(
        infra,
        "UPDATE nettrades_principal SET disabled_at = now() WHERE principal_id = %s",
        p["mia"],
    )
    assert unread(infra, p["mia"]) == 0


def test_reading_is_per_principal(infra):
    p = people(infra)
    shared = notify(infra, workspace_id=p["default"])
    other = notify(infra, workspace_id=p["other"])

    run(infra, lambda pool: nt.mark_read(pool, p["ada"], shared))
    run(infra, lambda pool: nt.mark_read(pool, p["ada"], shared))  # again: no change
    assert seen(infra, p["ada"], unread_only=True) == []
    assert seen(infra, p["mia"], unread_only=True) == [shared]

    for bad in (other, tenancy.new_id("ntf"), "nonsense"):
        with pytest.raises(nt.NotFound):
            run(infra, lambda pool, b=bad: nt.mark_read(pool, p["ada"], b))

    notify(infra, roles=["admin"])
    assert run(infra, lambda pool: nt.mark_all_read(pool, p["ada"])) == 1
    assert seen(infra, p["ada"], unread_only=True) == []
    assert seen(infra, p["rex"], unread_only=True) == [other]


def test_prune_deletes_old_notifications_and_their_reads(infra):
    p = people(infra)
    old = notify(infra, principal_id=p["ada"])
    new = notify(infra, principal_id=p["ada"])
    run(infra, lambda pool: nt.mark_read(pool, p["ada"], old))
    execute(
        infra,
        "UPDATE nettrades_notification SET created_at = now() - interval '91 days'"
        " WHERE notification_id = %s",
        old,
    )
    assert run(infra, lambda pool: nt.prune(pool, days=92)) == 0
    assert run(infra, lambda pool: nt.prune(pool, days=90)) == 1
    assert seen(infra, p["ada"]) == [new]
    assert rows(infra, "SELECT count(*) FROM nettrades_notification_read") == [(0,)]


# -----------------------------------------------------------------------------
# Producers
# -----------------------------------------------------------------------------
def test_a_node_going_offline_and_back_tells_admins_and_operators(infra):
    p = people(infra)
    node = types.SimpleNamespace(node_id="node-7", hostname="gpu-box\nfake line")

    async def fn(pool):
        nt.configure(pool)
        try:
            await nt.node_online(node)  # never reported offline: nothing
            await nt.node_offline(node)
            await nt.node_online(node)
        finally:
            nt.configure(None)

    run(infra, fn)
    kinds = rows(
        infra,
        "SELECT kind, roles, title FROM nettrades_notification ORDER BY created_at",
    )
    assert [(k, r) for k, r, _ in kinds] == [
        ("node_offline", ["admin", "operator"]),
        ("node_online", ["admin", "operator"]),
    ]
    assert kinds[0][2] == "NODE gpu-box fake line is offline"
    assert len(seen(infra, p["ada"])) == 2 and len(seen(infra, p["ola"])) == 2
    assert seen(infra, p["mia"]) == [] and seen(infra, p["rex"]) == []


def test_watching_node_health_registers_once():
    class Monitor:
        def __init__(self):
            self.down, self.up = [], []

        def on_node_unhealthy(self, cb):
            self.down.append(cb)

        def on_node_healthy(self, cb):
            self.up.append(cb)

    m = Monitor()
    saved = nt._watching
    nt._watching = False
    try:
        nt.watch_node_health(m)
        nt.watch_node_health(m)
    finally:
        nt._watching = saved
    assert m.down == [nt.node_offline] and m.up == [nt.node_online]


def test_a_mode_change_is_told_once_and_not_when_unchanged(infra):
    p = people(infra)

    async def fn(pool):
        current = (await operational_mode.read(pool))["mode"]
        other = next(m for m in operational_mode.DISPLAY if m != current)
        await operational_mode.set_mode(pool, other, changed_by=p["ada"])
        await operational_mode.set_mode(pool, other, changed_by=p["ada"])
        return other

    mode = run(infra, fn)
    got = rows(infra, "SELECT kind, title, body FROM nettrades_notification")
    assert got == [
        (
            "mode_changed",
            f"Operational mode changed to {operational_mode.DISPLAY[mode]}",
            f"Changed by {p['ada']}.",
        )
    ]
    assert len(seen(infra, p["ola"])) == 1 and seen(infra, p["mia"]) == []


def test_a_failed_provider_test_is_told_without_its_error_text(infra):
    p = people(infra)
    execute(
        infra,
        "INSERT INTO nettrades_inference_provider (name, kind, endpoint, models,"
        " data_class_ceiling, jurisdiction, credential_ref, created_by, changed_by)"
        " VALUES ('dc-1', 'vllm', 'https://dc-1.example', '[{\"name\": \"m\"}]',"
        " 'organisation', 'GB', 'ref', 't', 't')",
    )

    class NoKey:
        async def get(self, name, endpoint):
            raise inference_providers.CredentialStoreError("upstream said SECRET-TEXT")

    run(
        infra,
        lambda pool: inference_providers.test(
            pool, NoKey(), "dc-1", changed_by=p["ola"]
        ),
    )
    got = rows(infra, "SELECT kind, title, body FROM nettrades_notification")
    assert [(k, t) for k, t, _ in got] == [
        ("provider_failed", "Inference provider dc-1 failed its test")
    ]
    assert "SECRET-TEXT" not in got[0][2]


# -----------------------------------------------------------------------------
# The API
# -----------------------------------------------------------------------------
@pytest.fixture
def coordinator(monkeypatch, pg_database):
    """The real app on fresh databases, with every Odoo URL unreachable."""
    infra_dsn, ckpt = pg_database(), pg_database()
    sm.migrate(infra_dsn, INFRA, log=lambda *_: None)
    monkeypatch.setenv("INFRA_DATABASE_URL", infra_dsn)
    monkeypatch.setenv("CHECKPOINT_DATABASE_URL", ckpt)
    monkeypatch.setenv("ODOO_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("ODOO_PROXY_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("LANGGRAPH_API_KEY", SERVICE_KEY)
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.delenv("AUTH_ENABLED", raising=False)
    monkeypatch.delenv("NETTRADES_OIDC_ISSUER", raising=False)
    monkeypatch.setattr(access, "_recorder", access._Recorder())
    import app as app_module

    with TestClient(app_module.app, raise_server_exceptions=False) as client:
        app_module.app.state.token_verifier = tokens.TokenVerifier(
            issuer=ISSUER, audience=AUDIENCE, transport=httpx.MockTransport(FakeJWKS())
        )
        yield client, infra_dsn
        app_module.app.state.token_verifier = None


def test_the_api_with_odoo_unreachable(coordinator):
    client, dsn = coordinator
    admin, _ = sign_in(client, dsn, "ada", "admin")
    member, member_id = sign_in(client, dsn, "mia", "member")

    # Each first sign-in told the administrators, newest first; Mia, a
    # member, sees neither.
    got = client.get("/notifications", headers=admin)
    assert got.status_code == 200, got.text
    body = got.json()
    assert [n["title"] for n in body["notifications"]] == [
        "mia signed in for the first time",
        "ada signed in for the first time",
    ]
    assert {n["kind"] for n in body["notifications"]} == {"invitation_accepted"}
    assert body["unread"] == 2
    assert client.get("/notifications", headers=member).json()["notifications"] == []

    nid = body["notifications"][0]["notification_id"]
    assert client.post(f"/notifications/{nid}/read", headers=member).status_code == 404
    r = client.post(f"/notifications/{nid}/read", headers=admin)
    assert r.status_code == 200 and r.json() == {"notification_id": nid, "read": True}
    left = client.get("/notifications?unread_only=true", headers=admin).json()
    assert [n["title"] for n in left["notifications"]] == [
        "ada signed in for the first time"
    ]
    assert left["unread"] == 1
    # How many are new doesn't depend on how many are shown.
    client.post("/notifications/read-all", headers=member)
    short = client.get("/notifications?limit=1", headers=admin).json()
    assert short["unread"] == 1 and len(short["notifications"]) == 1
    assert client.get("/notifications/unread", headers=admin).json() == {
        "unread": 1,
        "again_in": 60,
    }
    assert client.get("/notifications/unread").status_code == 401
    assert client.get("/notifications/unread", headers=SERVICE).status_code == 403

    run(
        dsn,
        lambda pool: nt.notify(
            pool, kind="security", title="t", principal_id=member_id
        ),
    )
    assert client.post("/notifications/read-all", headers=member).json() == {
        "marked": 1
    }

    assert client.get("/notifications?limit=0", headers=admin).status_code == 422
    assert client.get("/notifications?limit=201", headers=admin).status_code == 422
    assert client.get("/notifications").status_code == 401
    assert client.get("/notifications", headers=SERVICE).status_code == 403

    app_key = bearer(new_key(client, member)["key"])
    assert client.get("/notifications", headers=app_key).status_code == 403
    assert client.post("/notifications/read-all", headers=app_key).status_code == 403
