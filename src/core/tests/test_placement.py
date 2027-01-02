"""
Placement of a general request on a NODE or a registered engine (issue #250).

These tests cover the acceptance criteria of #250:
  1. In 100% Sovereign AI, with the NODEs busy, a request is served by a
     registered engine, never the marketplace or an external API.
  2. A network-class request never goes to a provider whose ceiling is a less
     restricted class.
  3. The provider's key is not in the checkpointed state, the logs or any
     request to a NODE.
  4. With nothing qualifying, the request fails with the reason.

The registered providers are plain records in an inference_providers.Registry;
the engine is an httpx.MockTransport, so no database, OpenBao or network is
needed. How the engines are ordered by measured time and load, and what
happens when one fails, is tested in test_ai_router.py.
"""

from __future__ import annotations

import asyncio
import json
import logging

import httpx
import pytest

import engine_stats
import inference_providers as ip
import placement
import supervisor

KEY = "nt-placement-test-key-51c0de"
MODEL = "llama-3.1-70b"


def provider(name="dc-a", *, ceiling="network", models=(MODEL,), **extra):
    record = {
        "name": name,
        "endpoint": f"https://{name}.example.test",
        "kind": "vllm",
        "models": [{"name": m, "identity": f"{m}@1"} for m in models],
        "data_class_ceiling": ceiling,
        "jurisdiction": "GB",
        "enabled": True,
        "status": "ok",
    }
    record.update(extra)
    return record


class Store:
    """A stand-in for OpenBao: the same key for every provider."""

    async def get(self, name, endpoint):
        return KEY


def run(coro):
    return asyncio.run(coro)


# =============================================================================
# Data classes
# =============================================================================
@pytest.mark.parametrize("value", ip.DATA_CLASSES)
def test_adr037_classes_pass_through(value):
    assert placement.normalise_data_class(value) == value


@pytest.mark.parametrize(
    "value", ["restricted", "confidential", "internal", "public", None, "", "nope"]
)
def test_old_unknown_or_missing_classes_are_the_most_restricted(value):
    assert placement.normalise_data_class(value) == "network"


# =============================================================================
# The local queue
# =============================================================================
def test_local_queue_is_busy_at_its_target():
    q = placement.LocalQueue(target=2)

    async def go():
        async with q.slot():
            assert not q.busy()
            async with q.slot():
                assert q.busy()
            assert not q.busy()
        assert q.in_flight == 0

    run(go())


def test_local_queue_target_from_the_environment(monkeypatch):
    monkeypatch.setenv("NETTRADES_LOCAL_QUEUE_TARGET", "7")
    assert placement.LocalQueue.from_env().target == 7


@pytest.mark.parametrize("value", ["0", "-1", "many"])
def test_local_queue_target_must_be_a_positive_number(monkeypatch, value):
    monkeypatch.setenv("NETTRADES_LOCAL_QUEUE_TARGET", value)
    with pytest.raises(ValueError, match="NETTRADES_LOCAL_QUEUE_TARGET"):
        placement.LocalQueue.from_env()


# =============================================================================
# Placement
# =============================================================================
def place(providers=(), *, busy=False, local=(MODEL,), mode="sovereign", **kw):
    """The engine a request goes to first."""
    q = placement.LocalQueue(target=1)
    if busy:
        q.in_flight = 1
    kw.setdefault("model", MODEL)
    kw.setdefault("data_class", "network")
    now = placement.Situation(
        mode=mode,
        registry=ip.Registry.of(providers),
        queue=q,
        local_models=set(local),
    )
    return placement.plan(now=now, **kw).first


def use(monkeypatch, providers):
    """Register these providers for one test, with their keys in OpenBao."""
    monkeypatch.setattr(ip, "_registry", ip.Registry())
    monkeypatch.setattr(ip, "_store", Store())
    monkeypatch.setattr(ip, "_keys", {})
    monkeypatch.setattr(ip.operational_mode, "_registered_hosts", frozenset())
    ip.use_registry(ip.Registry.of(providers))


def test_a_free_node_serves_first():
    p = place([provider()])
    assert p.kind == "local"
    assert p.provider is None
    _url, key = run(placement.address(p))
    assert key is None


def test_sovereign_with_busy_nodes_overflows_to_a_registered_engine(monkeypatch):
    p = place([provider()], busy=True)
    assert p.kind == "provider"
    assert p.provider == "dc-a"
    assert p.endpoint == "https://dc-a.example.test"
    assert "overflow" in p.reason
    use(monkeypatch, [provider()])
    assert run(placement.address(p)) == ("https://dc-a.example.test/v1", KEY)


