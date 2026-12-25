"""Conversations with the agents on the RPC cluster (#480): a conversation
that runs on the cluster is answered by the cluster, and by nothing else.

Two real HTTP servers play the engines, the cluster's and the Coordinator's
own small one, and remember what they were asked.
"""

import asyncio

import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import MemorySaver

import cluster_engine
import operational_mode
import supervisor
from chat_engine import ChatEngine
from tools.llm_factory import LLMFactory

BIG = "acme-assistant@v3"
SMALL = "small-one"


class Scheduler:
    """The scheduler, as far as the supervisor asks it."""

    def __init__(self, runs, off=False):
        self.runs, self.off = runs, off

    async def turned_off(self, cluster_id):
        return self.off

    async def pre_generation_check(self, cluster_id):
        return self.runs

    async def ready_within(self, cluster_id, seconds):
        return self.runs


@pytest.fixture
def engines(monkeypatch, tmp_path):
    cluster, own = ChatEngine("from the cluster"), ChatEngine("from the small one")
    monkeypatch.setattr(cluster_engine, "URL", cluster.url)
    monkeypatch.setattr(cluster_engine, "ORDER_FILE", tmp_path / "rpc.env")
    cluster_engine.order(
        {"10.0.0.5:50052": 8000}, model=BIG, file="big.gguf", needs_mb=7000
    )
    monkeypatch.setenv("LLM_BASE_URL", f"{own.url}/v1")
    monkeypatch.setenv("MODEL_NAME", SMALL)
    LLMFactory().clear_cache()

    async def mode():
        return "sovereign"

    async def hardware(company_id):
        return {
            "dynamo_vram_mb": 0,
            "rpc_vram_mb": 8000,
            "rpc_nodes": ["nd-1"],
            "rpc_cluster_id": 1,
            "fallback_policy": {},
        }

    monkeypatch.setattr(operational_mode, "refresh", mode)
    monkeypatch.setattr(supervisor, "_get_available_hardware", hardware)
    monkeypatch.setattr(supervisor, "get_inference_backend", lambda: {"type": "gpu"})
    yield cluster, own
    LLMFactory().clear_cache()
    cluster.close()
    own.close()


QUESTION = {"role": "user", "content": "How long is a day on Mars?"}


def converse(monkeypatch, *, runs, **state):
    """One turn of a conversation, through the whole graph."""
    monkeypatch.setattr(
        supervisor.rpc_scheduler, "get_scheduler", lambda: Scheduler(runs)
    )
    graph = supervisor.build_supervisor()
    return asyncio.run(
        graph.ainvoke({"messages": [QUESTION], "company_id": 1, **state})
    )


def test_the_cluster_answers_and_nothing_else_is_asked(engines, monkeypatch):
    cluster, own = engines
    after = converse(monkeypatch, runs=True)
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


def test_the_cluster_gets_the_conversation(engines, monkeypatch):
    cluster, own = engines
    talk = [
        {"role": "user", "content": "I am Ann."},
        {"role": "assistant", "content": "Hello Ann."},
        {"role": "user", "content": "What is my name?"},
    ]
    converse(monkeypatch, runs=True, messages=list(talk))
    assert cluster.asked[-1]["messages"] == talk


def test_the_cluster_asks_back_too(engines, monkeypatch):
    """A question back about a medical question comes from the engine that
    answers in the end, not from the small one."""
    cluster, own = engines

    def says(messages):
        if "Sort this message by topic" in messages[0]["content"]:
            return "medical"
        return "Do you take any medicine?"

    cluster.says = says
    after = converse(monkeypatch, runs=True)
    assert after["analysis"] == "Do you take any medicine?"
    assert len(cluster.asked) == 2 and own.asked == []


def test_without_a_cluster_the_coordinators_own_engine_answers(engines, monkeypatch):
    cluster, own = engines
    after = converse(monkeypatch, runs=False)
    assert after["analysis"] == "from the small one"
    assert after["inference_track"] == "local"
    assert after["inference_provider"] is None
    assert "model_used" not in after
    assert cluster.asked == []


