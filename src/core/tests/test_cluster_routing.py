"""The RPC cluster as an engine of the AI Router (#437, #480): one model,
split across several computers, that everybody shares.

The technology sets the limits these tests are about. The cluster holds one
model, so nobody gets another one there for a single request; it answers a
few requests at once; and when one of its computers leaves, it is away until
the model is loaded again. Nothing of that ever changes the model of a
request, unless the administrator has left the choice to the router.

Part 1 tests the decision (placement.plan) with plain records.

Part 2 runs the real app against fresh databases, with the fake engines of
test_ai_router.py: the cluster is the host llama-rpc-master.
"""

from __future__ import annotations

import dataclasses
import json

import httpx
import pytest

import a_cluster
import engine_kinds
import inference_providers
import placement
import rpc_scheduler
import supervisor
from placement import CLUSTER, NODES, Needs
from test_ai_router import (  # noqa: F401  (a fixture)
    AUTH,
    BIG,
    INTERNAL,
    QUESTION,
    SMALL,
    World,
    entry,
    piece,
    provider,
    running,
    sse,
    streaming,
)
from test_model_rules import USE_DEFAULT, make, rule, stored

OWN = a_cluster.MODEL  # trained on the organisation's own data


# =============================================================================
# Part 1: the decision
# =============================================================================
def world(*providers, state="ready", local=(SMALL,), rule=None, **policy):
    """World of test_ai_router.py with an RPC cluster that has OWN."""
    w = World(*providers, local=local, rule=rule, **policy)
    if state is not None:
        cluster = rpc_scheduler.Running(1, "office", OWN, state)
        if state == "ready":
            cluster = dataclasses.replace(cluster, places=4, context_tokens=8192)
        w.now = dataclasses.replace(w.now, cluster=cluster)
    return w


def test_the_cluster_serves_its_own_model_and_no_other():
    w = world(provider("alpha"))
    p = w.plan(OWN)
    assert [(x.kind, x.engine, x.model) for x in p.placements] == [
        ("cluster", CLUSTER, OWN)
    ]
    assert p.first.reason == "the RPC cluster runs this model"
    assert w.order(BIG) == ["alpha"] and w.order(SMALL) == [NODES]
    left_out = {e.engine: e.reason for e in w.plan(BIG).excluded}
    assert left_out[CLUSTER] == f"it runs the model '{OWN}'"
    with pytest.raises(placement.NoPlacement, match="'unknown'"):
        w.plan("unknown")


def test_who_names_no_model_gets_the_clusters(monkeypatch):
    """The administrator has started it for the organisation. The rule comes
    first, and then the setting of the installation."""
    w = world(provider("alpha"))
    assert (w.plan(None).first.engine, w.plan(None).first.model) == (CLUSTER, OWN)
    monkeypatch.setenv("NETTRADES_DEFAULT_MODEL", BIG)
    assert w.plan(None).first.model == BIG
    by_rule = world(provider("alpha"), rule=stored(default=SMALL))
    assert by_rule.plan(None).first.model == SMALL
    monkeypatch.delenv("NETTRADES_DEFAULT_MODEL")
    # No cluster is started: the model that the NODEs have.
    p = world(state=None).plan(None).first
    assert (p.engine, p.model) == (NODES, None)
    # "auto" without a list has nothing to choose from either.
    assert w.plan("auto").first.model == OWN
    assert world(rule=stored("auto")).plan(None).first.model == OWN


