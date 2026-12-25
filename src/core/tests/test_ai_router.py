"""#435: the AI Router: the order of the engines, failover, the model
"auto", the administrator's policy, and what it shows.

Part 1 tests the decision (placement.plan) with plain records.

Part 2 runs the real app against fresh databases. Two registered gateways
("alpha" and "beta", both with big-model) and the NODEs' endpoint (with
small-model) are fakes behind placement's HTTP transport, so every byte sent
to an engine is seen here. OpenBao is a dict that counts how often it is read.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import time
from pathlib import Path

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient

import engine_errors
import engine_stats
import inference_api
import inference_providers as ip
import operational_mode
import placement
import router_policy
import schema_migrate as sm
from identity import access

INFRA = (
    Path(__file__).resolve().parents[3]
    / "deploy"
    / "docker"
    / "migrations"
    / "nettrades_infra"
)
BIG, SMALL = "big-model", "small-model"


def provider(name, *, models=(BIG,), ceiling="network", **extra):
    return {
        "name": name,
        "endpoint": f"https://{name}.example",
        "kind": "vllm",
        "models": [{"name": m, "identity": m} for m in models],
        "data_class_ceiling": ceiling,
        "jurisdiction": "GB",
        "enabled": True,
        "status": "ok",
    } | extra


# =============================================================================
# Part 1: the decision
# =============================================================================
class World:
    """The engines, and what was measured about them, for one test."""

    def __init__(self, *providers, local=(BIG,), queue_target=4, **policy):
        self.time = 1000.0
        self.stats = engine_stats.EngineStats(lambda: self.time)
        self.queue = placement.LocalQueue(queue_target)
        self.now = placement.Situation(
            mode="sovereign",
            registry=ip.Registry.of(providers),
            queue=self.queue,
            policy=router_policy.DEFAULTS | policy,
            stats=self.stats,
            local_models=set(local) if local is not None else None,
        )

    def measured(self, engine, first_ms, *, model=BIG, token_ms=10, size=0):
        a = self.stats.start(engine, model, size)
        self.time += first_ms / 1000
        a.piece()
        self.time += 100 * token_ms / 1000
        a.piece()
        a.answered(100)
        a.end()

    def failed(self, engine, model=BIG, **how):
        a = self.stats.start(engine, model)
        a.failed(**how)
        a.end()

    def plan(self, model=BIG, data_class="network", **kw):
        return placement.plan(model=model, data_class=data_class, now=self.now, **kw)

    def order(self, model=BIG, **kw):
        return [p.engine for p in self.plan(model, **kw).placements]


def test_the_faster_engine_comes_first():
    w = World(provider("alpha"), provider("beta"), local=())
    w.measured("alpha", 900)
    w.measured("beta", 200)
    assert w.order() == ["beta", "alpha"]
    # The same first token, but beta writes much more slowly.
    w = World(provider("alpha"), provider("beta"), local=())
    w.measured("beta", 200, token_ms=100)
    w.measured("alpha", 200, token_ms=10)
    assert w.order() == ["alpha", "beta"]


def test_an_engine_that_was_never_used_gets_a_chance():
    w = World(provider("alpha"), provider("beta"), local=())
    w.measured("alpha", 100)
    assert w.order() == ["beta", "alpha"]


def test_a_burst_is_spread_over_equal_engines():
    w = World(*(provider(n) for n in ("a", "b", "c")), local=())
    for name in ("a", "b", "c"):
        w.measured(name, 300)
    for _ in range(30):
        w.stats.start(w.plan().first.engine, BIG)
    assert [w.stats.in_flight(n, BIG) for n in ("a", "b", "c")] == [10, 10, 10]


def test_a_slow_engine_gets_little_until_it_is_fast_again():
    w = World(provider("alpha"), provider("beta"), local=())
    w.measured("beta", 300)
    w.measured("alpha", 9_000)
    chosen = []
    for _ in range(40):  # one request every few seconds
        w.time += 3
        name = w.plan().first.engine
        chosen.append(name)
        w.measured(name, 300 if name == "beta" else 9_000)
    assert chosen.count("beta") >= 36 and chosen.count("alpha") >= 1
    # alpha is fast now: it gets its share again.
    chosen = []
    for _ in range(60):
        w.time += 3
        name = w.plan().first.engine
        chosen.append(name)
        w.measured(name, 300)
    assert chosen.count("alpha") >= 15


def test_free_nodes_come_first_while_they_are_quick_enough():
    w = World(provider("alpha"))
    w.measured("alpha", 100)
    w.measured(placement.NODES, 1_500)
    p = w.plan()
    assert [x.engine for x in p.placements] == ["NODEs", "alpha"]
    assert (p.first.state, p.first.reason) == ("ready", "a NODE is free")
    # Slower than the wait target: the expected time decides.
    w.measured(placement.NODES, 6_000)
    p = w.plan()
    assert [x.engine for x in p.placements] == ["alpha", "NODEs"]
    assert "longer than the 2000 ms target" in p.first.reason
    assert p.placements[1].state == "slow"
    # Slow NODEs are still better than a slower engine.
    w.measured("alpha", 60_000)
    assert w.order() == ["NODEs", "alpha"]
    # The administrator allows more time: the NODEs are quick enough again.
    w = World(provider("alpha"), wait_target_ms=10_000)
    w.measured("alpha", 100)
    w.measured(placement.NODES, 6_000)
    assert w.order() == ["NODEs", "alpha"]


def test_busy_nodes_are_a_place_to_wait_when_the_engines_fail():
    w = World(provider("alpha"), queue_target=1)
    w.queue.in_flight = 1
    p = w.plan()
    assert [x.engine for x in p.placements] == ["alpha", "NODEs"]
    assert p.placements[1].state == "busy"


def test_a_resting_engine_goes_to_the_end_but_is_never_left_out():
    w = World(provider("alpha"), provider("beta"), queue_target=1)
    w.failed("alpha")
    w.failed(placement.NODES)
    p = w.plan()
    assert [x.engine for x in p.placements] == ["beta", "NODEs", "alpha"]
    assert "rests for 5 s" in p.placements[2].reason
    w.failed("beta", retry_after=60)
    assert w.order() == ["NODEs", "alpha", "beta"]
    w.time += 5
    assert w.order() == ["NODEs", "alpha", "beta"]
    assert w.plan().first.state == "ready"


def test_a_conversation_stays_on_its_engine_while_that_is_quick_enough():
    w = World(provider("alpha"), provider("beta"), local=())
    w.measured("alpha", 200)
    w.measured("beta", 800)
    assert w.order(previous="beta") == ["beta", "alpha"]
    assert w.plan(previous="beta").first.reason == "the previous turn's engine"
    w.measured("beta", 5_000)  # above the wait target
    assert w.order(previous="beta") == ["alpha", "beta"]
    w.measured("beta", 100)
    w.time += 600
    w.measured("beta", 800)
    w.measured("alpha", 200)
    w.failed("beta")
    assert w.order(previous="beta") == ["alpha", "beta"]


def test_a_conversation_leaves_an_engine_that_is_much_busier_than_another():
    """gamma was down, so everything moved to alpha and beta. Now it is back,
    and the conversations must not all stay where they are. The time to the
    first token is not known here: the callers don't stream."""
    w = World(provider("alpha"), provider("beta"), provider("gamma"), local=())

    def busy(engine, requests):
        return [w.stats.start(engine, BIG) for _ in range(requests)]

    held = busy("alpha", 3)
    assert w.plan(previous="alpha").first.engine == "alpha"  # only a few
    held += busy("alpha", 5) + busy("beta", 6)
    assert w.plan(previous="alpha").first.engine == "gamma"
    # Not more than twice as busy as any other: it stays.
    held += busy("gamma", 4)
    assert w.plan(previous="alpha").first.engine == "alpha"
    # An engine that rests doesn't count: alpha is the best place left.
    for a in held:
        a.end()
    held = busy("alpha", 9) + busy("beta", 5)
    w.failed("gamma")
    assert w.plan(previous="alpha").first.engine == "alpha"


