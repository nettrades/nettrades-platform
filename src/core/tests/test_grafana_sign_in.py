"""#841: one sign-in for the platform's applications; Grafana is the first.

A real Keycloak, a real Grafana with the settings of docker-compose.yaml, and
the real Coordinator: owners and administrators become administrators there,
operators and auditors read, and nobody else gets in. An account that is
closed loses its session.
"""

from __future__ import annotations

import secrets
import socket
import subprocess
import time
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
import uvicorn
import yaml

import test_application_keys as keys
import test_keycloak_integration as real
from identity import keycloak_admin, principals, tokens
from test_application_keys import ISSUER, bearer, sign_in, token
from test_keycloak_integration import REPO, docker_required

keycloak, coordinator = real.keycloak, keys.coordinator
SERVICE = yaml.safe_load((REPO / "deploy/docker/docker-compose.yaml").read_text())[
    "services"
]["grafana"]
ENTRY = REPO / "deploy/docker/grafana/entrypoint.sh"
ROUTE = "/identity/applications/grafana"
PEOPLE = {"olga": "owner", "adam": "admin", "otto": "operator", "aud": "auditor"}
# Two real programs start one after the other, and each may take 90 seconds.
STARTS = pytest.mark.timeout(300)


# -----------------------------------------------------------------------------
# What the Coordinator says
# -----------------------------------------------------------------------------
@pytest.fixture
def asks(coordinator, monkeypatch):
    """The route takes the tokens that keys.token() makes."""
    import app as app_module

    client, dsn = coordinator
    monkeypatch.setattr(
        app_module.app.state,
        "grafana_token_verifier",
        app_module.app.state.token_verifier,
        raising=False,
    )
    return client, dsn


def test_the_role_comes_from_the_coordinator(asks):
    client, dsn = asks
    for who, role in {**PEOPLE, "mia": "member", "rev": "reviewer"}.items():
        me, principal_id = sign_in(client, dsn, who, role)
        r = client.get(ROUTE, headers=me)
        there = {"owner": "Admin", "admin": "Admin"}.get(role, "Viewer")
        if role in ("member", "reviewer"):
            assert r.status_code == 403 and "role" not in r.json(), role
            continue
        assert r.status_code == 200, r.text
        assert r.json() == {
            "sub": principal_id,
            "login": principal_id,
            "name": who,
            # Their real address stays here.
            "email": f"{principal_id}@nettrades.invalid",
            "role": there,
        }
    # Nobody known, the service key, and nobody at all.
    assert client.get(ROUTE, headers=bearer(token("eve"))).status_code == 403
    assert client.get(ROUTE, headers=keys.SERVICE).status_code == 403
    assert client.get(ROUTE).status_code == 401


def test_only_a_token_for_grafana_opens_it(coordinator, monkeypatch):
    import app as app_module

    client, dsn = coordinator
    me, _ = sign_in(client, dsn, "adam", "admin")
    jwks = app_module.app.state.token_verifier._transport
    monkeypatch.setattr(
        app_module.app.state,
        "grafana_token_verifier",
        tokens.TokenVerifier(ISSUER, keycloak_admin.GRAFANA_AUDIENCE, transport=jwks),
        raising=False,
    )
    # The token of the web interface or the Launcher is for the Coordinator.
    assert client.get("/identity/me", headers=me).status_code == 200
    assert client.get(ROUTE, headers=me).status_code == 401


# -----------------------------------------------------------------------------
# How it is started
# -----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "on_web, id_host, at, secure",
    [
        ("", "id.ai.example.org", "http://localhost:3001", ""),
        ("false", "id.ai.example.org", "http://localhost:3001", ""),
        ("true", "id.ai.example.org", "https://grafana.ai.example.org", "true"),
        # Without a name of its own there is no address on the web.
        ("true", "ai.example.org", "http://localhost:3001", ""),
    ],
)
def test_it_knows_the_address_that_people_open(tmp_path, on_web, id_host, at, secure):
    said = tmp_path / "run.sh"
    said.write_text(
        'echo "$GF_SERVER_ROOT_URL"; echo "${GF_SECURITY_COOKIE_SECURE:-}"\n'
        'echo "$GF_AUTH_GENERIC_OAUTH_SIGNOUT_REDIRECT_URL"\n'
    )
    script = ENTRY.read_text().replace("exec /run.sh", f"exec sh {said}")
    env = {
        "PATH": "/usr/bin:/bin",
        "DOMAIN": "ai.example.org",
        "ID_HOST": id_host,
        "MONITORING_ON_WEB": on_web,
        "OIDC_ISSUER": f"https://{id_host}/realms/nettrades",
    }
    done = subprocess.run(
        ["sh", "-c", script], env=env, capture_output=True, text=True, check=True
    )
    root, cookie, out = done.stdout.split("\n")[:3]
    assert (root, cookie) == (f"{at}/", secure)
    back = parse_qs(urlparse(out).query)["post_logout_redirect_uri"]
    assert out.startswith(f"https://{id_host}/realms/") and back == [f"{at}/login"]


