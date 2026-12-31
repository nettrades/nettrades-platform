"""#179: application keys for the Coordinator's public API (ADR-044).

Covered here:
  - the key's form ("ntk_c_" and 43 base64url characters), and that only its
    SHA-256 hash and last 4 characters are stored, never the key; the key
    appears in no log line and no change record;
  - migration 0013: the scopes check, Row-Level Security forced, and no right
    at all for nettrades_workspace_scope;
  - authenticate(): unknown, revoked or expired keys, a disabled owner and an
    owner who left the workspace are all 401; a missing scope is 403; the
    quotas per minute and per day, of the key and of each visitor of a website
    (#843), give OverQuota with the seconds left, and
    many requests at once never take more than the quota;
  - disabling an owner, or removing it from the workspace, revokes its keys
    in the same transaction, with a change record each;
  - the API, against the real app: keys are made, listed and revoked by
    signed-in principals; the key is in the creation answer only; scopes are
    enforced on the agent routes; another workspace's thread is not found;
    administration routes answer 403 to any application key; over quota is
    429 with Retry-After; who may make keys for whom;
  - the exact list of routes that accept application keys.

Database tests use the pg_database fixture (conftest.py).
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import os
import re
import time
from pathlib import Path
from types import SimpleNamespace

import httpx
import jwt
import psycopg
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

import application_keys as ak
import schema_migrate as sm
import tenancy
from identity import access, principals, tokens

INFRA = (
    Path(__file__).resolve().parents[3]
    / "deploy"
    / "docker"
    / "migrations"
    / "nettrades_infra"
)
SERVICE_KEY = "test-service-key-0123456789"
ISSUER = "https://id.coordinator.example/realms/nettrades"
AUDIENCE = "nettrades-api"

_PRIV = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_JWK = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(_PRIV.public_key()))
_JWK.update({"kid": "k1", "use": "sig", "alg": "RS256"})


# -----------------------------------------------------------------------------
# Helpers
# -----------------------------------------------------------------------------
def run(dsn, fn, max_size=3):
    from psycopg_pool import AsyncConnectionPool

    async def main():
        pool = AsyncConnectionPool(dsn, min_size=1, max_size=max_size, open=False)
        await pool.open()
        try:
            return await fn(pool)
        finally:
            await pool.close()

    return asyncio.run(main())


def rows(dsn, sql, *args):
    with psycopg.connect(dsn) as conn:
        return conn.execute(sql, args).fetchall()


def execute(dsn, sql, *args):
    with psycopg.connect(dsn) as conn:
        conn.execute(sql, args)


@pytest.fixture
def infra(pg_database):
    dsn = pg_database()
    sm.migrate(dsn, INFRA, log=lambda *_: None)
    return dsn


def setup_people(dsn):
    """A tenant with its default workspace, a second workspace, a user who
    is a member of both, and a service account in the default one."""

    async def fn(pool):
        t = await tenancy.ensure_tenant(pool, changed_by="test")
        default = t["default_workspace_id"]
        other = (await tenancy.create_workspace(pool, "Research", changed_by="test"))[
            "workspace_id"
        ]
        user = (await tenancy.create_principal(pool, "user", "Uma", changed_by="test"))[
            "principal_id"
        ]
        robot = (
            await tenancy.create_principal(
                pool, "service_account", "Nightly job", changed_by="test"
            )
        )["principal_id"]
        for ws in (default, other):
            await tenancy.add_member(pool, ws, user, "member", changed_by="test")
        await tenancy.add_member(pool, default, robot, "member", changed_by="test")
        return {"default": default, "other": other, "user": user, "robot": robot}

    return run(dsn, fn)


def make_key(dsn, principal_id, scopes=("agents",), **kw):
    return run(
        dsn,
        lambda pool: ak.create(
            pool,
            principal_id=principal_id,
            workspace_id=kw.pop("workspace_id", None),
            name=kw.pop("name", "a key"),
            scopes=list(scopes),
            created_by="test",
            **kw,
        ),
    )


def authenticate(dsn, key, scope="agents", visitor=None):
    return run(dsn, lambda pool: ak.authenticate(pool, key, scope, visitor))


# -----------------------------------------------------------------------------
# The key and what is stored
# -----------------------------------------------------------------------------
def test_the_key_form():
    a, b = ak.new_key(), ak.new_key()
    assert re.fullmatch(r"ntk_c_[A-Za-z0-9_-]{43}", a) and a != b
    assert ak.looks_like_key(a)
    # A NODE key (#178) is not a Coordinator key, and no key works at both.
    assert not ak.looks_like_key("ntk_" + "A" * 43)
    assert ak.hash_key(a) == hashlib.sha256(a.encode()).hexdigest()


def test_only_the_hash_is_stored_and_the_key_is_never_logged(infra, caplog):
    p = setup_people(infra)
    caplog.set_level(logging.DEBUG)
    key, record = make_key(infra, p["user"], scopes=("agents", "inference"))
    assert "key_hash" not in record and record["last4"] == key[-4:]
    authenticate(infra, key)
    run(infra, lambda pool: ak.revoke(pool, record["key_id"], changed_by="test"))
    with pytest.raises(ak.Refused):
        authenticate(infra, key)

    ((stored,),) = rows(
        infra, "SELECT row_to_json(k)::text FROM nettrades_application_key k"
    )
    assert key not in stored
    assert hashlib.sha256(key.encode()).hexdigest() in stored
    changes = rows(
        infra, "SELECT detail::text, action FROM nettrades_application_key_change"
    )
    assert [c[1] for c in changes] == ["create", "revoke"]
    assert all(key not in c[0] and ak.hash_key(key) not in c[0] for c in changes)
    assert key not in caplog.text and ak.hash_key(key) not in caplog.text
    assert key[:20] not in caplog.text


# -----------------------------------------------------------------------------
# Migration 0013
# -----------------------------------------------------------------------------
def test_the_migration_checks_scopes_and_forces_row_level_security(infra):
    p = setup_people(infra)
    _, record = make_key(infra, p["user"])
    with pytest.raises(psycopg.errors.CheckViolation):
        execute(
            infra,
            "UPDATE nettrades_application_key SET scopes = ARRAY['admin']"
            " WHERE key_id = %s",
            record["key_id"],
        )
    forced = rows(
        infra,
        "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class"
        " WHERE relname LIKE 'nettrades_application_key%%' AND relkind = 'r'"
        " ORDER BY relname",
    )
    assert forced == [
        ("nettrades_application_key", True, True),
        ("nettrades_application_key_change", True, True),
    ]
    rights = rows(
        infra,
        "SELECT has_table_privilege('nettrades_workspace_scope',"
        " 'nettrades_application_key', 'SELECT'),"
        " has_table_privilege('nettrades_workspace_scope',"
        " 'nettrades_application_key_change', 'SELECT')",
    )
    assert rights == [(False, False)]


def test_a_new_key_without_a_workspace_is_in_the_default_one(infra):
    p = setup_people(infra)
    _, record = make_key(infra, p["user"])
    assert record["workspace_id"] == p["default"]
    _, record = make_key(infra, p["user"], workspace_id=p["other"])
    assert record["workspace_id"] == p["other"]


def test_creating_refuses_bad_values_and_non_members(infra):
    p = setup_people(infra)
    for kw in (
        {"scopes": ("admin",)},
        {"scopes": ()},
        {"name": " "},
        {"expires_in_days": 0},
        {"quota_per_minute": True},
    ):
        scopes = kw.pop("scopes", ("agents",))
        with pytest.raises(ak.Invalid):
            make_key(infra, p["user"], scopes=scopes, **kw)
    # The service account is not a member of "Research".
    with pytest.raises(ak.Invalid, match="not a member"):
        make_key(infra, p["robot"], workspace_id=p["other"])
    assert rows(infra, "SELECT count(*) FROM nettrades_application_key") == [(0,)]


# -----------------------------------------------------------------------------
# authenticate()
# -----------------------------------------------------------------------------
def test_refusals_are_401_without_saying_why(infra):
    p = setup_people(infra)
    key, record = make_key(infra, p["user"])
    assert authenticate(infra, key).principal_id == p["user"]

    for bad in ("", "ntk_c_short", "ntk_" + "A" * 43, ak.new_key()):
        with pytest.raises(ak.Refused) as e:
            authenticate(infra, bad)
        assert e.value.status == 401 and str(e.value) == "Unauthorized"

    expired, rec = make_key(infra, p["user"], expires_in_days=1)
    execute(
        infra,
        "UPDATE nettrades_application_key SET created_at = now() - interval '3 days',"
        " expires_at = now() - interval '1 second' WHERE key_id = %s",
        rec["key_id"],
    )
    with pytest.raises(ak.Refused) as e:
        authenticate(infra, expired)
    assert e.value.status == 401 and str(e.value) == "Unauthorized"


def test_a_missing_scope_is_403(infra):
    p = setup_people(infra)
    key, _ = make_key(infra, p["user"], scopes=("inference",))
    assert authenticate(infra, key, "inference").scopes == ("inference",)
    with pytest.raises(ak.Refused) as e:
        authenticate(infra, key, "agents")
    assert e.value.status == 403


def test_disabling_the_owner_revokes_its_keys_at_once(infra):
    p = setup_people(infra)
    k1, _ = make_key(infra, p["user"])
    k2, _ = make_key(infra, p["user"], workspace_id=p["other"])
    run(
        infra,
        lambda pool: tenancy.disable_principal(
            pool, p["user"], reason="left the company", changed_by="test"
        ),
    )
    for k in (k1, k2):
        with pytest.raises(ak.Refused):
            authenticate(infra, k)
    revoked = rows(
        infra,
        "SELECT revoked_reason, revoked_by FROM nettrades_application_key"
        " ORDER BY key_id",
    )
    assert revoked == [("owner disabled", "test")] * 2
    assert rows(
        infra,
        "SELECT count(*) FROM nettrades_application_key_change WHERE action = 'revoke'",
    ) == [(2,)]


def test_leaving_a_workspace_revokes_that_workspaces_keys_only(infra):
    p = setup_people(infra)
    stays, _ = make_key(infra, p["user"])
    goes, _ = make_key(infra, p["user"], workspace_id=p["other"])
    run(
        infra,
        lambda pool: tenancy.remove_member(
            pool, p["other"], p["user"], changed_by="test"
        ),
    )
    with pytest.raises(ak.Refused):
        authenticate(infra, goes)
    assert authenticate(infra, stays).workspace_id == p["default"]
    # Joining again does not bring the old key back.
    run(
        infra,
        lambda pool: tenancy.add_member(
            pool, p["other"], p["user"], "member", changed_by="test"
        ),
    )
    with pytest.raises(ak.Refused):
        authenticate(infra, goes)


def early_in_the_minute():
    """Waits when the minute is about to turn, which would start a new count
    in the middle of a test."""
    if (left := 60 - time.time() % 60) < 15:
        time.sleep(left)


def test_the_quota_per_minute(infra):
    p = setup_people(infra)
    key, rec = make_key(infra, p["user"], quota_per_minute=3)
    early_in_the_minute()
    for _ in range(3):
        authenticate(infra, key)
    with pytest.raises(ak.OverQuota) as e:
        authenticate(infra, key)
    assert e.value.which == "minute" and 1 <= e.value.retry_after <= 60
    # A new minute starts a new count.
    execute(
        infra,
        "UPDATE nettrades_application_key SET minute_start = minute_start"
        " - interval '1 minute' WHERE key_id = %s",
        rec["key_id"],
    )
    authenticate(infra, key)
    ((total,),) = rows(
        infra,
        "SELECT total_requests FROM nettrades_application_key WHERE key_id = %s",
        rec["key_id"],
    )
    assert total == 4


def test_the_quota_per_day_is_reported_when_used_up(infra):
    p = setup_people(infra)
    key, _ = make_key(infra, p["user"], quota_per_minute=5, quota_per_day=2)
    authenticate(infra, key)
    authenticate(infra, key)
    with pytest.raises(ak.OverQuota) as e:
        authenticate(infra, key)
    assert e.value.which == "day" and 1 <= e.value.retry_after <= 86400


def test_requests_at_once_never_take_more_than_the_quota(infra):
    p = setup_people(infra)
    key, _ = make_key(infra, p["user"], quota_per_minute=5)

    async def fn(pool):
        async def one():
            try:
                await ak.authenticate(pool, key, "agents")
                return "ok"
            except ak.OverQuota:
                return "over"

        return await asyncio.gather(*(one() for _ in range(20)))

    early_in_the_minute()
    assert run(infra, fn, max_size=10).count("ok") == 5


def test_each_visitor_has_a_limit_of_their_own(infra):
    """#843: a website asks with one key and names each visitor."""
    p = setup_people(infra)
    limits = {"visitor_per_minute": 2, "visitor_per_day": 3, "quota_per_day": 5}
    key, rec = make_key(infra, p["user"], ("agents", "models:read"), **limits)
    assert (rec["visitor_per_minute"], rec["visitor_per_day"]) == (2, 3)
    early_in_the_minute()
    for _ in range(2):
        authenticate(infra, key, visitor="customer-1")
    with pytest.raises(ak.OverQuota, match="the visitor's quota per minute") as e:
        authenticate(infra, key, visitor="customer-1")
    assert 1 <= e.value.retry_after <= 60
    authenticate(infra, key, visitor="customer-2")

    def a_minute_later():
        execute(
            infra,
            "UPDATE nettrades_visitor SET minute_start = minute_start"
            " - interval '1 minute'",
        )

    def counts():
        return sorted(
            rows(infra, "SELECT minute_count, day_count FROM nettrades_visitor")
        )

    a_minute_later()
    authenticate(infra, key, visitor="customer-1")
    a_minute_later()
    with pytest.raises(ak.OverQuota, match="the visitor's quota per day") as e:
        authenticate(infra, key, visitor="customer-1")
    assert 1 <= e.value.retry_after <= 86400
    # What was refused took nothing from the others: 4 of the key's 5 are used.
    authenticate(infra, key, visitor="customer-3")
    before = counts()
    with pytest.raises(ak.OverQuota, match="the key's quota per day"):
        authenticate(infra, key, visitor="customer-4")
    # And when the key's is used up, no visitor pays for it.
    assert counts() == before and len(before) == 3


