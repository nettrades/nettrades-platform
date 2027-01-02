"""What another computer sees at the Coordinator's address.

LOOK FOR: an answer is not enough. Each test checks who answered, because a
proxy that sends a path to the wrong service still says 200.
"""

# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial

from __future__ import annotations

import ipaddress
import re
import ssl

import pytest
from target import LOOPBACK, connect


@pytest.mark.scenario("front-door.https")
def test_plain_http_goes_to_https(target):
    answer = target.http("GET", "/")
    assert answer.status in (301, 308)
    assert answer.headers["location"].startswith("https://")


@pytest.mark.scenario("front-door.https")
def test_old_tls_versions_are_refused(target):
    context = ssl._create_unverified_context()
    context.minimum_version = ssl.TLSVersion.TLSv1
    context.maximum_version = ssl.TLSVersion.TLSv1_1
    context.set_ciphers("ALL:@SECLEVEL=0")
    with (
        connect((target.address, 443), timeout=10) as raw,
        pytest.raises((ssl.SSLError, ConnectionError)),
    ):
        context.wrap_socket(raw, server_hostname=target.address)


@pytest.mark.scenario("front-door.certificate")
def test_a_public_name_has_a_valid_certificate(target):
    try:
        ipaddress.ip_address(target.address)
        private = True
    except ValueError:
        private = "." not in target.address or target.address.endswith(".local")
    if private:
        pytest.skip("the address isn't a public name")
    context = ssl.create_default_context()
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    with connect((target.address, 443), timeout=10) as raw:
        context.wrap_socket(raw, server_hostname=target.address).close()


@pytest.mark.scenario("front-door.first-page")
def test_the_address_opens_the_first_page(target):
    page = target.https("GET", "/")
    assert page.status == 200
    assert "NETTRADES" in page.text
    # A page without its styles and pictures looks broken: each file is there
    files = re.findall(r'(?:src|href)="(/(?:static|ui)/[^"]+)"', page.text)
    assert files
    for path in files:
        file = target.https("GET", path)
        assert file.status == 200, path
        kind = file.headers["content-type"]
        assert "text/html" not in kind, f"a page came instead of {path}"


@pytest.mark.scenario("front-door.pages-need-sign-in")
@pytest.mark.parametrize("path", ["/admin", "/keys", "/documents", "/workspaces"])
def test_a_page_asks_to_sign_in(target, path):
    # A browser says that it wants a page; a program gets a plain 401
    assert target.https("GET", path).status == 401
    answer = target.https("GET", path, headers={"Accept": "text/html"})
    assert answer.status == 303
    assert answer.headers["location"].startswith("/auth/login?")


@pytest.mark.scenario("front-door.api-needs-a-key")
@pytest.mark.parametrize("path", ["/nodes", "/usage", "/v1/models", "/settings"])
def test_the_api_needs_a_key(target, path):
    assert target.https("GET", "/api" + path).status == 401


@pytest.mark.scenario("front-door.closed-paths")
@pytest.mark.parametrize("path", ["/api/metrics", "/metrics", "/admin/master/console/"])
def test_what_only_administrators_need_is_not_reachable(target, path):
    answer = target.https("GET", path)
    assert "# HELP" not in answer.text
    assert "keycloak" not in answer.text.lower()


@pytest.mark.scenario("front-door.ports")
@pytest.mark.on_host
def test_only_the_intended_ports_are_open(target):
    if target.address in LOOPBACK:
        pytest.skip("needs the address that other computers use, not localhost")
    listing = target.run("docker", "ps", "--format", "{{.Ports}}").stdout
    ports = {int(p) for p in re.findall(r":(\d+)->", listing)}
    assert {80, 443} <= ports
    allowed = {80, 443}
    if target.published not in LOOPBACK:
        allowed |= {8000, 8443}  # HUB_BIND_IP: the NODEs use them
    assert {p for p in ports if target.accepts(p)} <= allowed
