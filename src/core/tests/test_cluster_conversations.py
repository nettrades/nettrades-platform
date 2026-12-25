"""Conversations with the agents on the RPC cluster (#480, #437): the AI
Router sends each question to the cluster when the cluster has its model, and
nothing else answers in its place.

Two real HTTP servers play the engines, the cluster's and the Coordinator's
own small one, and remember what they were asked.
"""

import asyncio

import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import MemorySaver

import a_cluster
import cluster_engine
import inference_providers
import model_rules
import operational_mode
import placement
import router_policy
import supervisor
from chat_engine import ChatEngine
from tools.llm_factory import LLMFactory

BIG = a_cluster.MODEL
SMALL = "small-one"


@pytest.fixture
def engines(monkeypatch):
    cluster, own = ChatEngine("from the cluster"), ChatEngine("from the small one")
    monkeypatch.setattr(cluster_engine, "URL", cluster.url)
    monkeypatch.setenv("LLM_BASE_URL", f"{own.url}/v1")
    monkeypatch.setenv("MODEL_NAME", SMALL)
    LLMFactory().clear_cache()
    placement.configure()

    async def mode():
        return "sovereign"

    async def hardware(company_id):
        return {
            "dynamo_vram_mb": 0,
            "rpc_vram_mb": 8000,
            "rpc_nodes": ["nd-1"],
            "fallback_policy": {},
        }

    monkeypatch.setattr(operational_mode, "refresh", mode)
    monkeypatch.setattr(supervisor, "_get_available_hardware", hardware)
    none_registered = inference_providers.Registry.of([])
    monkeypatch.setattr(inference_providers, "_registry", none_registered)
    yield cluster, own
    placement.configure()
    LLMFactory().clear_cache()
    cluster.close()
    own.close()


QUESTION = {"role": "user", "content": "How long is a day on Mars?"}


def converse(**state):
    """One turn of a conversation, through the whole graph."""
    graph = supervisor.build_supervisor()
    return asyncio.run(
        graph.ainvoke({"messages": [QUESTION], "company_id": 1, **state})
    )


def test_the_cluster_answers_and_nothing_else_is_asked(engines):
    """The administrator has started it for the organisation, so its model
    answers whoever names none."""
    cluster, own = engines
    a_cluster.started()
    after = converse()
    assert after["analysis"] == "from the cluster"
    assert after["inference_track"] == "rpc"
    # Who answered, and with which model, is part of the result.
    assert after["inference_provider"] == cluster_engine.NAME
    assert after["model_used"] == BIG
    # The question is sorted by topic there too: the small engine on the
    # Coordinator's processor would take longer than the answer.
    sorting, answer = cluster.asked
    assert "Sort this message by topic" in sorting["messages"][0]["content"]
    assert answer["messages"] == [QUESTION]
    assert sorting["model"] == answer["model"] == BIG
    assert own.asked == []


def test_the_cluster_gets_the_conversation(engines):
    cluster, own = engines
    a_cluster.started()
    talk = [
        {"role": "user", "content": "I am Ann."},
        {"role": "assistant", "content": "Hello Ann."},
        {"role": "user", "content": "What is my name?"},
    ]
    converse(messages=list(talk))
    assert cluster.asked[-1]["messages"] == talk


def test_the_cluster_asks_back_too(engines):
    """A question back about a medical question comes from the engine that
    answers in the end, not from the small one."""
    cluster, own = engines
    a_cluster.started()

    def says(messages):
        if "Sort this message by topic" in messages[0]["content"]:
            return "medical"
        return "Do you take any medicine?"

    cluster.says = says
    after = converse()
    assert after["analysis"] == "Do you take any medicine?"
    assert len(cluster.asked) == 2 and own.asked == []


