"""The installed Coordinator that the acceptance tests talk to.

Only the standard library is used, so the tests run on any computer that has
Python 3.10 and pytest. Nothing here prints a secret: the values of .env are
Secret strings, and a failed assertion shows those as <hidden>.
"""

# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial

from __future__ import annotations

import http.client
import http.cookiejar
import json
import os
import socket
import ssl
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(os.environ.get("NETTRADES_ROOT") or Path(__file__).resolve().parents[2])
DEPLOY = ROOT / "deploy" / "docker"
LOOPBACK = {"", "localhost", "127.0.0.1", "::1", "0.0.0.0"}


class Secret(str):
    def __repr__(self) -> str:
        return "<hidden>"


@dataclass
class Answer:
    status: int
    headers: dict
    body: bytes
    url: str = ""

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", errors="replace")

    def json(self):
        return json.loads(self.body)

    def __repr__(self) -> str:
        # An answer can hold a new key, so a failed assertion doesn't show it.
        return f"<{self.status} from {self.url.partition('?')[0]}>"


def settings() -> dict:
    """deploy/docker/.env, or {} when this isn't the Coordinator's computer."""
    found = {}
    try:
        lines = (DEPLOY / ".env").read_text(encoding="utf-8").splitlines()
    except OSError:
        return {}
    for line in lines:
        name, sep, value = line.partition("=")
        if sep and name.strip() and not name.lstrip().startswith("#"):
            found[name.strip()] = Secret(value.strip().strip("'\""))
    return found


def connect(address, *args, **more) -> socket.socket:
    """socket.create_connection, but to where this Coordinator listens. With
    WEB_BIND_IP its web address is served on that one address of the computer,
    and the network brings requests for its name there: a tunnel, for example."""
    host, port = address
    env = settings()
    name, bind = env.get("DOMAIN"), str(env.get("WEB_BIND_IP", ""))
    if name and (host == name or host.endswith("." + name)):
        host = host if bind in ("", "0.0.0.0", "::") else bind
    return socket.create_connection((host, port), *args, **more)


class _Http(http.client.HTTPConnection):
    def __init__(self, *args, **more):
        super().__init__(*args, **more)
        self._create_connection = connect


class _Https(http.client.HTTPSConnection):
    def __init__(self, *args, **more):
        super().__init__(*args, **more)
        self._create_connection = connect


class _Handler(urllib.request.HTTPSHandler, urllib.request.HTTPHandler):
    def __init__(self):
        super().__init__()
        # The certificate is the proxy's own on a private address, so it isn't
        # checked here. test_front_door.py checks it for a public name.
        self.unchecked = ssl._create_unverified_context()

    def http_open(self, request):
        return self.do_open(_Http, request)

    def https_open(self, request):
        return self.do_open(_Https, request, context=self.unchecked)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None


class Browser:
    """Keeps cookies and follows links, as a person's browser does."""

    def __init__(self, follow=True):
        handlers = [
            _Handler(),
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
            urllib.request.ProxyHandler({}),
        ]
        if not follow:
            handlers.append(_NoRedirect())
        self._opener = urllib.request.build_opener(*handlers)
        if follow:  # what a person's browser says
            self._opener.addheaders = [("Accept", "text/html,*/*")]

    def ask(self, method, url, *, body=None, headers=None, timeout=60) -> Answer:
        headers = dict(headers or {})
        if isinstance(body, (dict, list)):
            body = json.dumps(body)
            headers.setdefault("Content-Type", "application/json")
        if isinstance(body, str):
            body = body.encode()
        request = urllib.request.Request(url, body, headers, method=method)
        try:
            response = self._opener.open(request, timeout=timeout)
        except urllib.error.HTTPError as e:  # an answer too: 401, 404 or 303
            response = e
        with response:
            return Answer(
                response.status,
                {k.lower(): v for k, v in response.headers.items()},
                response.read(),
                response.url,
            )

    def send_form(self, page: Answer, **values) -> Answer:
        """Fills in the form of a page and sends it."""
        form = _Form(page.text)
        assert form.action is not None, f"no form on {page!r}"
        return self.ask(
            "POST",
            urllib.parse.urljoin(page.url, form.action),
            body=urllib.parse.urlencode({**form.filled, **values}),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )


class _Form(HTMLParser):
    """The address and the fields of the first form of a page, as they are."""

    def __init__(self, page: str):
        super().__init__()
        self.action, self.filled, self.names = None, {}, set()
        self.feed(page)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form" and self.action is None:
            self.action = a.get("action") or ""
        elif tag == "input" and a.get("name"):
            self.names.add(a["name"])
            if a.get("value") and a.get("type") not in ("submit", "checkbox"):
                self.filled[a["name"]] = a["value"]


def fields(page: Answer) -> set:
    return _Form(page.text).names


class Target:
    def __init__(self):
        self.settings = settings()
        self.address = str(
            os.environ.get("NETTRADES_TARGET") or self.settings.get("DOMAIN") or ""
        )
        self.is_here = bool(self.settings)
        bind = str(self.settings.get("HUB_BIND_IP", ""))
        # Where Docker publishes 8000 and 8443 (scripts/lib/published-host.sh)
        self.published = "127.0.0.1" if bind in LOOPBACK else bind

    # -- over the network, as another computer does it
    def https(self, method, path, **more) -> Answer:
        """One request without cookies; a redirect is an answer."""
        browser = Browser(follow=False)
        return browser.ask(method, f"https://{self.address}{path}", **more)

    def http(self, method, path, **more) -> Answer:
        browser = Browser(follow=False)
        return browser.ask(method, f"http://{self.address}{path}", **more)

    def api(self, key, method, path, body=None, headers=None, **more) -> Answer:
        """The public API with an application key."""
        headers = {"Authorization": f"Bearer {key}", **(headers or {})}
        return self.https(method, "/api" + path, headers=headers, body=body, **more)

    def accepts(self, port) -> bool:
        try:
            with socket.create_connection((self.address, port), timeout=3):
                return True
        except OSError:
            return False

    # -- on the Coordinator's computer
    def run(self, *command, timeout=600, check=True, **more):
        result = subprocess.run(
            [str(c) for c in command],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            **more,
        )
        if check and result.returncode:
            raise AssertionError(
                f"{Path(str(command[0])).name} exited {result.returncode}: "
                + (result.stderr or result.stdout)[-600:]
            )
        return result

    def service_api(self, method, path, body=None) -> Answer:
        """The Coordinator's API with the service key."""
        return Browser(follow=False).ask(
            method,
            f"http://{self.published}:8000{path}",
            headers={"X-API-Key": self.settings["LANGGRAPH_API_KEY"]},
            body=body,
        )
