"""What people do with the platform, from beginning to end.

Each test is one use case: who wants what, and how they can tell that they have
it. Two people take part. "person" is the first administrator, "colleague" is a
member whom the administrator invited.

LOOK FOR: what the OTHER person sees. A platform for many people keeps its
promises there, not on the page of the one who made the change.
"""

# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial

from __future__ import annotations

import json
import time
import uuid
from urllib.parse import quote

import pytest
from persons import ADMIN, ask, conversation, invite, pieces

pytestmark = [pytest.mark.on_host, pytest.mark.changes_data]

EXPERTS = "/ui/experts"
KEYS = "/ui/keys/application-keys"
CONVERSATIONS = "/ui/conversations/conversations"
RULE = {
    "choice": "any",
    "models": [],
    "default_model": None,
    "other_models": "refuse",
    "temperature": None,
    "seed": None,
}


def _until(what, seconds=90):
    """what() as soon as it is something; the platform does some work later."""
    end = time.monotonic() + seconds
    while not (found := what()):
        assert time.monotonic() < end, f"nothing after {seconds} seconds"
        time.sleep(2)
    return found


def _good(answer, *codes):
    assert answer.status in (codes or (200, 201, 202, 204)), answer.text[:300]
    return answer


def _me(target, browser):
    return _good(ask(target, browser, "GET", f"{EXPERTS}/identity/me")).json()


def _in(workspace_id):
    return {"X-NETTRADES-Workspace": workspace_id}


@pytest.fixture(scope="module")
def shared(target, colleague):
    """The workspace that both people are in."""
    (workspace_id,) = _me(target, colleague.browser)["workspaces"]
    return workspace_id


@pytest.fixture(scope="module")
def private(target, person):
    """A workspace that only the administrator is in."""
    name = f"acceptance {uuid.uuid4().hex[:8]}"
    made = _good(ask(target, person, "POST", f"{ADMIN}/workspaces", {"name": name}))
    number = made.json()["workspace_id"]
    member = (
        f"{ADMIN}/workspaces/{number}/members/{_me(target, person)['principal_id']}"
    )
    _good(ask(target, person, "PUT", member, {"role": "admin"}))
    yield number
    _good(ask(target, person, "POST", f"{ADMIN}/workspaces/{number}/archive", {}))


def _question(target, browser, text, workspace_id):
    """Asks a model; returns the ID of the conversation and of the request."""
    number = conversation(target, browser, _in(workspace_id))
    body = {
        "messages": [{"role": "user", "content": text}],
        "conversation": {"id": number, "parent": 0},
    }
    answer = ask(
        target, browser, "POST", "/ui/chat", body, headers=_in(workspace_id), timeout=300
    )  # fmt: skip
    assert pieces(_good(answer))
    return number, answer.headers["x-request-id"]


# -----------------------------------------------------------------------------
# Ask Someone: a good answer is found again
# -----------------------------------------------------------------------------
@pytest.mark.scenario("use.ask-an-expert")
def test_an_expert_answers_and_the_answer_is_found_again(
    target, person, colleague, shared
):
    word = uuid.uuid4().hex[:8]
    fields = f"{ADMIN}/review-fields"
    made = _good(ask(target, person, "POST", fields, {"name": f"Garden {word}"}))
    field = made.json()["field_id"]
    reviewer = f"{fields}/{field}/reviewers/{colleague.principal_id}"
    _good(ask(target, person, "PUT", reviewer))

    question = f"Which greenhouse {word} window has to stay closed in winter?"
    asked = _good(
        ask(
            target, person, "POST", f"{EXPERTS}/reviews",
            {"field_id": field, "question": question, "share": True},
            headers=_in(shared),
        )
    ).json()  # fmt: skip
    one = f"{EXPERTS}/reviews/{asked['item_id']}"

    def given():
        found = ask(
            target, colleague.browser, "GET", f"{EXPERTS}/reviews?list=assigned"
        )
        return asked["item_id"] in found.text

    _until(given)
    news = ask(target, colleague.browser, "GET", "/ui/notifications?unread_only=true")
    assert "review_asked" in news.text, "the expert was not told"

    said = f"The north window of greenhouse {word}, because the water pipe is there."
    answer = {"verdict": "answer", "answer": said}
    _good(ask(target, colleague.browser, "POST", f"{one}/answer", answer))
    assert _good(ask(target, person, "GET", one)).json()["answer"] == said
    news = ask(target, person, "GET", "/ui/notifications?unread_only=true")
    assert "review_answered" in news.text, "who asked was not told"
    rating = f"{EXPERTS}/ratings/reviews/{asked['item_id']}"
    _good(ask(target, person, "PUT", rating, {"helpful": True}))

    # Somebody else asks nearly the same, in other words
    again = {"question": f"In winter, which window of greenhouse {word} stays closed?"}
    search = f"{EXPERTS}/knowledge/search"

    def found():
        r = ask(target, colleague.browser, "POST", search, again, headers=_in(shared))
        return [f["answer"] for f in _good(r).json()["found"]]

    assert said in _until(found)
    _good(ask(target, person, "DELETE", f"{fields}/{field}"))


