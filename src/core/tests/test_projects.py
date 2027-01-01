"""Projects inside a workspace (#281): projects.py, and what it changes for
files, documents, chats and answers.

With a real database, real encryption and the real app. The model is a fake that
remembers what it was sent. The most important rule is looked at from every side:
nobody but a project's members gets anything of it, from any address, from the
search, from an answer, or from the database itself."""

from __future__ import annotations

import json

import httpx
import psycopg
import pytest

import embeddings
import files
import placement
import projects
import tenancy
import test_conversations as chats
import test_document_search as documents_test
import test_files
import test_inference_api
from test_application_keys import SERVICE, execute, new_key, rows, run

coordinator = test_files.coordinator
setup = test_files.setup
reader = documents_test.reader
no_runner = documents_test.no_runner
before_the_app_starts = chats.before_the_app_starts

PLAN = {
    "name": "Harbour",
    "about": "The new harbour",
    "instructions": "We write to engineers.",
}
SECRET = "The harbour wall is 41 metres long. The builder is called Quillon."
OPEN = "The canteen of the harbour has lentil soup on Tuesday."


@pytest.fixture
def model(setup, monkeypatch):
    model = test_inference_api.Engine()
    test_inference_api.allow_chats_without_a_record(setup.dsn)
    monkeypatch.setattr(placement, "_transport", httpx.MockTransport(model))
    return model


@pytest.fixture(autouse=True)
def by_words_only(reader, monkeypatch):
    """The reader of documents is a stand-in, and there is no engine for
    vectors: which passages are found depends on the words alone."""
    monkeypatch.setattr(embeddings, "there", lambda: False)


@pytest.fixture
def mia(setup):
    return setup.person("mia", setup.default)


@pytest.fixture
def max_(setup):
    return setup.person("max", setup.default)


@pytest.fixture
def boss(setup):
    """An administrator of the organisation and of the workspace."""
    return setup.person("boss", setup.default, "admin", "admin")


def do(setup, who, method, path="", body=None, status=200):
    r = setup.client.request(method, f"/projects{path}", headers=who, json=body)
    assert r.status_code == status, (method, path, r.text)
    return r.json() if r.content else None


def start(setup, who, *members, **more):
    """A new project with these people in it."""
    one = do(setup, who, "POST", body={**PLAN, **more}, status=201)["project_id"]
    for pid in members:
        do(setup, who, "PUT", f"/{one}/members/{pid}", {"role": "member"}, 204)
    return one


def names(setup, who):
    return [p["name"] for p in do(setup, who, "GET")["projects"]]


def roles(setup, who, one):
    found = do(setup, who, "GET", f"/{one}/members")["members"]
    return {m["name"]: m["role"] for m in found}


def add(setup, who, text, **more):
    file_id = documents_test.add(setup, who, text, **more)
    documents_test.prepare(setup)
    return file_id


def ask(setup, who, question="How long is the harbour wall?", status=200, **about):
    body = {"messages": [{"role": "user", "content": question}], "nettrades": about}
    r = setup.client.post("/v1/chat/completions", headers=who, json=body)
    assert r.status_code == status, r.text
    return r.json()


def chat(setup, who, project=None, status=201):
    r = setup.client.post("/conversations", headers=who, json={"project": project})
    assert r.status_code == status, r.text
    return r.json().get("conversation_id")


def sent(model):
    return json.loads(model.requests[-1].content)["messages"]


def recorded(setup):
    return rows(
        setup.dsn,
        "SELECT action, detail - 'workspace_id', changed_by FROM nettrades_audit"
        " WHERE domain = 'project' ORDER BY entry",
    )


