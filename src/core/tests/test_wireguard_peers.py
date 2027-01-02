"""#265: the Coordinator's WireGuard peers, in nettrades_infra (migration
0015), not in Odoo.

Covered here:
  - the settings: NETTRADES_WG_SUBNET must be a private IPv4 network from /16
    to /30, and the server address must be inside it;
  - free addresses skip the server's own address and the used ones;
  - allowed_ips: private networks only, the peer's own /32 always included,
    and no overlap with another peer's networks or the server's address;
  - the migration: the public key form, exactly one of principal and NODE,
    Row-Level Security forced;
  - add, list and revoke: a change record each, naming who made it; revoking
    twice changes nothing; a revoked peer's address is given out again;
    adds at the same time get different addresses;
  - the API, against the real app with the Odoo URLs unreachable: who may
    read and who may change, application keys refused, the [Peer] text, and
    no private key in any answer;
  - the routes file has no Odoo call left.
"""

from __future__ import annotations

import asyncio
import base64
import ipaddress
from pathlib import Path

import httpx
import psycopg
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from fastapi.testclient import TestClient

import schema_migrate as sm
import tenancy
import wireguard_peers as wg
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

ROUTES = Path(__file__).resolve().parents[1] / "routes" / "wireguard.py"


def pubkey() -> str:
    """A real WireGuard public key: X25519, 32 bytes, base64."""
    raw = (
        X25519PrivateKey.generate()
        .public_key()
        .public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    )
    return base64.b64encode(raw).decode()


def rows(dsn, sql, *args):
    with psycopg.connect(dsn) as conn:
        return conn.execute(sql, args).fetchall()


@pytest.fixture
def infra(pg_database, monkeypatch):
    monkeypatch.delenv("NETTRADES_WG_SUBNET", raising=False)
    monkeypatch.delenv("NETTRADES_WG_SERVER_ADDRESS", raising=False)
    dsn = pg_database()
    sm.migrate(dsn, INFRA, log=lambda *_: None)
    return dsn


def a_principal(dsn) -> str:
    async def fn(pool):
        await tenancy.ensure_tenant(pool, changed_by="test")
        p = await tenancy.create_principal(pool, "user", "Uma", changed_by="test")
        return p["principal_id"]

    return run(dsn, fn)


def add(dsn, principal_id, **kw):
    kw.setdefault("name", "laptop")
    kw.setdefault("public_key", pubkey())
    kw.setdefault("changed_by", "prn_test")
    return run(dsn, lambda pool: wg.add_peer(pool, principal_id=principal_id, **kw))


# -----------------------------------------------------------------------------
# Settings and checks
# -----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "value", ["10.0.0.0/8", "10.10.10.0/31", "8.8.8.0/24", "fd00::/64", "nonsense"]
)
def test_the_subnet_must_be_private_ipv4_from_16_to_30(monkeypatch, value):
    monkeypatch.setenv("NETTRADES_WG_SUBNET", value)
    with pytest.raises(wg.Invalid):
        wg.subnet()


def test_the_default_subnet_and_server_address(monkeypatch):
    monkeypatch.delenv("NETTRADES_WG_SUBNET", raising=False)
    monkeypatch.delenv("NETTRADES_WG_SERVER_ADDRESS", raising=False)
    net = wg.subnet()
    assert str(net) == "10.10.10.0/24"
    assert str(wg.server_address(net)) == "10.10.10.1"
    monkeypatch.setenv("NETTRADES_WG_SERVER_ADDRESS", "10.10.11.1")
    with pytest.raises(wg.Invalid):
        wg.server_address(net)


def test_free_address_skips_the_server_and_used_addresses():
    net = ipaddress.ip_network("10.10.10.0/29")
    server = ipaddress.ip_address("10.10.10.1")
    used = {ipaddress.ip_address("10.10.10.2"), ipaddress.ip_address("10.10.10.4")}
    assert str(wg.free_address(net, server, used)) == "10.10.10.3"
    full = {ipaddress.ip_address(f"10.10.10.{i}") for i in range(2, 7)}
    with pytest.raises(wg.Conflict):
        wg.free_address(net, server, full)