def test_a_key_with_such_a_limit_needs_to_hear_who_asks(infra):
    p = setup_people(infra)
    key, _ = make_key(infra, p["user"], ("agents", "models:read"), visitor_per_minute=9)
    for wrong in (None, "", "two words", "a\n", "ü", "x" * 201):
        with pytest.raises(ak.Invalid, match="X-NETTRADES-Visitor"):
            authenticate(infra, key, visitor=wrong)
    authenticate(infra, key, "models:read")  # the same for all of them
    authenticate(infra, key, visitor="x" * 200)
    # Another key doesn't care, and keeps nothing about it.
    other, _ = make_key(infra, p["user"])
    authenticate(infra, other, visitor="customer-1")
    authenticate(infra, other)
    assert rows(infra, "SELECT count(*) FROM nettrades_visitor") == [(1,)]


def test_the_visitors_name_cannot_be_found_out_and_goes_the_next_day(infra):
    p = setup_people(infra)
    one, _ = make_key(infra, p["user"], visitor_per_day=9)
    two, _ = make_key(infra, p["user"], visitor_per_day=9)
    for key in (one, two):
        authenticate(infra, key, visitor="42")
    kept = [bytes(v) for (v,) in rows(infra, "SELECT visitor FROM nettrades_visitor")]
    hashes = [bytes.fromhex(ak.hash_key(k)) for k in (one, two)]
    guesses = {hashlib.sha256(b"42").digest()}
    guesses |= {hmac.digest(h, b"42", "sha256") for h in hashes}
    # Another name for each key, and none that the stored hash could make.
    assert len(set(kept)) == 2 and not guesses & set(kept)

    def forget():
        run(infra, lambda pool: ak._forget_visitors(SimpleNamespace(pool=pool)))

    forget()
    assert rows(infra, "SELECT count(*) FROM nettrades_visitor") == [(2,)]
    execute(
        infra,
        "UPDATE nettrades_visitor SET day_start = day_start - interval '1 day'"
        " WHERE visitor = %s",
        kept[0],
    )
    forget()
    assert rows(infra, "SELECT count(*) FROM nettrades_visitor") == [(1,)]


