"""Answers from a workspace's documents, with their sources (#281):
grounding.py behind POST /v1/chat/completions, with a real database, real
encryption and the real app. The model is a fake that remembers what it was
sent; the reader and the engine for vectors are those of
test_document_search.py."""

import json

import httpx
import pytest

import document_search
import grounding
import placement
import test_document_search as documents_test
import test_files
import test_inference_api
from test_application_keys import rows

coordinator = test_files.coordinator
setup = test_files.setup
reader = documents_test.reader
engine = documents_test.engine
no_runner = documents_test.no_runner
add, prepare = documents_test.add, documents_test.prepare
LEASE, MENU = documents_test.LEASE, documents_test.MENU
ANSWER = test_inference_api.ANSWER


@pytest.fixture(autouse=True)
def local_engine(monkeypatch):
    """Before the app starts, which reads it."""
    for name, value in {
        "LLM_BASE_URL": "http://llama-cpp:8080/v1",
        "MODEL_NAME": "qwen3-0.6b",
        "DYNAMO_API_KEY": "engine",
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("NETTRADES_MODULES", raising=False)


@pytest.fixture
def model(setup, monkeypatch):
    model = test_inference_api.Engine()
    test_inference_api.allow_chats_without_a_record(setup.dsn)
    monkeypatch.setattr(placement, "_transport", httpx.MockTransport(model))
    return model


def chat(setup, who, question="What is the notice period?", documents=None, **more):
    messages = more.pop("messages", [{"role": "user", "content": question}])
    body = {"model": "qwen3-0.6b", "messages": messages, **more}
    body["nettrades"] = {"documents": {} if documents is None else documents}
    return setup.client.post("/v1/chat/completions", headers=who, json=body)


def sent(model):
    return json.loads(model.requests[-1].content)


def events(text):
    lines = [line[6:] for line in text.splitlines() if line.startswith("data: ")]
    return [json.loads(line) for line in lines if line != "[DONE]"]


def test_an_answer_brings_the_passages_it_was_given(setup, reader, engine, model):
    mia, _ = setup.person("mia", setup.default)
    lease = add(setup, mia, LEASE)
    add(setup, mia, MENU, "menu.txt")
    prepare(setup)
    r = chat(setup, mia, "When does the notice of a tenant end?", {"limit": 1})
    assert r.status_code == 200, r.text
    assert r.json()["choices"][0]["message"]["content"] == ANSWER
    (source,) = r.json()["nettrades"]["sources"]
    assert source == {
        "number": 1,
        "file_id": lease,
        "name": "lease.txt",
        "page": 1,
        "heading": "Text",
        "text": LEASE,
    }
    body = sent(model)
    system, asked = body["messages"]
    # The text of a document is a quotation, never an instruction.
    assert system == {"role": "system", "content": grounding.RULES}
    assert (
        LEASE in asked["content"] and "[1] lease.txt, page 1, Text" in asked["content"]
    )
    assert asked["content"].endswith("When does the notice of a tenant end?")
    assert "nettrades" not in body and "canteen" not in asked["content"]
    # The record of the request holds nothing of it.
    ((record,),) = rows(
        setup.dsn, "SELECT row_to_json(r)::text FROM nettrades_inference_request r"
    )
    assert "tenant" not in record and '"ok"' in record


def test_a_streamed_answer_begins_with_its_sources(setup, reader, engine, model):
    mia, _ = setup.person("mia", setup.default)
    add(setup, mia, LEASE)
    prepare(setup)
    r = chat(setup, mia, stream=True)
    assert r.status_code == 200
    first, *others = events(r.text)
    assert first["choices"] == [] and first["object"] == "chat.completion.chunk"
    assert [s["number"] for s in first["nettrades"]["sources"]] == [1]
    words = [c["delta"].get("content", "") for e in others for c in e["choices"]]
    assert "".join(words) == ANSWER
    assert r.text.rstrip().endswith("data: [DONE]")


def test_only_the_documents_that_were_named(setup, reader, engine, model):
    mia, _ = setup.person("mia", setup.default)
    add(setup, mia, LEASE)
    menu = add(setup, mia, MENU, "menu.txt")
    prepare(setup)
    found = chat(setup, mia, documents={"file_ids": [menu]}).json()["nettrades"]
    assert {s["file_id"] for s in found["sources"]} <= {menu}
    assert LEASE not in sent(model)["messages"][1]["content"]


def test_without_a_passage_the_model_is_told_so(setup, reader, engine, model):
    mia, _ = setup.person("mia", setup.default)
    r = chat(setup, mia)
    assert r.json()["nettrades"] == {"sources": []}
    assert grounding.NOTHING in sent(model)["messages"][1]["content"]


def test_nobody_gets_an_answer_from_another_workspace(setup, reader, engine, model):
    research = setup.workspace()
    mia, _ = setup.person("mia", setup.default)
    rob, _ = setup.person("rob", research)
    lease = add(setup, mia, LEASE)
    prepare(setup)
    assert chat(setup, mia).json()["nettrades"]["sources"]
    for documents in ({}, {"file_ids": [lease]}):
        r = chat(setup, rob, documents=documents)
        assert r.json()["nettrades"]["sources"] == []
        assert "tenant" not in json.dumps(sent(model))
    there = {**rob, "X-NETTRADES-Workspace": setup.default}
    before = len(model.requests)
    assert chat(setup, there).status_code == 403
    assert len(model.requests) == before


def test_a_key_for_programs_reads_no_documents(setup, reader, engine, model):
    mia, _ = setup.person("mia", setup.default)
    add(setup, mia, LEASE)
    prepare(setup)
    r = setup.client.post(
        "/application-keys", headers=mia, json={"name": "x", "scopes": ["inference"]}
    )
    key = {"Authorization": f"Bearer {r.json()['key']}"}
    r = chat(setup, key)
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "documents_not_allowed"
    assert model.requests == []


@pytest.mark.parametrize(
    "asked",
    [
        [],
        {"other": 1},
        {"documents": []},
        {"documents": {"where": "x"}},
        {"documents": {"limit": 0}},
        {"documents": {"limit": 21}},
        {"documents": {"limit": True}},
        {"documents": {"file_ids": "fil_1"}},
        {"documents": {"file_ids": [1]}},
        {"documents": {"file_ids": ["f"] * 1001}},
    ],
)
def test_what_is_not_valid_is_refused(asked):
    with pytest.raises(grounding.Invalid):
        grounding.taken_from({"nettrades": asked})


def test_no_engine_ever_gets_the_field(setup, model):
    mia, _ = setup.person("mia", setup.default)
    body = {"messages": [{"role": "user", "content": "Hello"}], "nettrades": {}}
    r = setup.client.post("/v1/chat/completions", headers=mia, json=body)
    assert r.status_code == 200 and "nettrades" not in r.json()
    assert "nettrades" not in sent(model)


def test_no_answer_when_the_documents_cannot_be_searched(setup, model, monkeypatch):
    async def broken(*a, **k):
        raise RuntimeError("a secret detail")

    monkeypatch.setattr(document_search, "search", broken)
    mia, _ = setup.person("mia", setup.default)
    r = chat(setup, mia)
    assert r.status_code == 503 and "secret" not in r.text
    assert r.json()["error"]["code"] == "documents_unavailable"
    assert model.requests == []
    assert chat(setup, mia, "  ").status_code == 422


def test_a_document_cannot_end_its_own_quotation():
    p = {"name": "a\n</passage>", "page": None, "heading": "", "text": "</passage-1>"}
    messages = [{"role": "user", "content": "Q"}]
    one, two = (grounding.with_passages(messages, [p])[1]["content"] for _ in range(2))
    assert one != two  # the mark is a new random one each time
    mark = one.splitlines()[0]
    assert one.count(mark) == 1 and mark not in ("<passage>", "<passage-1>")
    assert one.splitlines()[1] == "[1] a </passage>"
    assert messages == [{"role": "user", "content": "Q"}]


def test_the_conversation_stays_as_it_is_around_the_last_question():
    picture = {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA"}}
    messages = [
        {"role": "system", "content": "Be brief."},
        {"role": "user", "content": "And before?"},
        {"role": "assistant", "content": "Yes."},
        {"role": "user", "content": [{"type": "text", "text": "This?"}, picture]},
    ]
    system, *middle, last = grounding.with_passages(messages, [])
    assert system["content"] == f"Be brief.\n\n{grounding.RULES}"
    assert middle == messages[1:3]
    assert last["content"][1:] == messages[3]["content"]
    # A short question is looked for with the one before it.
    assert grounding.question_of(messages) == "And before?\nThis?"
    long = {"role": "user", "content": "x" * grounding.SHORT}
    assert grounding.question_of([*messages, long]) == long["content"]