def test_allowed_ips_are_private_and_include_the_peers_own_address():
    own = ipaddress.ip_address("10.10.10.5")
    assert wg._allowed_ips(None, own) == ["10.10.10.5/32"]
    assert wg._allowed_ips(["192.168.50.0/24"], own) == [
        "10.10.10.5/32",
        "192.168.50.0/24",
    ]
    for bad in (["0.0.0.0/0"], ["8.8.8.0/24"], ["10.0.0.1/8"], [], "10.0.0.0/8"):
        with pytest.raises(wg.Invalid):
            wg._allowed_ips(bad, own)


def test_overlapping_networks_are_refused():
    server = ipaddress.ip_address("10.10.10.1")
    wg.check_no_overlap(["10.10.10.3/32"], ["10.10.10.2/32"], server)
    with pytest.raises(wg.Conflict):
        wg.check_no_overlap(["10.10.10.0/30"], ["10.10.10.2/32"], server)
    with pytest.raises(wg.Conflict):
        wg.check_no_overlap(["10.10.10.1/32"], [], server)


@pytest.mark.parametrize(
    "key", ["", "x" * 44, pubkey()[:-2] + "B=", pubkey() + "=", "a" * 43 + "="]
)
def test_public_keys_must_be_wireguard_keys(key):
    with pytest.raises(wg.Invalid):
        wg._public_key(key)


# -----------------------------------------------------------------------------
# The migration and the store
# -----------------------------------------------------------------------------
def test_the_migration_checks_and_forces_row_level_security(infra):
    pid = a_principal(infra)
    assert rows(
        infra,
        "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class"
        " WHERE relkind = 'r' AND relname LIKE 'nettrades_wireguard_%%'"
        " ORDER BY relname",
    ) == [
        ("nettrades_wireguard_change", True, True),
        ("nettrades_wireguard_peer", True, True),
        ("nettrades_wireguard_server", True, True),
    ]
    insert = (
        "INSERT INTO nettrades_wireguard_peer (peer_id, principal_id, node_key,"
        " name, public_key, address, allowed_ips, created_by)"
        " VALUES (%s, %s, %s, 'x', %s, '10.10.10.9/32', '{10.10.10.9/32}', 't')"
    )
    with pytest.raises(psycopg.errors.CheckViolation):  # not a key
        rows(infra, insert, tenancy.new_id("wgp"), pid, None, "x" * 44)
    with pytest.raises(psycopg.errors.CheckViolation):  # neither owner
        rows(infra, insert, tenancy.new_id("wgp"), None, None, pubkey())


def test_add_list_and_revoke_with_change_records(infra):
    pid = a_principal(infra)
    p = add(infra, pid, changed_by=pid)
    assert p["peer_id"].startswith("wgp_") and p["address"] == "10.10.10.2"
    assert p["allowed_ips"] == ["10.10.10.2/32"] and p["created_by"] == pid
    second = add(infra, pid, allowed_ips=["192.168.60.0/24"])
    assert second["address"] == "10.10.10.3"

    listed = run(infra, wg.list_peers)
    assert [x["peer_id"] for x in listed] == [p["peer_id"], second["peer_id"]]

    gone = run(infra, lambda pool: wg.revoke_peer(pool, p["peer_id"], changed_by=pid))
    assert gone["revoked_at"] is not None and gone["revoked_by"] == pid
    again = run(infra, lambda pool: wg.revoke_peer(pool, p["peer_id"], changed_by="x"))
    assert again["revoked_by"] == pid
    assert [x["peer_id"] for x in run(infra, wg.list_peers)] == [second["peer_id"]]

    changes = rows(
        infra,
        "SELECT peer_id, action, changed_by FROM nettrades_wireguard_change"
        " ORDER BY changed_at, action",
    )
    assert changes == [
        (p["peer_id"], "add", pid),
        (second["peer_id"], "add", "prn_test"),
        (p["peer_id"], "revoke", pid),
    ]

    # The revoked peer's address is free again.
    assert add(infra, pid)["address"] == "10.10.10.2"