def test_an_agent_asks_the_cluster_too(engines, monkeypatch):
    """The agents have no engines of their own: what the administrator has
    decided holds for them as well."""
    import agents.gpu_management_agent as agent

    async def one_cluster(*args, **kwargs):
        return [{"id": 1, "name": "office"}]

    monkeypatch.setattr(agent, "gpu_cluster_search", one_cluster)
    cluster, own = engines
    a_cluster.started()
    asked_before = len(cluster.asked)
    after = converse(
        messages=[{"role": "user", "content": "How is the gpu cluster doing?"}]
    )
    assert after["intent"] == "gpu_management"
    assert len(cluster.asked) > asked_before
    assert {body["model"] for body in cluster.asked} == {BIG}
    assert own.asked == []


def test_without_a_cluster_the_coordinators_own_engine_answers(engines):
    cluster, own = engines
    a_cluster.off()
    after = converse()
    assert after["analysis"] == "from the small one"
    assert after["inference_track"] == "local"
    assert after["inference_provider"] is None
    assert after["model_used"] == SMALL
    assert cluster.asked == []


def test_another_model_that_is_asked_for_by_name_isnt_the_clusters(engines):
    cluster, own = engines
    a_cluster.started()
    after = converse(model="another-model")
    assert cluster.asked == own.asked == []
    assert "from the" not in after["analysis"]
    assert "another-model" in after["analysis"]  # it says what is missing
    # A model that another engine has is answered there.
    after = converse(model=SMALL)
    assert after["analysis"] == "from the small one"
    assert after["inference_track"] == "local"
    assert cluster.asked == []
    # Its own model by name is the cluster's.
    after = converse(model=BIG)
    assert after["analysis"] == "from the cluster"


@pytest.mark.parametrize("does", ["loads", "breaks"])
def test_a_cluster_that_breaks_during_the_answer_is_said(engines, does):
    """Never a silently different model (ADR-007): the caller gets 503 and a
    time to try again, not an answer of the small engine."""
    cluster, own = engines
    a_cluster.started()
    cluster.does = does
    with pytest.raises(supervisor.ClusterRecovering, match="again in about 30 seconds"):
        converse()
    assert cluster.asked and own.asked == []


def test_a_question_that_the_cluster_refuses_is_no_failure_of_the_cluster(engines):
    cluster, own = engines
    a_cluster.started()
    cluster.does = 400  # longer than its context, for example
    after = converse()
    assert "error" in after and "from the" not in after["analysis"]
    assert own.asked == []


@pytest.mark.parametrize("state", ["waiting", "starting", "failed"])
def test_while_the_cluster_is_away_everybody_is_told_at_once(engines, state):
    """A conversation that begins now as well: it would get a smaller model
    without being told, and another one a minute later."""
    cluster, own = engines
    a_cluster.started(state, why="Not there now: pc-2.")
    with pytest.raises(supervisor.ClusterRecovering) as told:
        converse()
    assert BIG in told.value.message
    assert "again in about 30 seconds" in told.value.message
    # Which computers the organisation has is for the administrator.
    assert "pc-2" not in told.value.message
    # At once: nobody has sorted the question by topic first.
    assert cluster.asked == own.asked == []


def test_before_the_first_look_nothing_is_answered(engines):
    """The Coordinator has just started. Whoever asks now must not get
    another model because nobody has looked for the cluster yet."""
    cluster, own = engines
    a_cluster.not_looked_yet()
    after = converse()
    assert "isn't known yet" in after["analysis"]
    assert cluster.asked == own.asked == []


def test_the_ways_out_while_the_cluster_is_away(engines, monkeypatch):
    """Another model answers when somebody has decided it: the person, by
    its name, or the administrator, who leaves the choice to the router."""
    cluster, own = engines
    a_cluster.started("starting")
    assert converse(model=SMALL)["analysis"] == "from the small one"
    auto = [
        {"model": m, "images": False, "tools": True, "context_tokens": None}
        for m in (BIG, SMALL)
    ]
    monkeypatch.setattr(
        router_policy, "current", lambda: router_policy.DEFAULTS | {"auto_models": auto}
    )
    rule = model_rules.OPEN | {"choice": "auto", "default_model": "auto"}
    monkeypatch.setattr(model_rules, "rule_for", lambda workspace_id=None: rule)
    after = converse()
    assert after["analysis"] == "from the small one"
    assert after["model_used"] == SMALL
    # The cluster is back, and it has the better model.
    a_cluster.started()
    after = converse()
    assert after["analysis"] == "from the cluster"
    assert after["model_used"] == BIG


