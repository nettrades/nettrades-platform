"""#288: assistants that people build without code.

With a real database, real encryption and the real app: who sees and changes
one, its versions, and a question that is put to it. The model is a fake that
remembers what it was sent.
"""

from __future__ import annotations

import json

import httpx
import psycopg
import pytest

import assistants
import grounding
import placement
import test_conversations as conversations_test
import test_files
import test_inference_api
from test_application_keys import SERVICE, new_key, rows, sign_in

coordinator = test_files.coordinator
setup = test_files.setup
before_the_app_starts = conversations_test.before_the_app_starts
events = conversations_test.events
HERE = "/studio/assistants"
TUTOR = {
    "name": "Tutor",
    "about": "Explains things",
    "instructions": "Explain it to a beginner.",
    "starters": ["What is a loop?"],
}


@pytest.fixture
def model(setup, monkeypatch):
    model = test_inference_api.Engine()
    test_inference_api.allow_chats_without_a_record(setup.dsn)
    monkeypatch.setattr(placement, "_transport", httpx.MockTransport(model))
    return model


@pytest.fixture
def mia(setup):
    return setup.person("mia", setup.default)


@pytest.fixture
def max_(setup):
    return setup.person("max", setup.default)


def do(setup, who, method, path="", body=None, status=200):
    r = setup.client.request(method, f"{HERE}{path}", headers=who, json=body)
    assert r.status_code == status, r.text
    return r.json() if r.content else None


def build(setup, who, status=201, **more):
    made = do(setup, who, "POST", body={**TUTOR, **more}, status=status)
    return made["assistant_id"] if status == 201 else made["detail"]


def names(setup, who):
    return [a["name"] for a in do(setup, who, "GET")["assistants"]]


def ask(setup, who, assistant, status=200, about=None, **more):
    messages = more.pop("messages", [{"role": "user", "content": "And a list?"}])
    body = {"messages": messages, **more}
    body["nettrades"] = {"assistant": assistant, **(about or {})}
    r = setup.client.post("/v1/chat/completions", headers=who, json=body)
    assert r.status_code == status, r.text
    return r


def sent(model):
    return json.loads(model.requests[-1].content)


# -----------------------------------------------------------------------------
# Whose it is
# -----------------------------------------------------------------------------
def test_built_and_shared_and_used_by_a_colleague(setup, model, mia, max_):
    (hers, pid), (his, _) = mia, max_
    one = build(setup, hers)
    seen = do(setup, hers, "GET", f"/{one}")
    assert {k: seen[k] for k in TUTOR} == TUTOR
    assert (seen["mine"], seen["shared"], seen["owner"]) == (True, "private", pid)
    assert (seen["version"], seen["latest"]) == (1, 1)
    # Nobody else knows of it until it is shared.
    assert names(setup, his) == []
    do(setup, his, "GET", f"/{one}", status=404)
    ask(setup, his, one, status=404)
    do(setup, hers, "PUT", f"/{one}/sharing", {"shared": "workspace"}, 204)
    (listed,) = do(setup, his, "GET")["assistants"]
    assert (listed["name"], listed["mine"]) == ("Tutor", False)
    assert listed["owner_name"] == "mia"
    assert listed["starters"] == TUTOR["starters"]
    assert "instructions" not in listed
    ask(setup, his, one)
    # He uses it and doesn't change it.
    do(setup, his, "PUT", f"/{one}", {**TUTOR, "version": 1}, 403)
    do(setup, his, "PUT", f"/{one}/sharing", {"shared": "private"}, 403)
    do(setup, his, "POST", f"/{one}/versions/1/restore", {"version": 1}, 403)
    do(setup, his, "DELETE", f"/{one}", status=403)
    do(setup, hers, "PUT", f"/{one}/sharing", {"shared": "private"}, 204)
    assert names(setup, his) == [] and names(setup, hers) == ["Tutor"]


def test_only_in_its_own_workspace(setup, model, mia, max_):
    hers, pid = mia
    one = build(setup, hers, shared="workspace")
    research = setup.workspace()
    setup.join(pid, research)
    there = hers | {"X-NETTRADES-Workspace": research}
    assert names(setup, there) == []
    do(setup, there, "GET", f"/{one}", status=404)
    do(setup, there, "DELETE", f"/{one}", status=404)
    ask(setup, there, one, status=404)
    # Whoever isn't in a workspace has nothing there.
    do(setup, max_[0] | {"X-NETTRADES-Workspace": research}, "GET", status=403)


