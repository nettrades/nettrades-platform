"""#31: the Coordinator as an MCP server (mcp_server.py, routes/mcp.py).

MCP's own Python library talks to the real app, on a port of its own and with
fresh databases, in each version of the protocol that is supported. The engine
is stood in for."""

import asyncio
import json
import threading
import time

import httpx
import httpx2
import jwt
import mcp
import pytest
import uvicorn

import document_search
import file_store
import files
import mcp_server
import placement
import test_files
import test_inference_api as api
from identity import principals, tokens
from identity.keycloak_admin import MCP_AUDIENCE
from routes import mcp as route
from test_application_keys import execute

settings = api.settings
WEB = "https://ai.coordinator.example"
ALL = ("mcp", "inference", "models:read", "documents:read")
QUESTION = "How much is the notice period?"
CALLS = "SELECT tool, outcome, request_id, key_id IS NULL FROM nettrades_mcp_call"
FOUND = [
    {"name": "lease.pdf", "page": 3, "heading": "Notice", "text": "Three months."}
    | {"file_id": "fil_1", "number": 7, "similarity": 0.9}
]


class Runs(uvicorn.Server):
    def install_signal_handlers(self):
        pass


@pytest.fixture
def server(settings, monkeypatch):
    """(the address, the DSN, the answers of the engine, what it was asked)."""
    import app as app_module

    monkeypatch.setenv("NETTRADES_WEB_URL", WEB)
    seen, answer = [], {"to": api.Engine()}

    def engine(request):
        seen.append(json.loads(request.content))
        return answer["to"](request)

    config = uvicorn.Config(app_module.app, port=0, log_level="warning")
    runs = Runs(config)
    thread = threading.Thread(target=runs.run)
    thread.start()
    try:
        while not runs.started:
            time.sleep(0.02)
        keys = httpx.MockTransport(api.FakeJWKS())
        state = app_module.app.state
        for name, audience in (
            ("token_verifier", api.AUDIENCE),
            ("mcp_token_verifier", MCP_AUDIENCE),
        ):
            verifier = tokens.TokenVerifier(api.ISSUER, audience, transport=keys)
            monkeypatch.setattr(state, name, verifier)
        monkeypatch.setattr(placement, "_transport", httpx.MockTransport(engine))
        port = runs.servers[0].sockets[0].getsockname()[1]
        yield f"http://127.0.0.1:{port}", settings, answer, seen
    finally:
        runs.should_exit = True
        thread.join(15)


@pytest.fixture
def sealed(tmp_path, monkeypatch):
    """A place for the keys that conversations are encrypted with."""
    folder, password = tmp_path / "files", tmp_path / "token"
    folder.mkdir()
    password.write_text("t")
    vault = httpx.MockTransport(test_files.Vault())
    ring = file_store.Transit("http://bao", password, transport=vault)
    monkeypatch.setattr(file_store.LocalStore, "KEEP_FREE_BYTES", 0)
    monkeypatch.setattr(file_store.LocalStore, "KEEP_FREE_SHARE", 0)
    files.configure(files.Files(file_store.LocalStore(folder), ring))
    yield
    files.configure(None)


def turn(dsn, on=1):
    execute(
        dsn,
        "INSERT INTO nettrades_setting (key, value, changed_by)"
        " VALUES ('mcp.enabled', %s, 'test')"
        " ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        json.dumps(on),
    )


def token(sub="mia", audience=MCP_AUDIENCE):
    claims = jwt.decode(api.token(sub), options={"verify_signature": False})
    claims["aud"] = audience
    return jwt.encode(claims, api._PRIV, algorithm="RS256", headers={"kid": "k1"})


def invite(dsn, who="mia"):
    async def make(pool):
        await principals.create_invitation(
            pool, f"{who}@example.org", "member", invited_by="test"
        )

    api.run(dsn, make)


def key(base, dsn, scopes=ALL):
    with httpx.Client(base_url=base, timeout=30) as client:
        return api.make_key(client, dsn, scopes)


def use(base, credential, does, version="auto"):
    """What does(client) gives, with MCP's own library."""

    async def main():
        headers = {"Authorization": f"Bearer {credential}"}
        async with httpx2.AsyncClient(headers=headers, timeout=30) as http:
            way = mcp.client.streamable_http.streamable_http_client(
                f"{base}/mcp", http_client=http
            )
            async with mcp.Client(way, mode=version) as client:
                return await does(client)

    return asyncio.run(main())


