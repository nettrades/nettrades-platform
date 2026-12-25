"""#261: the Coordinator's Keycloak, end to end, against a real Keycloak container.

Skipped only when Docker is unavailable. The image is the one compose pins
(KEYCLOAK_IMAGE below; a test checks the two agree).

Covered here:
  - identity.keycloak_admin configures the realm and clients; a second run
    changes nothing, and no secret appears in its output;
  - anonymous Dynamic Client Registration is refused;
  - the temporary bootstrap administrator is replaced by a permanent one,
    then deleted, and can no longer sign in;
  - a person signs in with authorisation code + PKCE (S256) through
    nettrades-ui, and the access token, checked offline, calls the real
    app's /node-policy (403 without an invitation, 200 with one);
  - a code request without PKCE is refused.
"""

from __future__ import annotations

import base64
import hashlib
import html
import os
import re
import secrets
import shutil
import subprocess
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
import yaml

KEYCLOAK_IMAGE = (
    "quay.io/keycloak/keycloak:26.8.4"
    "@sha256:d6fa62cdbf02f731d58ecc23d26dc90d3696a7bd839d6452189ad19b454bb165"
)
REPO = Path(__file__).resolve().parents[3]
REDIRECT = "http://127.0.0.1/cb"
# How long to wait for one answer. The first request of a kind is slow while
# Keycloak loads what it needs for it, and slower on a busy computer: the HTTP
# library's own limit of 5 seconds is too short for that. No test here is
# about speed.
ANSWER_SECONDS = 60


def _docker_ok() -> bool:
    if not shutil.which("docker"):
        return False
    return subprocess.run(["docker", "info"], capture_output=True).returncode == 0


docker_required = pytest.mark.skipif(not _docker_ok(), reason="Docker is unavailable")


def test_compose_pins_the_same_keycloak_image():
    svc = yaml.safe_load((REPO / "deploy/docker/docker-compose.yaml").read_text())[
        "services"
    ]
    assert svc["keycloak"]["image"] == KEYCLOAK_IMAGE


@pytest.fixture(scope="module")
def keycloak():
    if not _docker_ok():
        pytest.skip("Docker is unavailable")
    tmp_user = "tmp-admin-" + secrets.token_hex(4)
    tmp_password = secrets.token_urlsafe(24)
    env = dict(
        os.environ,
        KC_BOOTSTRAP_ADMIN_USERNAME=tmp_user,
        KC_BOOTSTRAP_ADMIN_PASSWORD=tmp_password,
    )
    # The password goes through the environment (-e NAME), never argv.
    cid = subprocess.run(
        [
            "docker",
            "run",
            "-d",
            "--rm",
            "-p",
            "127.0.0.1::8080",
            "-e",
            "KC_BOOTSTRAP_ADMIN_USERNAME",
            "-e",
            "KC_BOOTSTRAP_ADMIN_PASSWORD",
            KEYCLOAK_IMAGE,
            "start-dev",
        ],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    try:
        port = (
            subprocess.run(
                ["docker", "port", cid, "8080/tcp"],
                capture_output=True,
                text=True,
                check=True,
            )
            .stdout.split(":")[-1]
            .strip()
        )
        base = f"http://127.0.0.1:{port}"
        deadline = time.monotonic() + 180
        while True:
            try:
                if httpx.get(f"{base}/realms/master", timeout=2).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            if time.monotonic() > deadline:
                pytest.fail("Keycloak did not start in 180 s")
            time.sleep(1)
        yield {"base": base, "tmp_user": tmp_user, "tmp_password": tmp_password}
    finally:
        subprocess.run(["docker", "rm", "-f", cid], capture_output=True)


def _admin(kc, user=None, password=None, log=None):
    from identity.keycloak_admin import KeycloakAdmin

    return KeycloakAdmin(
        kc["base"],
        user or kc["tmp_user"],
        password or kc["tmp_password"],
        log=log or (lambda *_: None),
    )


@pytest.fixture(scope="module")
def configured(keycloak):
    """Configured twice; then the bootstrap admin replaced by a permanent one."""
    out1, out2 = [], []
    a = _admin(keycloak, log=out1.append)
    first = a.configure([REDIRECT], ["http://127.0.0.1"])
    a.close()
    b = _admin(keycloak, log=out2.append)
    second = b.configure([REDIRECT], ["http://127.0.0.1"])
    secret = b.client_secret("nettrades-ui")
    glass_user, glass_password = "nettrades-break-glass", secrets.token_urlsafe(32)
    b.ensure_admin(glass_user, glass_password)
    b.close()
    c = _admin(keycloak, glass_user, glass_password)
    c.delete_user(keycloak["tmp_user"])
    c.close()
    return {
        **keycloak,
        "first": first,
        "second": second,
        "out": out1 + out2,
        "ui_secret": secret,
        "glass": (glass_user, glass_password),
    }


@docker_required
def test_configure_is_idempotent_and_prints_no_secret(configured):
    assert "created realm nettrades" in configured["first"]
    assert configured["second"] == []
    assert "[keycloak] no changes" in configured["out"]
    for line in configured["out"]:
        assert configured["ui_secret"] not in line
        assert configured["tmp_password"] not in line


@docker_required
def test_realm_settings(configured):
    from identity.keycloak_admin import KeycloakAdmin

    a = KeycloakAdmin(configured["base"], *configured["glass"], log=lambda *_: None)
    realm = a._call("GET", "/realms/nettrades").json()
    a.close()
    assert realm["registrationAllowed"] is False
    assert realm["bruteForceProtected"] is True
    assert realm["accessTokenLifespan"] == 300
    assert realm["revokeRefreshToken"] is True and realm["refreshTokenMaxReuse"] == 0
    assert "length(12)" in realm["passwordPolicy"]


@docker_required
def test_the_temporary_admin_is_gone_and_break_glass_works(configured):
    from identity.keycloak_admin import KeycloakAdmin, KeycloakError

    with pytest.raises(KeycloakError):
        KeycloakAdmin(
            configured["base"], configured["tmp_user"], configured["tmp_password"]
        )._login()
    KeycloakAdmin(configured["base"], *configured["glass"])._login()


@docker_required
def test_anonymous_client_registration_is_refused(configured):
    r = httpx.post(
        f"{configured['base']}/realms/nettrades/clients-registrations/openid-connect",
        json={"redirect_uris": ["https://evil.example/cb"], "client_name": "x"},
        timeout=ANSWER_SECONDS,
    )
    assert r.status_code in (401, 403), r.status_code


def _pkce():
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode()).digest()
    ).rstrip(b"=")
    return verifier, challenge.decode()