# -----------------------------------------------------------------------------
# Everybody sees only what is theirs
# -----------------------------------------------------------------------------
@pytest.mark.scenario("use.kept-apart")
def test_a_workspace_is_closed_for_everybody_else(target, person, colleague, private):
    name = f"plan {uuid.uuid4().hex[:8]}.txt"
    listed = "/ui/documents/documents"
    octets = {"Content-Type": "application/octet-stream"}
    sent = ask(
        target, person, "PUT", f"/ui/documents/upload?name={quote(name)}",
        b"The plan for the garden.", headers={**_in(private), **octets},
    )  # fmt: skip
    file = _good(sent).json()["file_id"]
    mine = _good(ask(target, person, "GET", listed, headers=_in(private)))
    assert name in mine.text

    other = colleague.browser
    assert ask(target, other, "GET", listed, headers=_in(private)).status == 403
    assert name not in _good(ask(target, other, "GET", listed)).text
    content = f"/ui/documents/content/{file}"
    for workspace in ("", f"?workspace={private}"):
        assert ask(target, other, "GET", content + workspace).status in (403, 404)


@pytest.mark.scenario("use.kept-apart")
def test_conversations_belong_to_one_person(target, person, colleague, shared):
    word = f"tulip{uuid.uuid4().hex[:8]}"
    number, _ = _question(target, colleague.browser, f"Say {word}.", shared)
    mine = _good(ask(target, colleague.browser, "GET", f"{CONVERSATIONS}/download"))
    assert word in mine.text, "a download has everything of one's own"
    # Not even an administrator, without a permission that others can see
    assert ask(target, person, "GET", f"{CONVERSATIONS}/{number}").status == 404
    theirs = _good(ask(target, person, "GET", f"{CONVERSATIONS}/download"))
    assert word not in theirs.text


@pytest.mark.scenario("use.kept-apart")
def test_a_department_opens_its_workspace_and_closes_it(
    target, person, colleague, private
):
    listed = "/ui/documents/documents"

    def opened():
        return ask(target, colleague.browser, "GET", listed, headers=_in(private))

    assert opened().status == 403
    name = {"name": f"department {uuid.uuid4().hex[:8]}"}
    group = _good(ask(target, person, "POST", f"{ADMIN}/groups", name)).json()
    one = f"{ADMIN}/groups/{group['group_id']}"
    of = f"{ADMIN}/identity/people/{colleague.principal_id}"
    try:
        _good(ask(target, person, "PUT", f"{one}/workspaces/{private}", {}))
        joined = {"groups": [group["group_id"]]}
        _good(ask(target, person, "PUT", f"{of}/groups", joined))
        _good(opened())
        said = _good(ask(target, person, "GET", f"{of}/access")).json()["workspaces"]
        (why,) = [w for w in said if w["workspace_id"] == private]
        assert why["groups"] == [name["name"]] and not why["directly"]
        # Another department: the way in closes with the same change.
        _good(ask(target, person, "PUT", f"{of}/groups", {"groups": []}))
        assert opened().status == 403
    finally:
        _good(ask(target, person, "DELETE", one))


