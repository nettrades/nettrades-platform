"""#949: an answer goes on at another computer when the one that writes it goes.

Part 1 tests what going_on.py asks for and passes on. Part 2 has several
computers (node_work.py), one of which goes in the middle. Part 3 is the whole
service and somebody who asks it.
"""

from __future__ import annotations

import asyncio
import json
import threading

import pytest

import engine_errors
import going_on
import node_work
from test_ai_router import running, sse  # noqa: F401  (a fixture)
from test_node_work import (  # noqa: F401  (fixtures)
    AUTH,
    M,
    frame,
    head,
    never,
    office,
    quick,
    run,
    there,
    works,
)

ASKED = [{"role": "user", "content": "Which river is the longest?"}]
STREAM = "text/event-stream"


def question(**more) -> dict:
    return {"model": M, "stream": True, "messages": ASKED, **more}


def event(ident="first", finish=None, usage=None, **delta) -> dict:
    return {
        "id": ident,
        "created": 1 if ident == "first" else 2,
        "object": "chat.completion.chunk",
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
        **({"usage": usage} if usage else {}),
    }


def begins(ident="first") -> dict:
    """What llama-server sends before the first word."""
    return event(ident, role="assistant", content=None)


def data(*events, done=False) -> bytes:
    return frame(b"D", sse(*events, done=done))


def read(stream: bytes) -> list[dict]:
    lines = [line for line in stream.decode().split("\n") if line]
    assert all(line.startswith("data: ") for line in lines), stream
    assert lines[-1] == "data: [DONE]" and lines.count("data: [DONE]") == 1
    return [json.loads(line[6:]) for line in lines[:-1]]


def said(events: list[dict], what="content") -> str:
    return "".join(
        c["delta"].get(what) or "" for e in events for c in e.get("choices", [])
    )


# =============================================================================
# Part 1: what was written, and what is asked next
# =============================================================================
def test_only_the_rest_is_asked_for():
    w = going_on.Written(question(max_tokens=100))
    w.feed(sse(begins(), event(reasoning_content="Two are "), done=False))
    w.feed(sse(event(reasoning_content="long."), event(content="The N"), done=False))
    rest = w.rest()
    assert rest["messages"] == [
        *ASKED,
        {"role": "assistant", "reasoning_content": "Two are long.", "content": "The N"},
    ]
    assert rest["max_tokens"] == 97 and rest["stream"] is True
    # Once more, with what the second computer wrote.
    w.feed(sse(begins("second"), event("second", content="ile"), done=False))
    assert w.rest()["messages"][-1]["content"] == "The Nile"
    assert w.rest()["max_tokens"] == 96


def test_half_an_event_is_never_seen():
    w = going_on.Written(question())
    whole = sse(begins(), event(content="The"), done=False)
    half = sse(event(content=" Nile"), done=False)
    assert w.feed(whole + half[:25]) == whole
    assert w.rest()["messages"][-1]["content"] == "The"
    after = sse(event("second", content=" Nile"), done=True)
    assert said(read(whole + w.feed(after))) == "The Nile"


def test_before_the_first_word_the_same_is_asked_again():
    asked = question()
    w = going_on.Written(asked)
    passed = w.feed(sse(begins(), done=False))
    assert w.rest() == asked
    passed += w.feed(sse(begins("second"), event("second", content="Nile")))
    events = read(passed)
    # The caller sees one answer, whose ID stays.
    assert [e["id"] for e in events] == ["first", "first"]
    assert said(events) == "Nile"


@pytest.mark.parametrize(
    "more",
    [
        {"stream": False},
        {"n": 2},
        {"response_format": {"type": "json_object"}},
        {"grammar": "root ::= [0-9]+"},
        {"logprobs": True},
        {"tool_choice": "required"},
        {"messages": [*ASKED, {"role": "assistant", "content": "The"}]},
        {"messages": []},
        {"messages": "x"},
    ],
    ids=lambda more: next(iter(more)),
)
def test_what_cant_be_joined_is_passed_on_as_it_is(more):
    w = going_on.Written(question(**more))
    text = sse(begins(), event(content="The"), done=False) + b"data: {half"
    assert w.feed(text) == text
    assert w.rest() is None and w.end() is None