def test_an_administrator_deletes_a_shared_one_only(setup, mia):
    hers, _ = mia
    boss, pid = sign_in(setup.client, setup.dsn, "boss", "admin")
    boss = boss | {"X-NETTRADES-Workspace": setup.default}
    setup.join(pid, setup.default)
    own, shared = build(setup, hers), build(setup, hers, shared="workspace")
    do(setup, boss, "DELETE", f"/{own}", status=404)
    do(setup, boss, "PUT", f"/{shared}", {**TUTOR, "version": 1}, 403)
    do(setup, boss, "DELETE", f"/{shared}", status=204)
    assert [a["assistant_id"] for a in do(setup, hers, "GET")["assistants"]] == [own]
    assert rows(setup.dsn, "SELECT count(*) FROM nettrades_assistant_version") == [(1,)]


@pytest.fixture
def boss(setup):
    who, pid = sign_in(setup.client, setup.dsn, "boss", "admin")
    setup.join(pid, setup.default)
    return who | {"X-NETTRADES-Workspace": setup.default}


@pytest.fixture
def ben(setup):
    """Somebody who is only in another workspace."""
    return setup.person("ben", setup.workspace("Sales"))


def test_an_administrator_offers_one_version_to_everybody(setup, model, mia, ben, boss):
    (hers, _), (his, _) = mia, ben
    one = build(setup, hers, shared="workspace")
    offer, everybody = f"/{one}/offer", {"version": 1}
    do(setup, his, "GET", f"/{one}", status=404)
    do(setup, hers, "PUT", offer, everybody, 403)
    do(setup, boss, "PUT", offer, everybody, 204)
    (listed,) = do(setup, his, "GET")["assistants"]
    assert (listed["here"], listed["offered"], listed["version"]) == (False, 1, 1)
    assert (listed["name"], listed["owner_name"]) == ("Tutor", "mia")
    ask(setup, his, one)
    assert TUTOR["instructions"] in sent(model)["messages"][0]["content"]

    # Its own workspace has a newer version at once, and the others don't.
    do(setup, hers, "PUT", f"/{one}", {**TUTOR, "instructions": "Now in verse.", "version": 1})  # fmt: skip
    seen = do(setup, his, "GET", f"/{one}")
    assert (seen["version"], seen["latest"], seen["in_use"]) == (1, 1, 1)
    assert seen["instructions"] == TUTOR["instructions"]
    do(setup, his, "GET", f"/{one}?version=2", status=404)
    assert [v["version"] for v in do(setup, his, "GET", f"/{one}/versions")["versions"]] == [1]  # fmt: skip
    ask(setup, his, one)
    assert "verse" not in sent(model)["messages"][0]["content"]
    ask(setup, hers, one)
    assert "verse" in sent(model)["messages"][0]["content"]

    # What was looked at is what is offered.
    do(setup, boss, "PUT", offer, everybody, 409)
    do(setup, boss, "PUT", offer, {"version": 2}, 204)
    assert do(setup, his, "GET", f"/{one}")["instructions"] == "Now in verse."
    recorded = "SELECT action, detail - 'workspace_id' FROM nettrades_assistant_change WHERE action = 'offer' ORDER BY id"  # fmt: skip
    assert rows(setup.dsn, recorded) == [
        ("offer", {"version": 1}),
        ("offer", {"version": 2, "instead_of": 1}),
    ]


def test_whoever_is_elsewhere_changes_nothing(setup, model, mia, ben, boss):
    (hers, pid), (his, _) = mia, ben
    one = build(setup, hers, shared="workspace")
    do(setup, boss, "PUT", f"/{one}/offer", {"version": 1}, 204)
    research = setup.workspace()
    setup.join(pid, research)
    # Not its owner either, when they are in another workspace.
    for who in (his, hers | {"X-NETTRADES-Workspace": research}):
        do(setup, who, "PUT", f"/{one}", {**TUTOR, "version": 1}, 404)
        do(setup, who, "PUT", f"/{one}/sharing", {"shared": "private"}, 404)
        do(setup, who, "POST", f"/{one}/versions/1/restore", {"version": 1}, 404)
        do(setup, who, "DELETE", f"/{one}", status=404)
    do(setup, his, "DELETE", f"/{one}/offer", status=403)
    at_home = hers | {"X-NETTRADES-Workspace": setup.default}
    assert do(setup, at_home, "GET", f"/{one}")["latest"] == 1