# -----------------------------------------------------------------------------
# Who is in it
# -----------------------------------------------------------------------------
def test_a_project_is_there_for_its_members_only(setup, mia, max_, boss):
    (hers, pid), (his, his_id) = mia, max_
    one = start(setup, hers)
    seen = do(setup, hers, "GET", f"/{one}")
    assert {k: seen[k] for k in PLAN} == PLAN
    assert (seen["role"], seen["version"]) == ("manager", 1)
    (listed,) = do(setup, hers, "GET")["projects"]
    assert listed["name"] == "Harbour" and "instructions" not in listed

    # To everybody else it doesn't exist, also to an administrator.
    for who in (his, boss[0]):
        assert names(setup, who) == []
        for method, path, body in (
            ("GET", "", None),
            ("PUT", "", {**PLAN, "version": 1}),
            ("DELETE", "", None),
            ("GET", "/members", None),
            ("GET", "/people", None),
            ("PUT", f"/members/{his_id}", {"role": "manager"}),
            ("DELETE", f"/members/{pid}", None),
        ):
            do(setup, who, method, f"/{one}{path}", body, 404)

    found = do(setup, hers, "GET", f"/{one}/people?text=MA")["people"]
    assert [p["name"] for p in found] == ["max"]
    do(setup, hers, "PUT", f"/{one}/members/{his_id}", {"role": "member"}, 204)
    assert names(setup, his) == ["Harbour"]
    assert roles(setup, his, one) == {"mia": "manager", "max": "member"}
    assert do(setup, hers, "GET", f"/{one}/people?text=ma")["people"] == []
    # A member uses it and doesn't change it.
    do(setup, his, "PUT", f"/{one}", {**PLAN, "version": 1}, 403)
    do(setup, his, "DELETE", f"/{one}", status=403)
    do(setup, his, "GET", f"/{one}/people", status=403)
    do(setup, his, "PUT", f"/{one}/members/{his_id}", {"role": "manager"}, 403)
    do(setup, his, "DELETE", f"/{one}/members/{pid}", status=403)
    do(setup, his, "DELETE", f"/{one}/members/{his_id}", status=204)  # he leaves
    do(setup, his, "GET", f"/{one}", status=404)
    assert recorded(setup) == [
        ("create", {}, pid),
        ("put_member", {"principal_id": his_id, "role": "member", "previous": None}, pid),
        ("remove_member", {"principal_id": his_id, "previous": "member"}, his_id),
    ]  # fmt: skip


def test_services_and_keys_have_no_projects(setup, model, mia):
    hers, _ = mia
    one = start(setup, hers)
    file_id = add(setup, hers, SECRET, project=one)
    service = SERVICE | {"X-NETTRADES-Workspace": setup.default}
    key = new_key(setup.client, hers, scopes=["inference"])["key"]
    key = {"Authorization": f"Bearer {key}"}
    for who in (service, key):
        assert setup.client.get("/projects", headers=who).status_code in (401, 403)
        body = {
            "messages": [{"role": "user", "content": "Hello?"}],
            "nettrades": {"project": one},
        }
        r = setup.client.post("/v1/chat/completions", headers=who, json=body)
        assert r.status_code == 403, r.text
        assert r.json()["error"]["code"] == "project_not_allowed"
    assert model.requests == []
    # A service works with the workspace's files, and with none of a project.
    get = setup.client.get
    assert get("/files", headers=service).json()["files"] == []
    assert get(f"/files?project={one}", headers=service).status_code == 404
    assert get(f"/files/{file_id}/content", headers=service).status_code == 404
    assert setup.client.delete(f"/files/{file_id}", headers=service).status_code == 404
    assert documents_test.ask(setup, service, "harbour wall") == []


def test_a_project_always_has_a_manager(setup, mia, max_):
    (hers, pid), (his, his_id) = mia, max_
    one = start(setup, hers, his_id)
    do(setup, hers, "DELETE", f"/{one}/members/{pid}", status=409)
    do(setup, hers, "PUT", f"/{one}/members/{pid}", {"role": "member"}, 409)
    do(setup, hers, "PUT", f"/{one}/members/{his_id}", {"role": "manager"}, 204)
    do(setup, hers, "DELETE", f"/{one}/members/{pid}", status=204)
    assert roles(setup, his, one) == {"max": "manager"}


def test_only_people_of_the_workspace_and_no_longer_than_that(setup, mia, max_):
    (hers, pid), (his, his_id) = mia, max_
    _, elsewhere = setup.person("eve", setup.workspace())
    one = start(setup, hers, his_id)
    file_id = add(setup, hers, SECRET, project=one)
    for who in (elsewhere, tenancy.new_id("prn"), "nobody"):
        do(setup, hers, "PUT", f"/{one}/members/{who}", {"role": "member"}, 422)
    # Whoever leaves the workspace leaves the project, and coming back to the
    # workspace doesn't bring them back into it.
    run(
        setup.dsn,
        lambda p: tenancy.remove_member(p, setup.default, his_id, changed_by="t"),
    )
    assert roles(setup, hers, one) == {"mia": "manager"}
    setup.join(his_id, setup.default)
    do(setup, his, "GET", f"/{one}", status=404)
    assert setup.client.get(f"/files/{file_id}", headers=his).status_code == 404