def test_measuring_never_changes_what_is_allowed():
    """The fastest engine by far, but not cleared for the data class, or
    disabled: it is left out, with the reason, whatever was measured."""
    w = World(
        provider("fast", ceiling="organisation"),
        provider("off", enabled=False),
        provider("slow"),
        local=(),
    )
    for name in ("fast", "off"):
        w.measured(name, 1)
    w.measured("slow", 30_000)
    p = w.plan()
    assert [x.engine for x in p.placements] == ["slow"]
    assert {e.engine: e.reason for e in p.excluded} == {
        "fast": "it may not receive data class 'network'",
        "off": "it is disabled",
        "NODEs": "no NODE serves model 'big-model'",
    }
    assert w.order(data_class="organisation") == ["fast", "slow"]


def test_the_number_of_tries_is_the_administrators():
    w = World(*(provider(n) for n in "abcdef"), local=())
    p = w.plan()
    assert len(p.placements) == 6
    assert len(p.tries(router_policy.DEFAULTS)) == 3
    assert len(p.tries(router_policy.DEFAULTS | {"max_attempts": 5})) == 5
    assert len(p.tries(router_policy.DEFAULTS | {"failover": False})) == 1


# -----------------------------------------------------------------------------
# "auto"
# -----------------------------------------------------------------------------
def entry(model, *, images=False, tools=True, context_tokens=None):
    return {
        "model": model,
        "images": images,
        "tools": tools,
        "context_tokens": context_tokens,
    }


def auto_world(**kw):
    kw.setdefault("auto_models", [entry(BIG), entry(SMALL)])
    return World(provider("alpha"), local=(SMALL,), **kw)


def chosen(w, **kw):
    p = w.plan("auto", **kw).first
    return p.engine, p.model


def test_auto_is_the_best_model_that_can_begin_in_time():
    w = auto_world()
    assert chosen(w) == ("alpha", BIG)
    w.measured("alpha", 1_900)
    assert chosen(w) == ("alpha", BIG)
    w.measured("alpha", 5_000)
    assert chosen(w) == ("NODEs", SMALL)
    # Every engine of both models is tried when one fails.
    assert [(p.engine, p.model) for p in w.plan("auto").placements] == [
        ("NODEs", SMALL),
        ("alpha", BIG),
    ]


def test_auto_without_a_quick_model_is_the_fastest_and_resting_ones_come_last():
    w = auto_world(queue_target=1)
    w.measured("alpha", 9_000)
    w.measured(placement.NODES, 4_000, model=SMALL)
    assert chosen(w) == ("NODEs", SMALL)
    w.measured(placement.NODES, 20_000, model=SMALL)
    assert chosen(w) == ("alpha", BIG)
    w.failed("alpha")
    assert chosen(w) == ("NODEs", SMALL)
    w.queue.in_flight = 1  # busy is still better than one that just failed
    assert chosen(w) == ("NODEs", SMALL)


def test_auto_leaves_out_models_that_can_not_take_the_request():
    models = [
        entry(BIG, tools=False, context_tokens=8_000),
        entry(SMALL, images=True, context_tokens=2_000),
    ]
    w = auto_world(auto_models=models)
    needs = placement.Needs
    assert chosen(w) == ("alpha", BIG)
    assert chosen(w, needs=needs(images=True)) == ("NODEs", SMALL)
    assert chosen(w, needs=needs(tools=True)) == ("NODEs", SMALL)
    assert chosen(w, needs=needs(prompt_tokens=7_000)) == ("alpha", BIG)
    with pytest.raises(placement.Unsuitable) as e:
        w.plan("auto", needs=needs(prompt_tokens=7_000, answer_tokens=2_000))
    assert "longer than its 8000 tokens" in str(e.value)
    with pytest.raises(placement.Unsuitable, match="can't read pictures"):
        w.plan("auto", needs=needs(images=True, prompt_tokens=3_000))


def test_auto_obeys_the_data_class_like_any_other_model():
    w = World(
        provider("alpha", ceiling="shareable"),
        local=(SMALL,),
        auto_models=[entry(BIG), entry(SMALL)],
    )
    assert chosen(w) == ("NODEs", SMALL)
    assert chosen(w, data_class="shareable") == ("alpha", BIG)
    w = World(
        provider("alpha", ceiling="shareable"), local=(), auto_models=[entry(BIG)]
    )
    with pytest.raises(placement.NoPlacement, match="data class 'network'"):
        w.plan("auto")


