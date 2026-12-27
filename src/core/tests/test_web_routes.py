"""#555: which service answers which address, with the real Traefik.

The rules are labels in docker-compose.yaml. Traefik gets the same rules here
from a file, without the services behind them; its access log names the rule
that each request matched. With a domain name Keycloak has a host of its own.
With an IP address or localhost it shares the one address, and there the more
exact rule has to win.

Skipped only when Docker is unavailable.
"""

import json
import os
import shutil
import subprocess
import time

import httpx
import pytest
import yaml

from conftest import REPO

COMPOSE = REPO / "deploy" / "docker"
LABEL = "traefik.http.routers."

PAGES = {
    "/chat": "nettrades-ui",
    "/experts": "nettrades-ui",
    "/workspaces": "nettrades-ui",
    "/keys": "nettrades-ui",
    "/reading": "nettrades-ui",
    "/developer": "nettrades-ui",
    "/documents": "nettrades-ui",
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


def _settings(domain, id_host):
    """docker-compose.yaml with the values of an installation."""
    env = {**os.environ, "DOMAIN": domain, "NETTRADES_ID_HOST": id_host}
    out = _run(
        "docker", "compose", "-f", "docker-compose.yaml", "--env-file",
        ".env.example", "config", "--format", "json",
        cwd=COMPOSE, env=env,
    )  # fmt: skip
    return json.loads(out)["services"]


def _rules(services):
    """The routers of the labels, in the form of Traefik's own file."""
    routers = {}
    for service in services.values():
        for key, value in service.get("labels", {}).items():
            if key.startswith(LABEL):
                name, what = key[len(LABEL) :].split(".", 1)
                if what in ("rule", "priority"):
                    kept = routers.setdefault(name, {"service": "x", "tls": {}})
                    kept[what] = int(value) if what == "priority" else value
    nowhere = {"loadBalancer": {"servers": [{"url": "http://127.0.0.1:9"}]}}
    return {"http": {"routers": routers, "services": {"x": nowhere}}}


@pytest.mark.parametrize(
    "domain, id_host, sign_in_at",
    [
        ("ai.example.org", "", "id.ai.example.org"),
        ("192.0.2.5", "192.0.2.5", "192.0.2.5"),
        ("localhost", "localhost", "localhost"),
    ],
)
def test_each_address_reaches_its_service(domain, id_host, sign_in_at):
    if not _docker_ok():
        pytest.skip("Docker is unavailable")
    services = _settings(domain, id_host)
    issuer = f"https://{sign_in_at}/realms/nettrades"
    for name in ("nettrades-ui", "langgraph-server"):
        assert services[name]["environment"]["NETTRADES_OIDC_ISSUER"] == issuer
    assert services["keycloak"]["environment"]["KC_HOSTNAME"] == f"https://{sign_in_at}"

    container = _run(
        "docker", "create", "-p", "127.0.0.1::443", services["traefik"]["image"],
        "--entrypoints.websecure.address=:443", "--providers.file.filename=/rules.yaml",
        "--accesslog=true", "--accesslog.format=json",
    ).strip()  # fmt: skip
    try:
        subprocess.run(
            ["docker", "cp", "-", f"{container}:/"],
            input=_tar("rules.yaml", yaml.safe_dump(_rules(services)).encode()),
            capture_output=True,
            check=True,
        )
        _run("docker", "start", container)
        port = _run("docker", "port", container, "443/tcp").split(":")[-1].strip()
        want = [(domain, p, s) for p, s in PAGES.items()]
        want += [(sign_in_at, p, s) for p, s in SIGN_IN.items()]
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
    finally:
        subprocess.run(["docker", "rm", "-f", container], capture_output=True)


def _tar(name, data):
    import io
    import tarfile

    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as t:
        info = tarfile.TarInfo(name)
        info.size, info.mode = len(data), 0o644
        t.addfile(info, io.BytesIO(data))
    return out.getvalue()