def test_an_administrator_helps_a_project_without_a_manager(setup, mia, max_, boss):
    (hers, pid), (his, his_id), (chief, _) = mia, max_, boss
    one, other = start(setup, hers, his_id), start(setup, his, name="Bridge")
    alone = "/without-manager"
    do(setup, hers, "GET", alone, status=403)
    assert do(setup, chief, "GET", alone)["projects"] == []
    execute(
        setup.dsn,
        "UPDATE nettrades_principal SET disabled_at = now(), disabled_by = 't',"
        " disabled_reason = 't' WHERE principal_id = %s",
        pid,
    )
    (found,) = do(setup, chief, "GET", alone)["projects"]
    assert (found["project_id"], found["name"], found["members"]) == (one, "Harbour", 2)
    assert set(found) == {"project_id", "name", "created_at", "members"}
    # They name a manager, and see nothing that is in it.
    do(setup, chief, "GET", f"/{one}", status=404)
    do(setup, chief, "PUT", f"/{other}/members/{his_id}", {"role": "member"}, 404)
    do(setup, his, "PUT", f"/{one}/members/{his_id}", {"role": "manager"}, 403)
    do(setup, chief, "PUT", f"/{one}/members/{his_id}", {"role": "manager"}, 204)
    assert do(setup, chief, "GET", alone)["projects"] == []
    do(setup, chief, "DELETE", f"/{one}", status=404)
    do(setup, his, "GET", f"/{one}")


# -----------------------------------------------------------------------------
# What it says
# -----------------------------------------------------------------------------
def test_nobody_overwrites_what_they_have_not_seen(setup, mia):
    hers, _ = mia
    one = start(setup, hers)
    new = {**PLAN, "name": "  Big \n harbour ", "version": 1}
    assert do(setup, hers, "PUT", f"/{one}", new)["version"] == 2
    do(setup, hers, "PUT", f"/{one}", new, 409)
    seen = do(setup, hers, "GET", f"/{one}")
    assert (seen["name"], seen["version"]) == ("Big harbour", 2)


@pytest.mark.parametrize(
    "wrong",
    [
        {"name": " "},
        {"name": "x" * 81},
        {"about": "x" * 301},
        {"instructions": "x" * 20_001},
        {"instructions": "a\0b"},
        {"more": 1},
    ],
)
def test_what_is_refused(setup, mia, wrong):
    do(setup, mia[0], "POST", body={**PLAN, **wrong}, status=422)
    assert names(setup, mia[0]) == []


def test_the_database_holds_nothing_readable(setup, mia):
    one = start(setup, mia[0])
    ((kept,),) = rows(setup.dsn, "SELECT sealed FROM nettrades_project")
    for text in PLAN.values():
        assert text.encode() not in bytes(kept)
    # What is moved to another project doesn't open there.
    other = start(setup, mia[0], name="Bridge")
    execute(
        setup.dsn,
        "UPDATE nettrades_project SET sealed = %s WHERE project_id = %s",
        bytes(kept),
        other,
    )
    do(setup, mia[0], "GET", f"/{other}", status=500)
    do(setup, mia[0], "GET", f"/{one}")


def test_the_pages_of_the_list(setup, mia):
    made = [start(setup, mia[0], name=f"P{n}") for n in range(5)]
    seen, before = [], ""
    while before is not None:
        page = do(setup, mia[0], "GET", f"?limit=2{before and '&before=' + before}")
        seen += [p["project_id"] for p in page["projects"]]
        before = page["next"]
    assert seen == sorted(made, reverse=True)
    do(setup, mia[0], "GET", "?before=x", status=422)


def test_there_is_a_limit_to_everything(setup, mia, max_, monkeypatch):
    (hers, _), (_, his_id) = mia, max_
    one = start(setup, hers)
    monkeypatch.setattr(projects, "MAX_MINE", 1)
    do(setup, hers, "POST", body=PLAN, status=409)
    monkeypatch.setattr(projects, "MAX_MEMBERS", 1)
    do(setup, hers, "PUT", f"/{one}/members/{his_id}", {"role": "member"}, 409)
    monkeypatch.setattr(files, "MAX_IN_PROJECT", 1)
    assert setup.upload(hers, project=one).status_code == 201
    assert setup.upload(hers, project=one).status_code == 409
    assert setup.upload(hers).status_code == 201  # the workspace has none


