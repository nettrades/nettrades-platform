"""#272: somebody who is signed in uses the chat's routes as themselves.

Covered here, with a real database and the real app:
  - /v1/chat/completions, /v1/models and /runs take the person's access token;
    the record names the person and the workspace;
  - the workspace: the named one, the only one, or the default one, never one
    that the person is no member of; its rule for the models counts;
  - who was not invited, or whose account is closed, gets nothing;
  - a token opens no other route of the agents.
"""

from __future__ import annotations

import pytest

import tenancy
import test_inference_api as api
from identity import principals
from routes import threads
from test_application_keys import SERVICE, execute
from test_inference_api import rows, run, token

coordinator, settings = api.coordinator, api.settings
QUESTION = {"model": "qwen3-0.6b", "messages": [{"role": "user", "content": "Hello"}]}
WORKSPACE = "X-NETTRADES-Workspace"


def invite(dsn, name):
    run(
        dsn,
        lambda p: principals.create_invitation(
            p, f"{name}@example.org", "member", invited_by="t"
        ),
    )
    return {"Authorization": f"Bearer {token(name)}"}


@pytest.fixture
def people(coordinator):
    client, dsn, _ = coordinator
    mia = invite(dsn, "mia")
    mia_id = client.get("/identity/me", headers=mia).json()["principal_id"]
    default = run(dsn, tenancy.get_tenant)["default_workspace_id"]
    other = run(
        dsn, lambda p: tenancy.create_workspace(p, "Research", changed_by="t")
    )  # fmt: skip
    # The questions here belong to no conversation.
    api.allow_chats_without_a_record(dsn)
    return client, dsn, mia, mia_id, default, other["workspace_id"]


def join(dsn, pid, workspace):
    run(
        dsn, lambda p: tenancy.add_member(p, workspace, pid, "member", changed_by="t")
    )  # fmt: skip


def ask(client, headers, workspace=None):
    more = {WORKSPACE: workspace} if workspace else {}
    return client.post("/v1/chat/completions", headers=headers | more, json=QUESTION)


def test_the_answer_and_the_record_are_the_persons(people):
    client, dsn, mia, mia_id, default, _ = people
    r = ask(client, mia)
    assert r.status_code == 200, r.text
    found = rows(
        dsn,
        "SELECT principal_id, workspace_id, key_id FROM nettrades_inference_request",
    )
    assert found == [(mia_id, default, None)]
    assert client.get("/v1/models", headers=mia).status_code == 200
    # The answer names its record, so the person can say whether it helped.
    path = f"/ratings/answers/{r.headers['X-Request-Id']}"
    assert client.put(path, headers=mia, json={"helpful": True}).status_code == 204
    model = rows(dsn, "SELECT model, workspace_id FROM nettrades_answer_rating")
    assert model == [(r.json()["model"], default)]


def test_the_first_request_of_an_invited_person_can_be_a_question(people):
    client, dsn, *_ = people
    assert ask(client, invite(dsn, "new")).status_code == 200


def test_which_workspace_it_is(people):
    client, dsn, mia, mia_id, default, other = people

    def last():
        return rows(
            dsn,
            "SELECT workspace_id FROM nettrades_inference_request"
            " ORDER BY created_at DESC LIMIT 1",
        )[0][0]

    assert ask(client, mia, other).status_code == 403  # no member yet
    assert ask(client, mia, "nonsense").status_code == 403
    join(dsn, mia_id, other)
    assert ask(client, mia, other).status_code == 200 and last() == other
    assert ask(client, mia).status_code == 200 and last() == default
    leave = "DELETE FROM nettrades_workspace_membership WHERE workspace_id = %s"
    third = run(dsn, lambda p: tenancy.create_workspace(p, "Law", changed_by="t"))
    join(dsn, mia_id, third["workspace_id"])
    execute(dsn, leave, default)
    r = ask(client, mia)
    assert r.status_code == 400 and WORKSPACE in r.json()["detail"]
    execute(dsn, leave, third["workspace_id"])
    assert ask(client, mia).status_code == 200 and last() == other
    execute(dsn, leave, other)
    assert ask(client, mia).status_code == 403


def test_the_rule_of_the_workspace_counts(people):
    client, dsn, mia, mia_id, _, other = people
    join(dsn, mia_id, other)
    r = client.put(
        f"/model-rules/{other}?version=0&even_if_not_served=true",
        headers=SERVICE,
        json={
            "choice": "fixed",
            "models": ["acme@v3"],
            "default_model": None,
            "other_models": "refuse",
            "temperature": None,
            "seed": None,
        },
    )
    assert r.status_code == 200, r.text
    r = ask(client, mia, other)
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "model_not_allowed"
    assert ask(client, mia).status_code == 200


def test_who_gets_nothing(people):
    client, dsn, mia, mia_id, *_ = people
    stranger = {"Authorization": f"Bearer {token('eve')}"}
    assert ask(client, stranger).status_code == 403
    assert ask(client, {"Authorization": "Bearer a.b.c"}).status_code == 401
    execute(
        dsn,
        "UPDATE nettrades_principal SET disabled_at = now() WHERE principal_id = %s",
        mia_id,
    )
    assert ask(client, mia).status_code == 401
    assert rows(dsn, "SELECT count(*) FROM nettrades_inference_request") == [(0,)]


def test_the_agents_are_asked_in_the_persons_workspace(people, monkeypatch):
    client, _, mia, _, default, _ = people
    seen = []

    async def supervisor(graph, state, config=None):
        seen.append(state["workspace_id"])
        return {"analysis": "Done."}

    monkeypatch.setattr(threads, "invoke_supervisor_with_retry", supervisor)
    monkeypatch.setattr(threads, "get_graph", lambda app: object())
    body = {"messages": QUESTION["messages"]}
    r = client.post("/runs", headers=mia, json=body)
    assert r.status_code == 200, r.text
    assert r.json()["messages"][0]["content"] == "Done." and seen == [default]
    # The rest of the agents' API is for programs.
    for method, path in (
        ("POST", "/invoke"),
        ("POST", "/threads"),
        ("GET", "/threads/x/state"),
        ("POST", "/threads/x/runs"),
        ("GET", "/assistants"),
    ):
        assert client.request(method, path, headers=mia, json={}).status_code == 401