def test_busy_nodes_with_no_qualifying_engine_queue_locally():
    p = place([provider(ceiling="shareable")], busy=True)
    assert p.kind == "local"
    assert "no provider" in p.reason


def test_a_model_no_node_serves_goes_to_an_engine():
    p = place([provider()], local=("small-1b",))
    assert p.kind == "provider"
    assert "no NODE serves" in p.reason


def test_network_class_never_reaches_a_less_restricted_ceiling():
    for ceiling in ip.DATA_CLASSES[1:]:
        with pytest.raises(placement.NoPlacement, match="data class 'network'"):
            place([provider(ceiling=ceiling)], local=())


def test_old_class_names_are_treated_as_network():
    with pytest.raises(placement.NoPlacement, match="data class 'network'"):
        place([provider(ceiling="organisation")], local=(), data_class="public")


def test_a_less_restricted_request_may_use_a_more_restricted_ceiling():
    p = place([provider(ceiling="network")], local=(), data_class="shareable")
    assert p.provider == "dc-a"


def test_nothing_qualifying_fails_with_the_reason():
    with pytest.raises(placement.NoPlacement) as e:
        place([], local=())
    assert f"no registered provider serves model {MODEL!r}" in str(e.value)


def test_the_previous_turns_provider_is_preferred_while_it_qualifies():
    both = [provider("dc-a"), provider("dc-b")]
    assert place(both, busy=True).provider == "dc-a"
    assert place(both, busy=True, previous="dc-b").provider == "dc-b"
    # It no longer qualifies: the next by name serves.
    gone = [provider("dc-a"), provider("dc-b", enabled=False)]
    assert place(gone, busy=True, previous="dc-b").provider == "dc-a"


def test_a_turn_on_an_engine_stays_there_while_it_qualifies():
    p = place([provider()], previous="dc-a")
    assert p.kind == "provider"
    assert "previous turn" in p.reason


def test_no_model_named_and_no_default_stays_local(monkeypatch):
    monkeypatch.delenv("NETTRADES_DEFAULT_MODEL", raising=False)
    p = place([provider()], busy=True, model=None)
    assert p.kind == "local"


def test_the_default_model_comes_from_the_environment(monkeypatch):
    monkeypatch.setenv("NETTRADES_DEFAULT_MODEL", MODEL)
    p = place([provider()], busy=True, model=None, local=())
    assert p.provider == "dc-a"
    assert p.model == MODEL


def test_the_key_is_not_in_the_repr_or_the_public_record():
    p = place([provider()], busy=True)
    assert not hasattr(p, "api_key")
    assert KEY not in repr(p)
    assert KEY not in json.dumps(p.public())
    assert p.public() == {"kind": "provider", "provider": "dc-a", "model": MODEL}


# =============================================================================
# The general route in the supervisor
# =============================================================================
class Engine:
    """An OpenAI-compatible engine that answers only the right key."""

    def __init__(self):
        self.calls = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(
            (request.url.host, request.url.path, request.headers.get("authorization"))
        )
        if request.headers.get("authorization") != f"Bearer {KEY}":
            return httpx.Response(401, json={"error": "bad key"})
        body = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "id": "c1",
                "object": "chat.completion",
                "created": 0,
                "model": body["model"],
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "from dc-a"},
                        "finish_reason": "stop",
                    }
                ],
            },
        )


class LocalNode:
    """The NODE's chat model as get_llm() returns it, recording what it got."""

    def __init__(self):
        self.calls, self.bound = [], {}

    def bind(self, **settings):
        self.bound = settings
        return self

    async def ainvoke(self, message):
        self.calls.append(message)

        class R:
            content = "from the NODE"

        return R()


def _ready(monkeypatch, providers, *, busy, local=(MODEL,), state=None):
    engine, node = Engine(), LocalNode()
    q = placement.LocalQueue(target=1)
    if busy:
        q.in_flight = 1
    monkeypatch.setattr(placement, "_queue", q)
    monkeypatch.setattr(placement, "_stats", engine_stats.EngineStats())
    monkeypatch.setattr(placement, "_transport", httpx.MockTransport(engine))
    use(monkeypatch, providers)
    monkeypatch.setattr(placement, "local_models", lambda: set(local))
    monkeypatch.setattr(supervisor.operational_mode, "cached_mode", lambda: "sovereign")
    monkeypatch.setattr(placement, "nodes_model", lambda: node)
    s = {
        "intent": "general",
        "model": MODEL,
        "data_class": "network",
        "messages": [{"role": "user", "content": "hello"}],
    }
    s.update(state or {})
    return s, engine, node


