"""#624: "Forgot password?" on the sign-in page, against a real Keycloak.

A small mail server takes what Keycloak sends, and a browser without a screen
follows the link. Tested here: who gets a new password and who doesn't; that
nothing is sent without encryption when it is asked for; and that a second run
of the set-up changes nothing and keeps the password of the mail server.

Keycloak sends the same person another mail only after a pause, so each case
has a person of its own.
"""

from __future__ import annotations

import base64
import email
import html
import json
import re
import secrets
import socketserver
import subprocess
import threading
import time
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from test_keycloak_integration import (
    ANSWER_SECONDS,
    REDIRECT,
    _admin,
    _Browser,
    _code,
    _pkce,
    configured,
    docker_required,
    keycloak,
    people_client,
)

__all__ = ["configured", "keycloak", "people_client"]  # the fixtures

OLD, NEW = "Old-password-1234567", "New-password-7654321"
FORM = {"password-new": NEW, "password-confirm": NEW}
MAIL_USER, MAIL_PASSWORD = "nettrades", "the-password-of-the-mail-server"
REALM = "/realms/nettrades"


class _Mails(socketserver.ThreadingTCPServer):
    """A mail server that offers no encryption."""

    daemon_threads = True

    def __init__(self, address):
        self.mails, self.signed_in, self.visits = [], [], 0
        super().__init__((address, 0), _Talk)
        threading.Thread(target=self.serve_forever, daemon=True).start()


class _Talk(socketserver.StreamRequestHandler):
    def _say(self, text):
        self.wfile.write(text.encode() + b"\r\n")

    def handle(self):
        self.server.visits += 1
        self._say("220 mail.example.org")
        to, body = "", None
        for raw in self.rfile:
            line = raw.decode().rstrip("\r\n")
            verb = line.split(" ")[0].upper()
            if body is not None:
                if line == ".":
                    self.server.mails.append((to, "\n".join(body)))
                    body = None
                    self._say("250 taken")
                else:
                    body.append(line)
            elif verb == "EHLO":
                self._say("250-mail.example.org")
                self._say("250 AUTH PLAIN")
            elif verb == "AUTH":
                given = base64.b64decode(line.split(" ")[2]).decode()
                self.server.signed_in.append(tuple(given.split("\0")[1:]))
                self._say("235 welcome")
            elif verb == "RCPT":
                to = line.split("<")[1].split(">")[0]
                self._say("250 ok")
            elif verb == "DATA":
                body = []
                self._say("354 go on")
            elif verb == "QUIT":
                self._say("221 bye")
                return
            else:
                self._say("250 ok")