def test_the_store_refuses_bad_requests(infra):
    pid = a_principal(infra)
    key = pubkey()
    add(infra, pid, public_key=key)
    with pytest.raises(wg.Conflict):  # the same key twice
        add(infra, pid, public_key=key)
    with pytest.raises(wg.Conflict):  # another peer's address
        add(infra, pid, allowed_ips=["10.10.10.2/32"])
    with pytest.raises(wg.NotFound):
        add(infra, tenancy.new_id("prn"))
    with pytest.raises(wg.NotFound):
        run(
            infra,
            lambda pool: wg.add_peer(
                pool,
                name="n",
                public_key=pubkey(),
                node_key="no-such-node",
                changed_by="t",
            ),
        )
    with pytest.raises(wg.Invalid):  # both owners
        run(
            infra,
            lambda pool: wg.add_peer(
                pool,
                name="n",
                public_key=pubkey(),
                principal_id=pid,
                node_key="n1",
                changed_by="t",
            ),
        )
    with pytest.raises(wg.NotFound):
        run(
            infra,
            lambda pool: wg.revoke_peer(pool, tenancy.new_id("wgp"), changed_by="t"),
        )


def test_adds_at_the_same_time_get_different_addresses(infra):
    pid = a_principal(infra)

    async def fn(pool):
        return await asyncio.gather(
            *(
                wg.add_peer(
                    pool,
                    name=f"d{i}",
                    public_key=pubkey(),
                    principal_id=pid,
                    changed_by="t",
                )
                for i in range(8)
            )
        )

    made = run(infra, fn, max_size=8)
    addresses = [p["address"] for p in made]
    assert len(set(addresses)) == 8
    assert sorted(addresses, key=ipaddress.ip_address) == [
        f"10.10.10.{i}" for i in range(2, 10)
    ]


def test_render_peers_lists_active_peers_without_names(infra):
    pid = a_principal(infra)
    keep = add(infra, pid, name="Uma's laptop")
    drop = add(infra, pid)
    run(infra, lambda pool: wg.revoke_peer(pool, drop["peer_id"], changed_by="t"))
    text = run(infra, wg.render_peers)
    assert f"PublicKey = {keep['public_key']}" in text
    assert "AllowedIPs = 10.10.10.2/32" in text
    assert drop["public_key"] not in text
    # A key is random, and now and then it holds these three letters.
    assert "Uma" not in text.replace(keep["public_key"], "")
    assert text.count("[Peer]") == 1 and "PrivateKey" not in text


# -----------------------------------------------------------------------------
# The API
# -----------------------------------------------------------------------------
@pytest.fixture
def coordinator(monkeypatch, pg_database):
    """The real app on fresh databases, with every Odoo URL unreachable, so
    a call to Odoo anywhere on these routes would fail the test."""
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
    monkeypatch.delenv("NETTRADES_WG_SUBNET", raising=False)
    monkeypatch.delenv("NETTRADES_WG_SERVER_ADDRESS", raising=False)
    monkeypatch.setattr(access, "_recorder", access._Recorder())
    import app as app_module

    with TestClient(app_module.app, raise_server_exceptions=False) as client:
        app_module.app.state.token_verifier = tokens.TokenVerifier(
            issuer=ISSUER, audience=AUDIENCE, transport=httpx.MockTransport(FakeJWKS())
        )
        yield client, infra_dsn
        app_module.app.state.token_verifier = None


