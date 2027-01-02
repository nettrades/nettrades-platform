"""#611, ADR-024: the organisation's computers answer questions for each other.

Part 1 tests node_work.py alone: which computer gets a question, and what
happens when one goes. Part 2 tests the decision of the AI Router. Part 3 runs
the real app: a computer that waits, and somebody who asks. What the NODE does
is tested with the daemon (nettrades-node/internal/answering).
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import json
import threading

import httpx
import psycopg
import pytest

import engine_errors
import node_models
import node_work
import placement
import test_node_enrolment as base
from node_work import COMPUTERS
from test_ai_router import (  # noqa: F401  (a fixture)
    AUTH,
    BIG,
    SMALL,
    World,
    piece,
    provider,
    running,
    sse,
)

M = "Office-Model"
DIGEST = "a" * 64
ANSWER = {"model": M, "choices": [{"message": {"content": "from a computer"}}]}
JSON = "application/json"


def frame(kind: bytes, content: bytes = b"") -> bytes:
    return kind + len(content).to_bytes(4, "big") + content


def head(status=200, kind=JSON) -> bytes:
    return frame(b"H", json.dumps({"status": status, "type": kind}).encode())


def whole(content=ANSWER, status=200, kind=JSON) -> bytes:
    data = content if isinstance(content, bytes) else json.dumps(content).encode()
    return head(status, kind) + frame(b"D", data) + frame(b"E")


# =============================================================================
# Part 1: questions and computers
# =============================================================================
@pytest.fixture
def quick(monkeypatch):
    """The times of node_work.py, shorter."""
    for name in ("WAIT", "PLACE", "CLAIM", "SILENT"):
        monkeypatch.setattr(node_work, f"{name}_SECONDS", 0.2)


async def pieces(*parts):
    for p in parts:
        if isinstance(p, bytes):
            yield p
        else:
            await p


def never():
    return asyncio.Event().wait()


async def works(c, *parts, node="nd-1", model=M, busy=0):
    """One computer that waits, and answers with these parts."""
    job = await c.offer(node, model, never, busy=busy)
    if job is not None:
        await c.take(job.id, pieces(*parts))
    return job


async def text(answer) -> bytes:
    try:
        return b"".join([p async for p in answer])
    finally:
        await answer.aclose()


def run(coro):
    return asyncio.run(asyncio.wait_for(coro, 20))


def test_a_question_goes_to_a_computer_and_its_answer_comes_back():
    async def go():
        c = node_work.Computers()
        assert c.places() == {}
        node = asyncio.create_task(works(c, whole()))
        await asyncio.sleep(0)
        assert c.places() == {M: 1}
        answer = await c.ask(M, {"model": M, "messages": []})
        assert c.places() == {M: 1}  # it answers now
        assert (answer.status, answer.type) == (200, JSON)
        assert json.loads(await text(answer)) == ANSWER
        job = await node
        assert job.request == {"model": M, "messages": []} and len(job.id) > 40
        assert c.places() == {M: 0} and not c._jobs

    run(go())


def test_an_answer_arrives_while_it_is_written():
    async def go():
        c = node_work.Computers()
        more = asyncio.Event()
        # Cut anywhere: the connection knows nothing of the frames.
        rest = frame(b"D", b"two") + frame(b"E")
        parts = (head() + frame(b"D", b"one"), more.wait(), rest[:3], rest[3:])
        node = asyncio.create_task(works(c, *parts))
        answer = await c.ask(M, {})
        got = aiter(answer)
        assert await anext(got) == b"one"
        more.set()
        assert await anext(got) == b"two"
        await answer.aclose()
        await node

    run(go())


def test_the_one_that_waits_longest_is_asked_first_and_each_gets_one():
    async def go():
        c = node_work.Computers()
        nodes = []
        for n in range(3):
            nodes.append(asyncio.create_task(works(c, whole(), node=f"nd-{n}")))
            await asyncio.sleep(0)
        asked = [await c.ask(M, {"n": n}) for n in range(3)]
        assert [a._job.node_key for a in asked] == ["nd-0", "nd-1", "nd-2"]
        assert c.places() == {M: 3}
        for a in asked:
            await text(a)

    run(go())


def test_everybody_has_a_computer_for_themselves_while_there_are_enough():
    """#944: one that writes an answer already is asked after all that don't,
    however long it waits."""

    async def go():
        c = node_work.Computers()
        nodes = []
        for node, busy in (("full", 3), ("one", 1), ("free-1", 0), ("free-2", 0)):
            nodes.append(asyncio.create_task(works(c, whole(), node=node, busy=busy)))
            await asyncio.sleep(0)
        assert c.places() == {M: 4}
        asked = []
        for _ in range(4):
            answer = await c.ask(M, {})
            asked.append(answer._job.node_key)
            await text(answer)
        assert asked == ["free-1", "free-2", "one", "full"]
        await asyncio.gather(*nodes)
        assert not c._free and not c._jobs

    run(go())


def test_one_computer_answers_several_people(quick):
    """#944: a computer that nobody uses has one offer open at a time. Each
    question opens the next one, so three people are answered beside each other."""

    async def go():
        c = node_work.Computers()
        go_on = asyncio.Event()
        writes = []

        async def computer():
            while len(writes) < 3:
                job = await c.offer("nd-1", M, never, busy=len(writes))
                if job is not None:
                    parts = pieces(
                        head() + frame(b"D", b"a"), go_on.wait(), frame(b"E")
                    )
                    writes.append(asyncio.create_task(c.take(job.id, parts)))

        node = asyncio.create_task(computer())
        answers = await asyncio.gather(*(c.ask(M, {"n": n}) for n in range(3)))
        assert c.places() == {M: 3}
        await node
        go_on.set()
        assert [await text(a) for a in answers] == [b"a"] * 3
        await asyncio.gather(*writes)
        assert c.places() == {M: 0} and not c._jobs

    run(go())


def test_a_question_waits_for_a_computer(quick):
    async def go():
        c = node_work.Computers()
        question = asyncio.create_task(c.ask(M, {}))
        await asyncio.sleep(0.05)
        other = asyncio.create_task(works(c, whole(), model="Another"))
        await asyncio.sleep(0)
        assert not question.done()  # that one has another model
        node = asyncio.create_task(works(c, whole()))
        assert json.loads(await text(await question)) == ANSWER
        await node
        assert await other is None  # no question came for it
        with pytest.raises(node_work._NoPlace):
            await c.ask(M, {})
        assert not c._wanted and not c._free and not c._jobs

    run(go())


@pytest.mark.parametrize(
    "parts",
    [
        (),  # it has gone
        (head(0) + frame(b"E"),),  # it doesn't answer after all
        (head(),),  # it goes before the first piece
        (b"nonsense!",),
        (frame(b"D", b"no head"),),
        (frame(b"H", b"[]"),),
    ],
)
def test_another_computer_is_asked_when_one_doesnt_answer(quick, parts):
    async def go():
        c = node_work.Computers()

        async def first():
            with contextlib.suppress(node_work.BadFrames, node_work.NobodyWaits):
                await works(c, *parts)

        bad = asyncio.create_task(first())
        await asyncio.sleep(0)
        good = asyncio.create_task(works(c, whole(), node="nd-2"))
        assert json.loads(await text(await c.ask(M, {}))) == ANSWER
        await bad
        await good

    run(go())


def test_after_a_few_that_go_the_caller_is_told(quick):
    async def go():
        c = node_work.Computers()

        async def goes(n):
            job = await c.offer(f"nd-{n}", M, never, wait=2)
            return job is not None

        nodes = [asyncio.create_task(goes(n)) for n in range(5)]
        await asyncio.sleep(0)
        with pytest.raises(node_work._Gone):
            await c.ask(M, {})
        assert sum([await n for n in nodes]) == node_work.TRIES
        assert not c._jobs and not c._works

    run(go())


def test_a_computer_that_goes_in_the_middle(quick):
    """What was written can't be taken back, so the caller is told; the other
    computers go on (engine_errors.py)."""

    async def go():
        c = node_work.Computers()
        node = asyncio.create_task(works(c, head() + frame(b"D", b"The fig")))
        answer = await c.ask(M, {})
        with pytest.raises(node_work.BadFrames):
            await node
        with pytest.raises(engine_errors.ComputerGone) as told:
            await text(answer)
        failure = engine_errors.broken(told.value)
        assert failure.elsewhere and not failure.rests and failure.status == 502
        # One that says nothing any more: neither a piece nor that it works.
        node = asyncio.create_task(works(c, head() + frame(b"D", b"x"), never()))
        answer = await c.ask(M, {})
        with pytest.raises(engine_errors.ComputerGone):
            await text(answer)
        with pytest.raises(node_work.NobodyWaits):
            await node

    run(go())


def test_a_computer_that_thinks_for_long_is_still_there(quick):
    async def go():
        c = node_work.Computers()
        alive = [p for _ in range(5) for p in (asyncio.sleep(0.1), frame(b"A"))]
        node = asyncio.create_task(works(c, head(), *alive, whole()[len(head()) :]))
        assert json.loads(await text(await c.ask(M, {}))) == ANSWER
        await node

    run(go())


def test_when_the_caller_goes_the_computer_stops():
    async def go():
        c = node_work.Computers()
        node = asyncio.create_task(works(c, head() + frame(b"D", b"one"), never()))
        answer = await c.ask(M, {})
        await answer.aclose()
        with pytest.raises(node_work.NobodyWaits):
            await node
        # A slow caller doesn't fill the memory, and may go as well.
        many = [frame(b"D", b"x") for _ in range(3 * node_work.HELD)]
        node = asyncio.create_task(works(c, head(), *many))
        answer = await c.ask(M, {})
        await asyncio.sleep(0.05)
        assert not node.done() and answer._job.frames.full()
        await answer.aclose()
        with pytest.raises(node_work.NobodyWaits):
            await node

    run(go())


def test_a_job_is_good_for_one_answer():
    async def go():
        c = node_work.Computers()
        with pytest.raises(node_work.NobodyWaits):
            await c.take("made-up", pieces(whole()))
        node = asyncio.create_task(c.offer("nd-1", M, never))
        asked = asyncio.create_task(c.ask(M, {}))
        job = await node
        await c.take(job.id, pieces(whole()))
        with pytest.raises(node_work.NobodyWaits):
            await c.take(job.id, pieces(whole({"model": "forged"})))
        assert json.loads(await text(await asked)) == ANSWER

    run(go())


def test_a_frame_has_a_limit(quick):
    async def go():
        c = node_work.Computers()
        most = node_work.FRAME_MAX
        node = asyncio.create_task(works(c, head() + frame(b"D", b"x" * (most + 1))))
        with pytest.raises(node_work._Gone):
            question = c.ask(M, {})
            await question
        with pytest.raises(node_work.BadFrames):
            await node

    monkey = node_work.TRIES
    node_work.TRIES = 1
    try:
        run(go())
    finally:
        node_work.TRIES = monkey


def test_one_that_may_not_answer_any_more(quick):
    """It gets no question, and what it is writing ends."""

    async def go():
        c = node_work.Computers()
        waits = asyncio.create_task(c.offer("nd-1", M, never))
        writes = asyncio.create_task(
            works(c, head() + frame(b"D", b"one"), never(), node="nd-2", model="Two")
        )
        await asyncio.sleep(0)
        answer = await c.ask("Two", {})
        c.forget("nd-1")
        assert await waits is None and c.places()[M] == 0
        c.forget("nd-2")
        with pytest.raises(engine_errors.ComputerGone):
            await text(answer)
        with pytest.raises(node_work.NobodyWaits):
            await writes
        # Changes may have been missed: each one is asked again, and what is
        # being written goes on.
        waits = asyncio.create_task(c.offer("nd-1", M, never))
        writes = asyncio.create_task(works(c, whole(), node="nd-2", model="Two"))
        await asyncio.sleep(0)
        answer = await c.ask("Two", {})
        c.forget(None)
        assert await waits is None
        assert json.loads(await text(answer)) == ANSWER

    run(go())


def test_a_computer_whose_request_ended_isnt_asked():
    async def go():
        c = node_work.Computers()
        gone = asyncio.Event()
        node = asyncio.create_task(c.offer("nd-1", M, gone.wait))
        await asyncio.sleep(0)
        gone.set()
        assert await node is None and not c._free
        # In the same moment as a question: another one is asked at once.
        gone.clear()
        node = asyncio.create_task(c.offer("nd-1", M, gone.wait))
        await asyncio.sleep(0)
        gone.set()
        asked = asyncio.create_task(c.ask(M, {}))
        await asyncio.sleep(0)
        good = asyncio.create_task(works(c, whole(), node="nd-2"))
        async with asyncio.timeout(1):  # not CLAIM_SECONDS
            assert json.loads(await text(await asked)) == ANSWER
        await good
        assert await node is None

    run(go())


def test_who_stops_waiting_gives_the_computer_back():
    async def go():
        c = node_work.Computers()
        question = asyncio.create_task(c.ask(M, {}))
        await asyncio.sleep(0)
        node = asyncio.create_task(c.offer("nd-1", M, never))
        await asyncio.sleep(0)  # the question has it, and doesn't know yet
        question.cancel()
        async with asyncio.timeout(1):
            assert await node is None  # it asks again at once
        with pytest.raises(asyncio.CancelledError):
            await question
        assert not c._wanted

    run(go())


def test_a_model_is_known_for_a_while(monkeypatch):
    """Between two requests of a NODE its model is still there."""

    async def go():
        c = node_work.Computers()
        assert await c.offer("nd-1", M, never, wait=0.01) is None
        assert c.places() == {M: 0}
        monkeypatch.setattr(node_work, "KNOWN_SECONDS", 0.0)
        assert c.places() == {}

    run(go())


def test_many_computers_and_questions():
    """Measured: 2,000 computers wait at one replica, and 2,000 questions."""

    async def go():
        c = node_work.Computers()
        many = 2_000
        loop = asyncio.get_running_loop()
        nodes = [
            asyncio.create_task(works(c, whole(), node=f"nd-{n}")) for n in range(many)
        ]
        await asyncio.sleep(0)
        assert c.places() == {M: many}

        async def ask():
            began = loop.time()
            await text(await c.ask(M, {}))
            return loop.time() - began

        began = loop.time()
        await asyncio.gather(*(ask() for _ in range(many)))
        took = loop.time() - began
        await asyncio.gather(*nodes)
        print(f"{many} questions in {took:.2f} s")
        assert took < 10

    run(go())


# =============================================================================
# Part 2: the decision
# =============================================================================
def world(*providers, places=2, local=(SMALL,), **kw):
    w = World(*providers, local=local, **kw)
    w.now = dataclasses.replace(w.now, computers={M: places})
    return w


def test_they_serve_their_model_and_no_other():
    w = world(provider("alpha"))
    p = w.plan(M).first
    assert (p.kind, p.engine, p.model) == ("computers", COMPUTERS, M)
    assert p.reason == "computers of the organisation have this model loaded"
    assert p.public() == {"kind": "computers", "provider": COMPUTERS, "model": M}
    assert w.order(BIG) == ["alpha"]
    with pytest.raises(placement.ModelNotFound):
        w.plan("unknown")
    # Without a name, the default answers as before.
    assert w.plan(None).first.engine == placement.NODES


def test_their_place_among_the_engines():
    w = world(provider("alpha", models=(M,)), local=(M,))
    w.measured("alpha", 900, model=M)
    w.measured(COMPUTERS, 300, model=M)
    assert w.order(M) == [placement.NODES, COMPUTERS, "alpha"]
    held = [w.stats.start(COMPUTERS, M) for _ in range(2)]
    p = w.plan(M).placements
    assert [x.engine for x in p] == [placement.NODES, "alpha", COMPUTERS]
    assert p[2].reason == "all its 2 places are taken; waiting for one"
    held.pop().end()
    assert w.order(M, previous=COMPUTERS)[0] == COMPUTERS
    # Between two requests of the only computer the question waits for it.
    p = world(places=0).plan(M).first
    assert p.state == "busy" and "none of them is free" in p.reason


# =============================================================================
# Part 3: the running service
# =============================================================================
class Computer:
    """An enrolled NODE that has loaded DIGEST."""

    def __init__(self, app):
        self.c = app.client
        self.priv, public = base.new_key()
        self.key = base._enrol(self.c, public)["node_key"]

    def may_answer(self, on=True):
        r = self.c.put(f"/nodes/{self.key}/answers", headers=AUTH, json={"on": on})
        assert r.status_code == 200, r.text
        return r.json()

    def wait(self, digest=DIGEST):
        body = {"sha256": digest}
        return base._signed_post(self.c, self.priv, self.key, body, "/nodes/work")

    def answer(self, job, frames):
        return self.c.post(
            "/nodes/work/answer", headers={"X-NETTRADES-Job": job}, content=frames
        )

    def works(self, *answers):
        """In a thread: one answer for each question. .join() gives what it was
        asked, and how the Coordinator took each answer."""
        seen = []

        def go():
            for frames in answers:
                r = self.wait()
                if r.status_code != 200:
                    seen.append((r.status_code, None))
                    return
                got = self.answer(r.json()["job"], frames)
                seen.append((got.status_code, r.json()["request"]))

        thread = threading.Thread(target=go)
        thread.start()

        def join():
            thread.join(30)
            assert not thread.is_alive()
            return seen

        return join


@pytest.fixture
def office(running, monkeypatch):  # noqa: F811
    """The service with one computer that may answer, and a model for it."""
    monkeypatch.setattr(node_work, "computers", node_work.Computers())
    monkeypatch.setattr(node_work, "WAIT_SECONDS", 5.0)
    monkeypatch.setattr(node_work, "PLACE_SECONDS", 5.0)

    async def offered(self, pool):
        return [{"sha256": DIGEST, "file": "x.gguf", "asked_as": M}]

    monkeypatch.setattr(node_models.Shelf, "offered", offered)
    import app as app_module

    app_module._credential_cache.clear()
    monkeypatch.setattr(app_module, "_heartbeat_replay", base.ne.ReplayCache())
    # Where the Coordinator sees requests come from: another computer. The NODE
    # listener itself is tested in test_node_tls.py.
    monkeypatch.setattr(
        running.client._transport, "client", (base.NODE_ADDR, 40000), raising=True
    )
    running.transport = app_module._require_node_transport
    monkeypatch.setattr(app_module, "_require_node_transport", lambda request: None)
    running.computer = Computer(running)
    running.computer.may_answer()
    return running


def there(app):
    """Waits until the computer does."""
    for _ in range(500):
        if node_work.computers.places().get(M):
            return
        threading.Event().wait(0.01)
    raise AssertionError("no computer waits")


@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])
def test_an_application_gets_an_answer_of_a_computer(office, stream):
    streamed = whole(sse(piece("from a "), piece("computer")), kind="text/event-stream")
    join = office.computer.works(streamed if stream else whole())
    there(office)
    listed = office.client.get("/v1/models", headers=AUTH).json()["data"]
    assert M in {m["id"] for m in listed}
    r = office.ask(model=M, stream=stream)
    assert r.status_code == 200 and office.text(r) == "from a computer"
    ((status, asked),) = join()
    assert status == 204
    assert asked["model"] == M and asked["messages"][0]["role"] == "user"
    assert office.engines.calls == []  # nobody else was asked
    office.records(1)
    assert office.rows(
        "SELECT placement, provider, served_model, status"
        " FROM nettrades_inference_request"
    ) == [("computers", COMPUTERS, M, "ok")]
    engine = office.engine(COMPUTERS)
    assert engine["kind"] == "computers" and engine["models"] == [M]


def test_another_engine_answers_when_the_computers_go(office, monkeypatch):
    monkeypatch.setenv("NETTRADES_LOCAL_MODELS", M)
    queue = placement.queue()
    monkeypatch.setattr(queue, "in_flight", queue.target)  # the NODEs are busy
    monkeypatch.setattr(node_work, "PLACE_SECONDS", 0.2)
    join = office.computer.works(head(0) + frame(b"E"))
    there(office)
    r = office.ask(model=M)
    assert r.status_code == 200 and office.text(r) == "from nodes"
    join()


def test_only_a_computer_that_may_gets_questions(office):
    c = office.computer
    assert c.wait("b" * 64).status_code == 409  # not a model of the Coordinator
    assert office.client.post("/nodes/work", json={"sha256": DIGEST}).status_code == 401
    r = office.client.post("/nodes/work", headers=AUTH, json={"sha256": DIGEST})
    assert r.status_code == 401  # no service key either
    assert c.answer("made-up", whole()).status_code == 410
    other = Computer(office)
    assert other.wait().status_code == 403  # nobody has turned it on
    join = c.works(whole())
    there(office)
    assert c.may_answer(False) == {"node_key": c.key, "on": False}
    assert join() == [(204, None)]  # sent away at once
    assert c.wait().status_code == 403
    c.may_answer()
    join = c.works(whole())
    there(office)
    r = office.client.post(f"/nodes/{c.key}/revoke", headers=AUTH)
    assert r.status_code == 200
    assert join() == [(204, None)]
    assert c.wait().status_code == 401


def test_the_switch_is_recorded_and_the_computer_is_told(office):
    c, client = office.computer, office.client

    def told():
        r = base._signed_post(client, c.priv, c.key, {"gpu_count": 1})
        assert r.status_code == 200, r.text
        return r.json()["policy"]["answers"]

    assert told() is True
    c.may_answer()  # as it was: no second record
    c.may_answer(False)
    assert told() is False
    shown = {
        n["node_id"]: n["answers"]
        for n in client.get("/nodes", headers=AUTH).json()["nodes"]
    }
    assert shown[c.key] is False
    seen = office.rows(
        "SELECT target, detail FROM nettrades_node_change"
        " WHERE action = 'answers' ORDER BY id"
    )
    assert seen == [(c.key, {"on": True}), (c.key, {"on": False})]
    r = client.put(
        "/nodes/nd-0000000000000000/answers", headers=AUTH, json={"on": True}
    )
    assert r.status_code == 404


def test_a_computer_is_told_which_model_it_keeps_ready(office):
    """#939: the administrator names it, and sees how it stands with it."""
    c, client = office.computer, office.client

    def put(**body):
        return client.put(f"/nodes/{c.key}/answers", headers=AUTH, json=body)

    def told(**beat):
        r = base._signed_post(client, c.priv, c.key, beat)
        assert r.status_code == 200, r.text
        return r.json()["policy"]["keeps_model"]

    def shown():
        r = client.get("/nodes", headers=AUTH).json()
        assert r["models"] == [{"sha256": DIGEST, "name": M}]
        (n,) = [n for n in r["nodes"] if n["node_id"] == c.key]
        return n["answers"], n["keeps_model"], n["standby"]

    assert told() == ""
    assert put(on=True, model=DIGEST).status_code == 200
    assert told(standby="loading") == DIGEST
    assert shown() == (True, DIGEST, "loading")
    # A change is seen at once, although heartbeats are saved once a minute.
    told(standby="ready")
    assert shown() == (True, DIGEST, "ready")
    # A word of a newer NODE doesn't count, and its heartbeat does.
    told(standby="something new")
    assert shown() == (True, DIGEST, "")
    # The switch alone leaves the choice as it is.
    assert put(on=False).status_code == 200
    assert told() == "" and shown() == (False, None, None)
    assert put(on=True).status_code == 200
    assert told() == DIGEST
    # One that no computer can get, and what is no SHA-256.
    r = put(on=True, model="0" * 64)
    assert r.status_code == 409 and "no such model" in r.json()["detail"]
    assert put(on=True, model="x").status_code == 422
    assert told() == DIGEST
    assert put(on=True, model=None).status_code == 200
    assert told() == ""
    seen = office.rows(
        "SELECT detail FROM nettrades_node_change WHERE action = 'answers' ORDER BY id"
    )
    assert [d for (d,) in seen] == [
        {"on": True},
        {"on": True, "model": DIGEST},
        {"on": False},
        {"on": True},
        {"on": True, "model": None},
    ]


