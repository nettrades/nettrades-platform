"""People at the installed Coordinator: how they sign in and what they send.

The first sign-in uses up the first password. The next one is made from it, so
nothing has to be written down and the tests can run again on the same computer.

LOOK FOR: whose page came back. A sign-in page answers 200 as well.
"""

# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial

from __future__ import annotations

import hashlib
import json
import re
import secrets
from dataclasses import dataclass

from target import ROOT, Browser, Secret, fields

ADMIN = "/admin/api/coordinator"  # what the pages of the administration ask


# -----------------------------------------------------------------------------
# Signing in
# -----------------------------------------------------------------------------
def start(target, browser):
    page = browser.ask("GET", f"https://{target.address}/auth/login?next=/chat")
    assert {"username", "password"} <= fields(page), f"no sign-in form: {page!r}"
    return page


def sign_in(target, email, password, name=("Ada", "Example"), new_password=None):
    """A browser in which this person is signed in. new_password() is asked for
    the next password when the one given was the first."""
    browser = Browser()
    page = start(target, browser)
    page = browser.send_form(page, username=email, password=password)
    if "password-new" in fields(page) and new_password:
        password = new_password()
        page = browser.send_form(
            page, **{"password-new": password, "password-confirm": password}
        )
    if {"firstName", "lastName"} <= fields(page):
        page = browser.send_form(page, firstName=name[0], lastName=name[1])
    assert "You are signed in" in page.text, f"the sign-in ended at {page!r}"
    return browser


def _next(first) -> Secret:
    """The password after the first one, the same each time."""
    made = hashlib.scrypt(first.encode(), salt=b"nettrades", n=2**14, r=8, p=1)
    return Secret("Aa1!" + made.hex()[:32])


def first_administrator(target) -> Browser:
    """Signed in with the address and password that the installer made."""
    said = target.run("bash", ROOT / "scripts" / "nettrades", "first-sign-in").stdout
    email = re.search(r"^E-mail: +(\S+)", said, re.MULTILINE).group(1)
    password = Secret(re.search(r"^Password: +(\S+)", said, re.MULTILINE).group(1))
    browser = Browser()
    page = browser.send_form(start(target, browser), username=email, password=password)
    if "password-new" not in fields(page):  # these tests were here before
        password = _next(password)
    return sign_in(target, email, password, new_password=lambda: _next(password))


@dataclass
class Colleague:
    browser: Browser
    email: str
    principal_id: str


def invite(target, administrator, name) -> Colleague:
    """An administrator invites somebody, who signs in for the first time."""
    email = f"acceptance-{secrets.token_hex(6)}@example.org"
    invitations = f"{ADMIN}/identity/invitations"
    invited = ask(
        target, administrator, "POST", invitations, {"email": email, "role": "member"}
    )
    assert invited.status == 201, invited.status
    browser = sign_in(
        target,
        email,
        Secret(invited.json()["first_password"]),
        name,
        new_password=lambda: Secret("Aa1!" + secrets.token_urlsafe(24)),
    )
    me = ask(target, browser, "GET", "/ui/experts/identity/me").json()
    return Colleague(browser, email, me["principal_id"])


# -----------------------------------------------------------------------------
# What a page of the platform sends
# -----------------------------------------------------------------------------
def ask(target, browser, method, path, body=None, **more):
    return browser.ask(method, f"https://{target.address}{path}", body=body, **more)


def conversation(target, browser, headers=None):
    """A new one, as the page makes it before the first question."""
    path = "/ui/conversations/conversations"
    made = ask(target, browser, "POST", path, {}, headers=headers)
    assert made.status == 201, made.text[:300]
    return made.json()["conversation_id"]


def pieces(answer):
    """The parts of an answer that arrives while it is written."""
    lines = [x[6:] for x in answer.text.splitlines() if x.startswith("data: ")]
    assert lines and lines[-1] == "[DONE]", f"the answer has no end: {answer!r}"
    return [json.loads(x) for x in lines[:-1]]