def test_one_visitor_at_once_never_takes_more_than_their_limit(infra):
    p = setup_people(infra)
    key, _ = make_key(infra, p["user"], visitor_per_minute=5)

    async def fn(pool):
        async def one(who):
            try:
                await ak.authenticate(pool, key, "agents", who)
                return who
            except ak.OverQuota:
                return "over"

        who = [name for name in ("a", "b") for _ in range(10)]
        return await asyncio.gather(*(one(w) for w in who))

    early_in_the_minute()
    got = run(infra, fn, max_size=10)
    assert (got.count("a"), got.count("b"), got.count("over")) == (5, 5, 10)


def test_only_the_owner_revokes_with_owner_set(infra):
    p = setup_people(infra)
    _, rec = make_key(infra, p["user"])
    with pytest.raises(ak.NotFound):
        run(
            infra,
            lambda pool: ak.revoke(
                pool, rec["key_id"], changed_by="x", owner=p["robot"]
            ),
        )
    row = run(
        infra,
        lambda pool: ak.revoke(pool, rec["key_id"], changed_by="u", owner=p["user"]),
    )
    assert row["revoked_at"] is not None
    # Again: nothing changes, nothing more is recorded.
    run(infra, lambda pool: ak.revoke(pool, rec["key_id"], changed_by="u"))
    assert rows(
        infra,
        "SELECT count(*) FROM nettrades_application_key_change WHERE action = 'revoke'",
    ) == [(1,)]


