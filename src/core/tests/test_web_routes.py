"""#555: which service answers which address, with the real Traefik.

Traefik gets the options and the routes of an installation here
(deploy/docker/traefik/routes.yml), without the services behind them; its access
log names the rule that each request matched. With a domain name Keycloak has a host of its own.
With an IP address or localhost it shares the one address, and there the more
exact rule has to win.

Skipped only when Docker is unavailable.
"""

import json
import os
import re
import shutil
import subprocess
import time
from urllib.parse import urlsplit

import httpx
import pytest
import yaml

from conftest import REPO

COMPOSE = REPO / "deploy" / "docker"
ROUTES = COMPOSE / "traefik" / "routes.yml"

PAGES = {
    "/chat": "nettrades-ui",
    "/experts": "nettrades-ui",
    "/workspaces": "nettrades-ui",
    "/keys": "nettrades-ui",
    "/reading": "nettrades-ui",
    "/developer": "nettrades-ui",
    "/documents": "nettrades-ui",
    "/workflows": "nettrades-ui",
    "/admin": "nettrades-ui",
    "/admin/api/coordinator/backups": "nettrades-ui",
    "/auth/callback?code=x": "nettrades-ui",
    "/static/chat.js": "nettrades-ui",
    "/ui/chat": "nettrades-ui",
    # What Odoo answered here belongs to nobody any more (#269).
    "/odoo": "nettrades-first",
    "/web/login": "nettrades-first",
    "/web/database/manager": "nettrades-first",
    "/jsonrpc": "nettrades-first",
    "/api/health": "langgraph-api",
    "/": "nettrades-first",
    "/chatter": "nettrades-first",
    "/administrator": "nettrades-first",
}
SIGN_IN = {
    "/realms/nettrades/protocol/openid-connect/auth": "keycloak",
    "/resources/x/login.css": "keycloak",
}


def _docker_ok() -> bool:
    if not shutil.which("docker"):
        return False
    return subprocess.run(["docker", "info"], capture_output=True).returncode == 0


def _run(*command, **more):
    return subprocess.run(
        command, capture_output=True, text=True, check=True, **more
    ).stdout


def _settings(domain, id_host, monitoring=""):
    """docker-compose.yaml with the values of an installation."""
    env = {**os.environ, "DOMAIN": domain, "NETTRADES_ID_HOST": id_host,
           "NETTRADES_MONITORING_ON_WEB": monitoring}  # fmt: skip
    out = _run(
        "docker", "compose", "-f", "docker-compose.yaml", "--env-file",
        ".env.example", "config", "--format", "json",
        cwd=COMPOSE, env=env,
    )  # fmt: skip
    return json.loads(out)["services"]