# -----------------------------------------------------------------------------
# Its documents
# -----------------------------------------------------------------------------
def test_nobody_else_gets_a_document_of_a_project(setup, mia, max_, boss):
    (hers, _), (his, his_id) = mia, max_
    one = start(setup, hers)
    hidden = add(setup, hers, SECRET, name="wall.txt", project=one)
    known = add(setup, hers, OPEN, name="menu.txt")
    get = setup.client.get

    for who in (his, boss[0]):
        listed = get("/files", headers=who).json()["files"]
        assert [f["file_id"] for f in listed] == [known]
        listed = get("/documents", headers=who).json()["documents"]
        assert [f["file_id"] for f in listed] == [known]
        for path in (
            f"/files/{hidden}",
            f"/files/{hidden}/content",
            f"/documents/{hidden}",
            f"/files?project={one}",
            f"/documents?project={one}",
        ):
            assert get(path, headers=who).status_code == 404, path
        r = setup.client.delete(f"/files/{hidden}", headers=who)
        assert r.status_code == 404
        r = setup.upload(who, project=one)
        assert r.status_code == 404, r.text
        found = documents_test.ask(setup, who, "How long is the harbour wall?")
        assert {p["file_id"] for p in found} == {known}
        named = documents_test.ask(setup, who, "harbour wall", file_ids=[hidden])
        assert named == []
        r = setup.client.post(
            "/documents/search", headers=who, json={"question": "wall", "project": one}
        )
        assert r.status_code == 404

    # Its members get it from the same addresses. The workspace's list and
    # search are the same for them as for all others.
    do(setup, hers, "PUT", f"/{one}/members/{his_id}", {"role": "member"}, 204)
    assert get(f"/files/{hidden}/content", headers=his).content == SECRET.encode()
    (listed,) = get(f"/documents?project={one}", headers=his).json()["documents"]
    assert (listed["name"], listed["state"]) == ("wall.txt", "ready")
    assert [f["file_id"] for f in get("/files", headers=his).json()["files"]] == [known]
    found = documents_test.ask(setup, his, "harbour wall")
    assert {p["file_id"] for p in found} == {known}
    found = documents_test.ask(setup, his, "harbour wall", project=one)
    assert {p["file_id"] for p in found} == {hidden, known}


def test_the_database_itself_keeps_projects_apart(setup, mia, max_):
    """Whatever the code asks for: without the right person, there is no row."""
    (hers, pid), (_, his_id) = mia, max_
    one = start(setup, hers)
    hidden = add(setup, hers, SECRET, project=one)
    counted = "SELECT count(*) FROM {} WHERE project_id = '" + one + "'"
    tables = (
        "nettrades_file",
        "nettrades_document",
        "nettrades_document_part",
        "nettrades_project",
        "nettrades_project_member",
    )

    async def seen(pool, person):
        async with pool.connection() as conn, conn.transaction():
            await conn.execute("SET LOCAL ROLE nettrades_workspace_scope")
            for name, value in (("workspace", setup.default), ("principal", person)):
                await conn.execute(
                    "SELECT set_config(%s, %s, true)", (f"nettrades.{name}_id", value)
                )
            result = []
            for table in tables:
                row = await (await conn.execute(counted.format(table))).fetchone()
                result.append(row[0])
            return result

    assert run(setup.dsn, lambda p: seen(p, pid)) == [1] * 5
    for other in (his_id, "", None):
        assert run(setup.dsn, lambda p: seen(p, other)) == [0] * 5

    async def put(pool):
        async with pool.connection() as conn, conn.transaction():
            async with tenancy.person_scope(conn, his_id):
                async with tenancy.workspace_scope(conn, setup.default):
                    await conn.execute(
                        "INSERT INTO nettrades_document (file_id, workspace_id,"
                        " project_id) VALUES (%s, %s, %s)",
                        (hidden, setup.default, one),
                    )

    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        run(setup.dsn, put)