@pytest.mark.scenario("use.kept-apart")
def test_a_member_does_not_administer(target, colleague):
    for path in ("settings", "audit", "identity/people", "usage", "model-rules"):
        answer = ask(target, colleague.browser, "GET", f"{ADMIN}/{path}")
        assert answer.status == 403, path


# -----------------------------------------------------------------------------
# The administrator decides, and can show what was decided
# -----------------------------------------------------------------------------
@pytest.mark.scenario("use.settings")
def test_a_setting_reaches_people_and_is_recorded(target, person, colleague):
    setting = f"{ADMIN}/settings/keys.people_may_make"
    body = {"name": "acceptance", "scopes": ["models:read"]}
    key = _good(ask(target, colleague.browser, "POST", KEYS, body)).json()["key_id"]
    _good(ask(target, colleague.browser, "POST", f"{KEYS}/{key}/revoke", {}))
    try:
        _good(ask(target, person, "PUT", setting, {"value": 0}))
        _until(lambda: ask(target, colleague.browser, "POST", KEYS, body).status == 403)
    finally:
        _good(ask(target, person, "PUT", setting, {"value": None}))
    changes = ask(target, person, "GET", f"{ADMIN}/audit?domain=setting&limit=5")
    recorded = _good(changes).json()["changes"]
    me = _me(target, person)["principal_id"]
    assert [c["changed_by"] for c in recorded[:2]] == [me, me]
    assert "keys.people_may_make" in recorded[0]["target"]


@pytest.mark.scenario("use.settings")
def test_the_working_hours_say_what_is_now(target, person, colleague):
    path = f"{ADMIN}/working-hours"
    assert ask(target, colleague.browser, "GET", path).status == 403
    before = _good(ask(target, person, "GET", path)).json()["hours"]
    days = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
    always = {day: [["00:00", "24:00"]] for day in days}
    hours = {"time_zone": "Europe/London", "week": always, "closed": []}
    try:
        said = _good(ask(target, person, "PUT", path, {"hours": hours})).json()
        assert said["working_now"] is True and said["until"] is None
        there = _good(ask(target, person, "GET", f"{path}/holidays")).json()
        assert {"code": "ENG", "name": "England"} in there["countries"]["GB"]
        days = _good(ask(target, person, "GET", f"{path}/holidays/GB")).json()["days"]
        assert "Christmas Day" in {d["name"] for d in days}
        nowhere = {"hours": {**hours, "time_zone": "Nowhere"}}
        assert ask(target, person, "PUT", path, nowhere).status == 422
        assert _good(ask(target, person, "GET", path)).json()["hours"] == hours
    finally:
        _good(ask(target, person, "PUT", path, {"hours": before}))


@pytest.mark.scenario("use.model-rules")
def test_a_workspace_uses_the_model_it_was_given(target, person, private):
    rules = f"{ADMIN}/model-rules"
    served = _good(ask(target, person, "GET", rules)).json()["served_models"]
    model = next(m for m in served if m != "auto")
    body = {"name": "rule", "scopes": ["inference"], "workspace_id": private}
    made = _good(ask(target, person, "POST", KEYS, body)).json()
    chat = {
        "model": "another-model",
        "max_tokens": 4,
        "messages": [{"role": "user", "content": "Say hello."}],
    }

    def answer():
        path = "/v1/chat/completions"
        return target.api(made["key"], "POST", path, chat, timeout=300)

    given = {**RULE, "choice": "fixed", "models": [model], "default_model": model}
    try:
        _good(ask(target, person, "PUT", f"{rules}/{private}", given))
        refusal = _until(lambda: (a := answer()).status == 403 and a)
        assert model in refusal.text, "the refusal doesn't say what to ask for"
        instead = {**given, "other_models": "use_default"}
        _good(ask(target, person, "PUT", f"{rules}/{private}", instead))
        replaced = _until(lambda: (a := answer()).status == 200 and a)
        assert replaced.json()["model"] == model
    finally:
        _good(ask(target, person, "DELETE", f"{rules}/{private}"))
        _good(ask(target, person, "POST", f"{KEYS}/{made['key_id']}/revoke", {}))


