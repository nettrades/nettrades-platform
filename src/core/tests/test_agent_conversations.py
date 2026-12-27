"""Conversations with the agents (#478): a message is sorted by topic
quickly, and the model answers the question with what was said before it.

A real HTTP server plays the Coordinator's engine.
"""

import asyncio

import pytest

import operational_mode
import supervisor
from chat_engine import ChatEngine
from tools.llm_factory import LLMFactory


@pytest.fixture
def engine(monkeypatch):
    """The Coordinator's engine. ``topic`` is what it says when it is asked
    to sort, ``back`` when it is asked whether something is missing."""

    def says(messages):
        asked = messages[-1]["content"]
        if "Sort this message by topic" in asked:
            return engine.topic
        if "SUFFICIENT" in asked:
            if engine.back is None:  # the connection ends without an answer
                raise ConnectionAbortedError
            return engine.back
        return "the answer"

    engine = ChatEngine(says)
    engine.topic, engine.back = "general", "SUFFICIENT"
    monkeypatch.setenv("LLM_BASE_URL", f"{engine.url}/v1")
    monkeypatch.setenv("MODEL_NAME", "small-one")
    LLMFactory().clear_cache()

    async def mode():
        return "sovereign"

    monkeypatch.setattr(operational_mode, "refresh", mode)
    yield engine
    LLMFactory().clear_cache()
    engine.close()


def said(*texts):
    """A conversation: the person and the assistant by turns."""
    roles = ("user", "assistant")
    return [{"role": roles[n % 2], "content": t} for n, t in enumerate(texts)]


def turn(messages, **state):
    """One turn, through the whole graph."""
    graph = supervisor.build_supervisor()
    return asyncio.run(graph.ainvoke({"messages": messages, **state}))


# -----------------------------------------------------------------------------
# The topic
# -----------------------------------------------------------------------------
def test_the_topic_is_asked_for_in_a_few_words(engine):
    turn(said("How long is a day on Mars?"))
    sorting, answer = engine.asked
    # A model that thinks first, a small one above all, would do so for
    # minutes. Neither holds for the answer.
    assert sorting["chat_template_kwargs"] == {"enable_thinking": False}
    assert sorting["max_completion_tokens"] == 512
    assert not {"chat_template_kwargs", "max_completion_tokens"} & set(answer)


def test_every_topic_is_explained_and_general_takes_the_rest(engine):
    turn(said("How long is a day on Mars?"))
    prompt = engine.asked[0]["messages"][0]["content"]
    for name, about in supervisor.TOPICS.items():
        assert f"\n{name}: {about}\n" in prompt
    assert prompt.index("general: ") < prompt.index("recruitment: ")
    assert "If no topic clearly fits, it is general." in prompt
    # A picture decides about that agent, not a word in the text.
    assert "vision" not in supervisor.TOPICS


@pytest.mark.parametrize(
    "reply, topic",
    [
        ("recruitment", "recruitment"),
        (" Gpu_Marketplace.\n", "gpu_marketplace"),
        ("**legal**", "legal"),
        ("`action`", "action"),
        ("", "general"),
        ("I am not sure", "general"),
        ("recruitment, freelance", "general"),
        ("vision", "general"),
    ],
)
def test_only_a_topics_name_counts(reply, topic):
    assert supervisor._topic(reply) == topic


def test_a_long_text_is_not_read_twice(engine):
    text = "Shorten this: " + "word " * 20_000 + "Two lines, please."
    turn(said(text))
    sorting, answer = engine.asked
    assert "Shorten this: word" in sorting["messages"][0]["content"]
    assert "Two lines, please." in sorting["messages"][0]["content"]
    assert len(sorting["messages"][0]["content"]) < 3000
    assert answer["messages"][0]["content"] == text


def test_what_somebody_wrote_stays_out_of_the_log(engine, caplog):
    engine.topic = "You wrote: my secret"
    with caplog.at_level("DEBUG", logger="supervisor"):
        turn(said("my secret"))
    assert "Classified intent: general" in caplog.text
    assert "my secret" not in caplog.text