def test_another_model_that_is_asked_for_by_name_isnt_the_clusters(
    engines, monkeypatch
):
    cluster, own = engines
    after = converse(monkeypatch, runs=True, model="another-model")
    assert cluster.asked == []
    assert "from the cluster" not in after["analysis"]
    # Its own model by name is.
    after = converse(monkeypatch, runs=True, model=BIG)
    assert after["analysis"] == "from the cluster"


@pytest.mark.parametrize("does", ["loads", "breaks"])
def test_a_cluster_that_breaks_during_the_answer_is_said(engines, monkeypatch, does):
    """Never a silently different model (ADR-007): the caller gets 503 and a
    time to try again, not an answer of the small engine."""
    cluster, own = engines
    cluster.does = does
    with pytest.raises(supervisor.ClusterRecovering, match="try again|retry"):
        converse(monkeypatch, runs=True)
    assert cluster.asked and own.asked == []


def test_a_question_that_the_cluster_refuses_is_no_failure_of_the_cluster(
    engines, monkeypatch
):
    cluster, own = engines
    cluster.does = 400  # longer than its context, for example
    after = converse(monkeypatch, runs=True)
    assert "error" in after and "from the" not in after["analysis"]
    assert own.asked == []


def test_a_conversation_tied_to_a_cluster_that_is_away_is_told_at_once(
    engines, monkeypatch
):
    cluster, own = engines
    with pytest.raises(supervisor.ClusterRecovering):
        converse(monkeypatch, runs=False, inference_track="rpc", rpc_cluster_id=1)
    # At once: nobody has sorted the question by topic first.
    assert cluster.asked == [] and own.asked == []


def test_the_cluster_is_asked_the_question_not_the_note_about_a_smaller_model(
    engines, monkeypatch
):
    """The Coordinator's own GPU engine being away doesn't matter to a
    conversation that runs on the cluster."""
    cluster, own = engines
    monkeypatch.setattr(supervisor, "get_inference_backend", lambda: {"type": "cpu"})
    after = converse(monkeypatch, runs=True)
    assert cluster.asked[-1]["messages"] == [QUESTION]
    assert not after.get("fallback_used")
    assert [m["role"] for m in after["messages"]] == ["user"]


@pytest.fixture
def talk(engines, monkeypatch):
    """A conversation turn by turn, saved in between as on a Coordinator."""
    graph = supervisor.build_supervisor(checkpointer=MemorySaver())

    def turn(thread, scheduler):
        monkeypatch.setattr(
            supervisor.rpc_scheduler, "get_scheduler", lambda: scheduler
        )
        state = {
            "messages": [{"role": "user", "content": "And then?"}],
            "company_id": 1,
        }
        config = {"configurable": {"thread_id": thread}}
        return asyncio.run(
            supervisor.invoke_supervisor_with_retry(graph, state, config=config)
        )

    return turn


def test_a_conversation_stays_with_the_cluster(engines, talk):
    """While the cluster is away, a conversation that has used it is not
    continued by the small engine; a new one may begin there."""
    cluster, own = engines
    assert talk("a", Scheduler(True))["analysis"] == "from the cluster"
    for _ in range(2):  # the person tries again, and is told again
        with pytest.raises(supervisor.ClusterRecovering):
            talk("a", Scheduler(False))
    assert own.asked == []
    assert talk("b", Scheduler(False))["analysis"] == "from the small one"
    assert talk("a", Scheduler(True))["analysis"] == "from the cluster"


def test_a_cluster_that_was_turned_off_lets_its_conversations_go(engines, talk):
    """The administrator has decided it: "try again in 30 seconds" would be
    wrong for ever."""
    cluster, own = engines
    talk("a", Scheduler(True))
    after = talk("a", Scheduler(False, off=True))
    assert after["analysis"] == "from the small one"
    assert after["inference_track"] == "local"
    assert supervisor.get_routing_events()[-2]["event"] == "unpinned"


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