@pytest.mark.parametrize(
    "line",
    [
        sse(event(tool_calls=[{"index": 0, "function": {"name": "f"}}]), done=False),
        sse({"choices": [{"index": 1, "delta": {"content": "b"}}]}, done=False),
        sse({"error": {"message": "x"}, "choices": "x"}, done=False),
        b"data: nothing\n\n",
    ],
    ids=["tool", "second answer", "error", "no JSON"],
)
def test_nor_what_isnt_known(line):
    w = going_on.Written(question(tools=[{"type": "function"}]))
    text = sse(event(content="I look"), done=False) + line
    assert w.feed(text) == text
    assert w.rest() is None


def test_after_the_last_word_only_the_end_is_missing():
    w = going_on.Written(question())
    text = w.feed(sse(event(content="Nile"), event(finish="stop"), done=False))
    assert w.rest() is None
    assert said(read(text + w.end())) == "Nile"
    w.feed(b"data: [DONE]\n\n")
    assert w.end() == b""


def test_the_tokens_are_those_of_both():
    w = going_on.Written(question(stream_options={"include_usage": True}))
    w.feed(sse(begins(), event(content="a"), event(content="b"), done=False))
    w.rest()
    usage = {"prompt_tokens": 20, "completion_tokens": 5, "total_tokens": 25}
    ((last),) = read(w.feed(sse({"id": "second", "choices": [], "usage": usage})))
    assert last["id"] == "first"
    assert last["usage"] == {
        "prompt_tokens": 18,
        "completion_tokens": 7,
        "total_tokens": 25,
    }


# =============================================================================
# Part 2: several computers
# =============================================================================
async def answer_of(c: node_work.Computers, request: dict) -> bytes:
    whole = node_work.WholeAnswer(c, M, request, await c.ask(M, request))
    try:
        return b"".join([part async for part in whole])
    finally:
        await whole.aclose()


LEAVES = head(kind=STREAM) + data(begins(), event(content="The N"))


def ends(text="ile.", ident="second") -> bytes:
    events = begins(ident), event(ident, content=text), event(ident, finish="stop")
    return head(kind=STREAM) + data(*events, done=True) + frame(b"E")


@pytest.mark.parametrize("silent", [False, True], ids=["cut off", "silent"])
def test_another_computer_writes_the_rest(quick, silent, monkeypatch):  # noqa: F811
    monkeypatch.setattr(node_work, "WAIT_SECONDS", 5.0)

    async def go():
        c = node_work.Computers()
        away = [never()] if silent else []
        one = asyncio.create_task(works(c, LEAVES, *away, node="nd-1"))
        await asyncio.sleep(0)
        two = asyncio.create_task(works(c, ends(), node="nd-2"))
        events = read(await answer_of(c, question()))
        assert said(events) == "The Nile."
        assert {e["id"] for e in events} == {"first"}
        job = await two
        assert job.request["messages"][-1] == {"role": "assistant", "content": "The N"}
        with pytest.raises((node_work.BadFrames, node_work.NobodyWaits)):
            await one
        assert not c._jobs and not c._works

    run(go())


def test_also_when_an_administrator_takes_the_computer_away(quick):  # noqa: F811
    async def go():
        c = node_work.Computers()
        one = asyncio.create_task(works(c, LEAVES, never(), node="nd-1"))
        await asyncio.sleep(0)
        two = asyncio.create_task(works(c, ends(), node="nd-2"))
        asyncio.get_running_loop().call_later(0.05, c.forget, "nd-1")
        assert said(read(await answer_of(c, question()))) == "The Nile."
        await two
        with pytest.raises(node_work.NobodyWaits):
            await one

    run(go())


