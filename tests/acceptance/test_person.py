"""A person signs in, asks a question and finds the answer again.

The first sign-in uses up the first password, so on a new installation the test
chooses the next one and keeps it in a file that only its owner can read
(NETTRADES_ACCEPTANCE_PASSWORD). With that file the tests can run again.

LOOK FOR: whose page came back. A sign-in page answers 200 as well.
"""

# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial

from __future__ import annotations

import json
import os
import re
import secrets
import time
import uuid
from pathlib import Path
from urllib.parse import quote

import pytest
from target import ROOT, Browser, Secret, fields

pytestmark = [pytest.mark.on_host, pytest.mark.changes_data]

KEPT = Path(
    os.environ.get("NETTRADES_ACCEPTANCE_PASSWORD")
    or Path.home() / ".nettrades-acceptance-password"
)


def _start(target, browser):
    page = browser.ask("GET", f"https://{target.address}/auth/login?next=/chat")
    assert {"username", "password"} <= fields(page), f"no sign-in form: {page!r}"
    return page


def _first_sign_in(target):
    """The address and first password that the installer made."""
    said = target.run("bash", ROOT / "scripts" / "nettrades", "first-sign-in").stdout
    email = re.search(r"^E-mail: +(\S+)", said, re.MULTILINE).group(1)
    password = re.search(r"^Password: +(\S+)", said, re.MULTILINE).group(1)
    return email, Secret(password)


@pytest.fixture(scope="session")
def person(target):
    """A browser in which the first administrator is signed in."""
    email, password = _first_sign_in(target)
    if KEPT.is_file():
        password = Secret(KEPT.read_text(encoding="utf-8").strip())
    browser = Browser()
    page = _start(target, browser)
    page = browser.send_form(page, username=email, password=password)
    if "password-new" in fields(page):
        password = Secret("Aa1!" + secrets.token_urlsafe(24))
        KEPT.touch(mode=0o600)
        KEPT.write_text(password, encoding="utf-8")
        page = browser.send_form(
            page, **{"password-new": password, "password-confirm": password}
        )
    if {"firstName", "lastName"} <= fields(page):
        page = browser.send_form(page, firstName="Ada", lastName="Example")
    assert "You are signed in" in page.text, f"the sign-in ended at {page!r}"
    return browser


def _ask(target, person, method, path, body=None, **more):
    return person.ask(method, f"https://{target.address}{path}", body=body, **more)


def _pieces(answer):
    """The parts of an answer that arrives while it is written."""
    lines = [x[6:] for x in answer.text.splitlines() if x.startswith("data: ")]
    assert lines and lines[-1] == "[DONE]", f"the answer has no end: {answer!r}"
    return [json.loads(x) for x in lines[:-1]]


@pytest.mark.scenario("person.sign-in")
def test_the_first_administrator_signs_in(target, person):
    me = _ask(target, person, "GET", "/ui/auth/me").json()
    assert me["authenticated"]
    assert me["user"]["is_admin"]
    admin = _ask(target, person, "GET", "/admin")
    assert admin.status == 200
    assert admin.url.endswith("/admin"), "another page came"


@pytest.mark.scenario("person.sign-in")
def test_a_wrong_password_is_refused(target, person):
    # after "person", so that it never counts against the first sign-in
    browser = Browser()
    page = browser.send_form(
        _start(target, browser), username="nobody@example.org", password="wrong"
    )
    assert "password" in fields(page), "no second try"
    me = _ask(target, browser, "GET", "/ui/auth/me").json()
    assert me == {"authenticated": False, "user": None}


def _conversation(target, person, headers=None):
    """A new one, as the page makes it before the first question."""
    path = "/ui/conversations/conversations"
    made = _ask(target, person, "POST", path, {}, headers=headers)
    assert made.status == 201, made.text[:300]
    return made.json()["conversation_id"]


@pytest.mark.scenario("person.chat")
def test_a_question_is_answered_and_kept(target, person):
    number = _conversation(target, person)
    body = {
        "messages": [{"role": "user", "content": "Say hello."}],
        "conversation": {"id": number, "parent": 0},
    }
    answer = _ask(target, person, "POST", "/ui/chat", body, timeout=300)
    assert answer.status == 200, answer.text[:300]
    text = "".join(
        choice.get("delta", {}).get("content") or ""
        for piece in _pieces(answer)
        for choice in piece.get("choices", [])
    )
    assert text.strip()
    kept = _ask(target, person, "GET", f"/ui/conversations/conversations/{number}")
    assert "Say hello." in kept.text
    first_words = " ".join(text.split()[:3])
    assert first_words in " ".join(kept.text.replace("\\n", " ").split())


