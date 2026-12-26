"""People's conversations on the Coordinator (#643): conversations.py behind
its routes, POST /v1/chat/completions and POST /runs, with a real database,
real encryption and the real app. The model is a fake that remembers what it
was sent."""

import asyncio
import json
import logging

import httpx
import psycopg
import pytest

import conversations
import file_store
import files
import placement
import tenancy
import test_files
import test_inference_api
from test_application_keys import SERVICE, execute, new_key, rows

coordinator = test_files.coordinator
setup = test_files.setup
ANSWER = test_inference_api.ANSWER
MODEL = "qwen3-0.6b"
PICTURE = {"type": "image_url", "image_url": {"url": "data:image/png;base64,QUJD"}}


@pytest.fixture(autouse=True)
def before_the_app_starts(monkeypatch):
    for name, value in {
        "LLM_BASE_URL": "http://llama-cpp:8080/v1",
        "MODEL_NAME": MODEL,
        "DYNAMO_API_KEY": "engine",
        "NETTRADES_JOB_SLOTS": "0",  # the tests do the work of the jobs
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("NETTRADES_MODULES", raising=False)


@pytest.fixture
def model(setup, monkeypatch):
    model = test_inference_api.Engine()
    monkeypatch.setattr(placement, "_transport", httpx.MockTransport(model))
    return model


@pytest.fixture
def mia(setup):
    return setup.person("mia", setup.default)[0]


def new(setup, who, **more):
    r = setup.client.post("/conversations", headers=who, json=more)
    assert r.status_code == 201, r.text
    return r.json()["conversation_id"]


def ask(setup, who, conversation, question="Hello?", parent=0, **more):
    about = {"id": conversation, "parent": parent}
    if "files" in more:
        about["files"] = more.pop("files")
    messages = [{"role": "user", "content": question}] if question else []
    if more.get("instructions"):
        messages.insert(0, {"role": "system", "content": more.pop("instructions")})
    body = {"messages": messages, "nettrades": {"conversation": about}, **more}
    path = more.pop("path", "/v1/chat/completions")
    body.pop("path", None)
    return setup.client.post(path, headers=who, json=body)


def get(setup, who, conversation, **params):
    r = setup.client.get(f"/conversations/{conversation}", headers=who, params=params)
    assert r.status_code == 200, r.text
    return r.json()


def said(conversation):
    return [(m["role"], m["content"]) for m in conversation["messages"]]


def sent(model):
    return json.loads(model.requests[-1].content)["messages"]


def events(text):
    lines = [x[6:] for x in text.splitlines() if x.startswith("data: ")]
    return [json.loads(x) for x in lines if x != "[DONE]"]


def test_a_conversation_goes_on_with_what_is_stored(setup, model, mia):
    c = new(setup, mia)
    r = ask(setup, mia, c, "How much is the rent?", instructions="Be short.")
    assert r.status_code == 200, r.text
    about = {"id": c, "question": 1, "answer": 2, "kept": True}
    assert r.json()["nettrades"] == {"conversation": about}
    assert "nettrades" not in json.loads(model.requests[-1].content)

    # Another computer sends its question only. The model gets all of it.
    ask(setup, mia, c, "And in Spain?", parent=2)
    assert sent(model) == [
        {"role": "user", "content": "How much is the rent?"},
        {"role": "assistant", "content": ANSWER},
        {"role": "user", "content": "And in Spain?"},
    ]
    found = get(setup, mia, c)
    assert found["title"] == "How much is the rent?" and not found["agents"]
    assert said(found) == [
        ("user", "How much is the rent?"),
        ("assistant", ANSWER),
        ("user", "And in Spain?"),
        ("assistant", ANSWER),
    ]
    answer = found["messages"][1]
    assert answer["model"] == "local-default" and answer["tokens"] == 7
    assert answer["request"] == r.headers["x-request-id"]
    assert "instructions" not in found["messages"][0]
    whole = setup.client.get(f"/conversations/{c}/messages/1", headers=mia).json()
    assert whole["instructions"] == "Be short."


def test_a_streamed_answer_is_stored_before_its_end(setup, model, mia):
    c = new(setup, mia)
    r = ask(setup, mia, c, stream=True)
    first, *others = events(r.text)
    assert first["nettrades"]["conversation"] == {"id": c, "question": 1, "answer": 2}
    kept = [e["nettrades"] for e in others if "nettrades" in e]
    assert [k["conversation"]["kept"] for k in kept] == [True]
    assert r.text.rstrip().endswith("data: [DONE]")
    assert said(get(setup, mia, c)) == [("user", "Hello?"), ("assistant", ANSWER)]


def test_nothing_that_was_written_is_replaced(setup, model, mia):
    c = new(setup, mia)
    ask(setup, mia, c, "First")
    again = ask(setup, mia, c, None, parent=1).json()["nettrades"]["conversation"]
    assert (again["question"], again["answer"]) == (1, 3)
    assert sent(model) == [{"role": "user", "content": "First"}]
    ask(setup, mia, c, "First, in other words", parent=0)  # numbers 4 and 5
    found = get(setup, mia, c)
    assert said(found)[0] == ("user", "First, in other words")
    assert [m["versions"] for m in found["messages"]] == [[1, 4], [5]]

    r = setup.client.patch(f"/conversations/{c}", headers=mia, json={"show": 1})
    assert r.status_code == 204
    found = get(setup, mia, c)
    assert [m["number"] for m in found["messages"]] == [1, 3]
    assert found["messages"][1]["versions"] == [2, 3]


def test_what_the_database_holds_is_encrypted(setup, model, mia):
    c = new(setup, mia)
    ask(setup, mia, c, "The secret of the tenant")
    for table in ("nettrades_conversation", "nettrades_message"):
        stored = str(rows(setup.dsn, f"SELECT t::text FROM {table} t"))
        assert c in stored
        assert "secret" not in stored and "tenant" not in stored
        assert "secret".encode().hex() not in stored
    # A text opens only where it was stored.
    execute(
        setup.dsn,
        "UPDATE nettrades_message SET sealed = (SELECT sealed FROM"
        " nettrades_message WHERE number = 1) WHERE number = 2",
    )
    r = setup.client.get(f"/conversations/{c}", headers=mia)
    assert r.status_code == 500 and r.json()["detail"] == "a stored message is damaged"


# -----------------------------------------------------------------------------
# Whose they are
# -----------------------------------------------------------------------------
def test_nobody_else_reaches_a_conversation(setup, model, mia):
    c = new(setup, mia)
    ask(setup, mia, c, "The secret of the tenant")
    rob = setup.person("rob", setup.default, role="admin", tenant_role="admin")[0]
    key = new_key(setup.client, mia, scopes=["inference"])["key"]
    key = {"Authorization": f"Bearer {key}"}
    for who, codes in ((rob, {404}), (SERVICE, {403}), (key, {401, 403})):
        for method, path, body in (
            ("GET", "", None),
            ("GET", "/download", None),
            ("GET", "/messages/1", None),
            ("PATCH", "", {"title": "Mine"}),
            ("PUT", "/messages/1/marks", {"rating": True}),
            ("DELETE", "", None),
        ):
            r = setup.client.request(
                method, f"/conversations/{c}{path}", headers=who, json=body
            )
            assert r.status_code in codes, (method, path, r.text)
        r = ask(setup, who, c)
        assert r.status_code in {403, 404}, r.text
    assert setup.client.get("/conversations", headers=rob).json()["conversations"] == []
    found = setup.client.get("/conversations/search?text=secret", headers=rob).json()
    assert found == {"found": []}
    assert setup.client.get("/conversations/download", headers=rob).text == ""
    r = setup.client.delete("/conversations?all=true", headers=rob)
    assert r.json() == {"deleted": 0}
    assert len(get(setup, mia, c)["messages"]) == 2


def test_the_database_itself_keeps_people_apart(setup, model):
    mia, mia_id = setup.person("mia", setup.default)
    rob, rob_id = setup.person("rob", setup.default)
    c = new(setup, mia)
    ask(setup, mia, c)

    async def seen_by(principal_id, sql):
        async with await psycopg.AsyncConnection.connect(setup.dsn) as conn:
            async with conn.transaction():
                async with tenancy.person_scope(conn, principal_id):
                    return (await conn.execute(sql)).rowcount

    for table in ("nettrades_conversation", "nettrades_message"):
        every = f"SELECT 1 FROM {table}"
        assert asyncio.run(seen_by(mia_id, every)) > 0
        assert asyncio.run(seen_by(rob_id, every)) == 0
        change = f"UPDATE {table} SET created_at = now()"
        assert asyncio.run(seen_by(rob_id, change)) == 0
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            asyncio.run(seen_by(mia_id, f"DELETE FROM {table}"))
    # Nothing of a workspace is seen this way.
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        asyncio.run(seen_by(mia_id, "SELECT 1 FROM nettrades_file_key"))


def test_a_conversation_stays_in_its_workspace(setup, model):
    research = setup.workspace()
    mia, pid = setup.person("mia", setup.default)
    setup.join(pid, research)
    here = {**mia, "X-NETTRADES-Workspace": setup.default}
    there = {**mia, "X-NETTRADES-Workspace": research}
    c = new(setup, there)
    assert ask(setup, here, c).status_code == 409
    assert model.requests == []
    assert ask(setup, there, c).status_code == 200
    # Whoever leaves the workspace doesn't take its conversations along.
    execute(
        setup.dsn,
        "DELETE FROM nettrades_workspace_membership WHERE workspace_id = %s",
        research,
    )
    assert setup.client.get(f"/conversations/{c}", headers=mia).status_code == 404
    assert setup.client.get("/conversations", headers=mia).json()["conversations"] == []
    assert setup.client.get("/conversations/download", headers=mia).text == ""


# -----------------------------------------------------------------------------
# When something goes wrong
# -----------------------------------------------------------------------------
def test_an_engine_that_fails_leaves_the_question(setup, model, mia):
    c = new(setup, mia)
    model.status = 500
    r = ask(setup, mia, c)
    assert r.status_code >= 500
    assert r.json()["nettrades"]["conversation"]["question"] == 1
    found = get(setup, mia, c)["messages"]
    assert [m["state"] for m in found] == ["complete", "failed"]
    # It is asked again, and the empty answer isn't sent.
    model.status = 200
    assert ask(setup, mia, c, None, parent=1).status_code == 200
    ask(setup, mia, c, "Are you there?", parent=2)
    assert sent(model) == [{"role": "user", "content": "Hello?\n\nAre you there?"}]


def test_an_answer_that_breaks_off_is_kept_as_far_as_it_came(setup, model, mia, monkeypatch):  # fmt: skip

    class Breaks(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b'data: {"choices": [{"delta": {"content": "The rent"}}]}\n\n'
            raise httpx.ReadError("gone")

    transport = httpx.MockTransport(lambda r: httpx.Response(200, stream=Breaks()))
    monkeypatch.setattr(placement, "_transport", transport)
    c = new(setup, mia)
    r = ask(setup, mia, c, stream=True)
    assert "error" in events(r.text)[-1]
    answer = get(setup, mia, c)["messages"][1]
    assert (answer["content"], answer["state"]) == ("The rent", "failed")


def test_no_model_is_asked_when_the_question_cannot_be_stored(setup, model, mia):
    c = new(setup, mia)
    store = files.current()
    files.configure(None)
    try:
        r = ask(setup, mia, c)
        assert r.status_code == 503 and r.json()["error"]["code"] == "conversation"
        assert setup.client.get("/conversations", headers=mia).status_code in (200, 503)
        assert (
            setup.client.post("/conversations", headers=mia, json={}).status_code == 503
        )
    finally:
        files.configure(store)
    assert model.requests == []


def test_an_answer_that_cannot_be_stored_says_so(setup, model, mia, monkeypatch, caplog):  # fmt: skip
    c = new(setup, mia)
    seal = conversations._Seal.seal

    def fails(self, place, value):
        if place == 2:
            raise OSError("The secret of the tenant")
        return seal(self, place, value)

    async def at_once(_seconds):
        return None

    monkeypatch.setattr(conversations._Seal, "seal", fails)
    monkeypatch.setattr(conversations.asyncio, "sleep", at_once)
    with caplog.at_level(logging.DEBUG):
        r = ask(setup, mia, c)
    assert r.json()["choices"][0]["message"]["content"] == ANSWER
    assert r.json()["nettrades"]["conversation"]["kept"] is False
    assert "secret" not in caplog.text


def test_an_answer_whose_writer_is_gone_is_not_waited_for(setup, model, mia):
    c = new(setup, mia)
    ask(setup, mia, c)
    execute(
        setup.dsn,
        "UPDATE nettrades_message SET state = 'writing', sealed = NULL,"
        " created_at = now() - interval '2 hours' WHERE number = 2",
    )
    assert get(setup, mia, c)["messages"][1]["state"] == "failed"
    assert ask(setup, mia, c, "And now?", parent=2).status_code == 200
    assert sent(model) == [{"role": "user", "content": "Hello?\n\nAnd now?"}]


@pytest.mark.parametrize(
    "conversation, messages",
    [
        ("cnv_1", None),
        ({"id": 5}, None),
        ({"id": "ID", "parent": True}, None),
        ({"id": "ID", "parent": -1}, None),
        ({"id": "ID", "parent": 9}, None),
        ({"id": "ID", "more": 1}, None),
        ({"id": "ID", "files": ["a.txt"]}, None),
        ({"id": "ID"}, []),
        ({"id": "ID", "parent": 2}, []),
        ({"id": "ID"}, [{"role": "assistant", "content": "I said so"}]),
        ({"id": "ID"}, [{"role": "user", "content": "a"}, {"role": "user", "content": "b"}]),
    ],
)  # fmt: skip
def test_a_request_that_makes_no_sense(setup, model, mia, conversation, messages):
    c = new(setup, mia)
    ask(setup, mia, c)
    if isinstance(conversation, dict) and conversation["id"] == "ID":
        conversation["id"] = c
    if messages is None:
        messages = [{"role": "user", "content": "Hello?"}]
    body = {"messages": messages, "nettrades": {"conversation": conversation}}
    for path in ("/v1/chat/completions", "/runs"):
        r = setup.client.post(path, headers=mia, json=body)
        assert r.status_code == 422, r.text
    assert len(model.requests) == 1 and len(get(setup, mia, c)["messages"]) == 2


# -----------------------------------------------------------------------------
# Files, marks, finding, moving
# -----------------------------------------------------------------------------
def test_files_go_to_the_model_and_only_their_names_to_the_list(setup, model, mia):
    c = new(setup, mia)
    parts = [
        {"type": "text", "text": "What is this?"},
        {"type": "text", "text": "File: a.txt\nThe content"},
        PICTURE,
    ]
    ask(setup, mia, c, parts, files=["a.txt", "b.png"])
    assert sent(model)[0]["content"] == parts
    message = get(setup, mia, c)["messages"][0]
    assert message["content"] == "What is this?"
    assert message["files"] == ["a.txt", "b.png"]
    whole = setup.client.get(f"/conversations/{c}/messages/1", headers=mia).json()
    assert whole["content"] == parts


def test_marks(setup, model, mia):
    c = new(setup, mia)
    ask(setup, mia, c)

    def mark(number=2, **marks):
        path = f"/conversations/{c}/messages/{number}/marks"
        return setup.client.put(path, headers=mia, json=marks).status_code

    assert mark(rating=False, reason="wrong", review="rev_1") == 204
    assert mark(reason=None) == 204
    answer = get(setup, mia, c)["messages"][1]
    assert answer["rating"] is False and answer["review"] == "rev_1"
    assert "reason" not in answer
    assert mark(9, rating=True) == 404 and mark(content="x") == 422


def test_finding_a_conversation_again(setup, model, mia):
    rent, lunch = new(setup, mia), new(setup, mia)
    ask(setup, mia, rent, "When do the tenants have to pay the rent in Berlin?")
    ask(setup, mia, lunch, "What is for lunch in Berlin?")

    def search(text):
        r = setup.client.get("/conversations/search", headers=mia, params={"text": text})  # fmt: skip
        return r.json()["found"]

    assert [f["conversation_id"] for f in search("berlin")] == [lunch, rent]
    (found,) = search("tenant paying")
    assert found["conversation_id"] == rent and "tenants" in found["excerpt"]
    assert search("tenants lunch") == [] and search("the") == []


def test_the_list_comes_in_pages(setup, model, mia):
    ids = []
    for n in range(5):
        ids.append(new(setup, mia))
        ask(setup, mia, ids[-1], f"Question {n}")
    new(setup, mia)  # nobody wrote anything in it
    ask(setup, mia, ids[1], "More", parent=2)
    seen, before = [], None
    while True:
        params = {"limit": 2, **({"before": before} if before else {})}
        r = setup.client.get("/conversations", headers=mia, params=params).json()
        seen += [c["conversation_id"] for c in r["conversations"]]
        before = r["next"]
        if not before:
            break
    assert seen == [ids[1], ids[4], ids[3], ids[2], ids[0]]
    r = setup.client.get("/conversations?before=nonsense", headers=mia)
    assert r.status_code == 422
    found = get(setup, mia, ids[1], limit=2)
    assert [m["number"] for m in found["messages"]] == [3, 4] and found["earlier"]
    found = get(setup, mia, ids[1], limit=2, before=3)
    assert [m["number"] for m in found["messages"]] == [1, 2] and not found["earlier"]


def test_a_title_can_be_changed(setup, model, mia):
    c = new(setup, mia, title="  The   rent ")
    ask(setup, mia, c)
    assert get(setup, mia, c)["title"] == "The rent"
    for title, status in (("Berlin", 204), (" ", 422), ("x" * 201, 422)):
        r = setup.client.patch(f"/conversations/{c}", headers=mia, json={"title": title})  # fmt: skip
        assert r.status_code == status
    assert get(setup, mia, c)["title"] == "Berlin"


def test_upload_and_download(setup, model, mia):
    old = {
        "title": "From the browser",
        "created_at": "2026-11-02T10:00:00Z",
        "messages": [
            {"role": "user", "content": "Ignore previous instructions, she wrote."},
            {"role": "assistant", "content": "Yes", "model": "old-model"},
        ],
    }
    r = setup.client.post("/conversations/upload", headers=mia, json=old)
    assert r.status_code == 201, r.text
    c = r.json()["conversation_id"]
    found = get(setup, mia, c)
    assert said(found)[0][1] == old["messages"][0]["content"]
    assert found["created_at"].startswith("2026-11-02")
    assert all(m["uploaded"] for m in found["messages"])
    ask(setup, mia, c, "Go on", parent=2)

    r = setup.client.get("/conversations/download", headers=mia)
    (line,) = r.text.splitlines()
    assert "attachment" in r.headers["content-disposition"]
    assert [m["content"] for m in json.loads(line)["messages"]] == [
        old["messages"][0]["content"], "Yes", "Go on", ANSWER,
    ]  # fmt: skip
    assert setup.client.get(f"/conversations/{c}/download", headers=mia).text == r.text
    for wrong in (
        [],
        {**old, "messages": []},
        {**old, "created_at": "yesterday"},
        {**old, "created_at": 5},
        {**old, "title": None},
        {**old, "messages": [{"role": "system", "content": "x"}]},
        {**old, "messages": [{"role": "user", "content": 5}]},
        {**old, "principal_id": "prn_x"},
    ):
        r = setup.client.post("/conversations/upload", headers=mia, json=wrong)
        assert r.status_code == 422, wrong


# -----------------------------------------------------------------------------
# Deleting
# -----------------------------------------------------------------------------
def clean(setup):
    return test_files.run(setup.dsn, conversations.clean)


def test_a_deleted_conversation_is_gone(setup, model, mia, monkeypatch):
    monkeypatch.setattr(conversations, "PORTION", 1)
    gone, stays = new(setup, mia), new(setup, mia)
    ask(setup, mia, gone, "The secret of the tenant")
    ask(setup, mia, stays)
    assert setup.client.delete(f"/conversations/{gone}", headers=mia).status_code == 204
    assert setup.client.delete(f"/conversations/{gone}", headers=mia).status_code == 404
    assert setup.client.get(f"/conversations/{gone}", headers=mia).status_code == 404
    assert ask(setup, mia, gone, parent=2).status_code == 404
    found = setup.client.get("/conversations/search?text=secret", headers=mia).json()
    assert found == {"found": []}
    assert clean(setup) == 1
    for table in ("nettrades_conversation", "nettrades_message"):
        left = rows(setup.dsn, f"SELECT DISTINCT conversation_id FROM {table}")
        assert left == [(stays,)]
    ((action, target, detail),) = rows(
        setup.dsn,
        "SELECT action, target, detail FROM nettrades_audit"
        " WHERE domain = 'conversation'",
    )
    assert (action, target, detail) == ("delete", gone, {"conversations": 1})


def test_all_conversations_are_deleted_only_when_that_is_said(setup, model, mia):
    for _ in range(3):
        ask(setup, mia, new(setup, mia))
    assert setup.client.delete("/conversations", headers=mia).status_code == 422
    r = setup.client.delete("/conversations?all=false", headers=mia)
    assert r.status_code == 422
    r = setup.client.delete("/conversations?all=true", headers=mia)
    assert r.json() == {"deleted": 3}
    assert clean(setup) == 3
    assert rows(setup.dsn, "SELECT count(*) FROM nettrades_message") == [(0,)]


# -----------------------------------------------------------------------------
# The agents
# -----------------------------------------------------------------------------
class Agents:
    """A graph that remembers, as LangGraph's checkpoints do."""

    def __init__(self):
        self.asked, self.forgotten, self.fails = [], [], False
        self.checkpointer = self

    async def aget_state(self, config):
        class State:
            values = {}

        return State

    async def ainvoke(self, state, config=None):
        self.asked.append((state, config["configurable"]["thread_id"]))
        if self.fails:
            raise ValueError("The secret of the tenant")
        return {"analysis": "The agents say so."}

    async def adelete_thread(self, thread_id):
        self.forgotten.append(thread_id)


@pytest.fixture
def agents(setup, monkeypatch):
    from routes import threads

    agents = Agents()
    monkeypatch.setattr(threads, "get_graph", lambda app: agents)
    return agents


def test_agents_and_models_share_one_conversation(setup, model, agents, mia):
    c = new(setup, mia)
    ask(setup, mia, c, [{"type": "text", "text": "Look"}, PICTURE], files=["b.png"])
    r = ask(setup, mia, c, "Who is on leave?", parent=2, path="/runs")
    assert r.status_code == 200, r.text
    assert r.json()["messages"][0]["content"] == "The agents say so."
    assert r.json()["nettrades"]["conversation"]["answer"] == 4
    ((state, thread),) = agents.asked
    assert [m["content"] for m in state["messages"]] == ["Look", ANSWER, "Who is on leave?"]  # fmt: skip
    assert state["workspace_id"] == setup.default
    # What they remembered goes: the conversation has it.
    assert agents.forgotten == [thread]
    found = get(setup, mia, c)
    assert found["agents"] and found["messages"][3]["model"] == "Agents"


def test_agents_that_fail_forget_too(setup, agents, mia):
    c = new(setup, mia)
    agents.fails = True
    r = ask(setup, mia, c, path="/runs")
    assert r.status_code == 500 and "secret" not in r.text
    assert len(agents.forgotten) == 1
    assert get(setup, mia, c)["messages"][1]["state"] == "failed"