def test_auto_without_a_list_is_the_default_model(monkeypatch):
    monkeypatch.delenv("NETTRADES_DEFAULT_MODEL", raising=False)
    w = World(provider("alpha"), local=(SMALL,))
    p = w.plan("auto").first
    assert (p.engine, p.model) == ("NODEs", None)
    monkeypatch.setenv("NETTRADES_DEFAULT_MODEL", BIG)
    assert chosen(w) == ("alpha", BIG)
    monkeypatch.setenv("NETTRADES_DEFAULT_MODEL", "auto")
    assert w.plan("auto").first.model is None
    # The other way round: "auto" as the default model.
    w = auto_world()
    assert w.plan(None).first.model == BIG


def test_the_nodes_default_model_is_a_model(monkeypatch):
    """ "auto" as the default asks for a choice; the NODEs don't have it."""
    monkeypatch.setenv("NETTRADES_DEFAULT_MODEL", "auto")
    monkeypatch.setenv("MODEL_NAME", SMALL)
    assert placement.local_default() == SMALL
    monkeypatch.delenv("MODEL_NAME")
    assert placement.local_default() is None


def test_auto_does_not_count_on_models_the_nodes_may_not_have():
    """Without a list of the NODEs' models they take any name, so the names
    in the automatic choice say nothing about them; their default does."""
    w = World(local=None, auto_models=[entry(BIG), entry(SMALL)])
    with pytest.raises(placement.NoPlacement):
        w.plan("auto")
    w.now = placement.dataclasses.replace(w.now, local_default=SMALL)
    assert chosen(w) == ("NODEs", SMALL)


# -----------------------------------------------------------------------------
# Conversations, needs, speed
# -----------------------------------------------------------------------------
def test_a_conversation_is_known_by_its_beginning():
    clock = [0.0]
    c = placement.Conversations(lambda: clock[0])
    system = {"role": "system", "content": "Be brief."}
    first = {"role": "user", "content": "What is a NODE?"}
    later = [
        system,
        first,
        {"role": "assistant", "content": "A computer."},
        {"role": "user", "content": "And a HUB?"},
    ]
    one = c.key(BIG, "key_1", [system, first])
    assert one == c.key(BIG, "key_1", later)
    parts = [{"type": "text", "text": "What is a NODE?"}]
    assert one == c.key(BIG, "key_1", [system, {"role": "user", "content": parts}])
    others = [
        c.key(SMALL, "key_1", later),
        c.key(BIG, "key_2", later),
        c.key(BIG, "key_1", [first]),
        c.key(BIG, "key_1", [system, {"role": "user", "content": "Hello"}]),
    ]
    assert one not in others

    c.served(one, "alpha")
    assert c.engine(one) == "alpha" and c.engine(others[0]) is None
    clock[0] += c.KEEP_SECONDS + 1
    assert c.engine(one) is None
    c.served(one, "alpha")
    c.served(one, None)  # a NODE served the last turn
    assert c.engine(one) is None


def test_the_memory_of_conversations_is_limited(monkeypatch):
    monkeypatch.setattr(placement.Conversations, "MOST", 10)
    c = placement.Conversations()
    for n in range(100):
        c.served(n, "alpha")
    assert c.engine(89) is None and c.engine(90) == "alpha"