# -----------------------------------------------------------------------------
# With the real programs
# -----------------------------------------------------------------------------
def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def grafana(keycloak, coordinator, monkeypatch):
    """(its address, its name in Docker, the Coordinator's client, the DSN)."""
    import app as app_module

    client, dsn = coordinator
    port = _free_port()
    here, issuer = f"http://localhost:{port}", f"{keycloak['base']}/realms/nettrades"
    a = real._admin(keycloak)
    a.configure([real.REDIRECT], ["http://127.0.0.1"], [here])
    for who, role in PEOPLE.items() | {("mia", "member")}:
        password = f"{who}-{secrets.token_urlsafe(18)}aA1!"
        a.ensure_person(f"{who}@example.org", password)
        person = a.person_by_email(f"{who}@example.org")
        person |= {"requiredActions": [], "firstName": who, "lastName": "Test"}
        path = f"/realms/nettrades/users/{person['id']}"
        a._call("PUT", path, json=person)
        password += "x"  # the policy refuses the one before
        first = {"type": "password", "value": password, "temporary": False}
        a._call("PUT", f"{path}/reset-password", json=first)
        client.portal.call(_belongs, dsn, issuer, person["id"], who, role)
        keycloak[who] = (person["id"], password)
    verifier = tokens.TokenVerifier(issuer, keycloak_admin.GRAFANA_AUDIENCE)
    state = app_module.app.state
    monkeypatch.setattr(state, "grafana_token_verifier", verifier, raising=False)

    # The app runs already (client); this gives it a port.
    config = uvicorn.Config(app_module.app, port=0, log_level="warning", lifespan="off")
    runs = uvicorn.Server(config)
    # The pools belong to the loop of the client, so the server runs there too.
    going = client.portal.start_task_soon(runs.serve)
    while not runs.started:
        time.sleep(0.02)
    api = f"http://127.0.0.1:{runs.servers[0].sockets[0].getsockname()[1]}"

    env = dict(line.split("=", 1) for line in SERVICE["environment"])
    env = {k: v for k, v in env.items() if k.startswith("GF_AUTH_")}
    public = "https://${NETTRADES_ID_HOST:-id.${DOMAIN}}/realms/nettrades"
    for name, value in env.items():
        for a_, b in (
            (public, issuer),
            ("http://keycloak:8080/realms/nettrades", issuer),
            ("http://langgraph-server:8000", api),
        ):
            value = value.replace(a_, b)
        assert "${" not in value and "langgraph" not in value, name
        env[name] = value
    env |= {
        "GF_SERVER_ROOT_URL": f"{here}/",
        "GF_SERVER_HTTP_PORT": str(port),
        "GF_SERVER_HTTP_ADDR": "127.0.0.1",
        "GF_ANALYTICS_CHECK_FOR_UPDATES": "false",
        "GF_ANALYTICS_REPORTING_ENABLED": "false",
        "GF_PLUGINS_PREINSTALL_DISABLED": "true",
    }
    started = subprocess.run(
        ["docker", "run", "-d", "--rm", "--network", "host"]
        + [f"--env={k}={v}" for k, v in env.items()]
        + [SERVICE["image"]],
        capture_output=True,
        text=True,
        check=True,
    )
    name = started.stdout.strip()
    try:
        for _ in range(900):
            try:
                if httpx.get(f"{here}/api/health", timeout=5).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(0.1)
        else:
            pytest.fail("Grafana did not start")
        yield here, name, keycloak
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)
        runs.should_exit = True
        going.result(20)
        a.close()


async def _belongs(dsn, issuer, subject, who, role):
    from psycopg_pool import AsyncConnectionPool

    async with AsyncConnectionPool(dsn, min_size=1, max_size=1) as pool:
        email = f"{who}@example.org"
        await principals.create_invitation(pool, email, role, invited_by="test")
        claims = {"sub": subject, "email": email, "email_verified": True, "name": who}
        await principals.principal_for_claims(pool, issuer, claims)


def _enters(here, kc, who):
    """A browser at Grafana after "Sign in with NETTRADES"."""
    browser = httpx.Client(base_url=here, timeout=real.ANSWER_SECONDS)
    r = browser.get("/login/generic_oauth")
    assert r.status_code in (302, 307), r.text[:300]
    asked = parse_qs(urlparse(r.headers["location"]).query)
    assert asked["code_challenge_method"] == ["S256"] and asked["scope"] == ["openid"]
    answer = {"username": f"{who}@example.org", "password": kc[who][1]}
    back, _ = real._Browser().go(r.headers["location"], [answer])
    assert back.startswith(here), (who, real._said(back))
    browser.get(back)
    return browser


@STARTS
@docker_required
def test_each_role_gets_what_the_table_says(grafana):
    here, _, kc = grafana
    for who, role in PEOPLE.items():
        b = _enters(here, kc, who)
        me = b.get("/api/user").json()
        assert me["name"] == who and me["email"].endswith("@nettrades.invalid"), me
        # Never the administrator of the whole Grafana server.
        assert me["isGrafanaAdmin"] is False
        (org,) = b.get("/api/user/orgs").json()
        assert org["role"] == ("Admin" if role in ("owner", "admin") else "Viewer")
        may = b.get("/api/org/users").status_code == 200
        assert may == (org["role"] == "Admin"), who
    b = _enters(here, kc, "mia")
    assert b.get("/api/user").status_code == 401


@STARTS
@docker_required
def test_a_closed_account_loses_its_session(grafana):
    here, name, kc = grafana
    # A closed account loses its session at the next renewal: within five
    # minutes, and here within seconds. (Grafana renews ten seconds before the
    # end, so shorter tokens than this would be renewed while signing in.)
    admin = real._admin(kc)
    client = admin._client(keycloak_admin.GRAFANA_CLIENT)
    client["attributes"]["access.token.lifespan"] = "13"
    admin._call("PUT", f"/realms/nettrades/clients/{client['id']}", json=client)
    b, stays = _enters(here, kc, "otto"), _enters(here, kc, "aud")
    assert b.get("/api/user").status_code == 200
    admin.set_enabled(kc["otto"][0], False)
    admin.close()
    for _ in range(9):  # three renewals for the one who may stay
        time.sleep(1)
        assert stays.get("/api/user").status_code == 200
    assert b.get("/api/user").status_code == 401
    said = subprocess.run(["docker", "logs", name], capture_output=True, text=True)
    assert kc["otto"][1] not in said.stdout + said.stderr
