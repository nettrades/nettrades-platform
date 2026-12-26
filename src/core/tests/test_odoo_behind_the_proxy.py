"""Odoo's pages work through Traefik.

Traefik is on the "web" network only, so it has to be told to use that
network for services that are on "internal" too. And Odoo writes its links
without a prefix (/web/login, /web/assets, /websocket), so those paths must
reach Odoo unchanged, while the database manager and the remote-procedure
interfaces stay off the network.
"""

import re

import pytest
import yaml

from conftest import REPO

SERVICES = yaml.safe_load((REPO / "deploy/docker/docker-compose.yaml").read_text())[
    "services"
]


def _labels(service):
    return dict(label.split("=", 1) for label in SERVICES[service]["labels"])


def _routed_to_odoo(path):
    rule = _labels("odoo")["traefik.http.routers.odoo.rule"].replace("$$", "$")
    refused = re.findall(r"!PathPrefix\(`([^`]+)`\)", rule)
    pattern = re.search(r"PathRegexp\(`([^`]+)`\)", rule).group(1)
    return not any(path.startswith(p) for p in refused) and bool(
        re.search(pattern, path)
    )


def test_traefik_uses_the_network_it_is_on():
    traefik = SERVICES["traefik"]
    assert traefik["networks"] == ["web"]
    assert "--providers.docker.network=web" in traefik["command"]


@pytest.mark.parametrize(
    "path",
    [
        "/odoo",
        "/odoo/discuss",
        "/web/login",
        "/web/assets/1/d697fe9/web.assets_frontend.min.css",
        "/web/dataset/call_kw/res.users/read",
        "/websocket",
        "/bus/websocket_worker_bundle",
        "/mail/data",
        "/nettrades_gpu_admin/static/description/icon.png",
        "/logo.png",
    ],
)
def test_the_paths_odoo_uses_reach_odoo(path):
    assert _routed_to_odoo(path)


@pytest.mark.parametrize(
    "path",
    [
        "/",
        "/index.html",
        "/api/health",
        "/web/database/manager",
        "/web/database/create",
        "/jsonrpc",
        "/xmlrpc/2/common",
        "/json/2/res.users/read",
        "/mcp",
        "/webhook",
        "/odoo-other",
    ],
)
def test_other_paths_do_not(path):
    assert not _routed_to_odoo(path)


def test_the_path_is_not_changed_on_the_way():
    labels = _labels("odoo")
    assert not [name for name in labels if "stripprefix" in name]
    assert "--proxy-mode" in SERVICES["odoo"]["command"]


def test_the_api_goes_first_and_the_first_page_last():
    def priority(service, router):
        return int(_labels(service)[f"traefik.http.routers.{router}.priority"])

    assert (
        priority("langgraph-server", "langgraph-api")
        > priority("odoo", "odoo")
        > priority("nettrades-ui", "nettrades-first")
    )
