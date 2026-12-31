"""Finding passages in documents (#281): passages.py, embeddings.py and
document_search.py, with a real database, real encryption and the real app.

The document reader and the engine for vectors are stood in for: the first
gives text/plain back as it is, the second knows a few topics in two
languages, so that a test can ask for something by what it means."""

import asyncio
import contextlib
import importlib.util
import io
import json
import re
from pathlib import Path

import httpx
import numpy as np
import pytest
import yaml

import document_search
import documents
import embeddings
import jobs
import passages
import test_files
from test_application_keys import SERVICE, execute, rows, run

ROOT = Path(__file__).resolve().parents[3]
coordinator = test_files.coordinator
setup = test_files.setup

LEASE = (
    "The tenant may end this lease with three months' notice to the end of a"
    " quarter. The rent is 1,250 euros."
)
MENU = "On Tuesday the canteen has lentil soup. Reference KX-4471 is for the cook."


# -----------------------------------------------------------------------------
# Passages
# -----------------------------------------------------------------------------
def part(text, page=1, heading=""):
    return {"page": page, "heading": heading, "text": text}


def test_a_long_text_is_cut_between_its_sentences_and_nothing_is_lost():
    said = [f"This is sentence number {n} of a long report." for n in range(200)]
    cut = passages.cut([part(" ".join(said), heading="Report")])
    assert len(cut) > 5
    assert all(len(p["text"]) <= passages.SIZE for p in cut)
    assert all(p["page"] == 1 and p["heading"] == "Report" for p in cut)
    for sentence in said:
        assert any(sentence in p["text"] for p in cut), sentence


def test_a_passage_never_goes_over_the_end_of_a_page():
    cut = passages.cut([part("First page.", 1), part("Second page.", 2)])
    assert [(p["page"], p["text"]) for p in cut] == [
        (1, "First page."),
        (2, "Second page."),
    ]