def test_its_place_among_engines_with_the_same_model():
    w = world(provider("alpha", models=(OWN,)), local=(OWN,))
    w.measured("alpha", 900, model=OWN)
    w.measured(CLUSTER, 300, model=OWN)
    w.measured(NODES, 1_000, model=OWN)
    # Free NODEs first, and then by the time that was measured.
    assert w.order(OWN) == [NODES, CLUSTER, "alpha"]
    w.measured(CLUSTER, 60_000, model=OWN)
    assert w.order(OWN) == [NODES, "alpha", CLUSTER]
    # The engine that holds the conversation goes on with it.
    w.measured("alpha", 100, model=OWN)
    w = world(provider("alpha", models=(OWN,)))
    assert w.order(OWN, previous=CLUSTER) == [CLUSTER, "alpha"]
    assert w.order(OWN, previous="alpha") == ["alpha", CLUSTER]
    # One that has just failed comes last, and is still tried.
    w.failed(CLUSTER, model=OWN)
    p = w.plan(OWN, previous=CLUSTER)
    assert [x.engine for x in p.placements] == ["alpha", CLUSTER]
    assert p.placements[1].state == "resting"


def test_it_answers_only_a_few_requests_at_once():
    """All four places are taken: another engine with the model goes first,
    whatever was measured; without one, the request waits."""
    w = world(provider("alpha", models=(OWN,)))
    w.measured("alpha", 9_000, model=OWN)
    w.measured(CLUSTER, 100, model=OWN)
    held = [w.stats.start(CLUSTER, OWN) for _ in range(3)]
    assert w.order(OWN) == [CLUSTER, "alpha"]
    held.append(w.stats.start(CLUSTER, OWN))
    p = w.plan(OWN)
    assert [x.engine for x in p.placements] == ["alpha", CLUSTER]
    assert p.placements[1].state == "busy"
    assert p.placements[1].reason == "all its 4 places are taken; waiting for one"
    held.pop().end()
    assert w.order(OWN) == [CLUSTER, "alpha"]
    alone = world()
    for _ in range(10):
        alone.stats.start(CLUSTER, OWN)
    assert alone.plan(OWN).first.state == "busy"


@pytest.mark.parametrize("state", ["waiting", "starting", "failed"])
def test_while_it_is_away_nothing_else_answers_in_its_place(state):
    w = world(provider("alpha"), state=state)
    for asked in (OWN, None):
        with pytest.raises(placement.ClusterRecovering) as told:
            w.plan(asked)
        assert OWN in told.value.message
        assert "again in about 30 seconds" in told.value.message
        left_out = {e.engine: e.reason for e in told.value.excluded}
        assert left_out[CLUSTER].startswith("it ")
    # Whoever asks for another model isn't told to wait for the cluster.
    assert w.order(BIG) == ["alpha"]
    with pytest.raises(placement.NoPlacement) as told:
        w.plan("unknown")
    assert not isinstance(told.value, placement.ClusterRecovering)
    # An engine with the same model answers meanwhile.
    w = world(provider("alpha", models=(OWN,)), state=state)
    assert w.order(OWN) == ["alpha"]


# -----------------------------------------------------------------------------
# A pipeline cluster and the administrator's rule
# -----------------------------------------------------------------------------
def test_a_pipeline_cluster_with_one_model_for_the_organisation():
    """The administrator has decided on one model, and the cluster runs it.
    Whatever a request asks for and whatever happens to the cluster, no other
    model answers."""
    fixed = stored("fixed", [OWN], **USE_DEFAULT)
    everywhere = [provider("alpha"), provider("beta", models=(SMALL,))]
    auto = {"auto_models": [entry(BIG), entry(SMALL)]}
    for state in ("ready", "waiting", "starting", "failed", None):
        w = world(*everywhere, state=state, rule=fixed, **auto)
        for asked in (None, OWN, BIG, SMALL, "auto", "unknown"):
            if state == "ready":
                assert {p.model for p in w.plan(asked).placements} == {OWN}
                continue
            with pytest.raises(placement.NoPlacement) as told:
                w.plan(asked)
            back = isinstance(told.value, placement.ClusterRecovering)
            # Turned off isn't away: waiting would not help.
            assert back is (state is not None)


