"""A program gets an answer from a model, with only the rights of its key.

LOOK FOR: which model answered, and what a key may not do. The words of the
answer don't matter here, so any small model will do; scripts/evals/ judges the
quality of answers.
"""

# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial

from __future__ import annotations

import json

import pytest

pytestmark = pytest.mark.on_host

PATH = "/v1/chat/completions"
CHAT = {
    "model": "auto",
    "max_tokens": 4,
    "messages": [{"role": "user", "content": "Say hello."}],
}


@pytest.fixture(scope="module")
def make_key(target):
    """make_key(**fields) -> (key, id). A service account made for this run
    owns the keys; turning it off at the end ends them all."""
    account = target.service_api(
        "POST", "/identity/service-accounts", {"name": "acceptance test"}
    )
    assert account.status == 201, account.status
    owner = account.json()["principal_id"]

    def make(**fields):
        body = {"principal_id": owner, "name": "acceptance", "scopes": ["inference"]}
        made = target.service_api("POST", "/application-keys", {**body, **fields})
        assert made.status == 201, made.status
        return made.json()["key"], made.json()["key_id"]

    yield make
    target.service_api("POST", f"/identity/service-accounts/{owner}/disable", {})


@pytest.mark.scenario("inference.answer")
def test_a_key_gets_an_answer(target, make_key):
    answer = target.api(make_key()[0], "POST", PATH, CHAT, timeout=300)
    assert answer.status == 200, answer.text[:300]
    reply = answer.json()
    assert reply["choices"][0]["message"]["role"] == "assistant"
    assert reply["model"] not in ("", "auto"), "it doesn't say which model answered"
    assert reply["usage"]["completion_tokens"] > 0


@pytest.mark.scenario("inference.streaming")
def test_the_answer_comes_in_pieces(target, make_key):
    body = {**CHAT, "stream": True}
    answer = target.api(make_key()[0], "POST", PATH, body, timeout=300)
    assert answer.headers["content-type"].startswith("text/event-stream")
    events = [x[6:] for x in answer.text.splitlines() if x.startswith("data: ")]
    assert events[-1] == "[DONE]"
    pieces = [json.loads(e) for e in events[:-1]]
    assert len(pieces) > 1
    assert any(p["choices"] and p["choices"][0].get("finish_reason") for p in pieces)


@pytest.mark.scenario("inference.responses")
def test_the_newer_format_of_openai_gets_an_answer(target, make_key):
    """The same model in the Responses format, streamed and not."""
    key, path = make_key()[0], "/v1/responses"
    question = {"model": "auto", "max_output_tokens": 4, "input": "Say hello."}
    answer = target.api(key, "POST", path, question, timeout=300)
    assert answer.status == 200, answer.text[:300]
    reply = answer.json()
    assert reply["object"] == "response" and reply["store"] is False
    assert reply["model"] not in ("", "auto"), "it doesn't say which model answered"
    assert reply["usage"]["output_tokens"] > 0
    body = {**question, "stream": True}
    answer = target.api(key, "POST", path, body, timeout=300)
    events = [x[7:] for x in answer.text.splitlines() if x.startswith("event: ")]
    assert events[0] == "response.created"
    assert events[-1] in ("response.completed", "response.incomplete")
    earlier = {**question, "previous_response_id": reply["id"]}
    assert target.api(key, "POST", path, earlier).status == 422


@pytest.mark.scenario("inference.messages")
def test_a_program_made_for_claude_gets_an_answer(target, make_key):
    """The same model in Anthropic's format, streamed and not."""
    key, path = make_key()[0], "/v1/messages"
    answer = target.api(key, "POST", path, CHAT, timeout=300)
    assert answer.status == 200, answer.text[:300]
    reply = answer.json()
    assert (reply["type"], reply["role"]) == ("message", "assistant")
    assert reply["model"] not in ("", "auto"), "it doesn't say which model answered"
    assert reply["usage"]["output_tokens"] > 0
    body = {**CHAT, "stream": True}
    answer = target.api(key, "POST", path, body, timeout=300)
    events = [x[7:] for x in answer.text.splitlines() if x.startswith("event: ")]
    assert events[0] == "message_start" and events[-1] == "message_stop"
    # A tool that has to run at Anthropic is refused, not left out.
    tools = [{"type": "web_search_20260318", "name": "web_search"}]
    refused = target.api(key, "POST", path, {**CHAT, "tools": tools})
    assert refused.status == 400
    assert refused.json()["error"]["type"] == "invalid_request_error"