@pytest.mark.parametrize(
    "others",
    [[], [head(503) + data() + frame(b"E")], [LEAVES, LEAVES, LEAVES]],
    ids=["nobody else", "refused", "too often"],
)
def test_the_caller_is_told_when_it_cant_go_on(quick, others):  # noqa: F811
    async def go():
        c = node_work.Computers()
        tasks = []
        for n, parts in enumerate([LEAVES, *others]):
            tasks.append(asyncio.create_task(works(c, parts, node=f"nd-{n}")))
            await asyncio.sleep(0)
        with pytest.raises(engine_errors.ComputerGone):
            await asyncio.wait_for(answer_of(c, question()), 5)
        assert not c._jobs and not c._works
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    run(go())


def test_a_computer_that_comes_back_in_a_moment_is_found(quick):  # noqa: F811
    """A NODE that waits begins a new request every WAIT_SECONDS. Between two of
    them it isn't there."""

    async def go():
        c = node_work.Computers()
        one = asyncio.create_task(works(c, LEAVES, node="nd-1"))
        await asyncio.sleep(0)
        answer = asyncio.create_task(answer_of(c, question()))
        await asyncio.sleep(0.05)
        two = asyncio.create_task(works(c, ends(), node="nd-2"))
        assert said(read(await answer)) == "The Nile."
        await asyncio.gather(one, two, return_exceptions=True)

    run(go())


def test_it_waits_for_a_computer_that_is_busy(quick, monkeypatch):  # noqa: F811
    monkeypatch.setattr(node_work, "PLACE_SECONDS", 5.0)

    async def go():
        c = node_work.Computers()
        one = asyncio.create_task(works(c, LEAVES, node="nd-1"))
        await asyncio.sleep(0)
        busy = asyncio.create_task(works(c, ends("x", "other"), node="nd-2"))
        mine = await c.ask(M, question())
        other = await c.ask(M, question())
        whole = asyncio.create_task(rest_of(c, mine))
        await asyncio.sleep(0.05)
        assert not whole.done()
        again = asyncio.create_task(works(c, ends(), node="nd-2"))
        assert said(read(await whole)) == "The Nile."
        await other.aclose()
        await asyncio.gather(one, busy, again, return_exceptions=True)

    async def rest_of(c, answer):
        whole = node_work.WholeAnswer(c, M, question(), answer)
        try:
            return b"".join([part async for part in whole])
        finally:
            await whole.aclose()

    run(go())


