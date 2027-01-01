"""A person signs in, asks a question and finds the answer again.

persons.py has how people sign in and what the pages send. What people do with
the platform beyond the chat is in test_use_cases.py.
"""

# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial

from __future__ import annotations

import time
import uuid
from pathlib import Path
from urllib.parse import quote

import pytest
from persons import ask, conversation, first_administrator, pieces, start
from target import Browser, fields

pytestmark = [pytest.mark.on_host, pytest.mark.changes_data]


@pytest.mark.scenario("person.sign-in")
def test_the_first_administrator_signs_in(target, person):
    me = ask(target, person, "GET", "/ui/auth/me").json()
    assert me["authenticated"]
    assert me["user"]["is_admin"]
    admin = ask(target, person, "GET", "/admin")
    assert admin.status == 200
    assert admin.url.endswith("/admin"), "another page came"


@pytest.mark.scenario("person.sign-in")
def test_a_wrong_password_is_refused(target, person):
    # after "person", so that it never counts against the first sign-in
    browser = Browser()
    page = browser.send_form(
        start(target, browser), username="nobody@example.org", password="wrong"
    )
    assert "password" in fields(page), "no second try"
    me = ask(target, browser, "GET", "/ui/auth/me").json()
    assert me == {"authenticated": False, "user": None}


@pytest.mark.scenario("person.chat")
def test_a_question_is_answered_and_kept(target, person):
    number = conversation(target, person)
    body = {
        "messages": [{"role": "user", "content": "Say hello."}],
        "conversation": {"id": number, "parent": 0},
    }
    answer = ask(target, person, "POST", "/ui/chat", body, timeout=300)
    assert answer.status == 200, answer.text[:300]
    text = "".join(
        choice.get("delta", {}).get("content") or ""
        for piece in pieces(answer)
        for choice in piece.get("choices", [])
    )
    assert text.strip()
    kept = ask(target, person, "GET", f"/ui/conversations/conversations/{number}")
    assert "Say hello." in kept.text
    first_words = " ".join(text.split()[:3])
    assert first_words in " ".join(kept.text.replace("\\n", " ").split())


@pytest.mark.scenario("person.documents")
def test_an_answer_comes_from_a_document_and_names_it(target, person):
    me = ask(target, person, "GET", "/ui/documents/identity/me").json()
    here = {"X-NETTRADES-Workspace": next(iter(me["workspaces"]))}
    name = f"garden {uuid.uuid4().hex[:8]}.txt"
    text = b"The key of the garden shed hangs behind the blue clock in the hall."
    listed = "/ui/documents/documents"

    sent = ask(
        target, person, "PUT", f"/ui/documents/upload?name={quote(name)}",
        text, headers={**here, "Content-Type": "application/octet-stream"},
    )  # fmt: skip
    assert sent.status == 201, sent.text[:300]
    for _ in range(60):
        found = ask(target, person, "GET", listed, headers=here).json()["documents"]
        document = next(d for d in found if d["name"] == name)
        if document["state"] != "waiting":
            break
        time.sleep(2)
    assert document["state"] == "ready", document.get("reason")

    question = "Where does the key of the garden shed hang?"
    body = {
        "messages": [{"role": "user", "content": question}],
        "documents": True,
        "conversation": {"id": conversation(target, person, here), "parent": 0},
    }
    answer = ask(target, person, "POST", "/ui/chat", body, headers=here, timeout=300)
    assert answer.status == 200, answer.text[:300]
    sources = [
        source["name"]
        for piece in pieces(answer)
        for source in (piece.get("nettrades") or {}).get("sources", [])
    ]
    assert name in sources

    file = f"/ui/documents/files/{document['file_id']}"
    assert ask(target, person, "DELETE", file, headers=here).status in (200, 204)
    left = ask(target, person, "GET", listed, headers=here).json()["documents"]
    assert name not in [d["name"] for d in left]


@pytest.mark.scenario("person.speech")
def test_what_a_person_says_becomes_text(target, person):
    """As the microphone of the chat sends it, to the model that the
    administrator chose. The recording: data/README.md."""
    recording = (Path(__file__).parent / "data" / "recording.webm").read_bytes()
    line = uuid.uuid4().hex
    body = (
        f'--{line}\r\nContent-Disposition: form-data; name="file";'
        ' filename="speech.webm"\r\nContent-Type: audio/webm\r\n\r\n'
    ).encode()
    said = person.ask(
        "POST",
        f"https://{target.address}/ui/voice/transcribe",
        body=body + recording + f"\r\n--{line}--\r\n".encode(),
        headers={"Content-Type": f"multipart/form-data; boundary={line}"},
        timeout=150,
    )
    assert said.status == 200, said.text[:300]
    assert "what you can do for your country" in said.json()["text"]


@pytest.mark.scenario("person.memory")
def test_what_a_person_wants_to_be_remembered_and_forgotten(target, person):
    me = ask(target, person, "GET", "/ui/documents/identity/me").json()
    workspace = next(iter(me["workspaces"]))
    here = {"X-NETTRADES-Workspace": workspace}

    def memory(method, path="", body=None):
        path = f"/ui/conversations/memories{path}"
        return ask(target, person, method, path, body, headers=here)

    def allow(allowed):
        path = f"/admin/api/coordinator/workspaces/{workspace}/memory"
        said = ask(target, person, "PUT", path, {"allowed": allowed})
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