@pytest.mark.scenario("inference.key-rights")
@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/v1/models"),  # needs a scope of its own
        ("GET", "/nodes"),
        ("POST", "/nodes/enrolment-tokens"),
        ("PUT", "/operational-mode"),
        ("PUT", "/node-policy"),
        ("GET", "/application-keys"),
        ("POST", "/application-keys"),
        ("GET", "/inference-providers"),
        ("GET", "/audit"),
        ("GET", "/conversations"),
        ("GET", "/connected-tools"),  # only for a person who is signed in
        ("POST", "/connected-tools"),
        ("GET", "/connected-changes"),
        ("POST", "/connected-changes"),
        ("GET", "/my-connections"),
    ],
)
def test_a_key_can_do_nothing_else(target, make_key, method, path):
    body = {} if method != "GET" else None
    assert target.api(make_key()[0], method, path, body).status == 403


@pytest.mark.scenario("inference.key-rights")
def test_a_revoked_key_stops_working(target, make_key):
    key, number = make_key(scopes=["models:read"])
    assert target.api(key, "GET", "/v1/models").status == 200
    revoked = target.service_api("POST", f"/application-keys/{number}/revoke", {})
    assert revoked.status == 200
    assert target.api(key, "GET", "/v1/models").status == 401


@pytest.mark.scenario("inference.quota")
def test_a_key_stops_at_its_quota(target, make_key):
    key, _ = make_key(quota_per_minute=2)
    answers = [target.api(key, "POST", PATH, CHAT, timeout=300) for _ in range(5)]
    # five requests can fall into two minutes, so at most four are answered
    refused = [a for a in answers if a.status == 429]
    assert refused and answers[0].status == 200
    assert int(refused[0].headers["retry-after"]) > 0


@pytest.mark.scenario("inference.quota")
def test_each_visitor_of_a_website_has_their_own_limit(target, make_key):
    """The website asks with one key and says who it is for."""
    key, _ = make_key(visitor_per_day=1)

    def ask(**who):
        return target.api(key, "POST", PATH, CHAT, timeout=300, headers=who)

    assert ask().status == 422
    assert ask(**{"X-NETTRADES-Visitor": "customer-1"}).status == 200
    second = ask(**{"X-NETTRADES-Visitor": "customer-1"})
    assert second.status == 429 and int(second.headers["retry-after"]) > 0
    assert ask(**{"X-NETTRADES-Visitor": "customer-2"}).status == 200


@pytest.mark.scenario("inference.bad-requests")
def test_bad_requests_get_clear_refusals(target, make_key):
    key, _ = make_key()
    assert target.api(key, "POST", PATH, "{").status == 422
    assert target.api(key, "POST", PATH, {"messages": "x"}).status == 422


@pytest.mark.scenario("inference.mcp")
def test_other_ai_programs_ask_through_mcp(target, make_key):
    """Off until an administrator turns it on; then a key lists the tools and
    asks a model."""
    scopes = ["mcp", "inference", "models:read"]
    key, setting = make_key(scopes=scopes)[0], "/settings/mcp.enabled"
    first = {"protocolVersion": "2025-11-25", "capabilities": {}}
    first["clientInfo"] = {"name": "acceptance", "version": "1"}

    def send(method, params):
        body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        more = {"MCP-Protocol-Version": "2025-11-25"}
        return target.api(key, "POST", "/mcp", body, timeout=300, headers=more)

    before = target.service_api("GET", "/settings").json()["settings"]
    was = next(s["value"] for s in before if s["key"] == "mcp.enabled")
    if not was:
        assert send("initialize", first).status == 404
    assert target.service_api("PUT", setting, {"value": 1}).status == 200
    try:
        begun = send("initialize", first)
        assert begun.status == 200, begun.text[:300]
        assert begun.json()["result"]["protocolVersion"] == "2025-11-25"
        listed = send("tools/list", {}).json()["result"]["tools"]
        assert [t["name"] for t in listed] == ["ask_model", "list_models"]
        asked = {"question": "Say hello.", "max_tokens": 4}
        answer = send("tools/call", {"name": "ask_model", "arguments": asked})
        (data,) = (x for x in answer.text.splitlines() if x.startswith("data: "))
        result = json.loads(data[6:])["result"]
        assert result["isError"] is False, data[:300]
        assert result["structuredContent"]["model"]
    finally:
        target.service_api("PUT", setting, {"value": was})