def post(base, credential, method="tools/list", params=None, id=1, **headers):
    """One request, written by hand."""
    meta = {
        "io.modelcontextprotocol/protocolVersion": mcp_server.NEWEST,
        "io.modelcontextprotocol/clientCapabilities": {},
    }
    params = {"_meta": meta, **(params or {})}
    sent = {
        "MCP-Protocol-Version": mcp_server.NEWEST,
        "Mcp-Method": method,
        "Accept": "application/json, text/event-stream",
        **({"Authorization": f"Bearer {credential}"} if credential else {}),
        **({"Mcp-Name": params["name"]} if "name" in params else {}),
        **{k.replace("_", "-"): v for k, v in headers.items()},
    }
    body = {"jsonrpc": "2.0", "method": method, "params": params}
    body |= {} if id is None else {"id": id}
    kept = {k: v for k, v in sent.items() if v is not None}
    return httpx.post(f"{base}/mcp", headers=kept, json=body, timeout=30)


# -----------------------------------------------------------------------------
# The library
# -----------------------------------------------------------------------------
@pytest.mark.parametrize("version", ["auto", "legacy"])
def test_the_library_uses_every_tool(server, version, monkeypatch):
    base, dsn, _, seen = server
    turn(dsn)
    asked = []

    async def search(pool, workspace_id, question, *, limit):
        asked.append((workspace_id, question, limit))
        return FOUND

    monkeypatch.setattr(document_search, "search", search)
    k = key(base, dsn)

    async def does(client):
        listed = await client.list_tools()
        return (
            [t.name for t in listed.tools],
            await client.call_tool("list_models", {}),
            await client.call_tool("search_documents", {"question": QUESTION}),
            await client.call_tool(
                "ask_model", {"question": QUESTION, "instructions": "Be brief."}
            ),
        )

    names, models, found, answer = use(base, k, does, version)
    assert names == ["ask_model", "list_models", "search_documents"]
    assert models.structured_content == {"models": ["qwen3-0.6b"]}
    ((workspace, question, limit),) = asked
    assert workspace.startswith("wsp_") and (question, limit) == (QUESTION, 8)
    passage = {"document": "lease.pdf", "page": 3, "heading": "Notice"}
    passage["text"] = "Three months."
    assert found.structured_content == {"passages": [passage]}
    assert json.loads(found.content[0].text) == [passage]
    assert not answer.is_error and answer.content[0].text == api.ANSWER
    said = {"answer": api.ANSWER, "model": "local-default", "complete": True}
    assert answer.structured_content == said
    assert [m["content"] for m in seen[0]["messages"]] == ["Be brief.", QUESTION]

    # Who used what is recorded, never what it was about.
    calls = api.rows_when(dsn, 3, CALLS + " ORDER BY id")
    assert [c[:2] for c in calls] == [
        ("list_models", "ok"),
        ("search_documents", "ok"),
        ("ask_model", "ok"),
    ]
    ((request,),) = api.rows(dsn, "SELECT request_id FROM nettrades_inference_request")
    assert calls[2][2] == request
    kept = str(api.rows(dsn, "SELECT row_to_json(c)::text FROM nettrades_mcp_call c"))
    assert QUESTION not in kept and api.ANSWER not in kept and k not in kept


def test_a_question_that_must_be_kept_becomes_a_conversation(server, sealed):
    """Without permission for chats without a record, the person finds the
    question and the answer in their web chat."""
    base, dsn, *_ = server
    turn(dsn)
    invite(dsn)
    who = {"Authorization": f"Bearer {token(audience=api.AUDIENCE)}"}
    assert httpx.get(f"{base}/identity/me", headers=who).status_code == 200

    async def does(client):
        return await client.call_tool("ask_model", {"question": QUESTION})

    answer = use(base, token(), does)
    assert answer.content[0].text == api.ANSWER, answer
    (made,) = httpx.get(f"{base}/conversations", headers=who).json()["conversations"]
    path = f"{base}/conversations/{made['conversation_id']}"
    assert QUESTION in httpx.get(path, headers=who).text
    assert [c[3] for c in api.rows_when(dsn, 1, CALLS)] == [True]


