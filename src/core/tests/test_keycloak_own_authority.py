"""#901: Keycloak's mails with a mail server whose certificate comes from the
organisation's own authority, against a real Keycloak.

Keycloak reads deploy/docker/keycloak/truststores when it starts.
scripts/keycloak-mail-console.py puts the certificate there and starts it
again; test_keycloak_mail.py has that part.
"""

from __future__ import annotations

import os
import secrets
import subprocess
import time

import httpx
import pytest

from conftest import REPO
from mail_server import PASSWORD, USER, MailServer
from test_keycloak_integration import KEYCLOAK_IMAGE, docker_required

FOLDER = REPO / "deploy" / "docker" / "keycloak" / "truststores"


def _docker(*arguments, **environment):
    return subprocess.run(
        ["docker", *arguments],
        env={**os.environ, **environment},
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


class Keycloak:
    def __init__(self, trusted):
        self.user = {"username": "admin", "password": secrets.token_urlsafe(24)}
        names = ("KC_BOOTSTRAP_ADMIN_USERNAME", "KC_BOOTSTRAP_ADMIN_PASSWORD")
        self.id = _docker(
            *("run", "-d", "-p", "127.0.0.1::8080"),
            *(part for name in names for part in ("-e", name)),
            *("-v", f"{trusted}:/opt/keycloak/conf/truststores:ro"),
            *(KEYCLOAK_IMAGE, "start-dev"),
            **dict(zip(names, self.user.values())),
        )

    def ready(self):
        """A client with the rights of its administrator, when it answers."""
        end = time.monotonic() + 180
        while True:
            port = _docker("port", self.id, "8080/tcp").split(":")[-1]
            http = httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=30)
            try:
                form = {"grant_type": "password", "client_id": "admin-cli"} | self.user
                r = http.post("/realms/master/protocol/openid-connect/token", data=form)
                if r.status_code == 200:
                    token = r.json()["access_token"]
                    http.headers["Authorization"] = f"Bearer {token}"
                    return http
            except httpx.HTTPError:
                pass
            http.close()
            assert time.monotonic() < end, "Keycloak did not start in 180 s"
            time.sleep(1)

    def again(self):
        _docker("restart", self.id)


def _takes(http, server):
    """Whether Keycloak can send a mail with this server."""
    host, port = server._socket.getsockname()
    before = len(server.mails)
    r = http.post(
        "/admin/realms/master/testSMTPConnection",
        json={
            "host": host,
            "port": str(port),
            "from": "nettrades@example.org",
            "auth": "true",
            "user": USER,
            "password": PASSWORD,
            "starttls": "true",
            "ssl": "false",
        },
    )
    assert r.status_code in (204, 500), r.text
    assert (len(server.mails) > before) == (r.status_code == 204)
    return r.status_code == 204


# Keycloak starts three times here. START_SECONDS in
# scripts/keycloak-mail-console.py is how long each start may take.
@pytest.mark.timeout(3 * 180)
@docker_required
def test_a_mail_server_with_a_certificate_of_their_own(tmp_path):
    form = "{{(index .IPAM.Config 0).Gateway}}"
    address = _docker("network", "inspect", "bridge", "--format", form)
    trusted = tmp_path / "truststores"
    trusted.mkdir()
    # What the repository has in the folder doesn't disturb it.
    (trusted / ".gitignore").write_bytes((FOLDER / ".gitignore").read_bytes())
    servers = []
    for name in ("theirs", "unknown"):
        (tmp_path / name).mkdir()
        servers.append(MailServer(tmp_path / name, address=address))
    theirs, unknown = servers
    keycloak = Keycloak(trusted)
    try:
        http = keycloak.ready()
        me = http.get("/admin/realms/master/users").json()[0]
        me |= {"email": "admin@example.org"}
        http.put(f"/admin/realms/master/users/{me['id']}", json=me).raise_for_status()
        assert not _takes(http, theirs)
        (trusted / "mail-server.pem").write_text(theirs.ca)
        assert not _takes(http, theirs), "it reads the folder only at its start"
        keycloak.again()
        http = keycloak.ready()
        assert _takes(http, theirs) and not _takes(http, unknown)
        (trusted / "mail-server.pem").unlink()
        keycloak.again()
        assert not _takes(keycloak.ready(), theirs)
    finally:
        _docker("rm", "-f", "-v", keycloak.id)
        for server in servers:
            server.close()