# =============================================================================
# Part 3: somebody asks
# =============================================================================
def test_an_application_gets_one_whole_answer(office):  # noqa: F811
    usage = {"prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 15}
    last = event("second", finish="stop", usage=usage)
    rest = data(begins("second"), event("second", content="ile."), last, done=True)
    first = office.computer.works(LEAVES)
    there(office)
    r = {}
    asks = threading.Thread(target=lambda: r.update(r=office.ask(model=M, stream=True)))
    second = office.computer.works(head(kind=STREAM) + rest + frame(b"E"))
    asks.start()
    asks.join(20)
    first(), second()
    assert office.text(r["r"]) == "The Nile."
    office.records(1)
    assert office.rows(
        "SELECT status, prompt_tokens, completion_tokens"
        " FROM nettrades_inference_request"
    ) == [("ok", 11, 4)]


# =============================================================================
# Part 4: which computer gets a question (#954)
# =============================================================================
def waits(c: node_work.Computers, node: str, busy=0) -> asyncio.Task:
    return asyncio.create_task(c.offer(node, M, never, busy=busy))


async def asked(c: node_work.Computers, request: dict, answers=True) -> str:
    """Asks, and says which computer got it."""
    asks = asyncio.create_task(c.ask(M, request))
    await asyncio.sleep(0)
    ((ident, job),) = c._jobs.items()

    async def parts():
        yield ends() if answers else LEAVES

    try:
        await c.take(ident, parts())
    except node_work.BadFrames:
        assert not answers
    answer = await asks
    try:
        async for _ in answer:
            pass
    except engine_errors.ComputerGone:
        assert not answers
    await answer.aclose()
    return job.node_key


def turn(first: str, *more: str) -> dict:
    texts = [first, *more]
    roles = ("user", "assistant") * len(texts)
    return question(messages=[{"role": r, "content": t} for r, t in zip(roles, texts)])


def test_a_conversation_goes_back_to_its_computer():
    async def go():
        c = node_work.Computers()
        offers = [waits(c, n) for n in ("nd-1", "nd-2", "nd-3")]
        await asyncio.sleep(0)
        assert await asked(c, turn("rivers")) == "nd-1"
        offers.append(waits(c, "nd-1"))  # now the last in the row
        await asyncio.sleep(0)
        assert await asked(c, turn("lakes")) == "nd-2"
        assert await asked(c, turn("rivers", "The Nile", "And then?")) == "nd-1"
        # It is busy: whoever has more room goes first.
        offers += [waits(c, "nd-1", busy=1), waits(c, "nd-2")]
        await asyncio.sleep(0)
        assert await asked(c, turn("rivers", "The Nile", "And then?")) == "nd-3"
        # It is not there: another one, and no waiting.
        assert await asked(c, turn("lakes", "Baikal", "And then?")) == "nd-2"
        assert await asked(c, turn("lakes", "Baikal", "Then?")) == "nd-1"
        await asyncio.gather(*offers)
        assert not c._offers and not c._free

    run(go())


def test_one_that_went_is_asked_last(monkeypatch):
    async def go():
        c = node_work.Computers()
        offers = [waits(c, "nd-1"), waits(c, "nd-2")]
        await asyncio.sleep(0)
        assert await asked(c, turn("rivers"), answers=False) == "nd-1"
        offers += [waits(c, "nd-1"), waits(c, "nd-3", busy=2)]
        await asyncio.sleep(0)
        # Neither its conversation nor its free time brings it forward.
        assert await asked(c, turn("rivers")) == "nd-2"
        assert await asked(c, turn("rivers")) == "nd-3"
        # But it is better than nobody.
        assert await asked(c, turn("rivers")) == "nd-1"
        # After a while it counts like the others.
        monkeypatch.setattr(node_work, "SHAKY_SECONDS", 0.0)
        offers += [waits(c, "nd-1"), waits(c, "nd-3", busy=2)]
        await asyncio.sleep(0)
        assert await asked(c, turn("lakes")) == "nd-1"
        offers[-1].cancel()
        await asyncio.gather(*offers, return_exceptions=True)

    run(go())


def test_a_computer_that_says_no_has_not_gone():
    """Its person needs the model just now."""

    async def go():
        c = node_work.Computers()
        one = asyncio.create_task(works(c, head(0) + frame(b"E"), node="nd-1"))
        await asyncio.sleep(0)
        two = asyncio.create_task(works(c, ends(), node="nd-2"))
        answer = await c.ask(M, turn("rivers"))
        await answer.aclose()
        assert not c._went
        await asyncio.gather(one, two, return_exceptions=True)

    run(go())


def test_choosing_takes_no_longer_with_many():
    """Counted, not timed: how many computers are looked at."""

    class Counted(dict):
        looked = 0

        def get(self, key, default=None):
            Counted.looked += 1
            return super().get(key, default)

    async def go():
        c = node_work.Computers()
        offers = [waits(c, f"nd-{n}") for n in range(2000)]
        await asyncio.sleep(0)
        c._went = Counted()
        for n in range(50):
            assert await asked(c, turn(f"question {n}")) == f"nd-{n}"
        assert Counted.looked <= 2 * 50
        for offer in offers:
            offer.cancel()
        await asyncio.gather(*offers, return_exceptions=True)

    run(go())