def test_it_can_be_taken_back(setup, model, mia, ben, boss):
    (hers, _), (his, _) = mia, ben
    one = build(setup, hers, shared="workspace")
    offer = f"/{one}/offer"

    def gone():
        assert names(setup, his) == []
        ask(setup, his, one, status=404)
        assert names(setup, hers) == ["Tutor"]

    do(setup, boss, "PUT", offer, {"version": 1}, 204)
    do(setup, hers, "DELETE", offer, status=204)
    gone()
    do(setup, boss, "PUT", offer, {"version": 1}, 204)
    # An administrator who is somewhere else.
    other = setup.workspace("Office")
    (pid,) = rows(setup.dsn, "SELECT principal_id FROM nettrades_principal WHERE display_name = 'boss'")[0]  # fmt: skip
    setup.join(pid, other)
    do(setup, boss | {"X-NETTRADES-Workspace": other}, "DELETE", offer, status=204)
    gone()
    do(setup, boss, "PUT", offer, {"version": 1}, 204)
    # Sharing it again doesn't offer it again.
    do(setup, hers, "PUT", f"/{one}/sharing", {"shared": "private"}, 204)
    gone()
    do(setup, hers, "PUT", f"/{one}/sharing", {"shared": "workspace"}, 204)
    gone()


def test_what_can_not_be_offered(setup, mia, boss):
    hers, _ = mia
    own = build(setup, hers)
    do(setup, boss, "PUT", f"/{own}/offer", {"version": 1}, 404)
    bosses = build(setup, boss)
    said = do(setup, boss, "PUT", f"/{bosses}/offer", {"version": 1}, 422)
    assert said["detail"] == "share it with its workspace first"
    do(setup, boss, "PUT", f"/{bosses}/offer", {"version": 2}, 404)
    # People elsewhere can't read a document of this workspace.
    file = setup.upload(boss).json()["file_id"]
    chosen = build(
        setup, boss, shared="workspace", documents={"file_ids": [file], "limit": 3}
    )
    said = do(setup, boss, "PUT", f"/{chosen}/offer", {"version": 1}, 422)
    assert "chosen documents" in said["detail"]
    assert rows(setup.dsn, "SELECT count(offered) FROM nettrades_assistant") == [(0,)]


def test_no_service_and_no_key_gets_in(setup, model, mia):
    who, _ = mia
    one = build(setup, who, shared="workspace")
    key = {
        "Authorization": f"Bearer {new_key(setup.client, who, scopes=['inference'])['key']}"
    }
    for headers in (SERVICE, key, {}):
        r = setup.client.get(HERE, headers=headers)
        assert r.status_code in (401, 403), r.text
    r = ask(setup, key, one, status=403)
    assert r.json()["error"]["code"] == "assistant_not_allowed"
    assert model.requests == []


def test_the_database_itself_keeps_them_apart(setup, mia, max_):
    (hers, pid), (_, other) = mia, max_
    one = build(setup, hers)
    research = setup.workspace()

    def count(person, workspace, sql):
        with psycopg.connect(setup.dsn) as c:
            c.execute("SET LOCAL ROLE nettrades_workspace_scope")
            for name, value in (("principal_id", person), ("workspace_id", workspace)):
                c.execute("SELECT set_config(%s, %s, true)", (f"nettrades.{name}", value))  # fmt: skip
            return c.execute(sql).rowcount

    both = ("nettrades_assistant", "nettrades_assistant_version")
    for table in both:
        assert count(pid, setup.default, f"SELECT 1 FROM {table}") == 1
        for place in ((other, setup.default), (pid, research), ("", "")):
            assert count(*place, f"SELECT 1 FROM {table}") == 0
    assert count(other, setup.default, "DELETE FROM nettrades_assistant") == 0
    for forbidden in (
        "UPDATE nettrades_assistant_version SET version = 2",
        "DELETE FROM nettrades_assistant_version",
        "SELECT 1 FROM nettrades_assistant_change",
        "INSERT INTO nettrades_assistant_version (assistant_id, version, key_id, card,"
        f" definition, made_by) SELECT '{one}', 2, 'fky', '', '', '{other}'",
    ):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            count(other, setup.default, forbidden)