def test_auto_chooses_among_the_models_that_are_loaded():
    """The administrator has left the choice to the router. The cluster can't
    load another model for a request, so its model is one of the choices, and
    the models that nothing has loaded are none."""
    models = [entry("not-loaded"), entry(OWN), entry(SMALL)]
    w = world(rule=stored("auto"), auto_models=models)
    p = w.plan(None)
    assert [(x.engine, x.model) for x in p.placements] == [
        (CLUSTER, OWN),
        (NODES, SMALL),
    ]
    # By latency and load ...
    w.measured(CLUSTER, 6_000, model=OWN)
    assert w.plan(None).first.model == SMALL
    # ... and with failover to the next model of the list, never past it.
    for state in ("waiting", "starting", "failed", None):
        w = world(
            provider("alpha"), state=state, rule=stored("auto"), auto_models=models
        )
        assert {x.model for x in w.plan(None).placements} == {SMALL}
    listed = stored("listed", [OWN, "not-loaded"], "auto")
    w = world(provider("alpha"), rule=listed, auto_models=models)
    assert {x.model for x in w.plan(None).placements} == {OWN}
    w = world(provider("alpha"), state="starting", rule=listed, auto_models=models)
    with pytest.raises(placement.ClusterRecovering):
        w.plan(None)


def test_auto_knows_what_the_running_cluster_can_take():
    """How long a conversation may be depends on the computers that are in
    the cluster now, not on the model alone."""
    w = world(auto_models=[entry(OWN, images=True), entry(SMALL, images=True)])
    assert w.plan("auto", needs=Needs(prompt_tokens=8_000)).first.model == OWN
    p = w.plan("auto", needs=Needs(prompt_tokens=8_000, answer_tokens=1_000))
    assert p.first.model == SMALL
    reasons = {(e.engine, e.model): e.reason for e in p.excluded}
    assert reasons[CLUSTER, OWN] == "the conversation is longer than its 8192 tokens"
    p = w.plan("auto", needs=Needs(images=True))
    reasons = {(e.engine, e.model): e.reason for e in p.excluded}
    assert p.first.model == SMALL
    assert reasons[CLUSTER, OWN] == "it can't read pictures"
    # With nothing else to choose, trying again would not help.
    only = world(auto_models=[entry(OWN, images=True)], local=())
    with pytest.raises(placement.Unsuitable, match="longer than its 8192 tokens"):
        only.plan("auto", needs=Needs(prompt_tokens=9_000))
    # While it is away, nobody knows yet, and the caller comes back.
    only = world(auto_models=[entry(OWN)], local=(), state="starting")
    with pytest.raises(placement.ClusterRecovering):
        only.plan("auto", needs=Needs(prompt_tokens=9_000))
    # A model that is asked for by name is tried: the sizes are estimates,
    # and the engine says best what is too long for it.
    assert w.order(OWN, needs=Needs(prompt_tokens=9_000)) == [CLUSTER]


def test_every_kind_of_engine_is_explained():
    """The screens say what each technology can do (engine_kinds.py)."""
    ours = {"local", "cluster", "computers"}
    assert set(engine_kinds.KINDS) == ours | set(inference_providers.KINDS)
    for kind in engine_kinds.public().values():
        assert set(kind) == {"name", "models", "change", "limits"}
        assert kind["models"] in ("one", "several")
        assert all(text.endswith(".") for text in (kind["change"], *kind["limits"]))
    assert engine_kinds.KINDS["cluster"].models == "one"


# =============================================================================
# Part 2: the running service
# =============================================================================
HOST = "llama-rpc-master"
BOTH = pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])


def where(running):  # noqa: F811
    """placement, provider and served_model of each recorded request."""
    running.records(1)
    return running.rows(
        "SELECT placement, provider, served_model, status, http_status"
        " FROM nettrades_inference_request ORDER BY id"
    )