def _general(*args, **how):
    s, engine, node = _ready(*args, **how)
    return run(supervisor.route(s)), engine, node


def test_route_overflows_to_the_engine_and_keeps_the_key_out(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    state, engine, node = _general(monkeypatch, [provider()], busy=True)
    assert state["analysis"] == "from dc-a"
    assert state["inference_provider"] == "dc-a"
    assert node.calls == []
    assert engine.calls == [
        ("dc-a.example.test", "/v1/chat/completions", f"Bearer {KEY}")
    ]
    # Not in the checkpointed state, not in any log record.
    assert KEY not in json.dumps(state, default=str)
    assert all(KEY not in r.getMessage() for r in caplog.records)


def test_route_on_a_free_node_never_sees_a_key(monkeypatch):
    state, engine, node = _general(monkeypatch, [provider()], busy=False)
    assert state["analysis"] == "from the NODE"
    assert state["inference_provider"] is None
    assert engine.calls == []
    assert node.calls == [[{"role": "user", "content": "hello"}]]
    assert node.bound == {"model": MODEL}  # the model of the plan, by name
    assert KEY not in json.dumps(state, default=str)


def test_route_with_nothing_qualifying_fails_with_the_reason(monkeypatch):
    s, engine, node = _ready(
        monkeypatch, [provider(ceiling="shareable")], busy=False, local=()
    )
    with pytest.raises(placement.NoPlacement, match="data class 'network'") as why:
        run(supervisor.route(s))
    # Waiting doesn't help here, and nothing secret is in the reason.
    assert not isinstance(why.value, placement.ClusterRecovering)
    assert KEY not in why.value.message
    assert engine.calls == [] and node.calls == []


def test_route_records_the_old_class_as_network(monkeypatch):
    state, _, _ = _general(
        monkeypatch, [provider()], busy=True, state={"data_class": "confidential"}
    )
    assert state["data_class"] == "network"


def test_route_never_calls_the_marketplace_in_sovereign(monkeypatch):
    # The registered engine is reached through the MockTransport. Any request
    # that would leave through a real transport (the HUB, the marketplace, an
    # external API) is recorded and refused.
    outside = []

    async def refuse(self, request):
        outside.append(str(request.url))
        raise httpx.ConnectError("no network in this test", request=request)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", refuse)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", refuse)
    state, engine, _ = _general(monkeypatch, [provider()], busy=True)
    assert outside == []
    assert state["analysis"] == "from dc-a"
    assert {c[0] for c in engine.calls} == {"dc-a.example.test"}


def test_after_a_restart_the_usually_faster_engine_is_asked_first(monkeypatch):
    """Nothing was measured yet, so without the usual speeds the name decides
    (#966)."""
    slow, quick = provider("a-slow"), provider("b-quick")
    use(monkeypatch, [slow, quick])

    class Pool:
        """The sums of the last days (test_usage.py has them in a database)."""

    async def usual(pool):
        assert pool is there
        return {("a-slow", MODEL): 50.0, ("b-quick", MODEL): 10.0}

    async def nothing(*_):
        pass

    there = Pool()
    monkeypatch.setattr(engine_stats, "usual_speeds", usual)
    monkeypatch.setattr(placement, "read_settings", nothing)
    placement.configure()
    run(placement.refresh(there))

    def first(registry):
        now = placement.Situation(
            mode="sovereign",
            registry=ip.Registry.of(registry),
            queue=placement.LocalQueue(target=1),
            stats=placement.stats(),
        )
        plan = placement.plan(model=MODEL, data_class="network", now=now)
        return plan.first.provider

    try:
        assert first([slow, quick]) == "b-quick"
        # Away is away, however fast it usually is.
        assert first([slow]) == "a-slow"
    finally:
        placement.configure()


def test_usual_speeds_that_can_not_be_read_change_nothing(monkeypatch, caplog):
    use(monkeypatch, [provider()])

    async def broken(_pool):
        raise RuntimeError("no database")

    async def nothing(*_):
        pass

    monkeypatch.setattr(engine_stats, "usual_speeds", broken)
    monkeypatch.setattr(placement, "read_settings", nothing)
    placement.configure()
    run(placement.refresh(object()))
    assert "the usual speeds can't be read: RuntimeError" in caplog.text
    assert place([provider()], local=()).provider == "dc-a"