def test_a_person_may_be_allowed_to_ask_without_a_record(server):
    base, dsn, *_ = server
    turn(dsn)
    invite(dsn)
    api.allow_chats_without_a_record(dsn)

    async def does(client):
        return await client.call_tool("ask_model", {"question": QUESTION})

    assert use(base, token(), does).content[0].text == api.ANSWER
    assert api.rows(dsn, "SELECT count(*) FROM nettrades_conversation") == [(0,)]


# -----------------------------------------------------------------------------
# Who may
# -----------------------------------------------------------------------------
def test_it_is_off_until_an_administrator_turns_it_on(server):
    base, dsn, *_ = server
    k = key(base, dsn)
    where = f"{base}/.well-known/oauth-protected-resource/mcp"
    assert post(base, k).status_code == 404 and httpx.get(where).status_code == 404
    turn(dsn)
    assert post(base, k).status_code == 200
    assert httpx.get(where).json() == {
        "resource": f"{WEB}/api/mcp",
        "authorization_servers": [api.ISSUER],
        "bearer_methods_supported": ["header"],
        "scopes_supported": ["openid", "email", "profile", "offline_access"],
        "resource_name": "NETTRADES",
    }


@pytest.mark.parametrize("credential", ["", "ntk_c_" + "x" * 43, "eyJh.eyJi.c"])
def test_a_program_learns_where_to_sign_in(server, credential):
    base, dsn, *_ = server
    turn(dsn)
    r = post(base, credential)
    assert r.status_code == 401
    where = f"{WEB}/api/.well-known/oauth-protected-resource/mcp"
    assert r.headers["www-authenticate"] == f'Bearer resource_metadata="{where}"'


def test_a_token_works_for_what_it_was_made(server):
    """The token of an MCP program opens this route and no other, and the token
    of the web interface doesn't open this one."""
    base, dsn, *_ = server
    turn(dsn)
    invite(dsn)
    here, elsewhere = token(), token(audience=api.AUDIENCE)
    assert post(base, elsewhere).status_code == 401
    assert post(base, here).status_code == 200
    for path in ("/identity/me", "/v1/models", "/documents", "/node-policy"):
        got = httpx.get(base + path, headers={"Authorization": f"Bearer {here}"})
        assert got.status_code == 401, path


def test_somebody_who_was_not_invited_is_refused(server):
    base, dsn, *_ = server
    turn(dsn)
    assert post(base, token("eve")).status_code == 403


def test_a_key_does_what_its_scopes_say(server):
    base, dsn, *_ = server
    turn(dsn)
    assert post(base, key(base, dsn, ["inference"])).status_code == 403
    some = key(base, dsn, ["mcp", "documents:read"])
    listed = post(base, some).json()["result"]["tools"]
    assert [t["name"] for t in listed] == ["search_documents"]
    asked = {"name": "ask_model", "arguments": {"question": QUESTION}}
    r = post(base, some, "tools/call", asked)
    assert (r.status_code, r.json()["error"]["code"]) == (400, -32602)
    assert api.rows(dsn, "SELECT count(*) FROM nettrades_inference_request") == [(0,)]


def test_another_website_is_refused(server):
    base, dsn, *_ = server
    turn(dsn)
    k = key(base, dsn)
    assert post(base, k, Origin="https://evil.example").status_code == 403
    assert post(base, k, Origin="null").status_code == 403
    assert post(base, k, Origin=WEB).status_code == 200


# -----------------------------------------------------------------------------
# The protocol
# -----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "headers, status, code",
    [
        ({"MCP_Protocol_Version": None}, 400, -32020),
        ({"MCP_Protocol_Version": "2025-11-25"}, 400, -32020),
        ({"MCP_Protocol_Version": "1900-01-01"}, 400, -32022),
        ({"Mcp_Method": None}, 400, -32020),
        ({"Mcp_Method": "tools/call"}, 400, -32020),
    ],
)
def test_the_headers_must_say_what_the_body_says(server, headers, status, code):
    base, dsn, *_ = server
    turn(dsn)
    r = post(base, key(base, dsn), **headers)
    assert (r.status_code, r.json()["error"]["code"]) == (status, code)
    if code == -32022:
        assert r.json()["error"]["data"] == {
            "supported": ["2026-07-28", "2025-11-25", "2025-06-18"],
            "requested": "1900-01-01",
        }