def test_who_deletes_a_document_of_a_project(setup, mia, max_, boss):
    (hers, _), (his, his_id), (chief, chief_id) = mia, max_, boss
    one = start(setup, hers, his_id, chief_id)
    own, others = add(setup, his, SECRET, project=one), add(
        setup, hers, OPEN, project=one
    )

    def delete(who, file_id):
        return setup.client.delete(f"/files/{file_id}", headers=who).status_code

    # The workspace's administrator is one member of many here.
    assert delete(his, others) == delete(chief, others) == delete(chief, own) == 403
    assert delete(hers, own) == delete(hers, others) == 204
    assert documents_test.ask(setup, hers, "harbour wall", project=one) == []


def test_an_upload_ends_when_the_person_is_taken_out(setup, mia, max_):
    (hers, _), (_, his_id) = mia, max_
    one = start(setup, hers, his_id)

    async def source():
        yield b"The first half. " * 70_000
        execute(
            setup.dsn,
            "DELETE FROM nettrades_project_member WHERE principal_id = %s",
            his_id,
        )
        yield b"The second half."

    async def go(pool):
        await setup.store.put(
            pool, setup.default, "document", "a.txt", source(), by=his_id,
            person=his_id, project_id=one,
        )  # fmt: skip

    with pytest.raises(files.Unavailable):
        run(setup.dsn, go)
    assert rows(setup.dsn, "SELECT count(*) FROM nettrades_file") == [(0,)]
    assert setup.on_disk() == []


def test_an_assistant_never_names_a_document_of_a_project(setup, mia):
    hers, _ = mia
    hidden = add(setup, hers, SECRET, project=start(setup, hers))
    body = {
        "name": "Helper",
        "instructions": "Help",
        "documents": {"file_ids": [hidden]},
    }
    r = setup.client.post("/studio/assistants", headers=hers, json=body)
    assert r.status_code == 422, r.text


# -----------------------------------------------------------------------------
# In an answer
# -----------------------------------------------------------------------------
def test_a_question_in_a_project_has_its_instructions_and_documents(setup, model, mia):
    hers, _ = mia
    one = start(setup, hers)
    hidden = add(setup, hers, SECRET, name="wall.txt", project=one)
    known = add(setup, hers, OPEN, name="menu.txt")
    said = ask(setup, hers, project=one)["nettrades"]
    assert said["project"] == {"id": one, "name": "Harbour"}
    assert [s["file_id"] for s in said["sources"]] == [hidden]
    system, question = sent(model)
    assert system["content"].startswith(PLAN["instructions"])
    assert "answer without them" in system["content"]
    assert "41 metres" in question["content"] and "soup" not in question["content"]
    assert "nettrades" not in json.loads(model.requests[-1].content)

    # The workspace's documents too, when the question asks for them, or only
    # certain ones besides the project's.
    for more in ({}, {"file_ids": [known]}):
        said = ask(setup, hers, project=one, documents=more)["nettrades"]
        assert {s["file_id"] for s in said["sources"]} == {hidden, known}

    # A question that has nothing to do with them goes as it is.
    said = ask(setup, hers, "Zxqv?", project=one)["nettrades"]
    assert "sources" not in said or said["sources"] == []
    assert sent(model)[-1]["content"] == "Zxqv?"
    # And outside the project the answer knows nothing of it.
    said = ask(setup, hers, documents={})["nettrades"]
    assert [s["file_id"] for s in said["sources"]] == [known]


def test_an_answer_never_has_what_the_person_may_not_read(setup, model, mia, max_):
    (hers, _), (his, his_id) = mia, max_
    one = start(setup, hers)
    hidden = add(setup, hers, SECRET, project=one)
    r = ask(setup, his, status=404, project=one)
    assert r["error"]["code"] == "project_not_found" and model.requests == []
    said = ask(setup, his, documents={"file_ids": [hidden]})["nettrades"]
    assert said["sources"] == [] and "41 metres" not in str(sent(model))
    # From the moment that he is taken out.
    do(setup, hers, "PUT", f"/{one}/members/{his_id}", {"role": "member"}, 204)
    assert ask(setup, his, project=one)["nettrades"]["sources"]
    do(setup, hers, "DELETE", f"/{one}/members/{his_id}", status=204)
    ask(setup, his, status=404, project=one)