# -----------------------------------------------------------------------------
# Versions
# -----------------------------------------------------------------------------
def test_every_change_is_a_version_and_going_back_is_one_action(setup, model, mia):
    who, pid = mia
    one = build(setup, who)
    new = {**TUTOR, "instructions": "Explain it to an expert.", "version": 1}
    assert do(setup, who, "PUT", f"/{one}", new)["version"] == 2
    # From an old page: nothing is lost.
    do(setup, who, "PUT", f"/{one}", {**new, "name": "Late"}, 409)
    do(setup, who, "POST", f"/{one}/versions/1/restore", {"version": 1}, 409)
    ask(setup, who, one)
    assert sent(model)["messages"][0]["content"] == "Explain it to an expert."
    old = do(setup, who, "GET", f"/{one}?version=1")
    assert (old["instructions"], old["latest"]) == (TUTOR["instructions"], 2)
    back = do(setup, who, "POST", f"/{one}/versions/1/restore", {"version": 2})
    assert back["version"] == 3
    r = ask(setup, who, one)
    assert sent(model)["messages"][0]["content"] == TUTOR["instructions"]
    assert r.json()["nettrades"]["assistant"]["version"] == 3
    kept = do(setup, who, "GET", f"/{one}/versions")["versions"]
    assert [(v["version"], v["made_by"]) for v in kept] == [(n, pid) for n in (3, 2, 1)]
    do(setup, who, "GET", f"/{one}?version=4", status=404)
    do(setup, who, "POST", f"/{one}/versions/9/restore", {"version": 3}, 404)
    # The records say what happened, and nothing of what is in it.
    done = rows(
        setup.dsn,
        "SELECT action, target, detail, changed_by FROM nettrades_audit"
        " WHERE domain = 'assistant' ORDER BY entry",
    )
    assert [r[0] for r in done] == ["create", "change", "go_back"]
    assert done[2][2] == {"workspace_id": setup.default, "version": 3, "back_to": 1}
    assert all(r[1] == one and pid in r[3] for r in done)
    assert "Tutor" not in str(done) and "Explain" not in str(done)


def test_what_is_stored_is_encrypted_and_stays_in_its_place(setup, mia):
    who, _ = mia
    one, two = build(setup, who), build(setup, who)
    kept = rows(setup.dsn, "SELECT card, definition FROM nettrades_assistant_version")
    for parts in kept:
        assert all(b"utor" not in bytes(p) and b"beginner" not in bytes(p) for p in parts)  # fmt: skip
    with psycopg.connect(setup.dsn) as conn:
        conn.execute(
            "UPDATE nettrades_assistant_version v SET definition = (SELECT definition"
            " FROM nettrades_assistant_version WHERE assistant_id = %s)"
            " WHERE assistant_id = %s",
            (one, two),
        )
    do(setup, who, "GET", f"/{two}", status=500)
    do(setup, who, "GET", f"/{one}")


@pytest.mark.parametrize(
    "wrong",
    [
        {"name": " "},
        {"name": "x" * 81},
        {"instructions": ""},
        {"instructions": "x" * 20_001},
        {"instructions": "a\0b"},
        {"starters": ["?"] * 7},
        {"starters": [""]},
        {"model": ""},
        {"documents": {"other": 1}},
        {"documents": {"file_ids": []}},
        {"documents": {"file_ids": ["fil_" + "0" * 26]}},
        {"documents": {"limit": 21}},
        {"shared": "everybody"},
        {"tools": ["shell"]},
    ],
)
def test_what_is_not_valid_is_not_stored(setup, mia, wrong):
    build(setup, mia[0], status=422, **wrong)
    assert names(setup, mia[0]) == []