def _sign_in(base, username, password, *, challenge=None):
    """Drive the Keycloak sign-in form; return the redirect's query."""
    params = {
        "client_id": "nettrades-ui",
        "response_type": "code",
        "scope": "openid email",
        "redirect_uri": REDIRECT,
        "state": secrets.token_hex(8),
    }
    if challenge:
        params.update(code_challenge=challenge, code_challenge_method="S256")
    with httpx.Client(follow_redirects=False, timeout=ANSWER_SECONDS) as c:
        r = c.get(
            f"{base}/realms/nettrades/protocol/openid-connect/auth", params=params
        )
        if r.status_code in (302, 303):
            return parse_qs(urlparse(r.headers["location"]).query)
        m = re.search(r'action="([^"]+)"', r.text)
        assert m, r.text[:500]
        # Keycloak marks its cookies Secure; over the test's plain http they
        # are sent back by hand.
        cookie = "; ".join(f"{k}={v}" for k, v in c.cookies.items())
        r = c.post(
            html.unescape(m.group(1)),
            data={"username": username, "password": password},
            headers={"Cookie": cookie},
        )
        assert r.status_code in (302, 303), r.text[:500]
        return parse_qs(urlparse(r.headers["location"]).query)


@docker_required
def test_code_without_pkce_is_refused(configured):
    q = _sign_in(configured["base"], "nobody", "x")
    assert q.get("error") == ["invalid_request"], q


@docker_required
def test_sign_in_with_pkce_then_call_node_policy(configured, monkeypatch, pg_database):
    import asyncio

    from fastapi.testclient import TestClient

    import schema_migrate as sm
    from identity import access, principals, tokens
    from identity.keycloak_admin import KeycloakAdmin

    base = configured["base"]
    email, password = "olga@example.org", secrets.token_urlsafe(18) + "aA1!"
    a = KeycloakAdmin(base, *configured["glass"], log=lambda *_: None)
    a._call(
        "POST",
        "/realms/nettrades/users",
        json={
            "username": "olga",
            "email": email,
            "emailVerified": True,
            "enabled": True,
            "firstName": "Olga",
            "lastName": "Test",
            "requiredActions": [],
            "credentials": [
                {"type": "password", "value": password, "temporary": False}
            ],
        },
    )
    a.close()

    verifier, challenge = _pkce()
    q = _sign_in(base, "olga", password, challenge=challenge)
    assert "code" in q, q
    r = httpx.post(
        f"{base}/realms/nettrades/protocol/openid-connect/token",
        data={
            "grant_type": "authorization_code",
            "code": q["code"][0],
            "redirect_uri": REDIRECT,
            "client_id": "nettrades-ui",
            "client_secret": configured["ui_secret"],
            "code_verifier": verifier,
        },
        timeout=ANSWER_SECONDS,
    )
    assert r.status_code == 200, r.text
    access_token = r.json()["access_token"]

    infra, ckpt = pg_database(), pg_database()
    sm.migrate(
        infra, REPO / "deploy/docker/migrations/nettrades_infra", log=lambda *_: None
    )
    for k, v in {
        "INFRA_DATABASE_URL": infra,
        "CHECKPOINT_DATABASE_URL": ckpt,
        "ODOO_URL": "http://127.0.0.1:9",
        "ODOO_PROXY_URL": "http://127.0.0.1:9",
        "LANGGRAPH_API_KEY": "test-service-key-0123456789",
        "ENVIRONMENT": "production",
    }.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("AUTH_ENABLED", raising=False)
    monkeypatch.delenv("NETTRADES_OIDC_ISSUER", raising=False)
    monkeypatch.setattr(access, "_recorder", access._Recorder())
    import app as app_module

    with TestClient(app_module.app, raise_server_exceptions=False) as client:
        app_module.app.state.token_verifier = tokens.TokenVerifier(
            issuer=f"{base}/realms/nettrades", audience="nettrades-api"
        )
        try:
            h = {"Authorization": f"Bearer {access_token}"}
            assert client.get("/node-policy", headers=h).status_code == 403

            async def invite():
                from psycopg_pool import AsyncConnectionPool

                pool = AsyncConnectionPool(infra, min_size=1, max_size=1, open=False)
                await pool.open()
                try:
                    await principals.create_invitation(
                        pool, email, "operator", invited_by="t"
                    )
                finally:
                    await pool.close()

            asyncio.run(invite())
            r = client.get("/node-policy", headers=h)
            assert r.status_code == 200, r.text
            assert client.get("/identity/me", headers=h).json()["roles"] == ["operator"]
        finally:
            app_module.app.state.token_verifier = None