# -----------------------------------------------------------------------------
# The answer
# -----------------------------------------------------------------------------
def test_the_model_answers_with_the_conversation_before(engine):
    system = {"role": "system", "content": "Answer in French."}
    talk = [system, *said("I am Ann.", "Hello Ann.", "What is my name?")]
    after = turn(list(talk))
    assert after["analysis"] == "the answer"
    sorting, answer = engine.asked
    assert answer["messages"] == talk
    # It is the last question that has a topic.
    assert "What is my name?" in sorting["messages"][0]["content"]
    assert "I am Ann." not in sorting["messages"][0]["content"]


def test_messages_as_other_programs_send_them(engine):
    talk = [
        {"type": "human", "content": "I am Ann."},
        {"type": "ai", "content": "Hello Ann."},
        {"role": "tool", "content": "42", "tool_call_id": "x"},
        {"role": "assistant", "content": ""},
        {"content": "What is my name?"},
    ]
    turn(talk)
    assert engine.asked[-1]["messages"] == said(
        "I am Ann.", "Hello Ann.", "What is my name?"
    )


def test_what_comes_after_the_question_is_not_the_question(engine):
    """A note that a program has put behind it, for example."""
    turn(said("How long is a day on Mars?", "Note: the answer may take a while."))
    assert engine.asked[-1]["messages"] == said("How long is a day on Mars?")


# -----------------------------------------------------------------------------
# A medical or legal question: something may be missing
# -----------------------------------------------------------------------------
@pytest.mark.parametrize("topic", ["medical", "legal"])
def test_a_question_back_ends_the_turn(engine, topic):
    engine.topic, engine.back = topic, "Do you take any medicine?"
    after = turn(said("I have a headache. What can I take?"))
    assert after["analysis"] == "Do you take any medicine?"
    assert after["messages"][-1] == {
        "role": "assistant",
        "content": "Do you take any medicine?",
    }
    # Sorted, and asked back once: the person has to reply, not the model.
    assert len(engine.asked) == 2


def test_the_reply_is_answered_together_with_the_question(engine):
    engine.topic = "medical"
    talk = said(
        "I have a headache. What can I take?", "Do you take any medicine?", "No."
    )
    after = turn(list(talk))
    assert after["analysis"] == "the answer"
    _sorting, screening, answer = engine.asked
    for part in ("I have a headache", "Do you take any medicine?", "No."):
        assert part in screening["messages"][0]["content"]
    assert screening["max_completion_tokens"] == 512
    assert answer["messages"] == talk


@pytest.mark.parametrize("topic", ["medical", "legal"])
@pytest.mark.parametrize("back", [None, "", " \n"])
def test_without_the_check_there_is_no_answer(engine, topic, back):
    """The engine fails or says nothing when it is asked what is missing."""
    engine.topic, engine.back = topic, back
    after = turn(said("I have a headache. What can I take?"))
    assert after["analysis"] == supervisor.NOT_CHECKED
    assert after["messages"][-1] == {
        "role": "assistant",
        "content": supervisor.NOT_CHECKED,
    }
    assert "the answer" not in [m["content"] for m in after["messages"]]


def test_a_check_that_was_not_made_is_not_a_question_back(engine):
    """However often it fails: the next turn is checked again."""
    engine.topic, engine.back = "medical", ""
    talk = said(*["Q", supervisor.NOT_CHECKED] * supervisor.MAX_FOLLOWUP_ROUNDS, "Q")
    assert turn(list(talk))["analysis"] == supervisor.NOT_CHECKED
    engine.back = "SUFFICIENT"
    assert turn(list(talk))["analysis"] == "the answer"


@pytest.mark.parametrize(
    "back, asks",
    [
        ("SUFFICIENT", False),
        ("**Sufficient.**", False),
        ("INSUFFICIENT. How old are you?", True),
        ("Not sufficient: how old are you?", True),
    ],
)
def test_only_the_word_itself_says_that_nothing_is_missing(engine, back, asks):
    engine.topic, engine.back = "medical", back
    after = turn(said("What can I take?"))
    assert after["analysis"] == (back if asks else "the answer")


def test_nobody_is_asked_back_for_ever(engine):
    engine.topic, engine.back = "medical", "And your age?"
    talk = said("Q", "back 1", "A", "back 2", "B", "back 3", "C")
    after = turn(list(talk))
    assert after["analysis"] == "the answer"
    assert len(engine.asked) == 2  # sorted, and answered