def test_what_a_request_needs():
    def needs(content="", **more):
        return inference_api.needs_of(
            {"messages": [{"role": "user", "content": content}], **more}
        )

    assert needs("x" * 3000) == placement.Needs(prompt_tokens=1000)
    assert needs("\u6f22" * 1000).prompt_tokens == 1000  # three bytes each
    picture = {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA"}}
    seen = needs([{"type": "text", "text": "x" * 300}, picture])
    assert seen.images and seen.prompt_tokens == 100 + inference_api.IMAGE_TOKENS
    seen = needs("hi", tools=[{"type": "function"}], max_tokens=500)
    assert seen.tools and seen.answer_tokens == 500 and seen.prompt_tokens > 0


def test_99_of_100_decisions_take_less_than_5_ms():
    """100 engines that all have the model, with measurements, in the busiest
    case (the NODEs are busy, so everything is weighed), for a named model
    and for the automatic choice among ten."""
    models = [f"model-{n}" for n in range(10)]
    w = World(
        *(provider(f"engine-{n:03}", models=models) for n in range(100)),
        local=models,
        queue_target=1,
        auto_models=[entry(m) for m in models],
    )
    w.queue.in_flight = 1
    for n in range(100):
        for m in models:
            w.stats.start(f"engine-{n:03}", m).piece()
    for model in ("model-5", "auto"):
        taken = []
        for _ in range(1000):
            # This thread's own processor time: a busy test machine must not
            # decide the result.
            start = time.thread_time()
            w.plan(model)
            taken.append(time.thread_time() - start)
        taken.sort()
        p99 = taken[int(len(taken) * 0.99)] * 1000
        assert p99 < 5, f"{model}: {p99:.2f} ms"


# =============================================================================
# Part 2: the app
# =============================================================================
SERVICE_KEY = "test-service-key-0123456789"
AUTH = {"Authorization": f"Bearer {SERVICE_KEY}"}
KEYS = {"alpha": "alpha-key-in-openbao", "beta": "beta-key-in-openbao"}
INTERNAL = "CUDA error at /opt/engine/kernels.cu:42"
QUESTION = "What changed in the quarterly figures?"


def sse(*events, done=True):
    text = "".join(f"data: {json.dumps(e)}\n\n" for e in events)
    return (text + ("data: [DONE]\n\n" if done else "")).encode()


def piece(text):
    return {
        "object": "chat.completion.chunk",
        "choices": [{"delta": {"content": text}}],
    }


def answered(host, body):
    """A complete answer that says which engine gave it."""
    usage = {"prompt_tokens": 11, "completion_tokens": 9}
    if body.get("stream"):
        last = {"choices": [{"delta": {}, "finish_reason": "stop"}], "usage": usage}
        return httpx.Response(200, content=sse(piece("from "), piece(host), last))
    message = {"role": "assistant", "content": f"from {host}"}
    return httpx.Response(
        200,
        json={
            "object": "chat.completion",
            "model": body.get("model"),
            "choices": [{"index": 0, "message": message}],
            "usage": usage,
        },
    )


class Engines:
    """Every engine of the organisation, by host name. ``how[name]`` makes one
    of them do something else than answer: a status, an exception, or a
    coroutine function that gets the request's body."""

    def __init__(self):
        self.calls = []
        self.bodies = []
        self.how = {}
        self.keys = dict(KEYS)

    @property
    def names(self):
        return [name for name, _key in self.calls]

    async def __call__(self, request):
        name = request.url.host.split(".")[0]
        key = request.headers.get("authorization", "").removeprefix("Bearer ")
        body = json.loads(request.content)
        self.calls.append((name, key))
        self.bodies.append(body)
        if name in self.keys and key != self.keys[name]:
            return httpx.Response(401, json={"error": {"message": INTERNAL}})
        how = self.how.get(name)
        if isinstance(how, int):
            return httpx.Response(how, json={"error": {"message": INTERNAL}})
        if isinstance(how, Exception):
            raise how
        if how is not None:
            return await how(body)
        return answered(name, body)


class OpenBao:
    """The credential store, counting its readers."""

    def __init__(self):
        self.keys, self.reads = dict(KEYS), 0

    async def get(self, name, endpoint):
        self.reads += 1
        if name not in self.keys:
            raise ip.CredentialStoreError("OpenBao is sealed")
        return self.keys[name]


class App:
    """The running service, with what surrounds it."""

    def __init__(self, client, dsn, engines, openbao):
        self.client, self.dsn = client, dsn
        self.engines, self.openbao = engines, openbao

    def ask(self, *, stream=False, model=BIG, content=QUESTION, headers=None, **more):
        return self.client.post(
            "/v1/chat/completions",
            headers=AUTH | (headers or {}),
            json={
                "model": model,
                "messages": [{"role": "user", "content": content}],
                "stream": stream,
                **more,
            },
        )

    def text(self, r):
        """The answer's text, streamed or not."""
        if not r.headers["content-type"].startswith("text/event-stream"):
            return r.json()["choices"][0]["message"]["content"]
        out = ""
        for line in r.text.splitlines():
            if line.startswith("data: {"):
                for c in json.loads(line[6:]).get("choices", ()):
                    out += c.get("delta", {}).get("content") or ""
        return out

    def rows(self, sql):
        with psycopg.connect(self.dsn) as conn:
            return conn.execute(sql).fetchall()

    def records(self, count):
        """provider, status, http_status, attempts, served_model per request.
        A streamed one is written just after its last byte."""
        until = time.monotonic() + 10
        while True:
            found = self.rows(
                "SELECT provider, status, http_status, attempts, served_model"
                " FROM nettrades_inference_request ORDER BY id"
            )
            if len(found) >= count or time.monotonic() > until:
                return found
            time.sleep(0.02)

    def policy(self, **changes):
        r = self.client.put(
            "/router-policy", headers=AUTH, json=router_policy.DEFAULTS | changes
        )
        assert r.status_code == 200, r.text
        return r.json()

    def engine(self, name):
        found = self.client.get("/inference/engines", headers=AUTH).json()["engines"]
        return next(e for e in found if e["engine"] == name)


@pytest.fixture
def running(monkeypatch, pg_database):
    dsn = pg_database()
    sm.migrate(dsn, INFRA, log=lambda *_: None)
    with psycopg.connect(dsn) as conn:
        for name in KEYS:
            conn.execute(
                "INSERT INTO nettrades_inference_provider (name, kind, endpoint,"
                " models, data_class_ceiling, jurisdiction, credential_ref, status,"
                " created_by, changed_by)"
                " VALUES (%s, 'vllm', %s, %s, 'network', 'GB', 'x', 'ok', 't', 't')",
                (
                    name,
                    f"https://{name}.example",
                    json.dumps([{"name": BIG, "identity": BIG}]),
                ),
            )
    for name, value in {
        "INFRA_DATABASE_URL": dsn,
        "CHECKPOINT_DATABASE_URL": pg_database(),
        "NETTRADES_ODOO_NODE_IMPORT": "off",
        "LANGGRAPH_API_KEY": SERVICE_KEY,
        "ENVIRONMENT": "production",
        "LLM_BASE_URL": "http://nodes:8080/v1",
        "NETTRADES_LOCAL_MODELS": SMALL,
    }.items():
        monkeypatch.setenv(name, value)
    for name in (
        "AUTH_ENABLED",
        "DYNAMO_API_KEY",
        "MODEL_NAME",
        "NETTRADES_DEFAULT_MODEL",
        "NETTRADES_OIDC_ISSUER",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(access, "_recorder", access._Recorder())
    import app as app_module

    engines, openbao = Engines(), OpenBao()
    with TestClient(app_module.app, raise_server_exceptions=False) as client:
        monkeypatch.setattr(ip, "_store", openbao)
        monkeypatch.setattr(placement, "_transport", httpx.MockTransport(engines))
        yield App(client, dsn, engines, openbao)


# -----------------------------------------------------------------------------
# Failover
# -----------------------------------------------------------------------------
async def _nothing(body):
    return httpx.Response(200, content=b"")


FAILURES = {
    "can't be reached": httpx.ConnectError("refused"),
    "breaks the connection": httpx.RemoteProtocolError("closed"),
    "is broken": 500,
    "is overloaded": 503,
    "has too many requests": 429,
    "no longer has the model": 404,
    "refuses the Coordinator's key": 403,
    "sends an empty answer": _nothing,
}


@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])
@pytest.mark.parametrize("how", FAILURES.values(), ids=FAILURES.keys())
def test_the_next_engine_answers_when_one(running, how, stream):
    running.engines.how["alpha"] = how
    r = running.ask(stream=stream)
    assert r.status_code == 200, r.text
    assert running.text(r) == "from beta"
    assert running.engines.names[0] == "alpha" and running.engines.names[-1] == "beta"
    assert running.records(1) == [("beta", "ok", 200, 2, BIG)]
    # alpha rests now, so the next request goes straight to beta.
    before = len(running.engines.calls)
    assert running.text(running.ask(stream=stream)) == "from beta"
    assert running.engines.names[before:] == ["beta"]
    alpha = running.engine("alpha")
    rests = [
        alpha["resting_seconds"],
        *(m["resting_seconds"] for m in alpha["measured"]),
    ]
    assert max(rests) > 0


@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])
def test_a_request_that_is_itself_refused_is_not_sent_again(running, stream):
    async def refuse(body):
        return httpx.Response(400, json={"error": {"message": "n must be 1"}})

    running.engines.how["alpha"] = refuse
    r = running.ask(stream=stream, n=2)
    assert r.status_code == 400 and r.json()["error"]["message"] == "n must be 1"
    assert running.engines.names == ["alpha"]
    assert running.records(1) == [("alpha", "engine_error", 400, 1, BIG)]
    assert running.engine("alpha")["measured"][0]["resting_seconds"] == 0