def test_a_chat_of_a_project_stays_with_its_person(setup, model, mia, max_):
    (hers, _), (his, his_id) = mia, max_
    one, other = start(setup, hers, his_id), start(setup, hers, name="Bridge")
    add(setup, hers, SECRET, project=one)
    c = chat(setup, his, one)
    said = ask(setup, his, conversation={"id": c})["nettrades"]
    assert said["project"]["id"] == one and said["sources"]
    chat(setup, his, other, status=404)
    chat(setup, his, "prj_nonsense", status=404)

    def listed(who, **asked):
        r = setup.client.get("/conversations", headers=who, params=asked).json()
        return [(x["conversation_id"], x["project_id"]) for x in r["conversations"]]

    assert listed(his) == listed(his, project=one) == [(c, one)]
    assert listed(his, project=other) == []
    # The project is shared, the chat is not: not even its manager sees it.
    assert listed(hers, project=one) == []
    r = setup.client.get(f"/conversations/{c}", headers=hers)
    assert r.status_code == 404
    # A program can't take a chat into another project by naming one.
    mine = chat(setup, hers, one)
    r = ask(setup, hers, status=422, conversation={"id": mine}, project=other)
    assert "isn't in that project" in r["error"]["message"]

    # Out of the project he still reads what he wrote, and goes on without it.
    do(setup, hers, "DELETE", f"/{one}/members/{his_id}", status=204)
    asked = len(model.requests)
    r = ask(setup, his, status=404, conversation={"id": c, "parent": 2})
    assert "Take the chat out of the project" in r["error"]["message"]
    assert len(model.requests) == asked
    assert setup.client.get(f"/conversations/{c}", headers=his).json()["messages"]
    path = f"/conversations/{c}/project"
    r = setup.client.put(path, headers=his, json={"project": other})
    assert r.status_code == 404
    r = setup.client.put(path, headers=hers, json={"project": None})
    assert r.status_code == 404  # it isn't hers
    r = setup.client.put(path, headers=his, json={"project": None})
    assert r.status_code == 204, r.text
    said = ask(setup, his, "And now?", conversation={"id": c, "parent": 2})
    assert "project" not in said["nettrades"] and "sources" not in said["nettrades"]


def test_a_deleted_project_is_gone_and_the_chats_stay(setup, model, mia, max_):
    (hers, pid), (his, his_id) = mia, max_
    one = start(setup, hers, his_id)
    hidden = add(setup, hers, SECRET, project=one)
    c = chat(setup, his, one)
    ask(setup, his, conversation={"id": c})
    do(setup, hers, "DELETE", f"/{one}", status=204)
    for who in (hers, his):
        assert names(setup, who) == []
        do(setup, who, "GET", f"/{one}", status=404)
        r = setup.client.get(f"/files/{hidden}/content", headers=who)
        assert r.status_code == 404
    assert rows(setup.dsn, "SELECT count(*) FROM nettrades_document_part") == [(0,)]
    kept = "SELECT sealed, deleted_at IS NOT NULL FROM nettrades_project"
    assert rows(setup.dsn, kept) == [(None, True)]
    assert recorded(setup)[-1] == ("delete", {"files": 1}, pid)
    action, target, detail, by = setup.records()[-1]
    assert (action, target, by) == ("delete", hidden, pid)
    assert detail["project_id"] == one
    assert setup.client.get(f"/conversations/{c}", headers=his).json()["messages"]
    ask(setup, his, status=404, conversation={"id": c, "parent": 2})
    # The content goes from the disk as that of every deleted file.
    execute(setup.dsn, "UPDATE nettrades_file SET deleted_at = now() - interval '99 days'")  # fmt: skip
    setup.clean()
    assert setup.on_disk() == []


def test_an_older_coordinator_does_not_show_a_projects_files(setup, mia):
    """During an update two versions run side by side. The older one names no
    person to the database, and doesn't know projects."""
    hers, _ = mia
    one = start(setup, hers)
    add(setup, hers, SECRET, project=one)

    async def as_before(pool):
        async with pool.connection() as conn, conn.transaction():
            async with tenancy.workspace_scope(conn, setup.default):
                cur = await conn.execute(
                    "SELECT file_id FROM nettrades_file WHERE state = 'ready'"
                )
                return await cur.fetchall()

    assert run(setup.dsn, as_before) == []