def test_the_cluster_does_not_need_the_coordinators_own_engine(engines):
    cluster, own = engines
    a_cluster.started()
    own.does = "breaks"
    after = converse()
    assert after["analysis"] == "from the cluster"
    # The conversation is the person's: the platform adds no notes to it.
    assert after["messages"] == [QUESTION]


@pytest.fixture
def talk(engines):
    """A conversation turn by turn, saved in between as on a Coordinator."""
    graph = supervisor.build_supervisor(checkpointer=MemorySaver())

    def turn(thread, **more):
        state = {
            "messages": [{"role": "user", "content": "And then?"}],
            "company_id": 1,
            **more,
        }
        config = {"configurable": {"thread_id": thread}}
        return asyncio.run(
            supervisor.invoke_supervisor_with_retry(graph, state, config=config)
        )

    return turn


def test_a_conversation_stays_with_the_cluster(engines, talk):
    """While the cluster is away, the small engine continues no conversation
    in its place, and begins none."""
    cluster, own = engines
    a_cluster.started()
    assert talk("a")["analysis"] == "from the cluster"
    a_cluster.started("starting")
    for thread in ("a", "a", "b"):  # the person tries again, and is told again
        with pytest.raises(supervisor.ClusterRecovering):
            talk(thread)
    assert own.asked == []
    a_cluster.started()
    for thread in ("a", "b"):
        assert talk(thread)["analysis"] == "from the cluster"


def test_a_cluster_that_was_turned_off_lets_its_conversations_go(engines, talk):
    """The administrator has decided it: "try again in 30 seconds" would be
    wrong for ever."""
    cluster, own = engines
    a_cluster.started()
    talk("a")
    a_cluster.off()
    after = talk("a")
    assert after["analysis"] == "from the small one"
    assert after["inference_track"] == "local"
    assert supervisor.get_routing_events()[-2]["event"] == "unpinned"


def test_the_next_turn_prefers_the_engine_of_the_last_one(engines, talk, monkeypatch):
    """Two engines have the model: the one that holds the conversation goes
    on with it (ADR-045 decision 4)."""
    cluster, own = engines
    monkeypatch.setenv("NETTRADES_LOCAL_MODELS", BIG)
    a_cluster.started()
    # The Coordinator's own engine is free, so it comes first ...
    assert talk("a")["analysis"] == "from the small one"
    # ... until it is busy, and the cluster takes over.
    queue = placement.queue()
    queue.in_flight = queue.target
    assert talk("a")["analysis"] == "from the cluster"
    queue.in_flight = 0
    assert talk("a")["analysis"] == "from the cluster"
    assert talk("b")["analysis"] == "from the small one"


@pytest.mark.parametrize("path", ["/runs", "/threads/{}/runs"])
def test_every_route_for_conversations_says_when_to_try_again(monkeypatch, path):
    key = "conversations-test-key-16"
    monkeypatch.setenv("LANGGRAPH_API_KEY", key)
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.delenv("AUTH_ENABLED", raising=False)
    import app as app_module

    class Graph:
        async def ainvoke(self, state, config=None):
            raise supervisor.ClusterRecovering("The cluster starts again.")

    monkeypatch.setattr(
        app_module.app.state, "ml_models", {"graph": Graph()}, raising=False
    )
    client = TestClient(app_module.app, raise_server_exceptions=False)
    client.headers["X-API-Key"] = key
    thread = client.post("/threads").json()["thread_id"]
    answer = client.post(
        path.format(thread), json={"messages": [{"role": "user", "content": "hello"}]}
    )
    assert answer.status_code == 503
    assert answer.headers["Retry-After"] == "30"
    assert answer.json()["detail"] == "The cluster starts again."