@pytest.mark.parametrize(
    "error",
    [
        {
            "type": "exceed_context_size_error",
            "message": "the request exceeds the available context size",
        },
        {"code": "context_length_exceeded", "message": "too long"},
        {"message": "This model's maximum context length is 4096 tokens."},
    ],
    ids=["llama.cpp", "OpenAI", "vLLM"],
)
def test_a_conversation_too_long_for_one_engine_goes_to_the_next(running, error):
    async def too_long(body):
        return httpx.Response(400, json={"error": error})

    running.engines.how["alpha"] = too_long
    assert running.text(running.ask()) == "from beta"
    assert running.engines.names == ["alpha", "beta"]
    assert running.engine("alpha")["measured"][0]["resting_seconds"] == 0
    # Too long for every engine: the caller learns why.
    running.engines.how["beta"] = too_long
    r = running.ask()
    assert r.status_code == 400 and r.json()["error"]["message"] == error["message"]


def test_the_administrator_can_switch_failover_off(running):
    running.engines.how["alpha"] = 500
    running.policy(failover=False)
    r = running.ask()
    assert r.status_code == 502 and running.engines.names == ["alpha"]
    running.policy(failover=True, max_attempts=1)
    running.engines.how["beta"] = 500
    assert running.ask().status_code == 502
    assert running.engines.names == ["alpha", "beta"]


@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])
def test_when_every_engine_fails_the_caller_gets_one_plain_error(running, stream):
    running.engines.how = {"alpha": 500, "beta": 500}
    r = running.ask(stream=stream)
    assert r.status_code == 502
    assert r.json()["error"]["message"] == "the engine could not answer"
    assert INTERNAL not in r.text and "beta" not in r.text
    assert running.engines.names == ["alpha", "beta"]
    assert running.records(1) == [("beta", "engine_error", 502, 2, BIG)]
    # Nothing else is left, so resting engines are tried all the same.
    running.engines.how = {}
    assert running.ask(stream=stream).status_code == 200


def test_an_overloaded_engines_retry_after_reaches_the_caller(running):
    async def busy(body):
        return httpx.Response(429, json={}, headers={"Retry-After": "42"})

    running.engines.how = {"alpha": 503, "beta": busy}
    r = running.ask()
    assert r.status_code == 429 and r.headers["retry-after"] == "42"
    assert 40 <= running.engine("beta")["measured"][0]["resting_seconds"] <= 42


# -----------------------------------------------------------------------------
# Streams
# -----------------------------------------------------------------------------
def streaming(*chunks, then=None):
    """An engine that sends these chunks and then ends, or breaks."""

    async def how(body):
        async def content():
            for chunk in chunks:
                if isinstance(chunk, float):
                    await asyncio.sleep(chunk)
                else:
                    yield chunk
            if then is not None:
                raise then

        return httpx.Response(200, content=content())

    return how


def test_an_answer_that_has_begun_is_never_started_again(running):
    running.engines.how["alpha"] = streaming(
        sse(piece("The figures "), done=False), then=httpx.ReadError("gone")
    )
    r = running.ask(stream=True)
    assert r.status_code == 200 and running.text(r) == "The figures "
    last = json.loads(r.text.strip().splitlines()[-1].removeprefix("data: "))
    assert last["error"]["type"] == "engine_error" and "[DONE]" not in r.text
    assert running.engines.names == ["alpha"]
    assert running.records(1) == [("alpha", "interrupted", 200, 1, BIG)]
    assert running.engine("alpha")["resting_seconds"] > 0
    assert running.text(running.ask(stream=True)) == "from beta"


def test_an_error_event_counts_like_an_error_answer(running):
    """Engines can fail after they have sent their status 200."""
    error = {"error": {"code": 500, "message": INTERNAL}}
    running.engines.how["alpha"] = streaming(b": hello\n\n", sse(error))
    r = running.ask(stream=True)
    assert running.text(r) == "from beta" and INTERNAL not in r.text
    # Later in the answer it ends it, without the engine's internals.
    running.engines.how["beta"] = streaming(sse(piece("Half"), done=False), sse(error))
    r = running.ask(stream=True)
    assert running.text(r) == "Half" and INTERNAL not in r.text
    assert '"engine_error"' in r.text and "[DONE]" not in r.text
    assert running.records(2)[1][:3] == ("beta", "engine_error", 200)


def test_a_stream_is_passed_on_unchanged(running):
    """Whatever the engine's chunks are cut into, the bytes are the same."""
    whole = b": note\r\n\r\n" + sse(
        piece("caf\u00e9 \u6f22"), piece('"error": not one'), {"usage": None}
    )
    cut = [whole[i : i + 7] for i in range(0, len(whole), 7)]
    running.engines.how["alpha"] = streaming(*cut)
    assert running.ask(stream=True).content == whole
    # Without a line break at the end.
    running.engines.how["alpha"] = streaming(whole.rstrip())
    assert running.ask(stream=True).content == whole.rstrip()


def test_an_engine_that_does_not_begin_in_time_is_left_for_the_next(running):
    running.policy(first_token_limit_seconds=1)
    running.engines.how["alpha"] = streaming(b": hello\n\n", 30.0, sse(piece("late")))
    started = time.monotonic()
    assert running.text(running.ask(stream=True)) == "from beta"
    assert 1 <= time.monotonic() - started < 10
    # alpha rests now. A late answer from beta is better than going back to an
    # engine that has just failed, so beta gets the time it needs.
    running.engines.how["beta"] = streaming(1.3, sse(piece("late, but here")))
    running.engines.how["alpha"] = 500
    assert running.text(running.ask(stream=True)) == "late, but here"


def test_while_nothing_has_answered_yet_the_connection_is_kept_alive(
    running, monkeypatch
):
    monkeypatch.setattr(inference_api, "HEADERS_WITHIN_SECONDS", 0.05)
    monkeypatch.setattr(inference_api, "KEEP_ALIVE_SECONDS", 0.1)
    running.engines.how["alpha"] = streaming(0.5, sse(piece("Here it is")))
    r = running.ask(stream=True)
    assert r.status_code == 200 and running.text(r) == "Here it is"
    waiting = inference_api.WAITING.decode()
    assert r.text.startswith(waiting * 3) and waiting not in r.text.split("data:", 1)[1]
    # Everything fails after the headers have gone out: an error event.
    running.engines.how["alpha"] = streaming(0.3, then=httpx.ReadError("gone"))
    running.engines.how["beta"] = 500
    r = running.ask(stream=True)
    assert r.status_code == 200 and '"engine_error"' in r.text
    assert running.records(2)[1] == ("beta", "engine_error", 200, 2, BIG)