@pytest.mark.scenario("person.assistant")
def test_a_person_builds_an_assistant_and_asks_it(target, person):
    me = ask(target, person, "GET", "/ui/documents/identity/me").json()
    here = {"X-NETTRADES-Workspace": next(iter(me["workspaces"]))}
    built = "/ui/conversations/studio/assistants"

    def studio(method, path="", body=None):
        return ask(target, person, method, f"{built}{path}", body, headers=here)

    name = f"Acceptance {uuid.uuid4().hex[:8]}"
    definition = {"name": name, "instructions": "Answer in one short sentence."}
    made = studio("POST", body=definition)
    assert made.status == 201, made.text[:300]
    one = made.json()["assistant_id"]
    try:
        assert name in studio("GET").text
        changed = {**definition, "about": "A second version", "version": 1}
        assert studio("PUT", f"/{one}", changed).json()["version"] == 2
        body = {
            "messages": [{"role": "user", "content": "Say hello."}],
            "assistant": one,
            "conversation": {"id": conversation(target, person, here), "parent": 0},
        }
        answer = ask(
            target, person, "POST", "/ui/chat", body, headers=here, timeout=300
        )
        assert answer.status == 200, answer.text[:300]
        named = [
            piece["nettrades"]["assistant"]
            for piece in pieces(answer)
            if "assistant" in (piece.get("nettrades") or {})
        ]
        assert named and named[0] == {"id": one, "version": 2, "name": name}
        back = studio("POST", f"/{one}/versions/1/restore", {"version": 2})
        assert back.json()["version"] == 3
        assert studio("GET", f"/{one}").json()["about"] == ""
        # A version with a check is used after the model has passed it.
        check = {"question": "Say hello.", "never": ["zzqx"]}
        checked = {**definition, "checks": [check], "version": 3}
        waits = studio("PUT", f"/{one}", checked).json()
        assert (waits["version"], waits["in_use"]) == (4, 3)
        went = ask(
            target,
            person,
            "POST",
            f"{built}/{one}/versions/4/checks/1",
            headers=here,
            timeout=300,
        )
        assert went.status == 200, went.text[:300]
        assert went.json()["passed"] and went.json()["in_use"] == 4
    finally:
        assert studio("DELETE", f"/{one}").status == 204
    assert name not in studio("GET").text


@pytest.mark.scenario("person.project")
def test_a_project_has_documents_of_its_own(target, person):
    """What is in a project is found there, and nowhere else in the workspace."""
    me = ask(target, person, "GET", "/ui/documents/identity/me").json()
    here = {"X-NETTRADES-Workspace": next(iter(me["workspaces"]))}
    through = "/ui/conversations"
    said = {"name": "Acceptance", "instructions": "Answer in one short sentence."}
    made = ask(target, person, "POST", f"{through}/projects", said, headers=here)
    assert made.status == 201, made.text[:300]
    one = made.json()["project_id"]
    try:
        name = f"bridge {uuid.uuid4().hex[:8]}.txt"
        sent = ask(
            target, person, "PUT",
            f"/ui/documents/upload?name={quote(name)}&project={one}",
            b"The key of the bridge house lies under the third green stone.",
            headers={**here, "Content-Type": "application/octet-stream"},
        )  # fmt: skip
        assert sent.status == 201, sent.text[:300]
        listed = "/ui/documents/documents"
        everybodys = ask(target, person, "GET", listed, headers=here).json()
        assert name not in [d["name"] for d in everybodys["documents"]]
        for _ in range(60):
            own = f"{listed}?project={one}"
            (document,) = ask(target, person, "GET", own, headers=here).json()[
                "documents"
            ]
            if document["state"] != "waiting":
                break
            time.sleep(2)
        assert document["state"] == "ready", document.get("reason")

        chat = ask(
            target, person, "POST", f"{through}/conversations", {"project": one},
            headers=here,
        ).json()["conversation_id"]  # fmt: skip
        body = {
            "messages": [{"role": "user", "content": "Where is the bridge house key?"}],
            "conversation": {"id": chat, "parent": 0},
        }
        answer = ask(
            target, person, "POST", "/ui/chat", body, headers=here, timeout=300
        )
        assert answer.status == 200, answer.text[:300]
        about = [piece.get("nettrades") or {} for piece in pieces(answer)]
        assert {"id": one, "name": "Acceptance"} in [a.get("project") for a in about]
        sources = [s["name"] for a in about for s in a.get("sources", [])]
        assert name in sources
    finally:
        gone = ask(target, person, "DELETE", f"{through}/projects/{one}", headers=here)
        assert gone.status == 204, gone.text[:300]


@pytest.mark.scenario("person.key")
def test_a_person_makes_a_key_and_ends_it(target, person):
    keys = "/ui/keys/application-keys"
    made = ask(
        target, person, "POST", keys, {"name": "acceptance", "scopes": ["models:read"]}
    )
    assert made.status == 201, made.status
    key, number = made.json()["key"], made.json()["key_id"]
    assert target.api(key, "GET", "/v1/models").json()["data"]
    assert ask(target, person, "POST", f"{keys}/{number}/revoke", {}).status == 200
    assert target.api(key, "GET", "/v1/models").status == 401


@pytest.mark.scenario("person.sign-in")
def test_signing_out_ends_the_session(target, person):
    # in a browser of its own: the other tests need the session of person
    browser = first_administrator(target)
    assert ask(target, browser, "GET", "/ui/auth/me").json()["authenticated"]
    ask(target, browser, "GET", "/auth/logout")
    me = ask(target, browser, "GET", "/ui/auth/me").json()
    assert not me["authenticated"]