@pytest.mark.scenario("use.usage")
def test_the_administrator_sees_how_much_but_not_what(target, person, shared):
    word = f"cedar{uuid.uuid4().hex[:8]}"
    _, request = _question(target, person, f"Say {word}.", shared)

    def counted():
        path = f"{ADMIN}/usage/requests?request_id={request}"
        return _good(ask(target, person, "GET", path)).json()["requests"]

    (row,) = _until(counted)
    # "model" is what was asked for, and the chat left that to the rules.
    assert row["served_model"] and row["status"] == "ok"
    # The record is written just after the last word of the answer, so a program
    # that rates at once is too early. A person needs longer to press the thumb.
    helped = f"{EXPERTS}/ratings/answers/{request}"
    _good(ask(target, person, "PUT", helped, {"helpful": True}))
    usage = _good(ask(target, person, "GET", f"{ADMIN}/usage?days=1"))
    assert usage.json()["total"]["requests"] >= 1
    rated = _good(ask(target, person, "GET", f"{ADMIN}/ratings/models?days=1"))
    assert sum(m["helpful"] for m in rated.json()["models"]) >= 1
    for page in (json.dumps(row), usage.text, rated.text):
        assert word not in page


@pytest.mark.scenario("use.keeping-rules")
def test_a_rule_is_tried_before_anything_is_deleted(target, person, shared):
    number, _ = _question(target, person, "Say hello.", shared)
    rules = f"{ADMIN}/conversation-rules"
    before = _good(ask(target, person, "GET", rules)).json()
    look = _good(
        ask(target, person, "POST", f"{rules}/preview", {"rules": [{"delete_days": 1}]})
    ).json()
    assert set(look) == {"conversations", "more"}
    after = _good(ask(target, person, "GET", rules)).json()
    assert after["version"] == before["version"], "looking changed the rules"
    _good(ask(target, person, "GET", f"{CONVERSATIONS}/{number}"))


# -----------------------------------------------------------------------------
# Somebody leaves
# -----------------------------------------------------------------------------
@pytest.mark.scenario("use.somebody-leaves")
def test_somebody_leaves_and_their_data_go(target, person):
    leaver = invite(target, person, ("Mary", "Leaver"))
    workspace = next(iter(_me(target, leaver.browser)["workspaces"]))
    conversation(target, leaver.browser, _in(workspace))
    body = {"name": "leaver", "scopes": ["models:read"]}
    key = _good(ask(target, leaver.browser, "POST", KEYS, body)).json()["key"]
    assert target.api(key, "GET", "/v1/models").status == 200

    one = f"{ADMIN}/identity/people/{leaver.principal_id}"
    _good(ask(target, person, "POST", f"{one}/disable", {"reason": "acceptance"}))
    _until(lambda: target.api(key, "GET", "/v1/models").status in (401, 403))
    own = ask(target, leaver.browser, "GET", CONVERSATIONS)
    assert own.status in (401, 403), "the open page still works"

    def closed(text):
        path = f"{ADMIN}/identity/people?closed=true&q={quote(text)}"
        return _good(ask(target, person, "GET", path)).json()["people"]

    assert [p["principal_id"] for p in closed(leaver.email)] == [leaver.principal_id]
    _good(ask(target, person, "POST", f"{one}/erasure", {}))

    def report():
        said = _good(ask(target, person, "GET", f"{one}/erasure")).json()
        return said["erasure"]["finished_at"] and said

    said = _until(report, 300)
    assert not said["stays"]
    assert closed(leaver.email) == closed("Leaver") == []
