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
  - a code request without PKCE is refused;
  - the first administrator of an installation signs in to the web interface,
    chooses a password, administers the Coordinator, and signs out (#555);
  - the Launcher signs a person in with its own code (launcher/sign-in.js),
    stays signed in, and signs out (#377);
  - somebody who signs in again gives the password, and the second factor where
    there is one, and the new token says when that was (#571);
  - the Coordinator's own client makes accounts for people, gives first
    passwords and closes accounts, which ends the sessions, and may do nothing
    else in Keycloak (#272);
  - people sign in with the account of their organisation, which another realm
    stands for: tried first, turned on, turned off, removed (#638).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import shutil
import struct
import subprocess
import time
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

import httpx
import pytest
import yaml
from fastapi import Request

KEYCLOAK_IMAGE = (
    "quay.io/keycloak/keycloak:26.8.4"
    "@sha256:d6fa62cdbf02f731d58ecc23d26dc90d3696a7bd839d6452189ad19b454bb165"
)
REPO = Path(__file__).resolve().parents[3]
THEME = REPO / "deploy" / "docker" / "keycloak" / "themes" / "nettrades"
REDIRECT = "http://127.0.0.1/cb"
WEB_REDIRECT = "http://127.0.0.1/auth/callback"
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
            "-v",
            f"{THEME}:/opt/keycloak/themes/nettrades:ro",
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
    first = a.configure([REDIRECT, WEB_REDIRECT], ["http://127.0.0.1"])
    a.close()
    b = _admin(keycloak, log=out2.append)
    second = b.configure([REDIRECT, WEB_REDIRECT], ["http://127.0.0.1"])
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
def test_every_sign_in_says_which_provider_it_came_through(configured):
    """identity/leavers.py asks for it, so no application may leave it out."""
    from identity.keycloak_admin import PROVIDER_MAPPER_SPEC, KeycloakAdmin

    a = KeycloakAdmin(configured["base"], *configured["glass"], log=lambda *_: None)
    clients = a._call("GET", "/realms/nettrades/clients").json()
    without = {
        c["clientId"]
        for c in clients
        if c["clientId"].startswith("nettrades-")
        and c["standardFlowEnabled"]
        and PROVIDER_MAPPER_SPEC["name"]
        not in [m["name"] for m in c.get("protocolMappers", [])]
    }
    a.close()
    assert not without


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
    assert realm["offlineSessionIdleTimeout"] == 14 * 24 * 3600
    assert realm["offlineSessionMaxLifespanEnabled"] is True
    assert realm["offlineSessionMaxLifespan"] == 90 * 24 * 3600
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
@pytest.mark.parametrize(
    "redirect", ["http://127.0.0.1:43127/callback", "http://localhost:5000/"]
)
def test_an_mcp_program_gets_a_token_for_mcp_only(configured, redirect):
    """The person agrees first; the token names the MCP server and not the API,
    whatever the program asks for."""
    from identity.keycloak_admin import MCP_AUDIENCE

    base = configured["base"]
    email, password = f"{secrets.token_hex(4)}@example.org", secrets.token_urlsafe(20)
    a = _admin(configured, *configured["glass"])
    a.ensure_person(email, password)
    person = a.person_by_email(email)
    person |= {"requiredActions": [], "firstName": "Ida", "lastName": "Test"}
    path = f"/realms/nettrades/users/{person['id']}"
    a._call("PUT", path, json=person)
    password += "aA1!"
    first = {"type": "password", "value": password, "temporary": False}
    a._call("PUT", f"{path}/reset-password", json=first)
    a.close()

    realm = f"{base}/realms/nettrades/protocol/openid-connect"
    verifier, challenge = _pkce()
    asked = {
        "client_id": "nettrades-mcp",
        "response_type": "code",
        "redirect_uri": redirect,
        "scope": "openid email profile offline_access",
        "state": "s",
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "resource": "https://ai.example.org/api/mcp",
        "audience": "nettrades-api",
    }
    browser = _Browser()
    to, seen = browser.go(
        str(httpx.URL(f"{realm}/auth", params=asked)),
        [{"username": email, "password": password}, {"accept": "Yes"}],
    )
    assert ["accept"] in seen and to.startswith(redirect), (seen, to[:300])
    data = {
        "grant_type": "authorization_code",
        "code": parse_qs(urlparse(to).query)["code"][0],
        "redirect_uri": redirect,
        "client_id": "nettrades-mcp",
        "code_verifier": verifier,
    }
    r = httpx.post(f"{realm}/token", data=data, timeout=ANSWER_SECONDS)
    assert r.status_code == 200, r.text
    audience = _claims(r.json()["access_token"])["aud"]
    assert audience == MCP_AUDIENCE and r.json()["refresh_token"]


@docker_required
def test_an_mcp_program_elsewhere_gets_no_code(configured):
    """A sign-in ends on the person's own computer or nowhere."""
    _, challenge = _pkce()
    params = {
        "client_id": "nettrades-mcp",
        "response_type": "code",
        "scope": "openid",
        "redirect_uri": "https://elsewhere.example/callback",
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    auth = f"{configured['base']}/realms/nettrades/protocol/openid-connect/auth"
    r = httpx.get(auth, params=params, timeout=ANSWER_SECONDS)
    assert r.status_code == 400 and "location" not in r.headers


@docker_required
def test_sign_in_with_pkce_then_call_node_policy(configured, monkeypatch, pg_database):
    import asyncio

    from fastapi.testclient import TestClient

    import schema_migrate as sm
    from identity import access, principals, tokens
    from identity.keycloak_admin import KeycloakAdmin

    base = configured["base"]
    email, password = "pia@example.org", secrets.token_urlsafe(18) + "aA1!"
    a = KeycloakAdmin(base, *configured["glass"], log=lambda *_: None)
    a._call(
        "POST",
        "/realms/nettrades/users",
        json={
            "username": "pia",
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
    q = _sign_in(base, "pia", password, challenge=challenge)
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


# ---------------------------------------------------------------------------
# The first administrator and the web interface (#555)
# ---------------------------------------------------------------------------
class _Browser:
    """At Keycloak's pages: follows redirects and fills in the forms."""

    def __init__(self):
        self.http = httpx.Client(follow_redirects=False, timeout=ANSWER_SECONDS)

    def _cookies(self):
        # Marked Secure, and this is plain http.
        return {"Cookie": "; ".join(f"{k}={v}" for k, v in self.http.cookies.items())}

    def go(self, address, answers):
        """The address that Keycloak sends the browser back to, or its page.
        An answer can be a function, called when its form is there."""
        r = self.http.get(address, headers=self._cookies())
        seen = []
        for _ in range(10):
            if r.status_code in (302, 303):
                to = r.headers["location"]
                if "/realms/nettrades/" not in to:
                    return to, seen
                r = self.http.get(to, headers=self._cookies())
                continue
            form = re.search(r'<form[^>]*action="([^"]+)"', r.text)
            fields = set(re.findall(r'name="([\w.-]+)"', r.text))
            fill = next((a for a in answers if set(a) <= fields), None)
            if r.status_code != 200 or not form or fill is None:
                return r.text, seen
            seen.append(sorted(fill))
            answers = [a for a in answers if a is not fill]
            to = str(r.url.join(html.unescape(form.group(1))))
            data = {k: v() if callable(v) else v for k, v in fill.items()}
            if 'type="hidden" name="logout-sessions" value="on"' in r.text:
                data["logout-sessions"] = "on"  # as a browser does
            if "accept" in data:  # that page has a hidden field too
                hidden = r'name="session_code" value="([^"]+)"'
                data["session_code"] = re.search(hidden, r.text)[1]
            r = self.http.post(to, data=data, headers=self._cookies())
        raise AssertionError(f"too many pages: {seen}")


def _said(page):
    """What one of Keycloak's pages tells the person: for the message of a test."""
    alerts = re.findall(r"(?:alert__title|error-text|input-error)[^>]*>([^<]*)", page)
    title = re.search(r'id="kc-page-title"[^>]*>([^<]*)', page)
    said = [" ".join(html.unescape(a).split()) for a in alerts]
    return f"{title and title[1].strip()!r} says {[s for s in said if s] or 'nothing'}"


@docker_required
def test_the_first_administrator_signs_in_to_the_web_interface(
    configured, monkeypatch, pg_database, tmp_path
):
    import asyncio
    import importlib
    import sys
    import types

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from psycopg_pool import AsyncConnectionPool

    import schema_migrate as sm
    from identity import access, first_administrator, tokens
    from identity.keycloak_admin import KeycloakAdmin

    base, issuer = configured["base"], f"{configured['base']}/realms/nettrades"
    infra, ckpt = pg_database(), pg_database()
    sm.migrate(
        infra, REPO / "deploy/docker/migrations/nettrades_infra", log=lambda *_: None
    )
    email, first = "Grace@example.org", secrets.token_urlsafe(18)
    said = []

    # As scripts/init-keycloak.sh runs it, twice.
    def make(address=email):
        async def go():
            kc = KeycloakAdmin(base, *configured["glass"], log=said.append)
            try:
                async with AsyncConnectionPool(infra, min_size=1, max_size=1) as pool:
                    return await first_administrator.ensure(pool, kc, address, first)
            finally:
                kc.close()

        return asyncio.run(go())

    assert make() is True and make() is True
    assert len(said) == 1 and first not in said[0]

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

    pkg = types.ModuleType("ui_app")
    pkg.__path__ = [str(REPO / "deploy/docker/nettrades-ui/app")]
    monkeypatch.setitem(sys.modules, "ui_app", pkg)
    signin = importlib.import_module("ui_app.signin")
    sessions = importlib.import_module("ui_app.sessions")

    with TestClient(app_module.app, raise_server_exceptions=False) as coordinator:
        monkeypatch.setattr(
            app_module.app.state,
            "token_verifier",
            tokens.TokenVerifier(issuer=issuer, audience="nettrades-api"),
        )

        class Network(httpx.AsyncBaseTransport):
            """The real Keycloak, and the Coordinator in this process."""

            async def handle_async_request(self, request):
                if request.url.host != "coordinator":
                    # A new connection each time: each request to the page
                    # has an event loop of its own here.
                    async with httpx.AsyncClient(timeout=ANSWER_SECONDS) as c:
                        r = await c.send(request)
                    return httpx.Response(r.status_code, content=r.content)
                r = await asyncio.to_thread(
                    coordinator.get,
                    request.url.path,
                    headers={"Authorization": request.headers["authorization"]},
                )
                return httpx.Response(r.status_code, content=r.content)

        secret = tmp_path / "secret"
        secret.write_text(configured["ui_secret"])
        env = {
            "NETTRADES_WEB_URL": "http://127.0.0.1",
            "NETTRADES_OIDC_ISSUER": issuer,
            "NETTRADES_UI_CLIENT_SECRET_FILE": str(secret),
            "LANGGRAPH_URL": "http://coordinator:8000",
        }
        valkey = sessions.MemoryValkey()
        name = sessions.cookie_name(False)
        signin.configure(env, "s" * 40, valkey, name, False, transport=Network())
        web = FastAPI()
        web.include_router(signin.router)

        @web.get("/who")
        async def who(request: Request):
            return {**request.session, "token": request.state.token}

        web.add_middleware(
            sessions.SessionMiddleware,
            sessions=lambda: signin.setup.sessions,
            cookie=name,
        )
        page = TestClient(web, base_url="http://127.0.0.1", follow_redirects=False)
        person = _Browser()
        to = page.get("/auth/login?next=/admin").headers["location"]
        own = secrets.token_urlsafe(18) + "aA1!"
        back, forms = person.go(
            to,
            [
                {"username": email, "password": first},
                {"password-new": own, "password-confirm": own},
                {"email": email, "firstName": "Grace", "lastName": "Hopper"},
            ],
        )
        # The first password only opens the page to choose another one.
        assert ["password-confirm", "password-new"] in forms, back[:800]
        assert back.startswith(WEB_REDIRECT), (forms, back[-1500:])
        r = page.get(back)
        assert r.status_code == 200, r.text
        user = page.get("/who").json()["user"]
        assert user["roles"] == ["owner"] and user["is_admin"] is True
        assert user["name"] == "Grace Hopper"

        # The Coordinator answers this person, and renewing works too.
        monkeypatch.setattr(sessions, "RENEW_BEFORE", 301)
        before = page.get("/who").json()["token"]
        token = page.get("/who").json()["token"]
        assert token != before
        h = {"Authorization": f"Bearer {token}"}
        assert coordinator.get("/audit", headers=h).status_code == 200

        # There is an owner now, so nobody else is made.
        assert make("somebody-else@example.org") is False
        assert len(said) == 1

        # Signing out also ends it at Keycloak: it asks for the password again.
        to = page.get("/auth/logout").headers["location"]
        back, _ = person.go(to, [])
        assert back == "http://127.0.0.1/auth/signed-out"
        assert page.get("/who").json() == {"token": ""} and valkey.kept == {}
        text, _ = person.go(page.get("/auth/login").headers["location"], [])
        assert 'name="password"' in text


# ---------------------------------------------------------------------------
# The accounts of people (#272)
# ---------------------------------------------------------------------------
def _session(configured, email, password, own=None):
    """Signs in, choosing the password own when asked. The tokens."""
    verifier, challenge = _pkce()
    params = {
        "client_id": "nettrades-ui",
        "response_type": "code",
        "scope": "openid email",
        "redirect_uri": REDIRECT,
        "state": secrets.token_hex(8),
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    realm = f"{configured['base']}/realms/nettrades/protocol/openid-connect"
    back, forms = _Browser().go(
        str(httpx.URL(f"{realm}/auth", params=params)),
        [
            {"username": email, "password": password},
            {"password-new": own, "password-confirm": own},
            {"email": email, "firstName": "Mia", "lastName": "Test"},
        ],
    )
    if not back.startswith(REDIRECT):
        return None, forms
    r = httpx.post(
        f"{realm}/token",
        data={
            "grant_type": "authorization_code",
            "code": parse_qs(urlparse(back).query)["code"][0],
            "redirect_uri": REDIRECT,
            "client_id": "nettrades-ui",
            "client_secret": configured["ui_secret"],
            "code_verifier": verifier,
        },
        timeout=ANSWER_SECONDS,
    )
    assert r.status_code == 200, r.text
    return r.json(), forms


def _claims(token):
    middle = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(middle + "=" * (-len(middle) % 4)))


def _code(secret, ago=0):
    """What an authenticator app shows now, or showed some seconds ago (RFC 6238)."""
    counter = struct.pack(">Q", int(time.time() - ago) // 30)
    digest = hmac.new(secret.encode(), counter, hashlib.sha1).digest()
    at = digest[-1] & 15
    number = struct.unpack(">I", digest[at : at + 4])[0] & 0x7FFFFFFF
    return f"{number % 10**6:06d}"


@docker_required
@pytest.mark.parametrize("second_factor", [False, True], ids=["password", "code_too"])
def test_signing_in_again_says_when(configured, second_factor):
    email = f"step{int(second_factor)}@example.org"
    password, secret = secrets.token_urlsafe(18) + "aA1!", secrets.token_hex(10)
    how = [{"type": "password", "value": password, "temporary": False}]
    if second_factor:
        kind = {"subType": "totp", "period": 30, "digits": 6, "algorithm": "HmacSHA1"}
        how.append(
            {
                "type": "otp",
                "secretData": json.dumps({"value": secret}),
                "credentialData": json.dumps(kind),
            }
        )
    a = _admin(configured, *configured["glass"])
    a._call(
        "POST",
        "/realms/nettrades/users",
        json={
            "username": email,
            "email": email,
            "emailVerified": True,
            "enabled": True,
            "firstName": "Ada",
            "lastName": "Test",
            "credentials": how,
        },
    )
    a.close()
    realm = f"{configured['base']}/realms/nettrades/protocol/openid-connect"
    browser = _Browser()

    def go(client, **more):
        verifier, challenge = _pkce()
        params = {
            "client_id": client,
            "response_type": "code",
            "scope": "openid email",
            "redirect_uri": REDIRECT,
            "state": secrets.token_hex(8),
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            **more,
        }
        # The page may already know who it is, and then asks for less.
        answers = [{"username": email, "password": password}, {"password": password}]
        if second_factor:
            answers.append({"otp": lambda: _code(secret)})
        back, forms = browser.go(
            str(httpx.URL(f"{realm}/auth", params=params)), answers
        )
        assert back.startswith(REDIRECT), (forms, back[-800:])
        r = httpx.post(
            f"{realm}/token",
            data={
                "grant_type": "authorization_code",
                "code": parse_qs(urlparse(back).query)["code"][0],
                "redirect_uri": REDIRECT,
                "client_id": client,
                "client_secret": configured["ui_secret"],
                "code_verifier": verifier,
            },
            timeout=ANSWER_SECONDS,
        )
        assert r.status_code == 200, r.text
        return r.json(), forms

    first, _ = go("nettrades-ui")
    then = _claims(first["access_token"])["auth_time"]
    assert abs(time.time() - then) < 30
    # The browser is signed in, so an ordinary sign-in asks for nothing, and is
    # not a recent one because of that. A code can be used once.
    time.sleep(30 - time.time() % 30 + 0.5 if second_factor else 1.1)
    quiet, forms = go("nettrades-ui")
    assert forms == [] and _claims(quiet["access_token"])["auth_time"] == then
    # This is how the web interface asks (app/signin.py) and the Launcher.
    fresh, forms = go("nettrades-ui", prompt="login")
    asked = [field for form in forms for field in form]
    assert "password" in asked and ("otp" in asked) == second_factor
    again = _claims(fresh["access_token"])["auth_time"]
    assert again > then and abs(time.time() - again) < 30
    # It stays the time of the sign-in when the token is renewed.
    time.sleep(1.1)
    r = httpx.post(
        f"{realm}/token",
        data={
            "grant_type": "refresh_token",
            "refresh_token": fresh["refresh_token"],
            "client_id": "nettrades-ui",
            "client_secret": configured["ui_secret"],
        },
        timeout=ANSWER_SECONDS,
    )
    assert _claims(r.json()["access_token"])["auth_time"] == again


def _renews(configured, tokens_):
    return httpx.post(
        f"{configured['base']}/realms/nettrades/protocol/openid-connect/token",
        data={
            "grant_type": "refresh_token",
            "refresh_token": tokens_["refresh_token"],
            "client_id": "nettrades-ui",
            "client_secret": configured["ui_secret"],
        },
        timeout=ANSWER_SECONDS,
    ).is_success


# The Launcher's sign-in with this Keycloak. The Coordinator is a stand-in, as
# its own part is tested elsewhere. It prints a line of JSON for each step.
LAUNCHER = """
const http = require('node:http');
const { signIn } = require(process.argv[1] + '/sign-in.js');
const say = (o) => console.log(JSON.stringify(o));
const post = (url, form) => fetch(url, { method: 'POST',
    body: new URLSearchParams({ client_id: 'nettrades-launcher', ...form }) });
let web;
const coordinator = http.createServer((req, res) => {
    res.setHeader('Content-Type', 'application/json');
    res.end(JSON.stringify(req.url.includes('well-known')
        ? { resource: web + '/api', authorization_servers: [process.argv[2]] }
        : { principal_id: 'prn_1', display_name: 'Ada', roles: ['admin'] }));
}).listen(0, '127.0.0.1', async () => {
    web = 'http://127.0.0.1:' + coordinator.address().port;
    const kept = [];
    const s = await signIn({ fetch, web, open: (url) => say({ url }),
        keep: (refresh) => kept.push(refresh) });
    const access = await s.token();
    const next = await s.token(true);
    const renew = async (token) => (await post(s.place.token,
        { grant_type: 'refresh_token', refresh_token: token })).status;
    const old = kept.at(-1);
    await s.again({ open: (url) => say({ url }) });
    const confirmed = await s.token();
    const oldOne = await renew(old);
    const goesOn = await s.token(true) !== confirmed;
    const told = await s.signOut();
    say({ name: s.person.name, access, confirmed, oldOne, goesOn, renewed: next !== access, told,
        kept, after: await renew(kept.at(-1)) });
    process.exit(0);
});
"""


@docker_required
def test_the_launcher_signs_in_and_stays_signed_in(configured):
    import asyncio

    from identity import tokens

    issuer = f"{configured['base']}/realms/nettrades"
    email, password = "lea@example.org", secrets.token_urlsafe(18) + "aA1!"
    a = _admin(configured, *configured["glass"])
    a._call(
        "POST",
        "/realms/nettrades/users",
        json={
            "username": "lea",
            "email": email,
            "emailVerified": True,
            "enabled": True,
            "firstName": "Lea",
            "lastName": "Test",
            "credentials": [
                {"type": "password", "value": password, "temporary": False}
            ],
        },
    )
    a.close()
    launcher = subprocess.Popen(
        ["node", "-e", LAUNCHER, str(REPO / "launcher"), issuer],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        page = json.loads(launcher.stdout.readline())["url"]
        back, _ = _Browser().go(page, [{"username": email, "password": password}])
        assert re.match(r"http://127\.0\.0\.1:\d+/callback\?", back), back[:500]
        assert httpx.get(back, timeout=ANSWER_SECONDS).status_code == 200
        # Before a step that needs a recent sign-in (#571).
        time.sleep(1.1)
        page = json.loads(launcher.stdout.readline())["url"]
        assert parse_qs(urlparse(page).query)["prompt"] == ["login"]
        back, forms = _Browser().go(page, [{"username": email, "password": password}])
        assert forms and httpx.get(back, timeout=ANSWER_SECONDS).status_code == 200
        done = json.loads(launcher.stdout.readline())
    finally:
        launcher.kill()
        launcher.wait()
    assert (done["name"], done["renewed"], done["told"]) == ("Ada", True, True)
    assert done["after"] == 400  # signed out: the last token renews nothing

    claims = _claims
    # The new token is a recent one, the old session is over, the new one lasts.
    assert claims(done["confirmed"])["auth_time"] > claims(done["access"])["auth_time"]
    assert (done["oldOne"], done["goesOn"]) == (400, True)

    # The token for the Coordinator is one that it takes.
    verifier = tokens.TokenVerifier(issuer=issuer, audience="nettrades-api")
    assert asyncio.run(verifier.verify(done["access"]))["email"] == email
    # Two weeks between two starts, and each token once.
    first, second = (claims(done["kept"][i]) for i in (0, -1))
    assert first["typ"] == second["typ"] == "Offline" and first != second
    assert 13 * 24 * 3600 < second["exp"] - time.time() <= 14 * 24 * 3600


@pytest.fixture
def people_client(configured, monkeypatch, tmp_path):
    a = _admin(configured, *configured["glass"])
    secret = tmp_path / "secret"
    secret.write_text(a.client_secret("nettrades-people"))
    a.close()
    monkeypatch.setenv("NETTRADES_KEYCLOAK_URL", configured["base"])
    monkeypatch.setenv("NETTRADES_PEOPLE_SECRET_FILE", str(secret))
    from identity import accounts

    monkeypatch.setattr(accounts, "ANSWER_SECONDS", ANSWER_SECONDS)
    return accounts


@pytest.fixture
def coordinator(configured, people_client, monkeypatch, pg_database):
    """The Coordinator's own program, with this Keycloak and new databases."""
    from fastapi.testclient import TestClient

    import schema_migrate as sm
    from identity import access, tokens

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
        "NETTRADES_WEB_URL": "https://ai.example.org",
        "ENVIRONMENT": "production",
    }.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("AUTH_ENABLED", raising=False)
    monkeypatch.delenv("NETTRADES_OIDC_ISSUER", raising=False)
    monkeypatch.setattr(access, "_recorder", access._Recorder())
    import app as app_module

    with TestClient(app_module.app, raise_server_exceptions=False) as client:
        monkeypatch.setattr(
            app_module.app.state,
            "token_verifier",
            tokens.TokenVerifier(
                issuer=f"{configured['base']}/realms/nettrades",
                audience="nettrades-api",
            ),
        )
        yield client


@docker_required
def test_an_invited_person_signs_in_and_a_closed_one_does_not(configured, coordinator):
    import app as app_module
    from identity import erasure

    service = {"X-API-Key": "test-service-key-0123456789"}
    email, own = "mia@example.org", secrets.token_urlsafe(18) + "aA1!"
    client = coordinator
    r = client.post(
        "/identity/invitations",
        headers=service,
        json={"email": email, "role": "member"},
    )
    assert r.status_code == 201 and r.json()["account"] == "ready", r.text
    first = r.json()["first_password"]
    signed_in, forms = _session(configured, email, first, own)
    assert ["password-confirm", "password-new"] in forms and signed_in

    def me(t):
        h = {"Authorization": f"Bearer {t['access_token']}"}
        return client.get("/identity/me", headers=h)

    mia = me(signed_in).json()["principal_id"]
    path = f"/identity/people/{mia}"

    # Closed: no access at once, no renewal, no sign-in.
    r = client.post(f"{path}/disable", headers=service)
    assert r.json()["account"] == "done", r.text
    assert me(signed_in).status_code == 401
    assert not _renews(configured, signed_in)
    assert _session(configured, email, own)[0] is None

    # Open again: the old session stays ended, and the password is theirs.
    r = client.post(f"{path}/enable", headers=service)
    assert r.json()["account"] == "done", r.text
    assert not _renews(configured, signed_in)
    signed_in, forms = _session(configured, email, own)
    assert me(signed_in).status_code == 200
    assert forms == [["password", "username"]]

    # Forgotten: a new first password, and the sessions end.
    r = client.post(f"{path}/password", headers=service)
    assert r.json()["account"] == "ready", r.text
    assert not _renews(configured, signed_in)
    assert _session(configured, email, own)[0] is None
    again = secrets.token_urlsafe(18) + "aA1!"
    signed_in, _ = _session(configured, email, r.json()["first_password"], again)
    assert me(signed_in).json()["principal_id"] == mia

    # Invited again by mistake: nothing changes for them.
    r = client.post(
        "/identity/invitations",
        headers=service,
        json={"email": email, "role": "admin"},
    )
    assert r.status_code == 409 and _renews(configured, signed_in)

    # Their data are deleted: the account is gone, and the same address is
    # somebody new.
    client.post(f"{path}/disable", headers=service)
    assert client.post(f"{path}/erasure", headers=service).status_code == 202
    client.portal.call(erasure.carry_out, app_module.app.state.db.infra, mia)
    assert _session(configured, email, again)[0] is None
    r = client.get(f"{path}/erasure", headers=service).json()
    assert r["erasure"]["finished_at"] and r["name"] == erasure.NO_NAME
    r = client.post(
        "/identity/invitations",
        headers=service,
        json={"email": email, "role": "member"},
    )
    assert r.json()["account"] == "ready", r.text
    signed_in, _ = _session(configured, email, r.json()["first_password"], own)
    assert me(signed_in).json()["principal_id"] != mia


@docker_required
def test_the_only_owner_gets_in_again(configured, coordinator, monkeypatch, capsys):
    """ "nettrades new-password" (#905), started as in the container."""
    import app as app_module
    import new_password
    from identity import principals

    email, old = "alone@example.org", secrets.token_urlsafe(18) + "aA1!"
    secret = secrets.token_hex(10)
    kind = {"subType": "totp", "period": 30, "digits": 6, "algorithm": "HmacSHA1"}
    a = _admin(configured, *configured["glass"])
    a._call(
        "POST",
        "/realms/nettrades/users",
        json={
            "username": email,
            "email": email,
            "emailVerified": True,
            "enabled": True,
            "credentials": [
                {"type": "password", "value": old, "temporary": False},
                {
                    "type": "otp",
                    "secretData": json.dumps({"value": secret}),
                    "credentialData": json.dumps(kind),
                },
            ],
        },
    )
    there = a.person_by_email(email)["id"]
    path = f"/realms/nettrades/users/{there}/credentials"

    def has():
        """What this person signs in with. Keycloak also lists each password
        that is over, so that it isn't chosen again."""
        kinds = [c["type"] for c in a._call("GET", path).json()]
        return sorted(k for k in kinds if k != "password-history")

    issuer = f"{configured['base']}/realms/nettrades"

    async def becomes_the_owner():
        pool = app_module.app.state.db.infra
        await principals.create_invitation(pool, email, "owner", invited_by="test")
        claims = {"sub": there, "email": email, "email_verified": True}
        await principals.principal_for_claims(pool, issuer, claims)

    coordinator.portal.call(becomes_the_owner)
    monkeypatch.setenv("NETTRADES_OIDC_ISSUER", issuer)
    assert new_password.main(["--yes"]) == 0
    first = re.search(r"Password:\s+(\S+)", capsys.readouterr().out)[1]
    assert has() == ["otp", "password"]
    for _ in range(2):  # so quickly that Keycloak makes them wait
        assert _session(configured, email, old)[0] is None
    assert new_password.main(["--yes", "--second-factor", email.upper()]) == 0
    second = re.search(r"Password:\s+(\S+)", capsys.readouterr().out)[1]
    assert has() == ["password"]
    # It works at once, and has to be changed.
    own = secrets.token_urlsafe(18) + "aA1!"
    signed_in, forms = _session(configured, email, second, own)
    assert ["password-confirm", "password-new"] in forms and signed_in
    assert _session(configured, email, first)[0] is None
    a.close()


@docker_required
def test_the_people_client_may_do_nothing_else(configured, people_client):
    from identity.keycloak_admin import KeycloakError

    k = people_client._keycloak()
    k.ensure_person("eve@example.org", people_client.new_password())
    eve = k.person_by_email("eve@example.org")
    assert k.person_has_password(eve) is True
    a = _admin(configured, *configured["glass"])
    manager = a._client("realm-management")["id"]
    realm = "/realms/nettrades"
    right = a._call("GET", f"{realm}/clients/{manager}/roles/realm-admin").json()
    own = a._client("nettrades-people")["id"]
    grant = f"{realm}/users/{eve['id']}/role-mappings/clients/{manager}"
    for method, path, body in (
        ("GET", f"{realm}/clients", None),
        ("GET", f"{realm}/clients/{own}/client-secret", None),
        ("PUT", realm, {"registrationAllowed": True}),
        ("GET", f"{realm}/identity-provider/instances", None),
        ("GET", "/realms/master/users", None),
        ("POST", grant, [right]),
    ):
        with pytest.raises(KeycloakError, match="403"):
            k._call(method, path, json=body)

    # A right that somebody added by hand is taken away again.
    account = a._call("GET", f"{realm}/clients/{own}/service-account-user").json()
    a._call(
        "POST",
        f"{realm}/users/{account['id']}/role-mappings/clients/{manager}",
        json=[right],
    )
    assert a.configure([REDIRECT, WEB_REDIRECT], ["http://127.0.0.1"]) == [
        "client nettrades-people: only manage-users"
    ]
    a.close()
    k.close()


# ---------------------------------------------------------------------------
# The organisation's own sign-in (#638)
# ---------------------------------------------------------------------------
@pytest.fixture
def work(configured):
    """The organisation's own provider: another realm of the same Keycloak,
    which reaches itself at INSIDE. An account that came with it stays in the
    Keycloak that the tests share, so each test needs names of its own."""
    a = _admin(configured, *configured["glass"])
    a._call("POST", "/realms", json={"realm": "work", "enabled": True})
    back = f"{configured['base']}/realms/nettrades/broker/own-oidc/endpoint"
    a._call(
        "POST",
        "/realms/work/clients",
        json={
            "clientId": "nettrades",
            "secret": "the-secret-at-work",
            "redirectUris": [back],
            "attributes": {"pkce.code.challenge.method": "S256"},
        },
    )

    def person(name):
        password = secrets.token_urlsafe(18)
        a._call(
            "POST",
            "/realms/work/users",
            json={
                "username": name,
                "email": f"{name}@example.org",
                "emailVerified": True,
                "firstName": name.title(),
                "lastName": "Test",
                "enabled": True,
                "credentials": [{"type": "password", "value": password}],
            },
        )
        return {"username": name, "password": password}

    person.keycloak = a
    yield person
    # Also after a test that failed, so that the next one begins without any.
    for provider in a.providers():
        a.remove_provider(provider["alias"])
    a._call("DELETE", "/realms/work")
    a.close()


INSIDE = "http://127.0.0.1:8080"


class _TwoSites:
    """A browser between two realms. Each has its own cookies, and the address
    that Keycloak has for itself is reached at the port that the test sees."""

    def __init__(self, base):
        self.base, self.kept = base, {}
        self.http = httpx.Client(timeout=ANSWER_SECONDS)

    def ask(self, method, address, **kw):
        realm = re.search(r"/realms/(\w+)/", address)[1]
        kept = self.kept.setdefault(realm, {})
        headers = {"Cookie": "; ".join(f"{k}={v}" for k, v in kept.items())}
        if address.startswith(INSIDE):
            headers["Host"] = INSIDE.removeprefix("http://")
        self.http.cookies.clear()
        there = address.replace(INSIDE, self.base, 1)
        r = self.http.request(method, there, headers=headers, **kw)
        kept.update(r.cookies.items())
        return r

    def go(self, address, fill, password=None):
        """The address back at the program, or the text of the page where it
        ended. fill is entered at the organisation's own provider only. With a
        password, whoever has an account here already joins the two: they press
        the button for it and enter the password that they have here."""
        r = self.ask("GET", address)
        for _ in range(15):
            if r.status_code in (302, 303):
                address = r.headers["location"]
                if "/realms/" not in address:
                    return address
                r = self.ask("GET", address)
                continue
            form = re.search(r'<form[^>]*action="([^"]+)"', r.text)
            if "/realms/work/" in address:
                data, fill = fill, None
            elif password and 'value="linkAccount"' in r.text:
                data = {"submitAction": "linkAccount"}
            elif password and 'name="password"' in r.text:
                who = re.search(r'name="username" value="([^"]+)"', r.text)[1]
                data, password = {"username": who, "password": password}, None
            else:
                data = None
            if not form or data is None:
                return r.text
            address = html.unescape(form[1])
            r = self.ask("POST", address, data=data)
        raise AssertionError("too many pages")


def _with_the_work_account(configured, account, password=None, **more):
    """Signs in as somebody who presses the button of the own sign-in."""
    verifier, challenge = _pkce()
    realm = f"{configured['base']}/realms/nettrades/protocol/openid-connect"
    params = {
        "client_id": "nettrades-ui",
        "response_type": "code",
        "scope": "openid email profile",
        "redirect_uri": REDIRECT,
        "state": secrets.token_hex(8),
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "kc_idp_hint": "own-oidc",
        **more,
    }
    back = _TwoSites(configured["base"]).go(
        str(httpx.URL(f"{realm}/auth", params=params)), account, password
    )
    if not back.startswith(REDIRECT):
        return None, back
    r = httpx.post(
        f"{realm}/token",
        data={
            "grant_type": "authorization_code",
            "code": parse_qs(urlparse(back).query)["code"][0],
            "redirect_uri": REDIRECT,
            "client_id": "nettrades-ui",
            "client_secret": configured["ui_secret"],
            "code_verifier": verifier,
        },
        timeout=ANSWER_SECONDS,
    )
    assert r.status_code == 200, r.text
    return r.json(), ""


@pytest.fixture
def providers_client(configured, monkeypatch, tmp_path):
    from identity import providers

    a = _admin(configured, *configured["glass"])
    secret = tmp_path / "providers-secret"
    secret.write_text(a.client_secret("nettrades-providers"))
    a.close()
    monkeypatch.setenv("NETTRADES_KEYCLOAK_URL", configured["base"])
    monkeypatch.setenv("NETTRADES_PROVIDERS_SECRET_FILE", str(secret))
    monkeypatch.setattr(providers, "ANSWER_SECONDS", ANSWER_SECONDS)
    return providers


@docker_required
def test_people_sign_in_with_the_account_they_have_at_work(
    configured, coordinator, providers_client, work, monkeypatch
):
    # The other realm speaks plain http, inside one container. The rule for
    # addresses has tests of its own in test_providers.py.
    monkeypatch.setattr(providers_client, "_checked_address", lambda a: a)
    service = {"X-API-Key": "test-service-key-0123456789"}
    path = "/identity/providers/oidc"
    paula, noah = work("paula"), work("noah")

    def put(to, body, status=200):
        r = coordinator.put(to, headers=service, json=body)
        assert r.status_code == status, r.text
        return r.json()

    def me(t):
        h = {"Authorization": f"Bearer {t['access_token']}"}
        return coordinator.get("/identity/me", headers=h)

    def on_the_page():
        return "own-oidc" in _with_the_work_account(configured, None, kc_idp_hint="")[1]

    # An issuer that isn't there, or that is another one, is refused.
    entry = {
        "name": "Our own",
        "organisation": f"{INSIDE}/realms/nobody",
        "client_id": "nettrades",
        "client_secret": "the-secret-at-work",
    }
    assert "no description" in put(path, entry, 422)["detail"]
    entry["organisation"] = f"{INSIDE}/realms/work/"
    assert "calls itself" in put(path, entry, 422)["detail"]
    entry["organisation"] = f"{INSIDE}/realms/work"
    made = put(path, entry)
    assert made["state"] == "test" and made["used"] is False

    # Test: who has the address gets there, and the sign-in page doesn't say so.
    assert not on_the_page()
    put(f"{path}/state", {"state": "on"}, 409)
    signed_in, page = _with_the_work_account(configured, paula)
    assert signed_in, page
    claims = _claims(signed_in["access_token"])
    assert claims["email"] == "paula@example.org"
    assert claims["identity_provider"] == "own-oidc" and claims["auth_time"]
    # Whatever the provider says about the address, it opens nothing here.
    assert claims["email_verified"] is False
    r = coordinator.post(
        "/identity/invitations",
        headers=service,
        json={"email": "paula@example.org", "role": "member", "account": False},
    )
    assert r.status_code == 201, r.text
    assert me(signed_in).status_code == 403
    link = r.json()["invitation_link"].partition("#")[2]
    r = coordinator.post(
        "/identity/invitations/accept",
        headers={"Authorization": f"Bearer {signed_in['access_token']}"},
        json={"link": link},
    )
    assert r.status_code == 200, r.text
    who = me(signed_in).json()["principal_id"]

    # On: only after an owner has a password here.
    assert "an owner" in put(f"{path}/state", {"state": "on"}, 409)["detail"]
    r = coordinator.post(
        "/identity/invitations",
        headers=service,
        json={"email": "olga@example.org", "role": "owner"},
    )
    own = secrets.token_urlsafe(18) + "aA1!"
    olga = _session(configured, "olga@example.org", r.json()["first_password"], own)[0]
    assert me(olga).status_code == 200
    assert put(f"{path}/state", {"state": "on"})["state"] == "on"
    assert on_the_page()

    # She joins the two and keeps her password, so there still is a way in.
    at_work = work("olga")
    assert _with_the_work_account(configured, at_work, own)[0]
    for state in ("off", "on"):
        assert put(f"{path}/state", {"state": state})["state"] == state

    # A new name doesn't touch the secret, and the same person stays the same.
    put(path, {k: v for k, v in entry.items() if k != "client_secret"} | {"name": "Us"})
    signed_in, page = _with_the_work_account(configured, paula)
    assert signed_in and me(signed_in).json()["principal_id"] == who, page

    # The same address as somebody here: that person only with the password that
    # they have here, once. Then they are the same person, with either.
    r = coordinator.post(
        "/identity/invitations",
        headers=service,
        json={"email": "noah@example.org", "role": "admin"},
    )
    his = own + "x"
    t = _session(configured, "noah@example.org", r.json()["first_password"], his)[0]
    noah_is = me(t).json()["principal_id"]
    assert _with_the_work_account(configured, noah)[0] is None
    assert _with_the_work_account(configured, noah, "not-his")[0] is None
    signed_in, page = _with_the_work_account(configured, noah, his)
    assert signed_in and me(signed_in).json()["principal_id"] == noah_is, page
    signed_in, page = _with_the_work_account(configured, noah)
    assert signed_in and me(signed_in).json()["principal_id"] == noah_is, page
    # So the password that he has here is no way around the organisation's
    # sign-in, except for an owner (identity/leavers.py).
    t = _session(configured, "noah@example.org", his)[0]
    assert "identity_provider" not in _claims(t["access_token"])
    assert me(t).status_code == 403
    olga = _session(configured, "olga@example.org", own)[0]
    assert me(olga).status_code == 200

    # Somebody without an invitation asks to join, and an administrator approves.
    eva = _with_the_work_account(configured, work("eva"))[0]
    assert me(eva).json()["detail"] == "not invited"
    put(f"{path}/joining", {"who": "approved"})
    assert "waits for an administrator" in me(eva).json()["detail"]
    asked = coordinator.get("/identity/join-requests", headers=service).json()
    (hers,) = asked["requests"]
    assert hers["email"] == "eva@example.org"
    r = coordinator.post(
        "/identity/join-requests/decide",
        headers=service,
        json={"request_ids": [hers["request_id"]], "approve": True},
    )
    assert r.json() == {"decided": 1}, r.text
    assert me(eva).json()["roles"] == ["member"]

    # Off: nobody comes in with it, and Olga does.
    put(f"{path}/state", {"state": "off"})
    assert not on_the_page()
    assert _with_the_work_account(configured, paula)[0] is None
    assert _session(configured, "olga@example.org", own)[0]

    # Removed, and connected again: nobody is taken for who they were there.
    assert coordinator.delete(path, headers=service).status_code == 204
    r = coordinator.get("/identity/providers", headers=service)
    assert r.json()["providers"] == []
    assert put(path, entry)["used"] is False
    assert (
        coordinator.get("/identity/providers", headers=service).json()["providers"][0][
            "used"
        ]
        is False
    )
    assert _with_the_work_account(configured, paula)[0] is None
    # An administrator gives her a first password, and with it she is Paula again.
    r = coordinator.post(f"/identity/people/{who}/password", headers=service)
    assert r.json()["account"] == "ready", r.text
    t = _session(configured, "paula@example.org", r.json()["first_password"], his)[0]
    assert me(t).json()["principal_id"] == who
    signed_in, page = _with_the_work_account(configured, paula, his)
    assert signed_in and me(signed_in).json()["principal_id"] == who, page
    put(f"{path}/state", {"state": "off"})
    assert coordinator.delete(path, headers=service).status_code == 204


@docker_required
def test_at_microsoft_people_are_known_by_their_object_id(
    configured, coordinator, providers_client, work, monkeypatch
):
    """The other realm does as Microsoft: "sub" is another one for each program,
    and "oid" the same for all."""
    p = providers_client
    monkeypatch.setattr(p, "_checked_address", lambda a: a)
    monkeypatch.setattr(p, "_issuer", lambda kind, org: f"{INSIDE}/realms/work")
    tenant, shown = "1b4e28ba-2fa1-41d2-883f-0016d3cca427", p._shown
    monkeypatch.setattr(
        p, "_shown", lambda *there: shown(*there) | {"organisation": tenant}
    )
    service = {"X-API-Key": "test-service-key-0123456789"}
    path = "/identity/providers/entra"
    back = f"{configured['base']}/realms/nettrades/broker/own-entra/endpoint"
    a = work.keycloak

    def mapper(kind, **config):
        shown = {"id.token.claim": "true", "access.token.claim": "true"}
        return {
            "name": kind,
            "protocol": "openid-connect",
            "protocolMapper": f"oidc-{kind}-mapper",
            "config": {**shown, "userinfo.token.claim": "true", **config},
        }

    def program(name, oid):
        says = [mapper("sha256-pairwise-sub", pairwiseSubAlgorithmSalt=name)]
        if oid:
            claim = {"claim.name": "oid", "jsonType.label": "String"}
            says.append(mapper("hardcoded-claim", **claim, **{"claim.value": oid}))
        spec = {
            "clientId": name,
            "secret": "the-secret-at-work",
            "redirectUris": [back],
            "protocolMappers": says,
        }
        a._call("POST", "/realms/work/clients", json=spec)

    def connect(name, status=200):
        entry = {
            "organisation": tenant,
            "client_id": name,
            "client_secret": "the-secret-at-work",
        }
        r = coordinator.put(path, headers=service, json=entry)
        assert r.status_code == status, r.text

    def signs_in(who):
        t, page = _with_the_work_account(configured, who, kc_idp_hint="own-entra")
        assert t, page
        return _claims(t["access_token"])["sub"]

    oid = "6e7a1b2c-0000-4000-8000-00000000000a"
    program("first", oid)
    program("second", oid)
    program("silent", None)
    petra = work("petra")
    connect("first")
    who = signs_in(petra)
    connect("second")
    assert signs_in(petra) == who
    assert a.ids_at_provider("own-entra") == [oid]
    # Without the object ID everybody would be the same person, so it can't be
    # turned on. (The owner's password, which is asked for after it, isn't.)
    connect("silent")
    signs_in(work("mona"))
    assert sorted(a.ids_at_provider("own-entra")) == ["", oid]
    r = coordinator.put(f"{path}/state", headers=service, json={"state": "on"})
    assert r.status_code == 409 and "object ID" in r.json()["detail"], r.text
    r = coordinator.put(f"{path}/state", headers=service, json={"state": "off"})
    assert r.status_code == 200, r.text
    assert coordinator.delete(path, headers=service).status_code == 204


@docker_required
def test_the_providers_client_may_do_nothing_else(configured, providers_client):
    from identity.keycloak_admin import KeycloakError

    k = providers_client._keycloak()
    assert k.providers() == [] and k.provider("own-entra") is None
    realm = "/realms/nettrades"
    for method, path, body in (
        ("GET", f"{realm}/users", None),
        ("POST", f"{realm}/users", {"username": "eve"}),
        ("GET", f"{realm}/clients", None),
        ("PUT", realm, {"registrationAllowed": True}),
        ("GET", "/realms/master/users", None),
    ):
        with pytest.raises(KeycloakError, match="403"):
            k._call(method, path, json=body)
    k.close()


@docker_required
def test_the_long_session_of_the_launcher_ends_with_the_account(
    configured, people_client
):
    """And stays ended when the account is opened again."""
    k = people_client._keycloak()
    a = _admin(configured, *configured["glass"])
    email, password = "off@example.org", secrets.token_urlsafe(18) + "aA1!"
    person = {
        "username": email,
        "email": email,
        "emailVerified": True,
        "enabled": True,
        "firstName": "O",
        "lastName": "F",
        "credentials": [{"type": "password", "value": password}],
    }
    a._call("POST", "/realms/nettrades/users", json=person)
    a.close()
    uid = k.person_by_email(email)["id"]
    realm = f"{configured['base']}/realms/nettrades/protocol/openid-connect"
    launcher = {"client_id": "nettrades-launcher"}
    back = {"redirect_uri": "http://127.0.0.1:4567/callback"}

    def tokens(**data):
        return httpx.post(f"{realm}/token", data=launcher | data)

    def signed_in():
        verifier, challenge = _pkce()
        ask = {
            "response_type": "code",
            "scope": "openid email offline_access",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": "x",
        }
        at, _ = _Browser().go(
            f"{realm}/auth?" + urlencode(launcher | back | ask),
            [{"username": email, "password": password}],
        )
        r = tokens(
            grant_type="authorization_code",
            code=parse_qs(urlparse(at).query)["code"][0],
            code_verifier=verifier,
            **back,
        )
        return r.json()["refresh_token"]

    def renewed(token):
        return tokens(grant_type="refresh_token", refresh_token=token)

    r = renewed(signed_in())
    assert r.status_code == 200, r.text
    time.sleep(1.1)  # Keycloak ends what began before this second
    k.end_sessions(uid)
    r = renewed(r.json()["refresh_token"])
    assert r.status_code == 400 and "session not found" in r.text, r.text
    token = signed_in()
    time.sleep(1.1)
    k.set_enabled(uid, False)
    assert renewed(token).status_code == 400
    k.set_enabled(uid, True)
    assert renewed(token).status_code == 400