@pytest.mark.scenario("person.documents")
def test_an_answer_comes_from_a_document_and_names_it(target, person):
    me = _ask(target, person, "GET", "/ui/documents/identity/me").json()
    here = {"X-NETTRADES-Workspace": next(iter(me["workspaces"]))}
    name = f"garden {uuid.uuid4().hex[:8]}.txt"
    text = b"The key of the garden shed hangs behind the blue clock in the hall."
    listed = "/ui/documents/documents"

    sent = _ask(
        target, person, "PUT", f"/ui/documents/upload?name={quote(name)}",
        text, headers={**here, "Content-Type": "application/octet-stream"},
    )  # fmt: skip
    assert sent.status == 201, sent.text[:300]
    for _ in range(60):
        found = _ask(target, person, "GET", listed, headers=here).json()["documents"]
        document = next(d for d in found if d["name"] == name)
        if document["state"] != "waiting":
            break
        time.sleep(2)
    assert document["state"] == "ready", document.get("reason")

    question = "Where does the key of the garden shed hang?"
    body = {
        "messages": [{"role": "user", "content": question}],
        "documents": True,
        "conversation": {"id": _conversation(target, person, here), "parent": 0},
    }
    answer = _ask(target, person, "POST", "/ui/chat", body, headers=here, timeout=300)
    assert answer.status == 200, answer.text[:300]
    sources = [
        source["name"]
        for piece in _pieces(answer)
        for source in (piece.get("nettrades") or {}).get("sources", [])
    ]
    assert name in sources

    file = f"/ui/documents/files/{document['file_id']}"
    assert _ask(target, person, "DELETE", file, headers=here).status in (200, 204)
    left = _ask(target, person, "GET", listed, headers=here).json()["documents"]
    assert name not in [d["name"] for d in left]


@pytest.mark.scenario("person.memory")
def test_what_a_person_wants_to_be_remembered_and_forgotten(target, person):
    me = _ask(target, person, "GET", "/ui/documents/identity/me").json()
    workspace = next(iter(me["workspaces"]))
    here = {"X-NETTRADES-Workspace": workspace}

    def memory(method, path="", body=None):
        path = f"/ui/conversations/memories{path}"
        return _ask(target, person, method, path, body, headers=here)

    def allow(allowed):
        path = f"/admin/api/coordinator/workspaces/{workspace}/memory"
        said = _ask(target, person, "PUT", path, {"allowed": allowed})
        assert said.status == 200, said.text[:300]

    before = memory("GET").json()
    if not before["on"]:
        refused = memory("POST", body={"text": "Not yet"})
        assert refused.status == 403, refused.text[:300]
    allow(True)
    try:
        assert memory("PUT", "/choice", {"wanted": True}).status == 204
        note = f"The acceptance test wrote {uuid.uuid4().hex}"
        made = memory("POST", body={"text": note})
        assert made.status == 201, made.text[:300]
        assert note in memory("GET").text
        assert note in memory("GET", "/download").text
        one = f"/{made.json()['memory_id']}"
        assert memory("DELETE", one).status == 204
        assert note not in memory("GET").text
    finally:
        memory("PUT", "/choice", {"wanted": before["wanted"]})
        allow(before["allowed"])


@pytest.mark.scenario("person.key")
def test_a_person_makes_a_key_and_ends_it(target, person):
    keys = "/ui/keys/application-keys"
    made = _ask(
        target, person, "POST", keys, {"name": "acceptance", "scopes": ["models:read"]}
    )
    assert made.status == 201, made.status
    key, number = made.json()["key"], made.json()["key_id"]
    assert target.api(key, "GET", "/v1/models").json()["data"]
    assert _ask(target, person, "POST", f"{keys}/{number}/revoke", {}).status == 200
    assert target.api(key, "GET", "/v1/models").status == 401


@pytest.mark.scenario("person.sign-in")
def test_signing_out_ends_the_session(target, person):
    # the last one in this file: the other tests need the session
    _ask(target, person, "GET", "/auth/logout")
    me = _ask(target, person, "GET", "/ui/auth/me").json()
    assert not me["authenticated"]
