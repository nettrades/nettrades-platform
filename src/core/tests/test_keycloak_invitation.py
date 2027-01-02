"""#624: an invitation by e-mail, against a real Keycloak.

The Coordinator asks as its client nettrades-people, a small mail server takes
the mail, and a browser without a screen follows the link. Tested here: what the
mail says; that the person chooses a password and can sign in with it; that the
link works once and ends; and what happens without a mail server.
"""

from __future__ import annotations

import datetime as dt
import email
import html
import re
import secrets
import time
from email.policy import default

from identity import accounts
from test_keycloak_forgot_password import (
    FORM,
    NEW,
    _enters,
    _has,
    _person,
    mails,
    realm,
)
from test_keycloak_integration import (
    _Browser,
    _code,
    configured,
    docker_required,
    keycloak,
    people_client,
)

__all__ = ["configured", "keycloak", "mails", "people_client", "realm"]  # fixtures


NAME = {"firstName": "Mia", "lastName": "Adams"}  # asked for once, with the address
CHAT = "http://127.0.0.1/chat"  # from WEB_REDIRECT, which the realm is set up with


def _invite(people_client, who, hours=24):
    """As the Coordinator does, with its own client."""
    import asyncio

    until = dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=hours)
    return asyncio.run(accounts.mail_invitation(who, until))


def _mail(mails, who):
    to, text = mails.mails[-1]
    assert to == who
    message = email.message_from_string(text, policy=default)
    plain = message.get_body(("plain",)).get_content()
    web = html.unescape(message.get_body(("html",)).get_content())
    return message["subject"], plain, web, re.search(r"https?://\S+", plain)[0]


def _follow(link, answers):
    """Opens the link and presses what the first page shows, as a person does.
    The page before means that a program which opens every link of a mail uses
    nothing up. Returns the browser, the last page and the forms it filled in."""
    browser = _Browser()
    page, seen = browser.go(link, answers)
    assert not seen
    on = re.search(r'href="([^"]*action-token[^"]*)"', page)
    if on:
        page, seen = browser.go(html.unescape(on[1]), answers)
    return browser, page, seen


def _new(realm):
    """An account as an invitation makes it."""
    who = f"i{secrets.token_hex(4)}@example.org"
    assert realm.ensure_person(who, first := accounts.new_password())
    return who, first


@docker_required
def test_an_invited_person_chooses_a_password(configured, realm, mails, people_client):
    who, first = _new(realm)
    assert _invite(people_client, who) is True
    subject, plain, web, link = _mail(mails, who)
    assert subject == "You are invited to NETTRADES"
    assert "within 23 hours" in plain and "didn't expect" in plain
    assert "{" not in plain + web and "didn't expect" in web
    assert first not in plain + web

    # Opened by a program that looks at links: nothing is used up.
    _Browser().go(link, [])
    name = NAME | {"email": who}
    _, page, seen = _follow(link, [FORM, name])
    assert seen == [sorted(FORM), sorted(name)], page
    # From the last page it goes on to NETTRADES.
    assert f'href="{CHAT}"' in page, page
    assert _enters(configured, who, NEW) and not _enters(configured, who, first)
    # Nothing is left to do at the sign-in.
    assert realm.person_by_email(who)["requiredActions"] == []
    # The link works once.
    *_, seen = _follow(link, [FORM | {"password-new": "x" * 20}])
    assert not seen and _enters(configured, who, NEW)


@docker_required
def test_the_link_ends(configured, realm, mails, people_client):
    who, first = _new(realm)
    assert _invite(people_client, who, hours=2 / 3600) is True
    *_, link = _mail(mails, who)
    time.sleep(3)
    *_, seen = _follow(link, [FORM])
    assert not seen and not _enters(configured, who, NEW)
    # The invitation is over: nothing is sent.
    before = len(mails.mails)
    assert _invite(people_client, who, hours=-1) is False
    assert len(mails.mails) == before


@docker_required
def test_a_link_that_was_left_over_opens_no_account_with_a_second_factor(
    configured, realm, mails, people_client
):
    secret = secrets.token_hex(10)
    who = _person(realm, secret=secret)
    assert _invite(people_client, who) is True
    *_, link = _mail(mails, who)
    _, page, seen = _follow(link, [FORM])
    assert seen == [sorted(FORM)], page
    # It gives a new password, as a mail for a forgotten one does. Without the
    # code nobody gets in with it, and the link itself opens no session.
    assert not _enters(configured, who, NEW)
    assert _has(realm, who) == ["otp", "password"]
    id_ = realm.person_by_email(who)["id"]
    assert realm._call("GET", f"/realms/nettrades/users/{id_}/sessions").json() == []
    assert _enters(configured, who, NEW, otp=_code(secret))


@docker_required
def test_without_a_mail_server_it_says_so(configured, realm, mails, people_client):
    who, _ = _new(realm)
    realm.set_mail({})
    before = len(mails.mails)
    assert _invite(people_client, who) is False
    assert len(mails.mails) == before