def test_every_replica_hears_of_it(office):
    """What another replica has changed is announced by the database."""
    c = office.computer
    join = c.works(whole())
    there(office)
    with psycopg.connect(office.dsn) as conn:
        conn.execute("UPDATE nettrades_node_credential SET answers = false")
        conn.execute(
            "INSERT INTO nettrades_node_change (action, target, detail, changed_by)"
            " VALUES ('answers', %s, '{}', 'another replica')",
            (c.key,),
        )
    assert join() == [(204, None)]
    assert c.wait().status_code == 403


def test_the_mode_and_the_rule_still_count(office):
    """Being asked for by name isn't enough: the administrator's rule for the
    models is asked first, as for every engine."""
    join = office.computer.works(whole())
    there(office)
    from test_model_rules import make

    make(office, "listed", [SMALL], SMALL)
    r = office.ask(model=M)
    assert r.status_code == 403, r.text
    office.computer.may_answer(False)
    assert join() == [(204, None)]


def test_answers_come_over_the_nodes_own_connection_only(office, monkeypatch):
    import app as app_module

    monkeypatch.setattr(app_module, "_require_node_transport", office.transport)
    assert office.computer.answer("made-up", whole()).status_code == 403


def test_the_service_can_stop_while_computers_wait(office):
    """The NODEs that wait are sent away, and come back to the next one."""
    join = office.computer.works(whole())
    there(office)
    node_work.computers.close()
    assert join() == [(204, None)]
    assert office.computer.wait().status_code == 204  # at once
    node_work.computers.open()
    join = office.computer.works(whole())
    there(office)
    assert office.ask(model=M).status_code == 200
    join()
