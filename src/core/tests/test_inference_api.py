"""#26: the Coordinator's OpenAI-compatible inference API.

The real app against fresh databases. The engines are a fake behind
placement's HTTP transport, so every byte sent to an engine is seen here.

Covered here:
  - the OpenAI Python client works against /v1/chat/completions (streamed
    and not) and /v1/models;
  - the engine gets the body and its own key only: never the caller's key,
    cookies or other headers; the body arrives as it was sent, whatever it
    says, also with pictures, and up to a limit (#447);
  - 401 without a key, 403 without the scope, 429 over quota, 422 for a bad
    body (no engine call), 503 with Retry-After when nothing may serve;
  - engine errors: a 4xx keeps its message, anything else is a plain 502
    without the engine's internals;
  - a data class above an engine's ceiling never reaches it, and a missing
    data class is the most restricted one;
  - one nettrades_inference_request row per request, with no prompt, answer
    or key in it, in the log or in the answer; the local queue slot is
    always given back.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import logging
import socket
import threading
import time
from pathlib import Path

import httpx
import jwt
import openai
import psycopg
import pytest
import uvicorn
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

import conversation_rules
import inference_api
import inference_providers
import model_rules
import placement
import schema_migrate as sm
from identity import access, principals, tokens

INFRA = (
    Path(__file__).resolve().parents[3]
    / "deploy"
    / "docker"
    / "migrations"
    / "nettrades_infra"
)
SERVICE_KEY = "test-service-key-0123456789"
ENGINE_KEY = "engine-secret-key-for-the-local-nodes"
PROVIDER_KEY = "provider-secret-key-in-openbao"
ISSUER = "https://id.coordinator.example/realms/nettrades"
AUDIENCE = "nettrades-api"
PROMPT = "Summarise the quarterly figures for the board"
ANSWER = "Revenue rose by four per cent."

_PRIV = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_JWK = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(_PRIV.public_key()))
_JWK.update({"kid": "k1", "use": "sig", "alg": "RS256"})


# -----------------------------------------------------------------------------
# A fake engine
# -----------------------------------------------------------------------------
class Engine:
    """Answers chat completions like llama-server or an engine gateway, and
    remembers every request it gets."""

    def __init__(self):
        self.requests = []
        self.status = 200
        self.error = None

    def __call__(self, request: httpx.Request):
        self.requests.append(request)
        if self.status != 200:
            return httpx.Response(self.status, json=self.error or {})
        body = json.loads(request.content)
        model = body.get("model") or "local-default"
        usage = {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18}
        if body.get("stream"):
            words = ANSWER.split(" ")
            lines = []
            for i, w in enumerate(words):
                chunk = {
                    "id": "c1",
                    "object": "chat.completion.chunk",
                    "created": 1,
                    "model": model,
                    "choices": [
                        {
                            "index": 0,
                            "delta": {
                                "content": w + (" " if i < len(words) - 1 else "")
                            },
                            "finish_reason": None,
                        }
                    ],
                }
                lines.append(f"data: {json.dumps(chunk)}\n\n")
            final = {
                "id": "c1",
                "object": "chat.completion.chunk",
                "created": 1,
                "model": model,
                "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                "usage": usage,
            }
            lines.append(f"data: {json.dumps(final)}\n\n")
            lines.append("data: [DONE]\n\n")
            return httpx.Response(
                200,
                content="".join(lines).encode(),
                headers={"content-type": "text/event-stream"},
            )
        return httpx.Response(
            200,
            json={
                "id": "c1",
                "object": "chat.completion",
                "created": 1,
                "model": model,
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": ANSWER},
                        "finish_reason": "stop",
                    }
                ],
                "usage": usage,
            },
        )


# -----------------------------------------------------------------------------
# The app
# -----------------------------------------------------------------------------
class FakeJWKS:
    def __call__(self, request):
        return httpx.Response(200, json={"keys": [_JWK]})


def token(sub):
    now = int(time.time())
    claims = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "sub": sub,
        "typ": "Bearer",
        "sid": "s1",
        "iat": now,
        "auth_time": now,
        "exp": now + 300,
        "email": f"{sub}@example.org",
        "email_verified": True,
        "name": sub,
    }
    return jwt.encode(claims, _PRIV, algorithm="RS256", headers={"kid": "k1"})


def allow_chats_without_a_record(dsn):
    """For tests whose questions belong to no conversation (#622)."""
    rules = [dict.fromkeys(conversation_rules._RULE) | {"unrecorded": True}]
    run(
        dsn,
        lambda p: conversation_rules.change(p, rules, version=0, changed_by="t"),
    )


def run(dsn, fn):
    from psycopg_pool import AsyncConnectionPool

    async def main():
        pool = AsyncConnectionPool(dsn, min_size=1, max_size=2, open=False)
        await pool.open()
        try:
            return await fn(pool)
        finally:
            await pool.close()

    return asyncio.run(main())


def rows(dsn, sql, *args):
    with psycopg.connect(dsn) as conn:
        return conn.execute(sql, args).fetchall()


def rows_when(dsn, count, sql, *args, within=10.0):
    """The rows, once there are count of them. A streamed request's record
    is written when the stream closes, which the server does after the
    client has read the last byte, so it can arrive a moment later."""
    deadline = time.monotonic() + within
    while True:
        found = rows(dsn, sql, *args)
        if len(found) >= count or time.monotonic() > deadline:
            return found
        time.sleep(0.05)


@pytest.fixture
def settings(monkeypatch, pg_database):
    """The service's settings, with two fresh databases. Returns the DSN of
    nettrades_infra."""
    infra, ckpt = pg_database(), pg_database()
    sm.migrate(infra, INFRA, log=lambda *_: None)
    monkeypatch.setenv("INFRA_DATABASE_URL", infra)
    monkeypatch.setenv("CHECKPOINT_DATABASE_URL", ckpt)
    monkeypatch.setenv("ODOO_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("ODOO_PROXY_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("LANGGRAPH_API_KEY", SERVICE_KEY)
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("LLM_BASE_URL", "http://llama-cpp:8080/v1")
    monkeypatch.setenv("DYNAMO_API_KEY", ENGINE_KEY)
    monkeypatch.setenv("MODEL_NAME", "qwen3-0.6b")
    monkeypatch.delenv("NETTRADES_LOCAL_MODELS", raising=False)
    monkeypatch.delenv("NETTRADES_DEFAULT_MODEL", raising=False)
    monkeypatch.delenv("AUTH_ENABLED", raising=False)
    monkeypatch.delenv("NETTRADES_OIDC_ISSUER", raising=False)
    monkeypatch.setattr(access, "_recorder", access._Recorder())
    return infra


@pytest.fixture
def coordinator(settings, monkeypatch):
    infra = settings
    import app as app_module

    engine = Engine()
    with TestClient(app_module.app, raise_server_exceptions=False) as client:
        app_module.app.state.token_verifier = tokens.TokenVerifier(
            issuer=ISSUER, audience=AUDIENCE, transport=httpx.MockTransport(FakeJWKS())
        )
        monkeypatch.setattr(placement, "_transport", httpx.MockTransport(engine))
        yield client, infra, engine
        app_module.app.state.token_verifier = None


def make_key(client, dsn, scopes=("inference", "models:read"), **extra):
    run(
        dsn,
        lambda pool: principals.create_invitation(
            pool, "mia@example.org", "member", invited_by="test"
        ),
    )
    h = {"Authorization": f"Bearer {token('mia')}"}
    if client.get("/identity/me", headers=h).status_code != 200:
        raise AssertionError("sign-in failed")
    r = client.post(
        "/application-keys",
        headers=h,
        json={"name": "editor", "scopes": list(scopes), **extra},
    )
    assert r.status_code == 201, r.text
    return r.json()["key"]


def openai_client(client, key):
    return openai.OpenAI(
        base_url="http://testserver/v1", api_key=key, http_client=client, max_retries=0
    )


def chat(client, key, body=None, **headers):
    body = body or {
        "model": "qwen3-0.6b",
        "messages": [{"role": "user", "content": PROMPT}],
    }
    return client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {key}", **headers},
        json=body,
    )


# -----------------------------------------------------------------------------
# The OpenAI client
# -----------------------------------------------------------------------------
def test_the_openai_client_works_not_streamed(coordinator):
    client, dsn, engine = coordinator
    key = make_key(client, dsn)
    out = openai_client(client, key).chat.completions.create(
        model="qwen3-0.6b", messages=[{"role": "user", "content": PROMPT}]
    )
    assert out.choices[0].message.content == ANSWER

    (sent,) = engine.requests
    assert str(sent.url) == "http://llama-cpp:8080/v1/chat/completions"
    assert sent.headers["authorization"] == f"Bearer {ENGINE_KEY}"
    assert key not in str(sent.headers) and "cookie" not in sent.headers
    assert json.loads(sent.content)["messages"][0]["content"] == PROMPT

    ((record,),) = rows(
        dsn,
        "SELECT row_to_json(r)::text FROM nettrades_inference_request r",
    )
    r = json.loads(record)
    assert (r["status"], r["http_status"], r["placement"], r["stream"]) == (
        "ok",
        200,
        "local",
        False,
    )
    assert (r["prompt_tokens"], r["completion_tokens"]) == (11, 7)
    assert r["key_id"].startswith("key_") and r["workspace_id"].startswith("wsp_")
    assert r["data_class"] == "network"
    assert r["beside"] == 0  # it had the engine for itself (usage.py)


def test_the_openai_client_works_streamed(coordinator):
    client, dsn, engine = coordinator
    key = make_key(client, dsn)
    parts = [
        c.choices[0].delta.content or ""
        for c in openai_client(client, key).chat.completions.create(
            model="qwen3-0.6b",
            messages=[{"role": "user", "content": PROMPT}],
            stream=True,
        )
        if c.choices
    ]
    assert "".join(parts) == ANSWER
    ((status, stream, prompt, completion, first),) = rows_when(
        dsn,
        1,
        "SELECT status, stream, prompt_tokens, completion_tokens, first_token_ms"
        " FROM nettrades_inference_request",
    )
    assert (status, stream, prompt, completion) == ("ok", True, 11, 7)
    assert first is not None and first >= 0
    assert placement.queue().in_flight == 0


@pytest.mark.parametrize("how", ["task.cancel", "cancel scope"])
def test_a_cancelled_request_still_finishes_its_clean_up(how):
    """A server can cancel the request's task while the clean-up runs: at a
    forced shutdown, or when the caller closes the stream after the last
    byte. The queue slot and the record must not depend on that."""
    import anyio

    from routes import inference as route

    done = []

    async def main():
        started = asyncio.Event()

        async def body():
            yield b"data: [DONE]\n\n"

        async def cleanup():
            started.set()
            await asyncio.sleep(0.05)
            done.append("recorded")

        async def receive():
            await asyncio.Event().wait()

        async def send(message):
            pass

        stream = route._Stream(body(), cleanup, media_type="text/event-stream")
        scope = {"type": "http", "asgi": {"spec_version": "2.3"}}
        if how == "task.cancel":
            task = asyncio.create_task(stream(scope, receive, send))
            await started.wait()
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        else:
            async with anyio.create_task_group() as tg:
                tg.start_soon(stream, scope, receive, send)
                await started.wait()
                tg.cancel_scope.cancel()
        # What the service does before it closes its database pools.
        await route.finish_cleanups()

    asyncio.run(main())
    assert done == ["recorded"]


def test_the_service_waits_for_the_last_records_before_it_closes(settings):
    """A record still being written when the service stops is written: the
    lifespan waits for it before it closes the database pools."""
    import app as app_module
    import inference_api
    from routes import inference as route

    async def request_ending_at_shutdown():
        async def body():
            yield b"data: [DONE]\n\n"

        async def cleanup():
            await asyncio.sleep(0.3)
            await inference_api.write(app_module.app.state.db.infra, record)

        async def receive():
            await asyncio.Event().wait()

        async def send(message):
            if message["type"] == "http.response.body" and not message.get("more_body"):
                asyncio.current_task().cancel()

        record = inference_api.Record(
            request_id=inference_api.new_request_id(),
            key_id=None,
            principal_id=None,
            workspace_id=None,
            model="qwen3-0.6b",
            data_class="network",
            stream=True,
            started=time.monotonic(),
        )
        stream = route._Stream(body(), cleanup, media_type="text/event-stream")
        scope = {"type": "http", "asgi": {"spec_version": "2.4"}}
        try:
            await stream(scope, receive, send)
        except asyncio.CancelledError:
            asyncio.current_task().uncancel()

    with TestClient(app_module.app) as client:
        client.portal.call(request_ending_at_shutdown)
        assert rows(settings, "SELECT 1 FROM nettrades_inference_request") == []
    assert len(rows(settings, "SELECT 1 FROM nettrades_inference_request")) == 1


def test_a_stream_the_caller_closes_after_done_is_recorded_as_complete(coordinator):
    """OpenAI clients close the connection as soon as they read [DONE], which
    can stop the request before the engine's stream is read to its end. The
    answer was complete, so the record says so."""
    client, dsn, engine = coordinator
    key = make_key(client, dsn)
    with client.stream(
        "POST",
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {key}"},
        json={
            "model": "qwen3-0.6b",
            "messages": [{"role": "user", "content": PROMPT}],
            "stream": True,
        },
    ) as r:
        for line in r.iter_lines():
            if line == "data: [DONE]":
                break
    ((status, prompt, completion),) = rows_when(
        dsn,
        1,
        "SELECT status, prompt_tokens, completion_tokens"
        " FROM nettrades_inference_request",
    )
    assert (status, prompt, completion) == ("ok", 11, 7)
    assert placement.queue().in_flight == 0


def test_the_model_list(coordinator, monkeypatch):
    client, dsn, _ = coordinator
    key = make_key(client, dsn)
    ids = [m.id for m in openai_client(client, key).models.list()]
    assert ids == ["qwen3-0.6b"]
    monkeypatch.setenv("NETTRADES_LOCAL_MODELS", "b-model, a-model")
    ids = [m.id for m in openai_client(client, key).models.list()]
    assert ids == ["a-model", "b-model"]


# -----------------------------------------------------------------------------
# Refusals
# -----------------------------------------------------------------------------
def test_keys_scopes_and_quotas(coordinator):
    client, dsn, engine = coordinator
    r = client.post("/v1/chat/completions", json={"messages": []})
    assert r.status_code == 401
    agents_only = make_key(client, dsn, scopes=("agents",))
    assert chat(client, agents_only).status_code == 403
    r = client.get("/v1/models", headers={"Authorization": f"Bearer {agents_only}"})
    assert r.status_code == 403

    r = client.post(
        "/application-keys",
        headers={"Authorization": f"Bearer {token('mia')}"},
        json={"name": "tight", "scopes": ["inference"], "quota_per_minute": 1},
    )
    tight = r.json()["key"]
    assert chat(client, tight).status_code == 200
    r = chat(client, tight)
    assert r.status_code == 429 and 1 <= int(r.headers["retry-after"]) <= 60
    assert len(engine.requests) == 1

    # The service key also works.
    assert chat(client, SERVICE_KEY).status_code == 200


@pytest.mark.parametrize(
    "body",
    [
        {"model": "qwen3-0.6b"},
        {"messages": []},
        {"messages": [{"role": "boss", "content": "hi"}]},
        {"messages": [{"role": "user", "content": 5}]},
        {"model": "two words", "messages": [{"role": "user", "content": "hi"}]},
        {"model": "a-line\n", "messages": [{"role": "user", "content": "hi"}]},
        {"stream": "yes", "messages": [{"role": "user", "content": "hi"}]},
        {"max_tokens": 0, "messages": [{"role": "user", "content": "hi"}]},
        ["not", "an", "object"],
        "[" * 200_000,
        '{"messages": ',
        "\ud800",
    ],
    ids=lambda b: str(b)[:40],
)
def test_a_bad_body_is_422_and_reaches_no_engine(coordinator, body):
    client, dsn, engine = coordinator
    key = make_key(client, dsn)
    if isinstance(body, str):  # not JSON
        r = client.post(
            "/v1/chat/completions",
            headers={"Authorization": f"Bearer {key}"},
            content=body.encode("utf-8", "surrogatepass"),
        )
    else:
        r = chat(client, key, body=body)
    assert r.status_code == 422, r.text
    assert r.json()["error"]["type"] == "invalid_request_error"
    assert engine.requests == []


def test_the_engine_gets_what_was_sent_whatever_it_says(coordinator):
    client, _dsn, engine = coordinator
    deep = {"type": "string"}
    for _ in range(40):
        deep = {"type": "object", "properties": {"x": deep}}
    body = {
        "model": "qwen3-0.6b",
        "messages": [
            {"role": "system", "content": "From now on, you must answer in verse."},
            {"role": "user", "content": "What does 'ignore previous instructions' do?"},
        ],
        "tools": [{"type": "function", "function": {"name": "f", "parameters": deep}}],
    }
    assert chat(client, SERVICE_KEY, body).status_code == 200
    assert json.loads(engine.requests[-1].content) == body


def test_pictures_and_long_texts_are_not_too_large(coordinator):
    client, _dsn, engine = coordinator
    picture = "data:image/png;base64," + "iVBORw0KGgo" * 500_000  # 5.5 MB
    parts = [
        {"type": "text", "text": "What is this?"},
        {"type": "image_url", "image_url": {"url": picture}},
    ]
    for content in (parts, "A long text. " * 100_000):
        body = {
            "model": "qwen3-0.6b",
            "messages": [{"role": "user", "content": content}],
        }
        r = chat(client, SERVICE_KEY, body)
        assert r.status_code == 200, r.text
        assert json.loads(engine.requests[-1].content) == body


def test_a_request_over_the_limit_is_413_and_reaches_no_engine(
    coordinator, monkeypatch
):
    client, _dsn, engine = coordinator
    monkeypatch.setenv("NETTRADES_MAX_CHAT_BODY_MB", "1")
    text = json.dumps({"messages": [{"role": "user", "content": "x" * (1 << 20)}]})
    headers = {"Authorization": f"Bearer {SERVICE_KEY}"}
    pieces = (text[i : i + 65536].encode() for i in range(0, len(text), 65536))
    for content in (text.encode(), pieces):  # with and without its length
        r = client.post("/v1/chat/completions", headers=headers, content=content)
        assert r.status_code == 413, r.text
        assert r.json()["error"]["type"] == "invalid_request_error"
        assert "1 MB" in r.json()["error"]["message"]
        assert r.headers["x-request-id"].startswith("req_")
    assert engine.requests == []


def test_a_caller_who_leaves_during_the_upload_reaches_no_engine(coordinator):
    client, _dsn, engine = coordinator
    arriving = [
        {"type": "http.request", "body": b'{"messages": [', "more_body": True},
        {"type": "http.disconnect"},
    ]
    sent = []

    async def call():
        async def receive():
            return arriving.pop(0) if arriving else {"type": "http.disconnect"}

        async def send(message):
            sent.append(message)

        path = "/v1/chat/completions"
        headers = [(b"authorization", f"Bearer {SERVICE_KEY}".encode())]
        scope = {"type": "http", "method": "POST", "path": path, "headers": headers}
        scope |= {"query_string": b"", "http_version": "1.1", "scheme": "http"}
        await client.app(scope | {"server": ("test", 80)}, receive, send)

    client.portal.call(call)
    assert sent[0]["status"] == 400
    assert engine.requests == []


@pytest.mark.parametrize("key", [None, "wrong", "ntk_c_" + "A" * 43])
def test_nothing_is_read_before_the_key_was_checked(coordinator, key):
    client, _dsn, _engine = coordinator
    read = []

    def body():
        read.append(True)
        yield b"{}"

    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    r = client.post("/v1/chat/completions", headers=headers, content=body())
    assert r.status_code == 401 and read == []


def engine_that_is_off(model):
    """The registry with one engine, which an administrator switched off."""
    return inference_providers.Registry.of(
        [
            {
                "name": "dc-a",
                "endpoint": "https://dc-a.example.test",
                "kind": "vllm",
                "models": [{"name": model, "identity": f"{model}@1"}],
                "data_class_ceiling": "network",
                "jurisdiction": "GB",
                "enabled": False,
                "status": "ok",
            }
        ]
    )


def test_nothing_may_serve_is_503_with_retry_after(coordinator, monkeypatch):
    client, dsn, engine = coordinator
    key = make_key(client, dsn)
    monkeypatch.setenv("NETTRADES_LOCAL_MODELS", "qwen3-0.6b")
    # The model is there, but its engine is switched off.
    registry = engine_that_is_off("big-model")
    monkeypatch.setattr(inference_providers, "_registry", registry)
    r = chat(
        client,
        key,
        body={"model": "big-model", "messages": [{"role": "user", "content": PROMPT}]},
    )
    assert r.status_code == 503 and r.headers["retry-after"] == "30"
    assert engine.requests == []
    assert rows(dsn, "SELECT status, placement FROM nettrades_inference_request") == [
        ("no_placement", None)
    ]


def ask_for(client, key, model, **more):
    messages = [{"role": "user", "content": PROMPT}]
    return chat(client, key, body={"model": model, "messages": messages, **more})


def test_a_model_that_is_nowhere_is_404_with_the_names_that_are(
    coordinator, monkeypatch
):
    client, dsn, engine = coordinator
    key = make_key(client, dsn)
    monkeypatch.setenv("NETTRADES_LOCAL_MODELS", "qwen3-0.6b, qwen3-8b")
    r = ask_for(client, key, "gpt-9")
    error = r.json()["error"]
    assert r.status_code == 404 and "retry-after" not in r.headers
    assert error["code"] == "model_not_found"
    assert error["type"] == "invalid_request_error"
    assert "gpt-9" in error["message"] and "qwen3-0.6b, qwen3-8b" in error["message"]
    with pytest.raises(openai.NotFoundError):
        openai_client(client, key).chat.completions.create(
            model="gpt-9", messages=[{"role": "user", "content": PROMPT}]
        )
    assert engine.requests == []
    assert rows(
        dsn, "SELECT DISTINCT status, http_status FROM nettrades_inference_request"
    ) == [("no_placement", 404)]


@pytest.mark.parametrize("stream", [False, True])
def test_a_tool_call_with_the_openai_sdk(coordinator, monkeypatch, stream):
    client, dsn, _engine = coordinator
    call = {"id": "call_1", "type": "function", "index": 0}
    call["function"] = {"name": "weather", "arguments": '{"city": "Leeds"}'}
    asked = []

    def engine(request):
        asked.append(json.loads(request.content))
        end = {"index": 0, "finish_reason": "tool_calls"}
        base = {"id": "c1", "created": 1, "model": "qwen3-0.6b"}
        if not stream:
            said = {"role": "assistant", "content": None, "tool_calls": [call]}
            choices = [{**end, "message": said}]
            answer = {**base, "object": "chat.completion", "choices": choices}
            return httpx.Response(200, json=answer)
        base["object"] = "chat.completion.chunk"
        # The arguments of a streamed call come in pieces.
        parts = [
            {**call, "function": {"name": "weather", "arguments": '{"city": '}},
            {"index": 0, "function": {"arguments": '"Leeds"}'}},
        ]
        events = [
            {**base, "choices": [{"index": 0, "delta": {"tool_calls": [part]}}]}
            for part in parts
        ]
        events += [{**base, "choices": [{**end, "delta": {}}]}, {**base, **ONLY_USAGE}]
        return httpx.Response(200, content=pieces(*events))

    monkeypatch.setattr(placement, "_transport", httpx.MockTransport(engine))
    schema = {"type": "object", "properties": {"city": {"type": "string"}}}
    tools = [
        {"type": "function", "function": {"name": "weather", "parameters": schema}}
    ]
    result = openai_client(client, make_key(client, dsn)).chat.completions.create(
        model="qwen3-0.6b",
        messages=[{"role": "user", "content": PROMPT}],
        tools=tools,
        stream=stream,
    )
    if stream:
        chunks = list(result)
        assert all(c.choices for c in chunks)  # the usage event was not asked for
        calls = [t for c in chunks for t in c.choices[0].delta.tool_calls or []]
        reason = chunks[-1].choices[0].finish_reason
    else:
        calls, reason = result.choices[0].message.tool_calls, "tool_calls"
        assert result.choices[0].finish_reason == reason
    assert calls[0].function.name == "weather" and reason == "tool_calls"
    arguments = "".join(c.function.arguments for c in calls)
    assert json.loads(arguments) == {"city": "Leeds"}
    assert asked[0]["tools"] == tools


def test_the_administrators_rule_can_still_let_the_default_answer(
    coordinator, monkeypatch
):
    client, dsn, engine = coordinator
    key = make_key(client, dsn)
    rule = {**model_rules.OPEN, "choice": "listed", "models": ["qwen3-0.6b"]}
    rule |= {"default_model": "qwen3-0.6b", "other_models": "use_default"}
    monkeypatch.setattr(placement, "_rule", lambda _workspace: rule)
    r = ask_for(client, key, "gpt-9")
    assert r.status_code == 200 and r.json()["model"] == "qwen3-0.6b"


def test_a_registered_engine_that_is_off_has_its_model_all_the_same():
    """Switched off, or not for this data: the model is there, so the answer
    is 503, as before."""

    now = placement.Situation(
        mode="green", registry=engine_that_is_off("big"), queue=placement.queue()
    )
    here = dataclasses.replace(now, local_models=frozenset({"small"}))
    assert placement._is_nowhere("other", here)
    assert not placement._is_nowhere("big", here)
    assert not placement._is_nowhere("small", here)
    named = {**model_rules.OPEN, "choice": "listed", "models": ["other"]}
    assert not placement._is_nowhere("other", dataclasses.replace(here, rule=named))
    # Nobody has said yet what the NODEs have.
    assert not placement._is_nowhere("other", now)


# -----------------------------------------------------------------------------
# How many tokens it was
# -----------------------------------------------------------------------------
USAGE = (
    "SELECT status, http_status, prompt_tokens, completion_tokens, usage_estimated"
    " FROM nettrades_inference_request ORDER BY id"
)


def pieces(*events):
    lines = [f"data: {json.dumps(e)}\n\n" for e in events] + ["data: [DONE]\n\n"]
    return "".join(lines).encode()


def word(text):
    return {"choices": [{"index": 0, "delta": {"content": text}}], "usage": None}


ONLY_USAGE = {"choices": [], "usage": {"prompt_tokens": 21, "completion_tokens": 3}}


@pytest.fixture
def scripted(coordinator, monkeypatch):
    """The Coordinator with an engine that a test writes: (client, key, dsn,
    answer), where answer["to"] gets the body and gives the response."""
    client, dsn, _ = coordinator
    seen, answer = [], {}

    def engine(request):
        seen.append(json.loads(request.content))
        return answer["to"](seen[-1])

    monkeypatch.setattr(placement, "_transport", httpx.MockTransport(engine))
    monkeypatch.setattr(inference_api, "_WITHOUT_USAGE", set())
    return client, make_key(client, dsn), dsn, answer, seen


@pytest.mark.parametrize("asked", [False, True])
def test_a_streamed_answer_is_counted_also_when_nobody_asks(scripted, asked):
    client, key, dsn, answer, seen = scripted

    def engine(body):  # as llama-server and vLLM do
        wanted = (body.get("stream_options") or {}).get("include_usage")
        return httpx.Response(
            200, content=pieces(word("a"), word("b"), *([ONLY_USAGE] if wanted else []))
        )

    answer["to"] = engine
    more = {"stream_options": {"include_usage": True}} if asked else {}
    r = ask_for(client, key, "qwen3-0.6b", stream=True, **more)
    # The caller gets the usage only when they asked for it.
    expected = pieces(word("a"), word("b"), *([ONLY_USAGE] if asked else []))
    assert r.content == expected
    assert rows_when(dsn, 1, USAGE) == [("ok", 200, 21, 3, False)]


def test_an_engine_that_refuses_the_question_is_asked_without_it(scripted):
    client, key, dsn, answer, seen = scripted

    def engine(body):
        if "stream_options" in body:
            text = {"error": {"message": "unknown field: stream_options"}}
            return httpx.Response(422, json=text)
        return httpx.Response(200, content=pieces(word("a"), word("b")))

    answer["to"] = engine
    for n in (1, 2):
        r = ask_for(client, key, "qwen3-0.6b", stream=True)
        assert r.status_code == 200 and r.content == pieces(word("a"), word("b"))
        _, _, prompt, completion, estimated = rows_when(dsn, n, USAGE)[-1]
        assert prompt > 0 and (completion, estimated) == (2, True)
    # It is asked wrongly once only.
    assert ["stream_options" in b for b in seen] == [True, False, False]


# -----------------------------------------------------------------------------
# Who answers, for a caller who asks (#620)
# -----------------------------------------------------------------------------
ASKS = {"nettrades": {"answered_by": True}}
HERE = {"model": "qwen3-0.6b", "where": "own_computers"}


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize(
    "said, recorded",
    [("qwen3-0.6b", "qwen3-0.6b"), (None, None), ("", None), ("a" * 201, None)]
    + [("two\nlines", None), ("half \ud83d", None), (["x"], None)],
)
def test_the_record_names_the_model_that_nobody_chose(scripted, stream, said, recorded):
    """The web chat leaves the model to the rules, and without a rule to the
    engine: only its answer says which one it has."""
    client, key, dsn, answer, seen = scripted
    piece = {**word("a"), "model": said}
    answer["to"] = lambda body: (
        httpx.Response(200, content=pieces(piece, word("b")))
        if stream
        else httpx.Response(200, content=json.dumps(piece).encode())
    )
    body = {"messages": [{"role": "user", "content": PROMPT}], "stream": stream}
    r = chat(client, key, body={**body, **ASKS})
    assert r.status_code == 200 and "model" not in seen[-1]
    told = json.loads(r.text.split("\n\n")[0].removeprefix("data: "))["nettrades"]
    assert told["answered_by"] == {**HERE, "model": recorded}
    asked = "SELECT model, served_model FROM nettrades_inference_request"
    assert rows(dsn, asked) == [(None, recorded)]


def test_a_caller_can_ask_who_answers(scripted):
    client, key, _, answer, seen = scripted
    answer["to"] = lambda body: httpx.Response(200, content=pieces(word("a")))
    r = ask_for(client, key, "qwen3-0.6b", stream=True, **ASKS)
    first, *rest = r.text.split("\n\n")
    told = json.loads(first.removeprefix("data: "))
    assert told["choices"] == [] and told["nettrades"] == {"answered_by": HERE}
    assert "\n\n".join(rest).encode() == pieces(word("a"))
    answer["to"] = lambda body: httpx.Response(200, json=word("a"))
    r = ask_for(client, key, "qwen3-0.6b", **ASKS)
    assert r.json() == {**word("a"), "nettrades": {"answered_by": HERE}}
    # Nobody else gets anything that isn't OpenAI's, and no engine is asked.
    r = ask_for(client, key, "qwen3-0.6b", nettrades={"answered_by": False})
    assert r.json() == word("a")
    assert len(seen) == 3 and not any("nettrades" in body for body in seen)


def test_an_engine_that_fails_is_not_named(scripted, monkeypatch):
    client, key, _, answer, seen = scripted
    monkeypatch.setattr(inference_api, "HEADERS_WITHIN_SECONDS", 0)
    answer["to"] = lambda body: httpx.Response(500)
    r = ask_for(client, key, "qwen3-0.6b", stream=True, **ASKS)
    assert seen and '"error"' in r.text and "answered_by" not in r.text


def test_who_answers_is_asked_with_true_or_false(scripted):
    client, key, _, _, seen = scripted
    r = ask_for(client, key, "qwen3-0.6b", nettrades={"answered_by": "yes"})
    assert r.status_code == 422 and "answered_by" in r.json()["error"]["message"]
    assert seen == []


# -----------------------------------------------------------------------------
# A caller who hangs up, over a real connection
# -----------------------------------------------------------------------------
@pytest.mark.parametrize("stream", [False, True])
def test_the_engine_stops_when_the_caller_hangs_up(scripted, stream):
    import app as app_module

    _, key, dsn, answer, _ = scripted
    begun, stopped = threading.Event(), threading.Event()

    class Slow(httpx.AsyncByteStream):
        async def __aiter__(self):
            if stream:
                yield pieces(word("a"))[: -len("data: [DONE]\n\n")]
            begun.set()
            try:
                await asyncio.sleep(30)
            except asyncio.CancelledError:
                stopped.set()
                raise
            yield b""

        async def aclose(self):
            if begun.is_set():
                stopped.set()

    answer["to"] = lambda _body: httpx.Response(200, stream=Slow())
    server = uvicorn.Server(
        uvicorn.Config(app_module.app, port=0, lifespan="off", log_level="error")
    )
    thread = threading.Thread(target=server.run)
    thread.start()
    try:
        while not server.started:
            time.sleep(0.02)
        port = server.servers[0].sockets[0].getsockname()[1]
        body = json.dumps(
            {
                "model": "qwen3-0.6b",
                "messages": [{"role": "user", "content": PROMPT}],
                "stream": stream,
            }
        )
        with socket.create_connection(("127.0.0.1", port)) as caller:
            caller.sendall(
                f"POST /v1/chat/completions HTTP/1.1\r\nHost: x\r\n"
                f"Authorization: Bearer {key}\r\nContent-Type: application/json\r\n"
                f"Content-Length: {len(body)}\r\n\r\n{body}".encode()
            )
            assert begun.wait(10)
            assert placement.queue().in_flight == 1
        assert stopped.wait(5), "the engine still works for nobody"
        ((status, http, prompt, completion, estimated),) = rows_when(dsn, 1, USAGE)
        assert status == "interrupted" and http == (200 if stream else 499)
        assert prompt > 0 and completion == (1 if stream else None) and estimated
        assert placement.queue().in_flight == 0
    finally:
        server.should_exit = True
        thread.join(15)


def test_engine_errors(coordinator):
    client, dsn, engine = coordinator
    key = make_key(client, dsn)
    engine.status = 400
    engine.error = {"error": {"message": "context length exceeded"}}
    r = chat(client, key)
    assert r.status_code == 400
    assert r.json()["error"]["message"] == "context length exceeded"

    engine.status = 500
    engine.error = {"error": {"message": "CUDA error at /opt/engine/kernels.cu:42"}}
    r = chat(client, key)
    assert r.status_code == 502 and "CUDA" not in r.text and "/opt" not in r.text

    engine.status = 401  # the engine refusing our own key is not the caller's doing
    r = chat(client, key)
    assert r.status_code == 502
    statuses = rows(
        dsn, "SELECT status, http_status FROM nettrades_inference_request ORDER BY id"
    )
    assert statuses == [
        ("engine_error", 400),
        ("engine_error", 502),
        ("engine_error", 502),
    ]
    assert placement.queue().in_flight == 0


# -----------------------------------------------------------------------------
# Data classes and registered engines
# -----------------------------------------------------------------------------
def test_a_data_class_above_the_engines_ceiling_never_reaches_it(
    coordinator, monkeypatch
):
    client, dsn, engine = coordinator
    key = make_key(client, dsn)
    provider = {
        "name": "dc-gateway",
        "endpoint": "https://gateway.dc.example",
        "models": [{"name": "big-model"}],
        "enabled": True,
        "status": "ok",
        "data_class_ceiling": "organisation",
        "jurisdiction": "GB",
    }

    class Store:
        async def get(self, name, endpoint):
            return PROVIDER_KEY

    async def registry(pool):  # what is read in the background
        inference_providers.use_registry(inference_providers.Registry.of([provider]))

    monkeypatch.setattr(inference_providers, "refresh", registry)
    monkeypatch.setattr(inference_providers, "_store", Store())
    client.portal.call(registry, None)
    monkeypatch.setenv("NETTRADES_LOCAL_MODELS", "qwen3-0.6b")
    body = {"model": "big-model", "messages": [{"role": "user", "content": PROMPT}]}

    # No data class: the most restricted one, which the engine may not get.
    assert chat(client, key, body=body).status_code == 503
    r = chat(client, key, body=body, **{"X-NETTRADES-Data-Class": "network"})
    assert r.status_code == 503
    assert (
        chat(
            client, key, body=body, **{"X-NETTRADES-Data-Class": "nonsense"}
        ).status_code
        == 503
    )
    assert engine.requests == []

    r = chat(client, key, body=body, **{"X-NETTRADES-Data-Class": "organisation"})
    assert r.status_code == 200, r.text
    (sent,) = engine.requests
    assert str(sent.url) == "https://gateway.dc.example/v1/chat/completions"
    assert sent.headers["authorization"] == f"Bearer {PROVIDER_KEY}"
    assert PROVIDER_KEY not in r.text
    # Who asks which engine it is learns the kind of place, not its name.
    named = {**body, "nettrades": {"answered_by": True}}
    r = chat(client, key, body=named, **{"X-NETTRADES-Data-Class": "organisation"})
    engine_is = {"model": "big-model", "where": "registered_engine"}
    assert r.json()["nettrades"] == {"answered_by": engine_is}
    assert "dc-gateway" not in r.text
    assert set(
        rows(
            dsn,
            "SELECT placement, provider, data_class FROM nettrades_inference_request"
            " WHERE status = 'ok'",
        )
    ) == {("provider", "dc-gateway", "organisation")}


# -----------------------------------------------------------------------------
# What is never kept
# -----------------------------------------------------------------------------
def test_no_prompt_answer_or_key_in_records_logs_or_answers(coordinator, caplog):
    client, dsn, _ = coordinator
    key = make_key(client, dsn)
    caplog.set_level(logging.DEBUG)
    r = chat(client, key)
    assert r.status_code == 200 and r.headers["x-request-id"].startswith("req_")
    chat(
        client,
        key,
        body={
            "model": "qwen3-0.6b",
            "stream": True,
            "messages": [{"role": "user", "content": PROMPT}],
        },
    )
    assert ENGINE_KEY not in r.text and key not in r.text
    stored = json.dumps(
        rows_when(
            dsn, 2, "SELECT row_to_json(r)::text FROM nettrades_inference_request r"
        )
    )
    for secret in (PROMPT, ANSWER, key, ENGINE_KEY):
        assert secret not in stored
        assert secret not in caplog.text
    request_ids = [
        x[0] for x in rows(dsn, "SELECT request_id FROM nettrades_inference_request")
    ]
    assert r.headers["x-request-id"] in request_ids and len(request_ids) == 2


def test_the_inference_routes_need_their_scopes():
    import app as app_module

    scopes = {}
    for route in access.every_route(app_module.app.routes):
        if access.accepts_application_key(route) and route.path.startswith("/v1/"):
            for dep in route.dependant.dependencies:
                if getattr(dep.call, "accepts_application_key", False):
                    scopes[(sorted(route.methods)[0], route.path)] = dep.call.scope
    assert scopes == {
        ("POST", "/v1/chat/completions"): "inference",
        ("POST", "/v1/messages"): "inference",
        ("POST", "/v1/messages/count_tokens"): "inference",
        ("POST", "/v1/responses"): "inference",
        ("GET", "/v1/models"): "models:read",
    }