def test_the_engine_is_released_when_the_caller_goes_away(running, monkeypatch):
    """The caller hangs up while the NODEs are still reading the prompt: the
    connection to them is closed and their place in the queue is free."""
    import app as app_module

    monkeypatch.setattr(inference_api, "HEADERS_WITHIN_SECONDS", 0.05)
    monkeypatch.setattr(inference_api, "KEEP_ALIVE_SECONDS", 0.05)
    seen = []

    async def scenario():
        reading = asyncio.Event()

        async def never(body):
            reading.set()
            try:
                await asyncio.sleep(30)
            except asyncio.CancelledError:
                seen.append("closed")
                raise

        running.engines.how["nodes"] = never
        body = json.dumps(
            {
                "model": SMALL,
                "stream": True,
                "messages": [{"role": "user", "content": QUESTION}],
            }
        ).encode()
        sent = [{"type": "http.request", "body": body, "more_body": False}]

        async def receive():
            if sent:
                return sent.pop()
            await reading.wait()
            seen.append(("in the queue", placement.queue().in_flight))
            await asyncio.sleep(0.2)
            return {"type": "http.disconnect"}

        async def send(message):
            pass

        scope = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": "/v1/chat/completions",
            "raw_path": b"/v1/chat/completions",
            "query_string": b"",
            "root_path": "",
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
                (b"authorization", f"Bearer {SERVICE_KEY}".encode()),
            ],
            "client": ("127.0.0.1", 1),
            "server": ("testserver", 80),
        }
        async with asyncio.timeout(10):
            await app_module.app(scope, receive, send)

    running.client.portal.call(scenario)
    assert seen == [("in the queue", 1), "closed"]
    assert placement.queue().in_flight == 0
    assert placement.stats().in_flight(placement.NODES, SMALL) == 0
    assert running.records(1)[0][:2] == (None, "interrupted")


# -----------------------------------------------------------------------------
# "auto"
# -----------------------------------------------------------------------------
def test_auto_lets_the_router_choose(running):
    listed = {
        m["id"] for m in running.client.get("/v1/models", headers=AUTH).json()["data"]
    }
    assert listed == {BIG, SMALL}
    body = running.policy(auto_models=[entry(BIG), entry("planned"), entry(SMALL)])
    assert body["not_served_now"] == ["planned"]
    listed = {
        m["id"] for m in running.client.get("/v1/models", headers=AUTH).json()["data"]
    }
    assert listed == {"auto", BIG, SMALL}

    r = running.ask(model="auto")
    assert running.text(r) == "from alpha" and r.json()["model"] == BIG
    assert running.engines.bodies[-1]["model"] == BIG
    # Its engines fail: the next model of the list serves.
    running.engines.how = {"alpha": 500, "beta": 500}
    assert running.text(running.ask(model="auto")) == "from nodes"
    assert running.engines.bodies[-1]["model"] == SMALL
    asked = running.rows(
        "SELECT model, served_model FROM nettrades_inference_request ORDER BY id"
    )
    assert asked == [("auto", BIG), ("auto", SMALL)]
    # A model the caller names is never replaced (ADR-007).
    assert running.ask(model=BIG).status_code == 502


