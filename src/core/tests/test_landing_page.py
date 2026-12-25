"""The Coordinator's first page is the one that .env chooses.

DEFAULT_LANDING_PAGE is "page" (the page in LANDING_PAGE_DIR), "odoo", or the
https address of another website.
"""

import re
import shlex
import shutil
import subprocess
import time
import urllib.error
import urllib.request

import pytest
import yaml

from conftest import REPO

REDIRECTOR = REPO / "deploy" / "docker" / "redirector"
TEMPLATE = REDIRECTOR / "nginx.conf.template"
SERVICES = yaml.safe_load(
    (REPO / "deploy/docker/docker-compose.yaml").read_text(encoding="utf-8")
)["services"]
COMMAND = SERVICES["redirector"]["command"]


def _config(choice: str) -> str:
    # Compose replaces $NAME in a command itself, before the container starts,
    # and $$NAME by $NAME.
    [names] = re.findall(r"envsubst '([^']*)'", COMMAND)
    assert names == "$$DEFAULT_LANDING_PAGE"
    return subprocess.run(
        ["envsubst", names.replace("$$", "$")],
        input=TEMPLATE.read_text(encoding="utf-8"),
        env={"PATH": "/usr/bin:/bin", "DEFAULT_LANDING_PAGE": choice},
        capture_output=True,
        text=True,
        check=True,
    ).stdout


@pytest.mark.skipif(not shutil.which("envsubst"), reason="needs envsubst")
@pytest.mark.parametrize("choice", ["page", "odoo", "https://example.org/start"])
def test_the_setting_reaches_the_web_server(choice):
    config = _config(choice)
    assert f'set $landing_page "{choice}";' in config
    # Its own variables stay.
    assert "try_files $uri $uri/ /index.html;" in config


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None


def _get(url: str):
    try:
        r = urllib.request.build_opener(_Stay).open(url, timeout=5)
    except urllib.error.HTTPError as e:
        r = e
    return r.status, r.headers.get("Location"), r.read().decode()


def _docker(*args) -> str:
    return subprocess.run(
        ["docker", *args], capture_output=True, text=True, check=True, timeout=120
    ).stdout.strip()


def _docker_runs() -> bool:
    return (
        bool(shutil.which("docker"))
        and not subprocess.run(["docker", "info"], capture_output=True).returncode
    )


@pytest.mark.skipif(not _docker_runs(), reason="needs Docker")
@pytest.mark.parametrize(
    "choice, status, location",
    [
        ("page", 200, None),
        ("custom", 200, None),  # its name in an older .env
        ("odoo", 302, "/odoo"),
        ("https://example.org/start?a=b", 302, "https://example.org/start?a=b"),
        ("http://example.org", 200, None),  # not encrypted: not followed
        ("https://example.org\\r\\nX: y", 200, None),
    ],
)
def test_what_people_see(choice, status, location):
    """In the container of docker-compose.yaml, with its own command."""
    command = shlex.split(COMMAND.replace("$$", "$"))
    name = _docker(
        *("run", "--rm", "-d", "-p", "127.0.0.1::80"),
        *("-v", f"{TEMPLATE}:/etc/nginx/nginx.conf.template:ro"),
        *("-v", f"{REDIRECTOR / 'landing-page'}:/usr/share/nginx/html:ro"),
        *("-e", f"DEFAULT_LANDING_PAGE={choice}"),
        SERVICES["redirector"]["image"],
        *command,
    )
    try:
        address = _docker("port", name, "80").splitlines()[0]
        for _ in range(200):
            try:
                got = _get(f"http://{address}/")
                break
            except (urllib.error.URLError, ConnectionError):
                time.sleep(0.05)
        assert got[:2] == (status, location)
        if status == 200:
            assert "NETTRADES" in got[2]
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)


def test_the_first_page_does_not_wait_for_odoo():
    assert "odoo" not in SERVICES["redirector"]["depends_on"]


def test_the_folder_can_be_the_customers_own():
    assert any(
        v.startswith("${LANDING_PAGE_DIR:-./redirector/landing-page}:")
        for v in SERVICES["redirector"]["volumes"]
    )


def test_the_pages_links_lead_somewhere():
    page = (REDIRECTOR / "landing-page" / "index.html").read_text(encoding="utf-8")
    links = re.findall(r'href="([^"]*)"', page)
    # Nothing replaces placeholders in this file.
    assert links and not [link for link in links if "$" in link or link == "#"]
    published = {
        str(port).split(":")[1]
        for service in SERVICES.values()
        for port in service.get("ports") or []
        if str(port).startswith("127.0.0.1:")
    }
    for port in re.findall(r"http://localhost:(\d+)", " ".join(links)):
        assert port in published