@pytest.mark.parametrize(
    "domain, id_host, sign_in_at, monitoring",
    [
        ("ai.example.org", "", "id.ai.example.org", ""),
        ("ai.example.org", "", "id.ai.example.org", "true"),
        ("192.0.2.5", "192.0.2.5", "192.0.2.5", ""),
        # There is no name below an address: the setting changes nothing.
        ("localhost", "localhost", "localhost", "true"),
    ],
)
def test_each_address_reaches_its_service(domain, id_host, sign_in_at, monitoring):
    if not _docker_ok():
        pytest.skip("Docker is unavailable")
    services = _settings(domain, id_host, monitoring)
    issuer = f"https://{sign_in_at}/realms/nettrades"
    for name in ("nettrades-ui", "langgraph-server"):
        assert services[name]["environment"]["NETTRADES_OIDC_ISSUER"] == issuer
    assert services["keycloak"]["environment"]["KC_HOSTNAME"] == f"https://{sign_in_at}"

    traefik = services["traefik"]
    given = traefik["environment"]
    options = traefik["command"]
    # Nothing listens there: it says for which names it wanted a certificate.
    nobody = "--certificatesresolvers.letsencrypt.acme.caserver=http://127.0.0.1:9/"
    behind = {urlsplit(s["loadBalancer"]["servers"][0]["url"]).hostname
              for s in _routes()["services"].values()}  # fmt: skip
    behind |= {"grafana", "prometheus"}
    container = _run(
        "docker", "create", "-p", "127.0.0.1::443", "--tmpfs", "/letsencrypt",
        *(f"--env={name}={value}" for name, value in given.items()),
        *(f"--add-host={name}:127.0.0.1" for name in behind),
        traefik["image"], *options, nobody, "--accesslog.format=json",
    ).strip()  # fmt: skip
    try:
        subprocess.run(
            ["docker", "cp", "-", f"{container}:/etc"],
            input=_tar("traefik/routes", ROUTES.parent),
            capture_output=True,
            check=True,
        )
        _run("docker", "start", container)
        port = _run("docker", "port", container, "443/tcp").split(":")[-1].strip()
        want = [(domain, p, s) for p, s in PAGES.items()]
        want += [(sign_in_at, p, s) for p, s in SIGN_IN.items()]
        on_web = monitoring == "true" and sign_in_at != domain
        for name in ("grafana", "prometheus"):
            to = name if on_web else "nettrades-first"
            want.append((f"{name}.{domain}", "/login", to))
        with httpx.Client(base_url=f"https://127.0.0.1:{port}", verify=False) as c:
            for _ in range(100):
                try:
                    # The rules are there when one matches: nothing is behind it.
                    if c.get("/waiting").status_code == 502:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(0.1)
            else:
                pytest.fail("Traefik did not start")
            for host, path, _ in want:
                c.get(path, headers={"Host": host})
        lines = [json.loads(x) for x in _run("docker", "logs", container).splitlines()
                 if x.startswith('{"')]  # fmt: skip
        got = [
            (x["RequestHost"], x["RequestPath"], x["RouterName"].removesuffix("@file"))
            for x in lines
            if x.get("RequestPath") not in (None, "/waiting")
        ]
        assert got == want
        # A name on the internet, and only that, gets a certificate from there.
        wanted = {domain, sign_in_at} if sign_in_at != domain else set()
        if on_web:
            wanted |= {f"grafana.{domain}", f"prometheus.{domain}"}
        for _ in range(100 if wanted else 1):
            asked = _asked_for(container)
            if asked == wanted:
                break
            time.sleep(0.1)
        assert asked == wanted
    finally:
        subprocess.run(["docker", "rm", "-f", container], capture_output=True)


def _routes():
    return yaml.safe_load(ROUTES.read_text(encoding="utf-8"))["http"]


def test_each_route_leads_to_a_service_that_always_runs():
    """A rule for an optional service would be an address without an answer, and
    a certificate that nobody can get."""
    services = yaml.safe_load((COMPOSE / "docker-compose.yaml").read_text())["services"]
    web = _routes()
    assert {r["service"] for r in web["routers"].values()} == set(web["services"])
    for name, service in web["services"].items():
        for server in service["loadBalancer"]["servers"]:
            there = services[urlsplit(server["url"]).hostname]
            assert "web" in there["networks"] and "profiles" not in there, name


def test_only_https_answers():
    for name, route in _routes()["routers"].items():
        assert route["entryPoints"] == ["websecure"], name


def _asked_for(container):
    """The names for which it wanted a certificate from Let's Encrypt."""
    done = subprocess.run(["docker", "logs", container], capture_output=True, text=True)
    said = re.sub(r"\x1b\[[0-9;]*m", "", done.stdout + done.stderr)
    return set(re.findall(r'domains=\["([^"]+)"', said))


def _tar(name, folder):
    import io
    import tarfile

    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as t:
        for file in folder.iterdir():
            info = tarfile.TarInfo(f"{name}/{file.name}")
            info.size, info.mode = file.stat().st_size, 0o644
            t.addfile(info, io.BytesIO(file.read_bytes()))
    return out.getvalue()