@pytest.mark.parametrize("row", [90, 700, 1190, 3000])
def test_no_passage_is_longer_than_the_limit(row):
    table = "Name | Amount\n" + "\n".join(f"{n} | " + "x" * row for n in range(9))
    lines = "\n".join("word " * (row // 5) for _ in range(9))
    for text in (table, lines, "Short.\n" + lines):
        cut = passages.cut([part(text)])
        assert cut and all(0 < len(p["text"]) <= passages.SIZE for p in cut)
    if row == 90:  # every passage of a table says what its columns are
        assert all(
            p["text"].startswith("Name | Amount") for p in passages.cut([part(table)])
        )


def test_a_text_without_spaces_or_sentences_is_cut_too():
    text = "".join(chr(0x4E00 + n % 3000) for n in range(5000))
    cut = passages.cut([part(text)])
    assert all(len(p["text"]) <= passages.SIZE for p in cut)
    assert set(text) == set("".join(p["text"] for p in cut))
    assert passages.cut([part("  \n ")]) == passages.cut([]) == []


# -----------------------------------------------------------------------------
# The engine for vectors
# -----------------------------------------------------------------------------
TOPICS = (
    ("lease", "tenant", "rent", "kündigen", "wohnung", "flat"),
    ("canteen", "soup", "lunch", "mittagessen"),
    ("holiday", "leave", "urlaub"),
)


class Engine:
    def __init__(self):
        self.asked, self.away, self.longest = [], False, 10**6

    def __call__(self, request):
        if self.away:
            raise httpx.ConnectError("away")
        texts = json.loads(request.content)["input"]
        self.asked.append(texts)
        if any(len(t) > self.longest for t in texts):
            return httpx.Response(500, json={"error": "input is too large"})
        data = []
        for n, text in enumerate(texts):
            v = np.full(768, 0.01)
            for topic, words in enumerate(TOPICS):
                v[topic] = sum(w in text.lower() for w in words)
            data.append({"index": n, "embedding": v.tolist()})
        return httpx.Response(200, json={"data": data[::-1]})


@pytest.fixture
def engine():
    e = Engine()
    env = {"NETTRADES_EMBEDDER_URL": "http://embedder"}
    embeddings.configure_from(env, transport=httpx.MockTransport(e))
    yield e
    embeddings.configure_from({})


def test_vectors_come_in_order_and_have_the_length_one(engine):
    found = asyncio.run(embeddings.of_passages([("a", "rent"), ("", "soup")]))
    assert found.shape == (2, embeddings.SIZE)
    assert np.allclose(np.linalg.norm(found, axis=1), 1)
    assert found[0].argmax() == 0 and found[1].argmax() == 1
    assert engine.asked == [["title: a | text: rent", "title: none | text: soup"]]


def test_a_passage_that_is_too_long_for_the_engine_is_found_by_its_start(engine):
    engine.longest = 700
    found = asyncio.run(embeddings.of_passages([("a", "rent" * 300), ("b", "soup")]))
    assert found[0].argmax() == 0 and found[1].argmax() == 1
    engine.longest = 10
    with pytest.raises(embeddings.Unavailable):  # that isn't the text's fault
        asyncio.run(embeddings.of_question("rent"))


def test_without_an_engine_there_are_no_vectors(engine):
    engine.away = True
    with pytest.raises(embeddings.Unavailable):
        asyncio.run(embeddings.of_question("rent"))
    embeddings.configure_from({"NETTRADES_EMBEDDER_URL": ""})
    assert not embeddings.there()


# -----------------------------------------------------------------------------
# Upload, prepare, find
# -----------------------------------------------------------------------------
@pytest.fixture
def reader(monkeypatch):
    """Gives a text back; "scan" has none, "broken" can't be read."""
    state = {"away": False}

    async def read(name, content, *, limit):
        if state["away"]:
            raise documents.Unavailable("the reader isn't there")
        text = b"".join([p async for p in content]).decode()
        if "broken" in text:
            raise documents.Refused("unreadable", "this document is damaged")
        parts = [] if "scan" in text else [part(text, heading="Text")]
        return {"parts": parts, "cut": False, "without_text": [] if parts else [1]}

    monkeypatch.setattr(documents, "read", read)
    return state


@pytest.fixture(autouse=True)
def no_runner(monkeypatch):
    monkeypatch.setenv("NETTRADES_JOB_SLOTS", "0")  # the tests do the jobs


def work(setup, name, **payload):
    run(setup.dsn, lambda p: jobs._jobs[name].run(jobs.Work(p, 1, 1, payload)))


def prepare(setup):
    """What the runners do after uploads."""
    for (payload,) in rows(
        setup.dsn,
        "DELETE FROM nettrades_job_run WHERE job = 'documents.read' RETURNING payload",
    ):
        work(setup, "documents.read", **payload)
    work(setup, "documents.embed")


def add(setup, who, text, name="lease.txt", **more):
    r = setup.upload(who, text.encode(), name=name, **more)
    assert r.status_code == 201, r.text
    return r.json()["file_id"]


def ask(setup, who, question, **more):
    r = setup.client.post(
        "/documents/search", headers=who, json={"question": question, **more}
    )
    assert r.status_code == 200, r.text
    return r.json()["passages"]


def state(setup, who, file_id):
    return setup.client.get(f"/documents/{file_id}", headers=who)


def test_an_uploaded_document_is_found_by_words_and_by_meaning(setup, reader, engine):
    mia, _ = setup.person("mia", setup.default)
    lease, menu = add(setup, mia, LEASE), add(setup, mia, MENU, "menu.txt")
    assert state(setup, mia, lease).json()["state"] == "waiting"
    assert ask(setup, mia, "notice") == []
    prepare(setup)
    assert state(setup, mia, lease).json() == {
        "file_id": lease,
        "state": "ready",
        "reason": "",
        "parts": 1,
        "without_text": 0,
        "cut": False,
        "by_meaning": True,
    }
    # A word, another form of a word, a code.
    for question, file_id in (
        ("notice", lease),
        ("Which tenants?", lease),
        ("KX-4471", menu),
    ):
        assert ask(setup, mia, question)[0]["file_id"] == file_id, question
    # No word in common.
    best = ask(setup, mia, "Wie kann ich die Wohnung kündigen?")[0]
    assert best["similarity"] > 0.9
    del best["similarity"]
    assert best == {
        "file_id": lease,
        "name": "lease.txt",
        "number": 0,
        "page": 1,
        "heading": "Text",
        "text": LEASE,
    }
    assert ask(setup, mia, "rent", file_ids=[menu])[0]["file_id"] == menu
    assert ask(setup, mia, "rent", file_ids=[]) == []
    assert len(ask(setup, mia, "rent", limit=1)) == 1


def test_without_the_engine_words_still_find(setup, reader, engine):
    mia, _ = setup.person("mia", setup.default)
    embeddings.configure_from({})
    lease = add(setup, mia, LEASE)
    add(setup, mia, MENU, "menu.txt")
    prepare(setup)
    assert state(setup, mia, lease).json()["by_meaning"] is False
    (only,) = ask(setup, mia, "When does the lease end?")
    assert only["file_id"] == lease and only["similarity"] is None
    assert ask(setup, mia, "Wohnung") == []


def test_an_engine_that_was_away_goes_on_where_it_was(setup, reader, engine):
    mia, _ = setup.person("mia", setup.default)
    text = " ".join(f"Sentence {n} is about the rent of a flat." for n in range(700))
    long = add(setup, mia, text)
    engine.away = True
    with pytest.raises(jobs.JobFailed):
        prepare(setup)
    assert ask(setup, mia, "rent")  # by words
    engine.away = False
    ordinary, embeddings_asked = embeddings.of_passages, []

    async def twice(passages):
        embeddings_asked.append(len(passages))
        if len(embeddings_asked) == document_search.BATCH + 3:
            raise embeddings.Unavailable("away")
        return await ordinary(passages)

    embeddings.of_passages = twice
    try:
        with pytest.raises(jobs.JobFailed):
            work(setup, "documents.embed")
        kept = rows(setup.dsn, "SELECT count(*) FROM nettrades_document_vector")[0][0]
        assert kept == document_search.BATCH
        work(setup, "documents.embed")
    finally:
        embeddings.of_passages = ordinary
    parts = state(setup, mia, long).json()["parts"]
    # Only the two before the one that failed were asked for again.
    assert set(embeddings_asked) == {1} and len(embeddings_asked) == parts + 3
    assert state(setup, mia, long).json()["by_meaning"] is True


def test_the_workspaces_take_turns(setup, reader, engine):
    mia, pid = setup.person("mia", setup.default)
    other = setup.workspace("Other")
    ben, _ = setup.person("ben", other)
    for n in range(3):
        add(setup, mia, f"{LEASE} {n}", f"mia{n}.txt")
    add(setup, ben, MENU, "ben.txt")
    prepare(setup)
    order = [t.split("title: ")[1].split(":")[0] for (t,) in engine.asked]
    assert order.index("ben") < 2 and len(order) == 4


def test_a_new_model_makes_the_vectors_again(setup, reader, engine, monkeypatch):
    mia, _ = setup.person("mia", setup.default)
    lease = add(setup, mia, LEASE)
    prepare(setup)
    execute(
        setup.dsn,
        "CREATE TABLE next_one (LIKE nettrades_document_vector INCLUDING ALL)",
    )
    monkeypatch.setattr(embeddings, "MODEL", "the next one")
    monkeypatch.setattr(embeddings, "TABLE", "next_one")
    assert state(setup, mia, lease).json()["by_meaning"] is False
    engine.asked.clear()
    work(setup, "documents.embed")
    assert len(engine.asked) == 1
    assert state(setup, mia, lease).json()["by_meaning"] is True
    monkeypatch.setattr(embeddings, "TABLE", "nettrades_document_vector")
    # The version before it, still running, answers as before.
    assert ask(setup, mia, "Wohnung")[0]["similarity"] > 0.9


@pytest.mark.parametrize(
    "text, reason",
    [
        ("a scan", "there is no text in it. Is it a scan?"),
        ("broken", "this document is damaged"),
    ],
)
def test_why_a_document_can_not_be_found(setup, reader, engine, text, reason):
    mia, _ = setup.person("mia", setup.default)
    file_id = add(setup, mia, text)
    prepare(setup)
    said = state(setup, mia, file_id).json()
    assert (said["state"], said["reason"]) == ("failed", reason)
    assert ask(setup, mia, text) == []


def test_a_document_is_read_when_the_reader_is_back(setup, reader, engine):
    mia, _ = setup.person("mia", setup.default)
    file_id = add(setup, mia, LEASE)
    reader["away"] = True
    with pytest.raises(jobs.JobFailed):
        work(setup, "documents.read", file_id=file_id)
    execute(setup.dsn, "DELETE FROM nettrades_job_run")
    queued = "SELECT payload FROM nettrades_job_run WHERE job = 'documents.read'"
    work(setup, "documents.unread")
    assert rows(setup.dsn, queued) == []  # it is too new
    execute(
        setup.dsn,
        "UPDATE nettrades_document SET changed_at = now() - interval '1 hour'",
    )
    work(setup, "documents.unread")
    work(setup, "documents.unread")
    assert rows(setup.dsn, queued) == [({"file_id": file_id},)]
    reader["away"] = False
    prepare(setup)
    work(setup, "documents.read", file_id=file_id)  # a second run changes nothing
    assert state(setup, mia, file_id).json()["parts"] == 1


def test_a_deleted_or_expired_document_is_not_found(setup, reader, engine):
    mia, _ = setup.person("mia", setup.default)
    lease = add(setup, mia, LEASE)
    menu = add(setup, mia, MENU, "menu.txt", keep_days=1)
    prepare(setup)
    count = (
        "SELECT (SELECT count(*) FROM nettrades_document),"
        " (SELECT count(*) FROM nettrades_document_part),"
        " (SELECT count(*) FROM nettrades_document_vector)"
    )
    assert rows(setup.dsn, count) == [(2, 2, 2)]
    assert setup.client.delete(f"/files/{lease}", headers=mia).status_code == 204
    assert rows(setup.dsn, count) == [(1, 1, 1)]
    assert state(setup, mia, lease).status_code == 404
    execute(
        setup.dsn,
        "UPDATE nettrades_file SET created_at = now() - interval '2 days',"
        " expires_at = now() - interval '1 second'",
    )
    assert ask(setup, mia, "canteen soup") == []  # before the clean-up
    setup.clean()
    assert rows(setup.dsn, count) == [(0, 0, 0)]
    assert menu


def test_nobody_finds_what_another_workspace_has(setup, reader, engine):
    mia, _ = setup.person("mia", setup.default)
    other = setup.workspace("Other")
    ben, _ = setup.person("ben", other)
    lease = add(setup, mia, LEASE)
    prepare(setup)
    assert ask(setup, ben, "rent") == ask(setup, ben, "rent", file_ids=[lease]) == []
    assert state(setup, ben, lease).status_code == 404
    named = ben | {"X-NETTRADES-Workspace": setup.default}
    r = setup.client.post("/documents/search", headers=named, json={"question": "rent"})
    assert r.status_code == 403
    service = SERVICE | {"X-NETTRADES-Workspace": setup.default}
    assert ask(setup, service, "rent")[0]["file_id"] == lease


def test_a_project_is_searched_by_meaning_too(setup, reader, engine, monkeypatch):
    """#281: the vectors know the project, with the index and without it."""
    mia, _ = setup.person("mia", setup.default)
    r = setup.client.post("/projects", headers=mia, json={"name": "Flats"})
    project = r.json()["project_id"]
    lease = add(setup, mia, LEASE, project=project)
    menu = add(setup, mia, MENU, "menu.txt")
    prepare(setup)
    for exact in (document_search.EXACT, 0):
        monkeypatch.setattr(document_search, "EXACT", exact)
        found = ask(setup, mia, "Wohnung kündigen", project=project)
        assert found[0]["file_id"] == lease and found[0]["similarity"] > 0.5
        found = ask(setup, mia, "Wohnung kündigen")
        assert {p["file_id"] for p in found} <= {menu}
    kept = "SELECT DISTINCT file_id, project_id FROM nettrades_document_vector"
    assert set(rows(setup.dsn, kept)) == {(lease, project), (menu, None)}


def test_the_database_holds_no_text_and_no_words(setup, reader, engine):
    mia, _ = setup.person("mia", setup.default)
    other = setup.workspace("Other")
    ben, _ = setup.person("ben", other)
    add(setup, mia, LEASE)
    add(setup, ben, LEASE)
    prepare(setup)
    stored = rows(setup.dsn, "SELECT sealed, words::text FROM nettrades_document_part")
    assert len(stored) == 2
    for sealed, words in stored:
        for word in ("tenant", "lease", "rent"):
            assert word.encode() not in bytes(sealed)
            assert word not in re.findall(r"[a-z]+", words.lower())
    # The same words look different in another workspace.
    mine, theirs = (set(w.split()) for _, w in stored)
    assert not mine & theirs


def test_the_index_for_large_workspaces_finds_the_same(
    setup, reader, engine, monkeypatch
):
    mia, _ = setup.person("mia", setup.default)
    lease = add(setup, mia, LEASE)
    for n in range(5):
        add(setup, mia, f"{MENU} {n}", f"menu{n}.txt")
    prepare(setup)
    exact = ask(setup, mia, "Wohnung kündigen", limit=1)
    monkeypatch.setattr(document_search, "EXACT", 0)
    assert ask(setup, mia, "Wohnung kündigen", limit=1) == exact
    assert exact[0]["file_id"] == lease


@pytest.mark.parametrize(
    "body", [{}, {"question": ""}, {"question": "a", "limit": 51}, {"question": "a", "x": 1}]
)  # fmt: skip
def test_a_wrong_question_is_refused(setup, body):
    mia, _ = setup.person("mia", setup.default)
    r = setup.client.post("/documents/search", headers=mia, json=body)
    assert r.status_code == 422


def test_a_question_of_signs_only_finds_nothing_by_words(setup, reader, engine):
    mia, _ = setup.person("mia", setup.default)
    embeddings.configure_from({})
    add(setup, mia, LEASE)
    prepare(setup)
    for question in ("' | & ! :* \\", "the of and", "?"):
        assert ask(setup, mia, question) == []


# ---- where the engine runs ---------------------------------------------------
def test_the_engine_is_alone_and_has_the_checked_model():
    compose = yaml.safe_load((ROOT / "deploy/docker/docker-compose.yaml").read_text())
    service = compose["services"]["embedder"]
    assert service["networks"] == ["embeddings"]
    assert compose["networks"]["embeddings"]["internal"] is True
    neighbours = {
        n for n, s in compose["services"].items() if "embeddings" in (s.get("networks") or [])
    }  # fmt: skip
    assert neighbours == {"embedder", "langgraph-server"}
    assert service["read_only"] and service["cap_drop"] == ["ALL"]
    assert service["user"] == "65534:65534"
    assert service["security_opt"] == ["no-new-privileges:true"]
    for name in ("ports", "labels", "env_file", "privileged", "secrets"):
        assert name not in service
    assert service["volumes"] == ["./dynamo-data/embedder:/model:ro"]
    # The file that the script gets, under a fixed SHA-256, is the one it opens.
    pinned = re.search(
        r"^embeddinggemma-2\|[^|]+\|([^|]+)\|\w{40}\|\w{40}\|\w{64}\|",
        (ROOT / "scripts/download-model.sh").read_text(),
        re.M,
    )
    assert f"MODEL=/model/{pinned[1]}" in service["environment"]
    # A passage has at most 1200 characters, and each text room for its share.
    command = service["command"][0]
    room = int(re.search(r"--ctx-size (\d+)", command)[1])
    at_once = int(re.search(r"--parallel (\d+)", command)[1])
    assert room // at_once >= 2048


# ---- the script that measures it ----------------------------------------------
def test_the_script_measures_a_coordinator(setup, reader, engine, tmp_path):
    """scripts/measure-document-search.py, asking the app itself."""
    spec = importlib.util.spec_from_file_location(
        "measure", ROOT / "scripts/measure-document-search.py"
    )
    measure = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(measure)
    mia, _ = setup.person("mia", setup.default)

    class Here(measure.Coordinator):
        def __init__(self, url, token, workspace, context):
            assert (url, token, workspace) == ("https://here", "secret", "w")

        def ask(self, method, path, body=None):
            how = {"json": body} if isinstance(body, dict) else {"content": body}
            r = setup.client.request(method, path, headers=mia, **how)
            assert r.status_code < 300, r.text
            if path.startswith("/files?"):
                prepare(setup)
            return r.json() if r.content else None

    asked = [(LEASE, ["rent", "Wohnung"]), (MENU, ["KX-4471", "holiday"])]
    paragraphs = [
        {"context": text, "qas": [{"question": q} for q in questions]}
        for text, questions in asked
    ]
    squad = tmp_path / "set.json"
    squad.write_text(json.dumps({"data": [{"paragraphs": paragraphs}]}))
    out = io.StringIO()
    with pytest.MonkeyPatch.context() as m, contextlib.redirect_stdout(out):
        m.setattr(measure, "Coordinator", Here)
        m.setattr(measure, "ThreadPoolExecutor", OneAfterTheOther)
        m.setenv("NETTRADES_TOKEN", "secret")
        m.setattr("sys.argv", ["x", "https://here", str(squad), "--workspace", "w"])
        assert measure.main() == 0
    assert "2 documents" in out.getvalue() and "4 questions" in out.getvalue()
    assert "recall@3  1.000" in out.getvalue()
    left = "SELECT count(*) FROM nettrades_document"
    assert rows(setup.dsn, left) == [(0,)]


class OneAfterTheOther:
    """The test's client can't be used by two threads."""

    def __init__(self, _):
        self.map = map

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass


def test_the_documents_of_a_workspace_are_listed(setup, reader, engine):
    research = setup.workspace()
    mia, _ = setup.person("mia", setup.default)
    rob, _ = setup.person("rob", research)
    lease = add(setup, mia, LEASE)
    bad = add(setup, mia, "broken", "old.doc.txt")
    prepare(setup)
    new = add(setup, mia, MENU, "menu.txt")
    add(setup, rob, LEASE, "theirs.txt")

    def listed(who, **asked):
        r = setup.client.get("/documents", headers=who, params=asked)
        assert r.status_code == 200, r.text
        return r.json()

    page = listed(mia)
    assert [(d["file_id"], d["state"]) for d in page["documents"]] == [
        (new, "waiting"),
        (bad, "failed"),
        (lease, "ready"),
    ]
    assert page["next"] is None
    assert page["documents"][1]["reason"] == "this document is damaged"
    last = page["documents"][2]
    assert (last["name"], last["size"], last["by_meaning"]) == (
        "lease.txt",
        len(LEASE),
        True,
    )
    assert last["created_by_name"] and last["created_at"]
    first = listed(mia, limit=1)
    assert first["next"] == new
    assert [d["file_id"] for d in listed(mia, before=new)["documents"]] == [bad, lease]
    assert [d["name"] for d in listed(rob)["documents"]] == ["theirs.txt"]
    # One from before documents were searched, and one that isn't a document.
    execute(setup.dsn, "DELETE FROM nettrades_document WHERE file_id = %s", lease)
    assert listed(mia)["documents"][2]["reason"] == "upload it again to find it"