@pytest.fixture(scope="module")
def mails():
    """Where a container reaches this computer, and nobody else does."""
    form = "{{(index .IPAM.Config 0).Gateway}}"
    gateway = subprocess.run(
        ["docker", "network", "inspect", "bridge", "--format", form],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    server = _Mails(gateway)
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture
def realm(configured, mails):
    """The administrator of Keycloak, and mails on. set_mail() always asks for
    encryption; this server has none, so it is entered past set_mail()."""
    a = _admin(configured, *configured["glass"])
    host, port = mails.server_address
    a.mail_server = {
        "host": host,
        "port": str(port),
        "from": "nettrades@example.org",
        "auth": "true",
        "user": MAIL_USER,
        "password": MAIL_PASSWORD,
    }
    a._set_realm(resetPasswordAllowed=True, smtpServer=a.mail_server)
    yield a
    a.set_mail({})
    a.close()


def _spec(**change):
    return {
        "host": "mail.example.org",
        "port": 587,
        "security": "starttls",
        "username": MAIL_USER,
        "password": MAIL_PASSWORD,
        "sender": "nettrades@example.org",
        "sender_name": "NETTRADES",
    } | change


def _person(a, *, marked=True, password=True, secret=None, enabled=True):
    address = f"p{secrets.token_hex(4)}@example.org"
    credentials = []
    if password:
        credentials.append({"type": "password", "value": OLD, "temporary": False})
    if secret:
        how = {"subType": "totp", "period": 30, "digits": 6, "algorithm": "HmacSHA1"}
        credentials.append(
            {
                "type": "otp",
                "secretData": json.dumps({"value": secret}),
                "credentialData": json.dumps(how),
            }
        )
    a._call(
        "POST",
        f"{REALM}/users",
        json={
            "username": address,
            "email": address,
            "emailVerified": True,
            "enabled": enabled,
            "firstName": "A",
            "lastName": "B",
            "credentials": credentials,
            "attributes": {"nettrades_password": ["yes"]} if marked else {},
        },
    )
    return address


def _has(a, address):
    user = a.person_by_email(address)["id"]
    kinds = [
        c["type"] for c in a._call("GET", f"{REALM}/users/{user}/credentials").json()
    ]
    return sorted(k for k in kinds if k != "password-history")


def _sign_in_page(configured):
    browser, (verifier, challenge) = _Browser(), _pkce()
    page = browser.http.get(
        f"{configured['base']}{REALM}/protocol/openid-connect/auth",
        params={
            "client_id": "nettrades-ui",
            "response_type": "code",
            "scope": "openid",
            "redirect_uri": REDIRECT,
            "state": "s",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        },
    )
    assert page.status_code == 200
    return browser, page


def _action(page):
    form = re.search(r'<form[^>]*action="([^"]+)"', page.text)
    return str(page.url.join(html.unescape(form[1])))


def _enters(configured, address, password, **more):
    """Whether this password opens the account."""
    browser, page = _sign_in_page(configured)
    form = {"username": address, "password": password}
    r = browser.http.post(_action(page), data=form, headers=browser._cookies())
    if r.status_code == 200 and more and 'name="otp"' in r.text:
        r = browser.http.post(_action(r), data=more, headers=browser._cookies())
    return r.status_code == 302 and r.headers["location"].startswith(REDIRECT)


@docker_required
def test_a_code_that_has_just_changed_is_still_taken(configured, realm):
    """Who reads the code when it is about to change types it a moment too late.
    The one before counts too, and no older one."""
    late, old = (secrets.token_hex(10) for _ in range(2))
    a, b = _person(realm, secret=late), _person(realm, secret=old)
    # Not across a change of the code, which would make it one older.
    if time.time() % 30 > 15:
        time.sleep(30 - time.time() % 30)
    assert _enters(configured, a, OLD, otp=_code(late, ago=30))
    assert not _enters(configured, b, OLD, otp=_code(old, ago=90))
    assert _enters(configured, a, OLD, otp=_code(late))


def _launcher(configured, address, password):
    """Signs in as a Launcher does, and returns its refresh token."""
    browser, (verifier, challenge) = _Browser(), _pkce()
    base = f"{configured['base']}{REALM}/protocol/openid-connect"
    back = "http://127.0.0.1:50000/callback"
    wants = {
        "client_id": "nettrades-launcher",
        "response_type": "code",
        "scope": "openid offline_access",
        "redirect_uri": back,
        "state": "s",
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    to, _ = browser.go(
        str(httpx.URL(f"{base}/auth", params=wants)),
        [{"username": address, "password": password}],
    )
    form = {
        "grant_type": "authorization_code",
        "code": parse_qs(urlparse(to).query)["code"][0],
        "redirect_uri": back,
        "code_verifier": verifier,
    }
    return _token(base, form)


def _renewed(configured, refresh):
    """The next refresh token, or None when the session is over."""
    base = f"{configured['base']}{REALM}/protocol/openid-connect"
    return _token(base, {"grant_type": "refresh_token", "refresh_token": refresh})


def _token(base, form):
    form["client_id"] = "nettrades-launcher"
    r = httpx.post(f"{base}/token", data=form, timeout=ANSWER_SECONDS)
    assert r.status_code in (200, 400), r.text
    return r.json().get("refresh_token")


def _ask(configured, mails, address, seconds=10.0):
    """Presses "Forgot password?". Returns the browser, what the page says and
    the link in the mail, or None when none came."""
    browser, page = _sign_in_page(configured)
    link = re.search(r'href="([^"]*reset-credentials[^"]*)"', page.text)
    page = browser.http.get(
        str(page.url.join(html.unescape(link[1]))), headers=browser._cookies()
    )
    before = len(mails.mails)
    r = browser.http.post(
        _action(page), data={"username": address}, headers=browser._cookies()
    )
    while r.status_code in (302, 303):
        r = browser.http.get(r.headers["location"], headers=browser._cookies())
    end = time.monotonic() + seconds
    while len(mails.mails) == before and time.monotonic() < end:
        time.sleep(0.1)
    if len(mails.mails) == before:
        return browser, r.text, None
    to, text = mails.mails[-1]
    assert to == address
    parts = email.message_from_string(text).walk()
    plain = next(p for p in parts if p.get_content_type() == "text/plain")
    body = plain.get_payload(decode=True).decode()
    return browser, r.text, re.search(r"https?://\S+", body)[0]


def _said(text):
    """What a page of Keycloak tells the person, without what belongs to them."""
    return re.findall(r'<span class="[^"]*alert[^"]*title[^"]*">(.*?)</span>', text)


@docker_required
def test_the_sign_in_page_says_where_help_is(configured, realm):
    """#905: with a mail server the link, and without one what to do instead."""
    _, page = _sign_in_page(configured)
    assert "reset-credentials" in page.text and "new-password" not in page.text
    realm.set_mail({})
    browser, page = _sign_in_page(configured)
    assert "reset-credentials" not in page.text
    assert "Ask an administrator for a new one" in page.text
    assert "./scripts/nettrades new-password" in page.text
    # On the page that asks for the password, and not on those after it.
    who = _person(realm)
    user = realm.person_by_email(who)["id"]
    wants = {"requiredActions": ["UPDATE_PASSWORD"]}
    realm._call("PUT", f"{REALM}/users/{user}", json=wants)
    form = {"username": who, "password": OLD}
    r = browser.http.post(_action(page), data=form, headers=browser._cookies())
    while r.status_code in (302, 303):
        r = browser.http.get(r.headers["location"], headers=browser._cookies())
    assert "password-new" in r.text and "./scripts/nettrades" not in r.text


# -----------------------------------------------------------------------------
# Who gets a new password
# -----------------------------------------------------------------------------
@docker_required
def test_a_new_password_by_mail(configured, realm, mails):
    who = _person(realm)
    assert _enters(configured, who, OLD)
    sessions = f"{REALM}/users/{realm.person_by_email(who)['id']}/sessions"
    (earlier,) = realm._call("GET", sessions).json()
    # A Launcher stays signed in for weeks, with a session of another kind.
    launcher = _launcher(configured, who, OLD)
    assert (launcher := _renewed(configured, launcher)) is not None
    browser, _, link = _ask(configured, mails, who)
    assert mails.signed_in[-1] == (MAIL_USER, MAIL_PASSWORD)
    to, seen = browser.go(link, [FORM])
    assert to.startswith(REDIRECT) and seen == [sorted(FORM)]
    assert earlier["id"] not in [s["id"] for s in realm._call("GET", sessions).json()]
    assert _renewed(configured, launcher) is None
    assert _enters(configured, who, NEW) and not _enters(configured, who, OLD)
    # The link works once.
    again, seen = _Browser().go(link, [FORM])
    assert not again.startswith(REDIRECT) and not seen


@docker_required
def test_the_second_factor_is_asked_for(configured, realm, mails):
    secret = secrets.token_hex(10)
    who = _person(realm, secret=secret)
    browser, _, link = _ask(configured, mails, who)
    to, seen = browser.go(link, [FORM, {"otp": "000000"}])
    assert not to.startswith(REDIRECT) and seen == [["otp"]]
    assert _has(realm, who) == ["otp", "password"]

    who = _person(realm, secret=secret)
    browser, _, link = _ask(configured, mails, who)
    to, seen = browser.go(link, [FORM, {"otp": lambda: _code(secret)}])
    assert to.startswith(REDIRECT) and seen == [["otp"], sorted(FORM)]
    assert _has(realm, who) == ["otp", "password"]


@docker_required
def test_without_a_password_here_there_is_none_afterwards(configured, realm, mails):
    """Somebody who comes with the account of their organisation."""
    who = _person(realm, marked=False, password=False)
    browser, _, link = _ask(configured, mails, who)
    page, seen = browser.go(link, [FORM])
    assert "no password of its own here" in page and not seen
    assert _has(realm, who) == []


@docker_required
def test_closed_and_unknown_get_no_mail_and_the_page_says_the_same(
    configured, realm, mails
):
    _, page, link = _ask(configured, mails, _person(realm))
    assert link and _said(page)
    for who in (_person(realm, enabled=False), "nobody@example.org"):
        _, other, link = _ask(configured, mails, who, seconds=2)
        assert link is None and _said(other) == _said(page)


@docker_required
def test_without_encryption_there_is_no_mail(configured, realm, mails):
    """What set_mail() asks for, at a server that doesn't offer it."""
    from identity.keycloak_admin import _MAIL_SECURITY

    for how in _MAIL_SECURITY.values():
        realm._set_realm(smtpServer={**realm.mail_server, **how})
        before, signed_in = mails.visits, len(mails.signed_in)
        _, _, link = _ask(configured, mails, _person(realm), seconds=3)
        assert link is None
        # It was there, and told the server neither the password nor the mail.
        assert mails.visits > before and len(mails.signed_in) == signed_in


# -----------------------------------------------------------------------------
# Setting it up
# -----------------------------------------------------------------------------
@docker_required
def test_on_and_off(configured, realm):
    def now():
        return realm._call("GET", REALM).json()

    realm.set_mail(_spec())
    has = now()["smtpServer"]
    assert (has["host"], has["port"]) == ("mail.example.org", "587")
    assert (has["starttls"], has["auth"]) == ("true", "true")
    assert MAIL_PASSWORD not in json.dumps(now())
    assert "reset-credentials" in _sign_in_page(configured)[1].text

    realm.set_mail(_spec(security="tls", port=465, username="", password=""))
    has = now()["smtpServer"]
    assert (has["ssl"], has["starttls"], has["auth"]) == ("true", "false", "false")
    assert "user" not in has and "password" not in has

    realm.set_mail({})
    assert not now()["smtpServer"] and now()["resetPasswordAllowed"] is False
    assert "reset-credentials" not in _sign_in_page(configured)[1].text


@docker_required
def test_the_next_set_up_keeps_it_and_repairs_it(configured, realm, mails):
    def set_up():
        a = _admin(configured, *configured["glass"])
        changes = a.configure([REDIRECT], ["http://127.0.0.1"])
        a.close()
        return changes

    set_up()  # the addresses of this test
    assert set_up() == []
    flow = "/realms/nettrades/authentication/flows/nettrades%20reset%20password"
    steps = realm._call("GET", f"{flow}/executions").json()
    code = next(s for s in steps if s.get("providerId") == "auth-otp-form")
    code["requirement"] = "DISABLED"
    realm._call("PUT", f"{flow}/executions", json=code, ok=(200, 202, 204))
    assert set_up() == ['"Forgot password?": set up']
    assert set_up() == []
    # And it still works, with the same mail server and its password.
    who, before = _person(realm), len(mails.signed_in)
    browser, _, link = _ask(configured, mails, who)
    assert browser.go(link, [FORM])[0].startswith(REDIRECT)
    assert mails.signed_in[before:] == [(MAIL_USER, MAIL_PASSWORD)]


@docker_required
def test_whoever_gets_a_password_gets_the_mark(configured, realm, people_client):
    """With the client that the Coordinator uses for people."""

    def mark(address):
        user = realm.person_by_email(address)
        return (user.get("attributes") or {}).get("nettrades_password")

    people = people_client._keycloak()
    who = f"new{secrets.token_hex(4)}@example.org"
    assert people.ensure_person(who, OLD) and mark(who) == ["yes"]
    # Closing and opening an account keeps it, and what else is known of them.
    user = people.person_by_email(who)["id"]
    people.set_enabled(user, False)
    people.set_enabled(user, True)
    assert mark(who) == ["yes"]

    # Accounts from before: the next password, or the next look, adds it.
    old = _person(realm, marked=False)
    assert not people.ensure_person(old, NEW) and mark(old) == ["yes"]
    assert _enters(configured, old, OLD)
    bare = _person(realm, marked=False, password=False)
    assert not people.ensure_person(bare, NEW) and mark(bare) is None
    people.set_first_password(people.person_by_email(bare)["id"], NEW)
    assert mark(bare) == ["yes"]
    user = realm.person_by_email(bare)
    assert (user["firstName"], user["lastName"]) == ("A", "B")
    people.close()


@docker_required
def test_an_installation_from_before_takes_the_last_code_too(configured, realm):
    realm._set_realm(otpPolicyLookAheadWindow=0)
    assert realm._realm_now()["otpPolicyLookAheadWindow"] == 0
    realm.ensure_realm()
    assert realm._realm_now()["otpPolicyLookAheadWindow"] == 1


@docker_required
def test_an_installation_from_before_gets_the_mark_too(configured, realm):
    """Once, for whoever has a password."""
    old = _person(realm, marked=False)
    bare = _person(realm, marked=False, password=False)
    path = f"{REALM}/users/profile"
    profile = realm._call("GET", path).json()
    profile["attributes"] = [
        a for a in profile["attributes"] if a["name"] != "nettrades_password"
    ]
    realm._call("PUT", path, json=profile)
    realm.ensure_password_mark()
    marks = [realm.person_by_email(who).get("attributes") for who in (old, bare)]
    assert marks == [{"nettrades_password": ["yes"]}, None]
    assert _enters(configured, old, OLD)