def test_auto_says_why_no_model_can_take_the_request(running):
    running.policy(auto_models=[entry(BIG)])
    picture = {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA"}}
    r = running.ask(model="auto", content=[{"type": "text", "text": "?"}, picture])
    assert r.status_code == 422
    assert "can't read pictures" in r.json()["error"]["message"]
    assert running.engines.calls == []


def test_a_request_without_a_model_gets_the_defaults_name(running, monkeypatch):
    """Engines behind a gateway need the model's name in the body."""
    monkeypatch.setenv("NETTRADES_DEFAULT_MODEL", BIG)
    assert running.text(running.ask(model=None)) == "from alpha"
    assert running.engines.bodies[-1]["model"] == BIG


# -----------------------------------------------------------------------------
# What routing reads, and when
# -----------------------------------------------------------------------------
def test_a_request_waits_for_neither_the_registry_nor_openbao(running, monkeypatch):
    running.client.portal.call(ip.warm_keys)
    assert running.openbao.reads == 2

    async def no(*_a, **_kw):
        raise AssertionError("read while a request was waiting")

    for module, name in (
        (ip, "list_providers"),
        (router_policy, "read"),
        (operational_mode, "read"),
    ):
        monkeypatch.setattr(module, name, no)
    for _ in range(5):
        r = running.ask()
        assert r.status_code == 200, r.text
    assert running.openbao.reads == 2
    ((slowest,),) = running.rows(
        "SELECT max(route_us) FROM nettrades_inference_request"
    )
    assert 0 < slowest < 100_000
    name, _, duration = r.headers["server-timing"].partition(";dur=")
    assert name == "route" and 0 < float(duration) < 100


def test_a_key_replaced_in_openbao_is_used_at_once(running):
    assert running.text(running.ask()) == "from alpha"
    running.openbao.keys["alpha"] = running.engines.keys["alpha"] = "a-new-key"
    assert running.text(running.ask()) == "from alpha"
    assert [key for _name, key in running.engines.calls] == [
        KEYS["alpha"],
        KEYS["alpha"],
        "a-new-key",
    ]
    assert running.records(2)[1] == ("alpha", "ok", 200, 1, BIG)


def test_a_key_that_can_not_be_read_is_a_failed_engine(running):
    del running.openbao.keys["alpha"]
    assert running.text(running.ask()) == "from beta"
    assert running.engines.names == ["beta"]


def test_a_key_is_only_ever_sent_to_the_endpoint_it_was_read_for(running):
    assert running.text(running.ask()) == "from alpha"
    moved = [
        provider("alpha", endpoint="https://elsewhere.example"),
        provider("beta", enabled=False),
    ]
    running.client.portal.call(lambda: ip.use_registry(ip.Registry.of(moved)))
    assert ip._keys == {}
    running.openbao.keys["alpha"] = "the-key-for-elsewhere"
    running.ask()
    assert running.engines.calls[-1] == ("elsewhere", "the-key-for-elsewhere")


def test_switching_an_engine_off_applies_to_the_next_request(running):
    assert running.text(running.ask()) == "from alpha"
    ip_off = running.client.post("/inference-providers/alpha/disable", headers=AUTH)
    assert ip_off.status_code == 200
    assert running.text(running.ask()) == "from beta"


class HeldBack:
    """The database, with answers that arrive late: a read has its rows, but
    goes on only once ``go`` is set."""

    def __init__(self, pool, reads):
        self.pool, self.left = pool, reads
        self.read, self.go = asyncio.Event(), asyncio.Event()

    @contextlib.asynccontextmanager
    async def connection(self):
        async with self.pool.connection() as conn:
            yield conn
        self.left -= 1
        if not self.left:
            self.read.set()
        await self.go.wait()


def test_a_slow_read_never_undoes_a_later_change(running):
    """The reads in the background can begin before a change and end after it."""
    import app as app_module

    pool = app_module.app.state.db.infra

    async def scenario():
        slow = HeldBack(pool, reads=3)
        operational_mode.configure(slow)
        async with asyncio.TaskGroup() as reads:
            reads.create_task(ip.refresh(slow))
            reads.create_task(router_policy.refresh(slow))
            reads.create_task(operational_mode.refresh())
            await slow.read.wait()
            operational_mode.configure(pool)
            await ip.set_enabled(pool, "alpha", False, changed_by="t")
            await router_policy.set_policy(
                pool, router_policy.DEFAULTS | {"max_attempts": 1}, changed_by="t"
            )
            await operational_mode.set_mode(pool, "hybrid", changed_by="t")
            slow.go.set()
        return (
            ip.registry().still_serves("alpha", "https://alpha.example"),
            router_policy.current()["max_attempts"],
            operational_mode.cached_mode(),
        )

    assert running.client.portal.call(scenario) == (False, 1, "hybrid")


def test_an_engine_switched_off_meanwhile_is_not_asked(running):
    """beta is in the plan, but is disabled while alpha has the request."""
    import app as app_module

    async def fail(body):
        pool = app_module.app.state.db.infra
        await ip.set_enabled(pool, "beta", False, changed_by="t")
        return httpx.Response(500)

    running.engines.how["alpha"] = fail
    r = running.ask()
    assert r.status_code == 503 and "no longer in use" in r.json()["error"]["message"]
    assert running.engines.names == ["alpha"]
    assert running.engine("beta")["measured"][0]["resting_seconds"] == 0


def test_a_stricter_mode_applies_to_the_attempts_still_to_come(running, monkeypatch):
    """The NODEs' endpoint is outside the organisation, which only the Cloud
    mode allows; the mode changes while the engines are tried."""
    mode = ["cloud"]
    monkeypatch.setattr(operational_mode, "cached_mode", lambda: mode[0])
    monkeypatch.setenv("LLM_BASE_URL", "https://nodes.example.com/v1")
    monkeypatch.setenv("NETTRADES_LOCAL_MODELS", f"{BIG},{SMALL}")
    assert running.text(running.ask()) == "from nodes"

    async def fail(body):
        mode[0] = "sovereign"
        return httpx.Response(500)

    # The NODEs rest, so they are asked last.
    nodes = placement.stats().start(placement.NODES, BIG)
    nodes.failed()
    nodes.end()
    running.engines.how = {"alpha": 500, "beta": fail}
    before = len(running.engines.calls)
    r = running.ask()
    assert r.status_code == 503 and "100% Sovereign AI" in r.json()["error"]["message"]
    assert running.engines.names[before:] == ["alpha", "beta"]


def test_a_request_has_one_time_limit_for_all_its_attempts(running, monkeypatch):
    async def never(body):
        await asyncio.sleep(30)

    monkeypatch.setattr(placement, "REQUEST_SECONDS", 0.5)
    running.engines.how["alpha"] = never
    r = running.ask()
    assert r.status_code == 504 and running.engines.names == ["alpha"]
    assert running.records(1) == [("alpha", "engine_error", 504, 1, BIG)]
    # beta had no part in it.
    assert running.engine("beta")["measured"] == []


def test_the_connections_are_shared_and_keep_no_cookies(running):
    async def cookie(body):
        r = answered("alpha", body)
        r.headers["set-cookie"] = "session=1; Path=/"
        return r

    running.engines.how["alpha"] = cookie
    assert running.text(running.ask()) == "from alpha"

    async def look():
        client = placement.engine_client()
        assert client is placement.engine_client()
        assert len(client.cookies.jar) == 0
        assert client.follow_redirects is False
        return client.headers

    headers = running.client.portal.call(look)
    assert "authorization" not in headers and "cookie" not in headers


def test_the_next_turn_goes_to_the_same_engine(running):
    def turn(*messages):
        r = running.client.post(
            "/v1/chat/completions",
            headers=AUTH,
            json={
                "model": BIG,
                "messages": [{"role": "user", "content": m} for m in messages],
            },
        )
        return running.text(r)

    # beta was never measured, so the second conversation goes there.
    assert turn("First conversation") == "from alpha"
    assert turn("Second conversation") == "from beta"
    for _ in range(3):
        assert turn("First conversation", "And then?") == "from alpha"
        assert turn("Second conversation", "And then?") == "from beta"


# -----------------------------------------------------------------------------
# The administrator's side
# -----------------------------------------------------------------------------
def test_the_policy_is_stored_with_a_change_record(running):
    got = running.client.get("/router-policy", headers=AUTH).json()
    assert {k: got[k] for k in router_policy.DEFAULTS} == router_policy.DEFAULTS
    assert (got["changed_by"], got["not_served_now"]) == ("", [])
    wanted = {
        "failover": False,
        "max_attempts": 2,
        "wait_target_ms": 500,
        "first_token_limit_seconds": 30,
        "auto_models": [entry(BIG, context_tokens=32_000)],
    }
    running.policy(**wanted)
    got = running.client.get("/router-policy", headers=AUTH).json()
    assert {k: got[k] for k in wanted} == wanted and got["changed_by"]
    assert router_policy.current() == wanted
    ((previous, policy),) = running.rows(
        "SELECT previous, policy FROM nettrades_router_policy_change"
    )
    assert (previous, policy) == (router_policy.DEFAULTS, wanted)


@pytest.mark.parametrize(
    "change",
    [
        {"max_attempts": 0},
        {"max_attempts": 6},
        {"wait_target_ms": 99},
        {"wait_target_ms": 60_001},
        {"first_token_limit_seconds": 0},
        {"failover": "yes"},
        {"surprise": 1},
        {"auto_models": [entry("auto")]},
        {"auto_models": [entry("two words")]},
        {"auto_models": [entry(BIG), entry(BIG)]},
        {"auto_models": [entry(BIG, context_tokens=1)]},
        {"auto_models": [{"model": BIG}]},
        {"auto_models": [entry(f"m{n}") for n in range(21)]},
    ],
    ids=str,
)
def test_a_wrong_policy_is_refused_and_nothing_changes(running, change):
    r = running.client.put(
        "/router-policy", headers=AUTH, json=router_policy.DEFAULTS | change
    )
    assert r.status_code == 422, r.text
    assert router_policy.current() == router_policy.DEFAULTS
    assert running.rows("SELECT 1 FROM nettrades_router_policy_change") == []


def test_the_last_policy_stays_in_force_while_the_database_is_away(caplog):
    class Away:
        def connection(self):
            raise psycopg.OperationalError("no database")

    async def go():
        for _ in range(3):
            await router_policy.refresh(Away())

    router_policy._remember(router_policy.DEFAULTS | {"max_attempts": 5})
    try:
        asyncio.run(go())
        assert router_policy.current()["max_attempts"] == 5
        assert caplog.text.count("can't be read") == 1  # not every few seconds
    finally:
        router_policy.reset()
    assert router_policy.current() == router_policy.DEFAULTS


def test_the_administrator_sees_the_engines(running):
    for _ in range(2):
        running.ask(stream=True)
    running.engines.how["beta"] = 500
    engines = running.client.get("/inference/engines", headers=AUTH).json()["engines"]
    assert [e["engine"] for e in engines] == ["NODEs", "alpha", "beta"]
    nodes, alpha, _beta = engines
    assert nodes["models"] == [SMALL] and nodes["queue"] == {
        "in_flight": 0,
        "target": 4,
    }
    assert alpha["usable"] is True and alpha["measured"][0]["first_token_ms"] >= 0
    text = json.dumps(engines)
    assert not any(key in text for key in KEYS.values())
    running.client.post("/inference-providers/alpha/disable", headers=AUTH)
    assert running.engine("alpha")["why_not"] == "it is disabled"


def test_the_preview_says_what_would_happen_and_sends_nothing(running):
    def preview(**sample):
        r = running.client.post("/inference/route-preview", headers=AUTH, json=sample)
        assert r.status_code == 200, r.text
        return r.json()

    seen = preview(model=BIG)
    assert (seen["mode_name"], seen["data_class"]) == ("100% Sovereign AI", "network")
    assert [(o["engine"], o["tried"]) for o in seen["order"]] == [
        ("alpha", True),
        ("beta", True),
    ]
    assert seen["excluded"] == [
        {"engine": "NODEs", "model": BIG, "reason": "no NODE serves model 'big-model'"}
    ]
    running.policy(failover=False, auto_models=[entry(BIG, context_tokens=1_000)])
    assert [o["tried"] for o in preview(model=BIG)["order"]] == [True, False]
    seen = preview(model="auto", prompt_tokens=5_000)
    assert seen["order"] == [] and "longer than its 1000 tokens" in seen["refusal"]
    seen = preview(model="unknown", mode="cloud")
    assert seen["mode_name"] == "Cloud"
    assert "no registered provider serves" in seen["refusal"]
    assert running.engines.calls == []


def test_callers_do_not_learn_the_engines_names(running):
    r = running.ask()
    seen = json.dumps(dict(r.headers)) + json.dumps(r.json() | {"choices": []})
    assert "alpha" not in seen


def test_the_router_is_measured_for_prometheus(running):
    def value(text, line):
        found = [x for x in text.splitlines() if x.startswith(line)]
        return float(found[0].rsplit(" ", 1)[1]) if found else 0.0

    names = [
        "nettrades_route_seconds_count",
        "nettrades_inference_failovers_total",
        'nettrades_engine_failures_total{engine="alpha",why="error"}',
        'nettrades_inference_requests_total{engine="beta",outcome="ok"}',
        'nettrades_inference_tokens_total{engine="beta",kind="completion"}',
        'nettrades_inference_first_token_seconds_count{engine="beta"}',
    ]
    before = running.client.get("/metrics", headers=AUTH).text
    running.engines.how["alpha"] = 500
    running.ask(stream=True)
    running.records(1)
    after = running.client.get("/metrics", headers=AUTH).text
    grown = [value(after, n) - value(before, n) for n in names]
    assert grown == [1, 1, 1, 1, 9, 1]
    assert value(after, 'nettrades_engine_resting{engine="alpha"}') == 1
    assert value(after, 'nettrades_engine_requests_in_flight{engine="beta"}') == 0
    assert BIG not in after


# -----------------------------------------------------------------------------
# The supervisor's general route
# -----------------------------------------------------------------------------
def test_the_graph_path_fails_over_as_well(running):
    async def general():
        state = {"model": BIG, "messages": [{"role": "user", "content": QUESTION}]}
        result = await placement.answer(state, lambda: None)
        return state, result

    running.engines.how["alpha"] = 503
    state, result = running.client.portal.call(general)
    assert result == {"analysis": "from beta"}
    assert state["inference_provider"] == "beta" and state["data_class"] == "network"
    assert running.engines.names == ["alpha", "beta"]
    assert running.engine("alpha")["measured"][0]["resting_seconds"] > 0
    assert placement.stats().in_flight("beta", BIG) == 0

    # A request the engine refuses is not sent to another one.
    async def refuse(body):
        return httpx.Response(400, json={"error": {"message": "no"}})

    running.engines.how = {"alpha": refuse, "beta": refuse}
    before = len(running.engines.calls)
    with pytest.raises(Exception, match="no"):
        running.client.portal.call(general)
    assert len(running.engines.calls) == before + 1


def test_the_graph_path_goes_on_without_a_local_model(running, monkeypatch):
    monkeypatch.setenv("NETTRADES_LOCAL_MODELS", BIG)

    async def general():
        state = {"model": BIG, "messages": [{"role": "user", "content": QUESTION}]}
        return await placement.answer(state, lambda: None)

    assert running.client.portal.call(general) == {"analysis": "from alpha"}
    assert placement.stats().resting(placement.NODES, BIG) == 0
    running.openbao.keys.clear()
    running.client.portal.call(ip.use_registry, ip.Registry.of([]))
    with pytest.raises(engine_errors.EngineFailure, match="no local model"):
        running.client.portal.call(general)