@BOTH
def test_an_application_gets_the_cluster(running, stream):  # noqa: F811
    a_cluster.started()
    r = running.ask(model=OWN, stream=stream)
    assert r.status_code == 200 and running.text(r) == f"from {HOST}"
    # No key goes there: it has none, and the caller's own stays here.
    assert running.engines.calls == [(HOST, "")]
    assert where(running) == [("cluster", CLUSTER, OWN, "ok", 200)]
    metrics = running.client.get("/metrics", headers=AUTH).text
    assert f'nettrades_engine_requests_in_flight{{engine="{CLUSTER}"}} 0.0' in metrics


def test_a_request_without_a_model_name_gets_the_clusters(
    running, monkeypatch  # noqa: F811
):
    def default():
        seen = running.client.get("/model-rules", headers=AUTH).json()
        # The web chat marks the same model as "(default)".
        listed = running.client.get("/v1/models", headers=AUTH).json()
        assert listed["default_model"] == (seen["installation_default"] or SMALL)
        return seen["installation_default"], seen["installation_default_from"]

    assert default() == (None, "nodes")
    a_cluster.started()
    assert default() == (OWN, "cluster")
    assert running.text(running.ask(model=None)) == f"from {HOST}"
    monkeypatch.setenv("NETTRADES_DEFAULT_MODEL", BIG)
    assert default() == (BIG, "setting")
    assert running.text(running.ask(model=None)) == "from alpha"


def test_the_models_a_caller_can_ask_for(running):  # noqa: F811
    def names():
        r = running.client.get("/v1/models", headers=AUTH)
        return {m["id"] for m in r.json()["data"]}

    assert OWN not in names()
    for state in ("ready", "starting", "failed", "waiting"):
        a_cluster.started(state)
        assert names() == {BIG, SMALL, OWN}  # it comes back
    a_cluster.off()
    assert OWN not in names()


BREAKS = {
    "can't be reached": httpx.ConnectError("refused"),
    "breaks the connection": httpx.RemoteProtocolError("closed"),
    "loads the model": 503,
    "is broken": 500,
}


@BOTH
@pytest.mark.parametrize("how", BREAKS.values(), ids=BREAKS.keys())
def test_a_cluster_that_breaks_comes_back(running, how, stream):  # noqa: F811
    """It starts again by itself, so the caller is told when to ask again:
    OpenAI's clients do that by themselves for a 503."""
    a_cluster.started()
    running.engines.how[HOST] = how
    r = running.ask(model=OWN, stream=stream)
    assert r.status_code == 503 and r.headers["Retry-After"] == "30"
    error = r.json()["error"]
    assert OWN in error["message"] and "again in about 30 seconds" in error["message"]
    assert error["code"] == "cluster_recovering"
    assert INTERNAL not in r.text and running.engines.names == [HOST]
    assert where(running) == [("cluster", CLUSTER, OWN, "engine_error", 503)]
    running.engines.how.clear()
    assert running.text(running.ask(model=OWN, stream=stream)) == f"from {HOST}"


def test_an_answer_that_breaks_off_says_so(running):  # noqa: F811
    a_cluster.started()
    running.engines.how[HOST] = streaming(
        sse(piece("The figures "), done=False), then=httpx.ReadError("gone")
    )
    r = running.ask(model=OWN, stream=True)
    assert r.status_code == 200 and running.text(r) == "The figures "
    last = json.loads(r.text.strip().splitlines()[-1].removeprefix("data: "))
    assert "again in about 30 seconds" in last["error"]["message"]
    assert "[DONE]" not in r.text


def test_too_long_for_the_cluster_is_no_reason_to_try_again(running):  # noqa: F811
    async def too_long(body):
        error = {"type": "exceed_context_size_error", "message": "8300 tokens"}
        return httpx.Response(400, json={"error": error})

    a_cluster.started()
    running.engines.how[HOST] = too_long
    r = running.ask(model=OWN)
    assert r.status_code == 400 and r.json()["error"]["message"] == "8300 tokens"
    assert "Retry-After" not in r.headers