def test_pages_and_the_limit(setup, mia, max_, monkeypatch):
    who, _ = mia
    monkeypatch.setattr(assistants, "MAX_OWN", 3)
    made = [build(setup, who, name=f"A{n}") for n in range(3)]
    build(setup, who, status=409)
    made.append(build(setup, max_[0], name="His", shared="workspace"))
    build(setup, max_[0], name="His own")
    found, before = [], ""
    while before is not None:
        page = do(setup, who, "GET", f"?limit=3{before and f'&before={before}'}")
        found += [a["assistant_id"] for a in page["assistants"]]
        before = page["next"]
    assert sorted(found) == sorted(made) and len(found) == 4
    do(setup, who, "GET", "?before=x", status=422)


# -----------------------------------------------------------------------------
# In an answer
# -----------------------------------------------------------------------------
def test_its_instructions_come_first_and_the_answer_names_it(setup, model, mia):
    who, _ = mia
    one = build(setup, who)
    said = {"id": one, "version": 1, "name": "Tutor"}
    question = {"role": "user", "content": "And a list?"}
    r = ask(setup, who, one, messages=[{"role": "system", "content": "Be brief."}, question])  # fmt: skip
    assert r.json()["nettrades"] == {"assistant": said}
    first = {"role": "system", "content": "Explain it to a beginner.\n\nBe brief."}
    assert sent(model)["messages"] == [first, question]
    assert "nettrades" not in sent(model)
    kept = rows(
        setup.dsn,
        "SELECT assistant_id, assistant_version FROM nettrades_inference_request",
    )
    assert kept == [(one, 1)]
    ask(setup, who, None)  # none
    assert sent(model)["messages"] == [question]
    ask(setup, who, "ast_1", status=422)
    ask(setup, who, "ast_" + "0" * 26, status=404)


def test_its_model_is_asked(setup, model, mia):
    who, _ = mia
    r = ask(setup, who, build(setup, who, model="another"), status=404, model="qwen3-0.6b")  # fmt: skip
    assert "another" in r.text and model.requests == []
    ask(setup, who, build(setup, who, model="qwen3-0.6b"), model="another")
    assert sent(model)["model"] == "qwen3-0.6b"


def test_its_documents_are_searched_as_the_person_who_asks(
    setup, model, mia, monkeypatch
):
    who, _ = mia
    searched = []

    async def search(pool, workspace_id, question, **how):
        searched.append((workspace_id, question, how["file_ids"], how["limit"]))
        return []

    monkeypatch.setattr(grounding.document_search, "search", search)
    file = setup.upload(who).json()["file_id"]
    one = build(setup, who, documents={"file_ids": [file], "limit": 3})
    r = ask(setup, who, one)
    assert r.json()["nettrades"]["sources"] == []
    system, _ = sent(model)["messages"]
    assert system["content"] == f"{TUTOR['instructions']}\n\n{grounding.RULES}"
    ask(setup, who, one, about={"documents": {}})  # the question names others
    ask(setup, who, build(setup, who, documents={}))
    ask(setup, who, build(setup, who))
    place = (setup.default, "And a list?")
    assert searched == [(*place, [file], 3), (*place, None, 6), (*place, None, 6)]


def test_no_answer_without_the_assistant(setup, model, mia, monkeypatch):
    who, _ = mia
    one = build(setup, who)

    async def away(*_):
        raise OSError("away")

    monkeypatch.setattr(assistants, "of", away)
    r = ask(setup, who, one, status=503)
    assert r.json()["error"]["code"] == "assistant_unavailable"
    assert model.requests == []


def test_the_conversation_says_which_version_answered(setup, model, mia):
    who, _ = mia
    one = build(setup, who)
    made = setup.client.post("/conversations", headers=who, json={})
    number = made.json()["conversation_id"]
    asked = {"conversation": {"id": number, "parent": 0}}
    r = ask(setup, who, one, about=asked, stream=True)
    said = {"id": one, "version": 1, "name": "Tutor"}
    assert events(r.text)[0]["nettrades"]["assistant"] == said
    # It is still there when the assistant isn't.
    do(setup, who, "DELETE", f"/{one}", status=204)
    r = setup.client.get(f"/conversations/{number}", headers=who)
    assert r.json()["messages"][1]["assistant"] == said