def test_the_api_with_odoo_unreachable(coordinator, monkeypatch):
    client, dsn = coordinator
    monkeypatch.setenv("NETTRADES_WG_ENDPOINT", "vpn.coordinator.example:51820")
    admin, admin_id = sign_in(client, dsn, "ada", "admin")
    auditor, _ = sign_in(client, dsn, "aud", "auditor")
    member, member_id = sign_in(client, dsn, "mia", "member")

    key = pubkey()
    body = {"name": "Mia's laptop", "public_key": key, "principal_id": member_id}
    assert (
        client.post("/api/wireguard/users", headers=member, json=body).status_code
        == 403
    )
    assert (
        client.post("/api/wireguard/users", headers=auditor, json=body).status_code
        == 403
    )
    assert client.post("/api/wireguard/users", json=body).status_code == 401

    r = client.post("/api/wireguard/users", headers=admin, json=body)
    assert r.status_code == 201, r.text
    made = r.json()
    assert made["address"] == "10.10.10.2" and made["created_by"] == admin_id
    assert made["server"]["endpoint"] == "vpn.coordinator.example:51820"
    assert made["server"]["server_address"] == "10.10.10.1"
    assert "private" not in r.text.lower()

    assert (
        client.post("/api/wireguard/users", headers=admin, json=body).status_code == 409
    )
    bad = dict(body, public_key="x" * 44)
    assert (
        client.post("/api/wireguard/users", headers=admin, json=bad).status_code == 422
    )
    extra = dict(body, private_key=key)
    assert (
        client.post("/api/wireguard/users", headers=admin, json=extra).status_code
        == 422
    )

    listed = client.get("/api/wireguard/users", headers=auditor)
    assert listed.status_code == 200
    assert [u["peer_id"] for u in listed.json()["users"]] == [made["peer_id"]]
    assert client.get("/api/wireguard/users", headers=member).status_code == 403
    status = client.get("/api/wireguard/status", headers=auditor).json()
    assert status["peers"] == 1 and status["subnet"] == "10.10.10.0/24"

    conf = client.get("/api/wireguard/peers.conf", headers=SERVICE)
    assert conf.status_code == 200 and f"PublicKey = {key}" in conf.text
    assert conf.headers["cache-control"] == "no-store"
    assert client.get("/api/wireguard/peers.conf", headers=auditor).status_code == 403

    r = client.delete(f"/api/wireguard/users/{made['peer_id']}", headers=admin)
    assert r.status_code == 200 and r.json()["revoked"] is True
    assert r.json()["revoked_by"] == admin_id
    missing = client.delete(
        f"/api/wireguard/users/{tenancy.new_id('wgp')}", headers=admin
    )
    assert missing.status_code == 404
    assert (
        client.delete("/api/wireguard/users/nonsense", headers=admin).status_code == 404
    )

    changes = run(dsn, _changes)
    assert changes == [("add", admin_id), ("revoke", admin_id)]


async def _changes(pool):
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT action, changed_by FROM nettrades_wireguard_change"
            " ORDER BY changed_at, action"
        )
        return await cur.fetchall()


def test_application_keys_cannot_manage_peers(coordinator):
    client, dsn = coordinator
    member, member_id = sign_in(client, dsn, "mia", "member")
    app_key = bearer(new_key(client, member)["key"])
    for method, path in (
        ("GET", "/api/wireguard/status"),
        ("GET", "/api/wireguard/users"),
        ("GET", "/api/wireguard/peers.conf"),
        ("DELETE", f"/api/wireguard/users/{tenancy.new_id('wgp')}"),
    ):
        assert client.request(method, path, headers=app_key).status_code == 403
    body = {"name": "x", "public_key": pubkey(), "principal_id": member_id}
    r = client.post("/api/wireguard/users", headers=app_key, json=body)
    assert r.status_code == 403


def test_the_routes_file_has_no_odoo_call_left():
    text = ROUTES.read_text().lower()
    assert "odoo_proxy" not in text and "execute_kw" not in text
    assert "odoo_" not in text