def test_a_cluster_that_is_only_slow_is_not_away(running):  # noqa: F811
    """The same question would take as long again."""
    a_cluster.started()
    running.engines.how[HOST] = httpx.ReadTimeout("no word for ten minutes")
    r = running.ask(model=OWN)
    assert r.status_code == 504 and "Retry-After" not in r.headers


@BOTH
def test_another_engine_with_its_model_takes_over(
    running, monkeypatch, stream  # noqa: F811
):
    monkeypatch.setenv("NETTRADES_LOCAL_MODELS", OWN)
    a_cluster.started()
    queue = placement.queue()
    monkeypatch.setattr(queue, "in_flight", queue.target)  # the NODEs are busy
    running.engines.how[HOST] = httpx.ConnectError("refused")
    r = running.ask(model=OWN, stream=stream)
    assert r.status_code == 200 and running.text(r) == "from nodes"
    assert running.engines.names == [HOST, "nodes"]
    # Neither can answer now, but the cluster will.
    running.engines.how["nodes"] = 500
    r = running.ask(model=OWN, stream=stream)
    assert r.status_code == 503 and r.headers["Retry-After"] == "30"


@BOTH
def test_while_it_is_away_the_caller_is_told_when_to_ask_again(
    running, stream  # noqa: F811
):
    a_cluster.started("starting")
    make(running, "fixed", [OWN], **USE_DEFAULT)
    for asked in (OWN, BIG, None):
        r = running.ask(model=asked, stream=stream)
        assert r.status_code == 503 and r.headers["Retry-After"] == "30"
        error = r.json()["error"]
        assert OWN in error["message"] and error["type"] == "no_placement"
        assert error["code"] == "cluster_recovering"
    # Turned off, it won't be back by itself: that is another error.
    a_cluster.off()
    r = running.ask(model=OWN, stream=stream)
    assert r.status_code == 503 and r.json()["error"]["code"] is None
    assert running.engines.calls == []


@pytest.mark.parametrize(
    "change", [a_cluster.off, lambda: a_cluster.started(model=BIG)], ids=["off", "new"]
)
def test_a_cluster_that_was_changed_meanwhile_is_not_asked(
    running, monkeypatch, change  # noqa: F811
):
    """Turned off, or given another model, just after the decision."""
    a_cluster.started()
    decide = placement.plan

    def then_it_changes(**kw):
        plan = decide(**kw)
        change()
        return plan

    monkeypatch.setattr(placement, "plan", then_it_changes)
    r = running.ask(model=OWN)
    assert r.status_code == 503 and running.engines.calls == []
    assert "doesn't run the model" in r.json()["error"]["message"]


def test_the_administrator_sees_the_cluster_and_the_limits(running):  # noqa: F811
    def engines():
        return running.client.get("/inference/engines", headers=AUTH).json()

    seen = engines()
    assert [e["kind"] for e in seen["engines"]] == ["local", "vllm", "vllm"]
    assert seen["kinds"] == json.loads(json.dumps(engine_kinds.public()))
    a_cluster.started()
    running.ask(model=OWN, stream=True)
    cluster = engines()["engines"][1]
    assert cluster["measured"][0]["first_token_ms"] >= 0
    assert {k: v for k, v in cluster.items() if k != "measured"} == {
        "engine": CLUSTER,
        "kind": "cluster",
        "name": "office",
        "models": [OWN],
        "usable": True,
        "why_not": None,
        "places": 4,
        "context_tokens": 8192,
        "images": False,
        "in_flight": 0,
        "resting_seconds": 0,
    }
    a_cluster.started("waiting", why="Not there now: pc-2.")
    cluster = engines()["engines"][1]
    assert cluster["usable"] is False
    assert cluster["why_not"] == "it waits for its computers: Not there now: pc-2."
    a_cluster.not_looked_yet()
    seen = engines()
    assert "isn't known yet" in seen["unknown"] and len(seen["engines"]) == 3