# -----------------------------------------------------------------------------
# The API
# -----------------------------------------------------------------------------
class FakeJWKS:
    def __call__(self, request):
        return httpx.Response(200, json={"keys": [_JWK]})


def token(sub, sid="s1"):
    now = int(time.time())
    claims = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "sub": sub,
        "typ": "Bearer",
        "sid": sid,
        "iat": now,
        "auth_time": now,
        "exp": now + 300,
        "email": f"{sub}@example.org",
        "email_verified": True,
        "name": sub,
    }
    return jwt.encode(claims, _PRIV, algorithm="RS256", headers={"kid": "k1"})


def bearer(value):
    return {"Authorization": f"Bearer {value}"}


SERVICE = {"X-API-Key": SERVICE_KEY}


@pytest.fixture
def coordinator(monkeypatch, pg_database):
    infra_dsn, ckpt = pg_database(), pg_database()
    sm.migrate(infra_dsn, INFRA, log=lambda *_: None)
    monkeypatch.setenv("INFRA_DATABASE_URL", infra_dsn)
    monkeypatch.setenv("CHECKPOINT_DATABASE_URL", ckpt)
    monkeypatch.setenv("ODOO_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("ODOO_PROXY_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("LANGGRAPH_API_KEY", SERVICE_KEY)
    monkeypatch.setenv("ENVIRONMENT", "production")
    # The tests do the work of the jobs themselves. A runner beside them does it
    # a moment earlier now and then, and the test finds nothing left to do.
    # The tests of the jobs themselves (test_jobs.py) ask for a runner.
    if not os.environ.get("NETTRADES_JOB_SLOTS"):
        monkeypatch.setenv("NETTRADES_JOB_SLOTS", "0")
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


def sign_in(client, dsn, sub, role):
    """Invite sub with role; its first request signs it in. Returns its
    headers and principal ID."""
    run(
        dsn,
        lambda pool: principals.create_invitation(
            pool, f"{sub}@example.org", role, invited_by="test"
        ),
    )
    h = bearer(token(sub))
    me = client.get("/identity/me", headers=h)
    assert me.status_code == 200, me.text
    return h, me.json()["principal_id"]


def new_key(client, headers, **body):
    body.setdefault("name", "my script")
    body.setdefault("scopes", ["agents"])
    r = client.post("/application-keys", headers=headers, json=body)
    assert r.status_code == 201, r.text
    return r.json()


def test_a_member_makes_lists_and_revokes_its_own_key(coordinator):
    client, dsn = coordinator
    me, pid = sign_in(client, dsn, "mia", "member")
    made = new_key(client, me)
    assert made["key"].startswith("ntk_c_") and made["principal_id"] == pid
    assert "key_hash" not in made

    listed = client.get("/application-keys", headers=me).json()["keys"]
    assert [k["key_id"] for k in listed] == [made["key_id"]]
    assert made["key"] not in json.dumps(listed) and "key_hash" not in listed[0]

    key = bearer(made["key"])
    assert client.get("/assistants", headers=key).status_code == 200
    r = client.post(f"/application-keys/{made['key_id']}/revoke", headers=me, json={})
    assert r.status_code == 200 and r.json()["revoked"] is True
    r = client.get("/assistants", headers=key)
    assert r.status_code == 401 and r.headers["www-authenticate"] == "Bearer"


def test_scopes_are_enforced_on_the_agent_routes(coordinator):
    client, dsn = coordinator
    me, _ = sign_in(client, dsn, "mia", "member")
    inference_only = bearer(new_key(client, me, scopes=["inference"])["key"])
    agents = bearer(new_key(client, me, scopes=["agents"])["key"])
    for method, path in [("GET", "/assistants"), ("POST", "/threads")]:
        assert client.request(method, path, headers=inference_only).status_code == 403
        assert client.request(method, path, headers=agents).status_code == 200
    # As X-API-Key too.
    key = agents["Authorization"][7:]
    assert client.get("/assistants", headers={"X-API-Key": key}).status_code == 200


def test_another_workspaces_thread_is_not_found(coordinator):
    client, dsn = coordinator
    me, pid = sign_in(client, dsn, "mia", "member")

    async def second_workspace(pool):
        ws = await tenancy.create_workspace(pool, "Research", changed_by="test")
        await tenancy.add_member(
            pool, ws["workspace_id"], pid, "member", changed_by="test"
        )
        return ws["workspace_id"]

    research = run(dsn, second_workspace)
    a = new_key(client, me)
    b = new_key(client, me, workspace_id=research)
    assert b["workspace_id"] == research != a["workspace_id"]

    thread = client.post("/threads", headers=bearer(a["key"])).json()["thread_id"]
    path = f"/threads/{thread}/state"
    assert client.get(path, headers=bearer(a["key"])).status_code == 200
    assert client.get(path, headers=bearer(b["key"])).status_code == 404
    assert client.get(path, headers=SERVICE).status_code == 404
    # Naming another workspace than the key's is refused.
    r = client.get(
        "/assistants",
        headers={**bearer(a["key"]), "X-NETTRADES-Workspace": research},
    )
    assert r.status_code == 403
    r = client.get(
        "/assistants",
        headers={**bearer(b["key"]), "X-NETTRADES-Workspace": research},
    )
    assert r.status_code == 200


def test_administration_answers_403_to_any_application_key(coordinator):
    client, dsn = coordinator
    me, _ = sign_in(client, dsn, "ada", "owner")
    made = new_key(client, me, scopes=["agents", "inference", "models:read", "review"])
    for key in (made["key"], ak.new_key()):  # a real key, and an unknown one
        for h in (bearer(key), {"X-API-Key": key}):
            for method, path in [
                ("GET", "/node-policy"),
                ("PUT", "/operational-mode"),
                ("GET", "/application-keys"),
                ("POST", "/application-keys"),
                ("GET", "/identity/me"),
                ("GET", "/nodes"),
                ("POST", "/rpc-clusters/1/start"),
                ("GET", "/rpc-models"),
                ("GET", "/routing/events"),
                ("GET", "/status"),
            ]:
                r = client.request(method, path, headers=h, json={})
                assert r.status_code == 403, (method, path, r.status_code)


def test_over_quota_is_429_with_retry_after(coordinator):
    client, dsn = coordinator
    me, _ = sign_in(client, dsn, "mia", "member")
    key = bearer(new_key(client, me, quota_per_minute=2)["key"])
    early_in_the_minute()
    assert client.get("/assistants", headers=key).status_code == 200
    assert client.get("/assistants", headers=key).status_code == 200
    r = client.get("/assistants", headers=key)
    assert r.status_code == 429
    assert 1 <= int(r.headers["retry-after"]) <= 60


def test_a_website_names_its_visitor_in_a_header(coordinator):
    client, dsn = coordinator
    me, _ = sign_in(client, dsn, "mia", "member")
    made = new_key(client, me, visitor_per_minute=1)
    assert made["visitor_per_minute"] == 1 and made["visitor_per_day"] is None
    key = bearer(made["key"])
    early_in_the_minute()

    def ask(**more):
        return client.get("/assistants", headers={**key, **more})

    r = ask()
    assert r.status_code == 422 and "X-NETTRADES-Visitor" in r.text
    assert ask(**{"X-NETTRADES-Visitor": "customer-1"}).status_code == 200
    r = ask(**{"X-NETTRADES-Visitor": "customer-1"})
    assert r.status_code == 429 and 1 <= int(r.headers["retry-after"]) <= 60
    assert ask(**{"X-NETTRADES-Visitor": "customer-2"}).status_code == 200


def test_who_may_make_keys_for_whom(coordinator):
    client, dsn = coordinator
    member, mia = sign_in(client, dsn, "mia", "member")
    admin, ada = sign_in(client, dsn, "ada", "admin")
    auditor, _ = sign_in(client, dsn, "aud", "auditor")

    async def robot(pool):
        t = await tenancy.get_tenant(pool)
        r = await tenancy.create_principal(
            pool, "service_account", "Nightly job", changed_by="test"
        )
        await tenancy.add_member(
            pool,
            t["default_workspace_id"],
            r["principal_id"],
            "member",
            changed_by="test",
        )
        return r["principal_id"]

    bot = run(dsn, robot)
    body = {"name": "k", "scopes": ["agents"]}

    # A member makes keys only for itself.
    r = client.post(
        "/application-keys", headers=member, json={**body, "principal_id": bot}
    )
    assert r.status_code == 403
    # An administrator makes keys for a service account, never for a person.
    assert (
        client.post(
            "/application-keys", headers=admin, json={**body, "principal_id": bot}
        ).status_code
        == 201
    )
    r = client.post(
        "/application-keys", headers=admin, json={**body, "principal_id": mia}
    )
    assert r.status_code == 403
    # The service key must name the service account.
    assert (
        client.post("/application-keys", headers=SERVICE, json=body).status_code == 422
    )
    assert (
        client.post(
            "/application-keys", headers=SERVICE, json={**body, "principal_id": bot}
        ).status_code
        == 201
    )
    mine = new_key(client, member)

    # Listing: a member sees its own; an administrator or auditor sees all.
    def seen(headers, **params):
        r = client.get("/application-keys", headers=headers, params=params)
        assert r.status_code == 200, r.text
        return r.json()["keys"]

    assert [k["key_id"] for k in seen(member)] == [mine["key_id"]]
    assert len(seen(admin)) == len(seen(auditor)) == 3
    assert seen(admin, mine=True) == seen(auditor, mine=True) == []
    r = client.get("/application-keys", headers=member, params={"principal_id": ada})
    assert r.status_code == 403

    # Revoking: someone else's key is not found for a member; an
    # administrator revokes any key.
    others = seen(admin, principal_id=bot)
    r = client.post(f"/application-keys/{others[0]['key_id']}/revoke", headers=member)
    assert r.status_code == 404
    r = client.post(
        f"/application-keys/{mine['key_id']}/revoke",
        headers=admin,
        json={"reason": "lost laptop"},
    )
    assert r.status_code == 200 and r.json()["revoked_reason"] == "lost laptop"
    # Bad values.
    r = client.post(
        "/application-keys", headers=member, json={**body, "scopes": ["admin"]}
    )
    assert r.status_code == 422


def test_the_service_key_still_works_on_the_agent_routes(coordinator):
    client, _ = coordinator
    assert client.get("/assistants", headers=SERVICE).status_code == 200
    assert client.get("/assistants", headers=bearer(SERVICE_KEY)).status_code == 200
    assert client.get("/assistants").status_code == 401
    assert (
        client.get(
            "/assistants", headers={"X-API-Key": "wrong-key-123456789"}
        ).status_code
        == 401
    )


def test_the_routes_that_accept_application_keys_are_exactly_these():
    import app as app_module

    got = sorted(
        (sorted(r.methods)[0], r.path)
        for r in access.every_route(app_module.app.routes)
        if access.accepts_application_key(r)
    )
    assert got == sorted(
        [
            ("POST", "/invoke"),
            ("POST", "/threads"),
            ("GET", "/threads/{thread_id}/state"),
            ("POST", "/threads/{thread_id}/runs"),
            ("POST", "/runs"),
            ("GET", "/assistants"),
            ("POST", "/v1/chat/completions"),
            ("POST", "/v1/messages"),
            ("POST", "/v1/messages/count_tokens"),
            ("POST", "/v1/responses"),
            ("GET", "/v1/models"),
            ("POST", "/mcp"),
            ("DELETE", "/mcp"),
        ]
    )
    # And these are the only ones that somebody who is signed in can use too:
    # what the chat of the web interface asks. So no route for administration
    # takes a key.
    both = sorted(
        (sorted(r.methods)[0], r.path)
        for r in access.every_route(app_module.app.routes)
        if access.accepts_application_key(r) and access.accepts_signin(r)
    )
    assert both == [
        ("DELETE", "/mcp"),
        ("GET", "/v1/models"),
        ("POST", "/mcp"),
        ("POST", "/runs"),
        ("POST", "/v1/chat/completions"),
        ("POST", "/v1/messages"),
        ("POST", "/v1/messages/count_tokens"),
        ("POST", "/v1/responses"),
    ]