def test_what_is_not_there_and_what_is_no_request(server):
    base, dsn, *_ = server
    turn(dsn)
    k = key(base, dsn)
    r = post(base, k, "resources/list")
    assert (r.status_code, r.json()["error"]["code"]) == (404, -32601)
    r = post(base, k, "tools/call", {"name": "delete_everything"})
    assert (r.status_code, r.json()["error"]["code"]) == (400, -32602)
    r = post(base, k, "notifications/progress", id=None)
    assert (r.status_code, r.content) == (202, b"")
    headers = {"Authorization": f"Bearer {k}"}
    for body in (b"{", b"[]", b'{"jsonrpc":"1.0","id":1,"method":"ping"}'):
        r = httpx.post(f"{base}/mcp", headers=headers, content=body)
        assert r.status_code == 400 and "error" in r.json(), body
    much = b" " * (mcp_server.MAX_BODY + 1)
    assert httpx.post(f"{base}/mcp", headers=headers, content=much).status_code == 413
    for method in ("GET", "DELETE"):
        r = httpx.request(method, f"{base}/mcp", headers=headers)
        assert r.status_code == 405


@pytest.mark.parametrize(
    "given, why",
    [
        ({}, "'question' is missing"),
        ({"question": "  "}, "'question' must be text"),
        ({"question": 7}, "'question' must be text"),
        ({"question": "a", "max_tokens": 0}, "from 1 to 32000"),
        ({"question": "a", "max_tokens": True}, "from 1 to 32000"),
        ({"question": "a", "workspace": "b"}, "there is no 'workspace'"),
        ({"question": "a", "model": "no-such-model"}, "no-such-model"),
    ],
)
def test_a_model_reads_what_was_wrong(server, given, why):
    base, dsn, _, seen = server
    turn(dsn)

    async def does(client):
        return await client.call_tool("ask_model", given)

    got = use(base, key(base, dsn), does)
    assert got.is_error and why in got.content[0].text
    assert not seen
    assert [c[1] for c in api.rows_when(dsn, 1, CALLS)] == ["failed"]


def test_a_failing_engine_is_told_without_its_details(server):
    base, dsn, answer, _ = server
    turn(dsn)
    answer["to"] = lambda _: httpx.Response(500, text="secret at 10.0.0.7")

    async def does(client):
        return await client.call_tool("ask_model", {"question": QUESTION})

    got = use(base, key(base, dsn), does)
    assert got.is_error and "10.0.0.7" not in got.content[0].text


def test_a_program_that_leaves_ends_the_work(server, monkeypatch):
    """And while it waits, it hears that somebody is at work."""
    base, dsn, *_ = server
    turn(dsn)
    k = key(base, dsn)
    monkeypatch.setattr(route, "STILL_THERE_SECONDS", 0.1)
    ended = threading.Event()

    class Slow(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            try:
                await asyncio.sleep(60)
            finally:
                ended.set()

    monkeypatch.setattr(placement, "_transport", Slow())
    params = {"name": "ask_model", "arguments": {"question": QUESTION}}
    meta = {
        "io.modelcontextprotocol/protocolVersion": mcp_server.NEWEST,
        "io.modelcontextprotocol/clientCapabilities": {},
    }
    headers = {
        "Authorization": f"Bearer {k}",
        "MCP-Protocol-Version": mcp_server.NEWEST,
        "Mcp-Method": "tools/call",
        "Mcp-Name": "ask_model",
    }
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call"}
    body["params"] = {**params, "_meta": meta}
    with httpx.stream("POST", f"{base}/mcp", headers=headers, json=body) as r:
        assert r.headers["content-type"].startswith("text/event-stream")
        lines = r.iter_lines()
        heard = [next(lines) for _ in range(5)]
        assert heard.count(": working") >= 2 and not ended.is_set()
    assert ended.wait(10)
    assert [c[1] for c in api.rows_when(dsn, 1, CALLS)] == ["stopped"]
    ask = "SELECT status FROM nettrades_inference_request"
    assert api.rows_when(dsn, 1, ask) == [("interrupted",)]
    assert placement.queue().in_flight == 0