def test_the_preview_knows_the_cluster(running):  # noqa: F811
    def preview(**sample):
        r = running.client.post("/inference/route-preview", headers=AUTH, json=sample)
        assert r.status_code == 200, r.text
        return r.json()

    a_cluster.started()
    (first,) = preview(model=OWN)["order"]
    assert (first["engine"], first["model"], first["tried"]) == (CLUSTER, OWN, True)
    draft = rule("fixed", [OWN], **USE_DEFAULT)
    seen = preview(model=BIG, rule=draft)
    assert [o["model"] for o in seen["order"]] == [OWN]
    a_cluster.started("waiting", why="Not there now: pc-2.")
    seen = preview(model=OWN)
    assert seen["order"] == [] and "again in about 30 seconds" in seen["refusal"]
    why = next(e["reason"] for e in seen["excluded"] if e["engine"] == CLUSTER)
    assert "pc-2" in why
    assert running.engines.calls == []


def test_nothing_is_answered_before_the_first_look(running):  # noqa: F811
    a_cluster.not_looked_yet()
    r = running.ask(model=None)
    assert r.status_code == 503 and "isn't known yet" in r.json()["error"]["message"]
    assert running.engines.calls == []


# -----------------------------------------------------------------------------
# The failover tiers of the agents' route (ADR-007)
# -----------------------------------------------------------------------------
DYNAMO = {
    "dynamo_vram_mb": 100_000,
    "rpc_nodes": [],
    "operational_mode": "sovereign",
    "fallback_policy": {"allow_dynamo_fallback": True},
}


def track(running, hardware=DYNAMO, **state):  # noqa: F811
    """What the supervisor decides, and the model that then answers."""

    async def decide():
        track = await supervisor._select_inference_track(state, dict(hardware))
        return track, placement.look(state)[0].first

    return running.client.portal.call(decide)


def test_the_dynamo_workers_answer_only_within_the_rule(running):  # noqa: F811
    """Failover tier 2: the Dynamo workers have a model of their own. It
    answers whoever names none; it isn't given out as the cluster's, and it
    doesn't answer against the rule."""
    a_cluster.started("waiting")
    state = {"messages": [{"role": "user", "content": QUESTION}]}
    name, first = track(running, **state)
    assert (name, first.engine, first.model) == ("dynamo", NODES, None)
    with pytest.raises(supervisor.ClusterRecovering):
        track(running, model=OWN, **state)
    with pytest.raises(supervisor.ClusterRecovering):
        track(running, DYNAMO | {"fallback_policy": {}}, **state)
    make(running, "fixed", [OWN])
    with pytest.raises(supervisor.ClusterRecovering):
        track(running, **state)


def test_a_request_cannot_leave_the_cluster_out_by_itself(running):  # noqa: F811
    """without_cluster belongs to tier 2. In a request, or left from a try
    that is repeated, it doesn't count."""
    a_cluster.started()
    asked = [{"role": "user", "content": QUESTION}]
    name, first = track(running, messages=asked, without_cluster=True)
    assert (name, first.engine) == ("rpc", CLUSTER)


def test_the_track_names_the_engine_that_the_router_chose(running):  # noqa: F811
    state = {"messages": [{"role": "user", "content": QUESTION}]}
    a_cluster.started()
    name, first = track(running, **state)
    assert (name, first.engine) == ("rpc", CLUSTER)
    name, first = track(running, model=BIG, **state)
    assert (name, first.engine) == ("local", "alpha")
    a_cluster.off()
    name, first = track(running, model_size_bytes=1024, **state)
    assert (name, first.engine) == ("dynamo", NODES)
    name, first = track(running, DYNAMO | {"dynamo_vram_mb": 0}, **state)
    assert (name, first.engine) == ("local", NODES)
