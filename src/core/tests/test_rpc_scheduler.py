"""The scheduler of the RPC cluster (#480): rpc_scheduler.py keeps the
cluster running that the administrator has started.

The clusters are in a real database, and the orders go into a real rpc.env.
The clock, the computers' heartbeats and the engine's answers are the test's
(World), so an hour takes no time.
"""

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

import cluster_engine as ce
import cluster_store as cs
import rpc_scheduler as rs
from node_health import NodeHealthMonitor
from test_cluster_store import add_node, infra, models  # noqa: F401  (fixtures)
from test_cluster_store import run as with_pool

BY = {"changed_by": "prn_admin"}


class World:
    def __init__(self, dsn, monkeypatch, order_file):
        self.dsn = dsn
        self.now = 1000.0
        self.monitor = NodeHealthMonitor()
        self.engine = ce.State()  # what became of the last order
        self.work = ce.Work(False, ("0", "0"))
        self.looked = 0
        order_file.write_text("RPC_BACKENDS=\n")

        async def look(client=None):
            order = ce.ordered()
            if not order.workers:
                return ce.State()
            return ce.State(
                **{**vars(self.engine), "model": order.model, "since": order.since}
            )

        async def work(client=None):
            self.looked += 1
            return self.work

        monkeypatch.setattr(ce, "ORDER_FILE", order_file)
        monkeypatch.setattr(ce, "look", look)
        monkeypatch.setattr(ce, "work", work)
        clock = SimpleNamespace(monotonic=lambda: self.now)
        monkeypatch.setattr(rs, "time", clock)
        monkeypatch.setattr(rs, "get_health_monitor", lambda: self.monitor)
        self.scheduler = rs.RPCScheduler()
        self.now += rs.REPORT_WITHIN_SECONDS + 1

    # --- the computers -------------------------------------------------------
    def computer(self, key, *gpus_mb, address=None):
        """An enrolled GPU worker that has not reported yet."""
        address = address or f"10.0.0.{int(key[1:])}"
        add_node(self.dsn, key, vram=sum(gpus_mb), wg_ip=address)
        self.monitor.register_node(key, f"pc-{key}", "rpc_worker", address)
        self.gpus = getattr(self, "gpus", {}) | {key: (address, gpus_mb)}

    def online(self, *keys, draining=False):
        for key in keys:
            address, gpus = self.gpus[key]
            node = self.monitor.record_heartbeat(
                key,
                vram_total_mb=sum(gpus),
                gpu_count=len(gpus),
                rpc_backends=[f"{address}:{50052 + n}" for n in range(len(gpus))],
                per_gpu_vram_mb=list(gpus),
                draining=draining,
            )
            node.is_healthy = not draining

    def offline(self, *keys):
        for key in keys:
            self.monitor.get(key).is_healthy = False

    # --- the engine ----------------------------------------------------------
    @property
    def workers(self):
        """The computers of the last order, by the end of their address."""
        return [w.split(".")[3] for w in ce.ordered().workers]

    def ready(self, **free):
        self.engine = ce.State(ce.READY, places=4, context_tokens=8192, free=free)

    def starting(self):
        self.engine = ce.State(ce.STARTING)

    def failed(self, why="it broke", missing=()):
        self.engine = ce.State(ce.FAILED, why=why, missing=missing)

    # --- time ----------------------------------------------------------------
    async def look(self, after=5.0):
        """The scheduler's next look. Says whether it gave an order."""
        self.now += after
        before = ce.ordered().number
        await self.scheduler.keep()
        return ce.ordered().number != before

    async def cluster(self, *keys, file="big.gguf", start=True, **spec):
        c = await cs.create(
            cs.pool(), {"name": "office", "model_file": file, **spec}, **BY
        )
        await cs.set_members(cs.pool(), c["id"], list(keys), **BY)
        if start:
            await self.scheduler.start(c["id"], **BY)
        return c["id"]

    def run(self, story):
        async def main(pool):
            cs.configure(pool)
            try:
                return await story(self)
            finally:
                cs.configure(None)

        return with_pool(self.dsn, main)


@pytest.fixture
def world(infra, models, monkeypatch, tmp_path):  # noqa: F811
    # big.gguf has 1000 MB and needs 1150 MB; small.gguf needs 115 MB.
    return World(infra, monkeypatch, tmp_path / "rpc.env")


# =============================================================================
# The workers and the split
# =============================================================================
def test_each_gpu_of_a_computer_is_a_worker(world):
    world.computer("w1", 24000, 12000)
    world.online("w1")
    node = world.monitor.get("w1")
    assert rs.offers(node) == [
        rs.Worker("w1", "10.0.0.1:50052", 24000),
        rs.Worker("w1", "10.0.0.1:50053", 12000),
    ]
    # GPUs that share one rpc-server: it offers all of their memory.
    node.rpc_backends = ["10.0.0.1:50052"]
    assert rs.offers(node) == [rs.Worker("w1", "10.0.0.1:50052", 36000)]
    # A worker without memory to offer, or without a real address, is none.
    node.rpc_backends = ["10.0.0.1:50052", "evil.example:50052"]
    assert [w.address for w in rs.offers(node)] == ["10.0.0.1:50052"]
    node.vram_total_mb, node.per_gpu_vram_mb = 0, []
    assert rs.offers(node) == []
    node.rpc_backends = []
    assert rs.offers(node) == []


def test_layers_are_divided_as_llama_cpp_does():
    assert rs.layers([1000, 1000, 1000], 24) == [9, 8, 7]  # and the output layer
    assert rs.layers([3000, 1000], 28) == [22, 6]
    assert rs.layers([5], 24) == [24]
    assert rs.layers([18000, 6000, 1], 32) == [25, 7, 0]
    for memory, count in (([7, 5, 3, 11], 61), ([1, 1000], 80), ([9, 9], 1)):
        assert sum(rs.layers(memory, count)) == count


# =============================================================================
# Start and stop
# =============================================================================
def test_start_orders_every_computer_that_is_online(world):
    async def story(w):
        w.computer("w1", 800)
        w.computer("w2", 400, 300)
        w.online("w1", "w2")
        cid = await w.cluster("w1", "w2", model="acme-assistant@v3")
        order = ce.ordered()
        assert order.workers == ("10.0.0.1:50052", "10.0.0.2:50052", "10.0.0.2:50053")
        assert (order.model, order.file) == ("acme-assistant@v3", "big.gguf")
        text = ce.ORDER_FILE.read_text()
        assert "RPC_MEMORY=800,400,300\n" in text and "RPC_NEEDS=1150\n" in text
        w.starting()
        assert not await w.look()
        # Somebody uses part of the first card: the split follows it.
        w.ready(**{"10.0.0.1:50052": 700, "10.0.0.2:50052": 500})
        assert not await w.look()
        c = await cs.get(cs.pool(), cid)
        parts = c["layer_assignment"]
        assert list(parts) == ["w1:50052", "w2:50052", "w2:50053"]
        assert [p["memory_mb"] for p in parts.values()] == [700, 400, 300]
        assert [(p["start_layer"], p["end_layer"]) for p in parts.values()] == [
            (0, 12),
            (13, 19),
            (20, 23),
        ]
        assert parts["w2:50053"] == {
            "hostname": "pc-w2",
            "wg_ip": "10.0.0.2",
            "rpc_port": 50053,
            "start_layer": 20,
            "end_layer": 23,
            "share": 0.214286,
            "memory_mb": 300,
        }
        # Kept once, not every five seconds.
        await w.look()
        assert (await cs.get(cs.pool(), cid))["updated_at"] == c["updated_at"]

    world.run(story)


def test_a_model_that_can_never_fit_is_refused(world):
    async def story(w):
        w.computer("w1", 600)
        w.computer("w2", 500)
        w.online("w1", "w2")
        with pytest.raises(rs.RPCSchedulerError) as e:
            await w.cluster("w1", "w2")
        # 1150 MB and 1100 MB: rounded so that they don't look the same.
        assert e.value.message == (
            "big needs 1.2 GB of graphics memory."
            " The cluster's computers have 1.0 GB together."
        )
        [c] = await cs.list_clusters(cs.pool())
        assert c["running"] is False and w.workers == []
        await cs.set_members(cs.pool(), c["id"], [], **BY)
        with pytest.raises(rs.RPCSchedulerError, match="has no computers yet"):
            await w.scheduler.start(c["id"], **BY)
        # The same cluster holds a smaller model.
        await cs.set_members(cs.pool(), c["id"], ["w1"], **BY)
        await cs.update(cs.pool(), c["id"], {"model_file": "small.gguf"}, **BY)
        await w.scheduler.start(c["id"], **BY)
        assert w.workers == ["1:50052"]

    world.run(story)


def test_it_starts_when_enough_computers_are_there(world):
    async def story(w):
        w.computer("w1", 800)
        w.computer("w2", 800)
        w.online("w1")
        cid = await w.cluster("w1", "w2")
        assert w.workers == []
        c = await w.scheduler.view(await cs.get(cs.pool(), cid))
        assert c["running"] and c["engine"]["state"] == rs.WAITING
        assert c["engine"]["why"] == (
            "big needs 1.2 GB of graphics memory. The computers that are there"
            " have 0.7 GB together. Not there now: host-w2."
        )
        assert not await w.look()
        w.offline("w1")
        assert not await w.look()
        c = await w.scheduler.view(await cs.get(cs.pool(), cid))
        assert c["engine"]["why"] == (
            "big needs 1.2 GB of graphics memory. None of the cluster's"
            " computers is there now: host-w1, host-w2."
        )
        w.online("w1", "w2")
        assert await w.look()
        assert w.workers == ["1:50052", "2:50052"]
        w.starting()
        c = await w.scheduler.view(await cs.get(cs.pool(), cid))
        assert (c["engine"]["state"], c["engine"]["why"]) == (ce.STARTING, "")

    world.run(story)


def test_stop_turns_the_engine_off_until_it_is_started_again(world):
    async def story(w):
        w.computer("w1", 1200)
        w.online("w1")
        cid = await w.cluster("w1")
        w.ready()
        await w.look()
        await w.scheduler.stop(cid, **BY)
        assert w.workers == []
        assert not await w.look()
        await w.scheduler.start(cid, **BY)
        assert w.workers == ["1:50052"]
        # Started again while it runs: with every computer, at once.
        number = ce.ordered().number
        await w.scheduler.start(cid, **BY)
        assert ce.ordered().number != number
        # A cluster that is removed doesn't run on.
        await cs.delete(cs.pool(), cid, **BY)
        assert await w.look()
        assert w.workers == []

    world.run(story)


def test_a_model_file_that_can_not_be_used(world, models):  # noqa: F811
    async def story(w):
        w.computer("w1", 1200)
        w.online("w1")
        cid = await w.cluster("w1")
        w.ready()
        await w.look()
        (models / "big.gguf").rename(models / "gone")
        with pytest.raises(rs.RPCSchedulerError, match="big.gguf can't be used"):
            await w.scheduler.start(cid, **BY)
        # The engine that runs has the model in memory already.
        assert not await w.look()
        w.failed()
        assert await w.look()
        assert w.workers == [] and "there is no file" in w.scheduler.why
        (models / "gone").rename(models / "big.gguf")
        assert await w.look()
        assert w.workers == ["1:50052"]

    world.run(story)


# =============================================================================
# Computers that leave and come back
# =============================================================================
def three(w, mb=800):
    for key in ("w1", "w2", "w3"):
        w.computer(key, mb)
    w.online("w1", "w2", "w3")


def test_it_goes_on_without_a_computer_that_is_gone(world):
    async def story(w):
        three(w)
        await w.cluster("w1", "w2", "w3")
        w.ready()
        await w.look()
        w.offline("w2")
        assert await w.look()
        assert w.workers == ["1:50052", "3:50052"]
        w.ready()
        await w.look()
        # One alone can't hold the model: off, with the reason, not a smaller
        # model and not this computer's processor.
        w.offline("w3")
        assert await w.look()
        assert w.workers == [] and "Not there now: host-w2, host-w3" in w.scheduler.why
        w.online("w2")
        assert await w.look()
        assert w.workers == ["1:50052", "2:50052"]

    world.run(story)


def test_a_computer_that_is_taken_out_of_the_cluster(world):
    async def story(w):
        three(w)
        cid = await w.cluster("w1", "w2", "w3")
        w.ready()
        await w.look()
        await cs.set_members(cs.pool(), cid, ["w1", "w3"], **BY)
        assert await w.look()
        assert w.workers == ["1:50052", "3:50052"]

    world.run(story)


def test_a_computer_that_comes_later_waits_for_a_quiet_moment(world):
    async def story(w):
        three(w)
        w.offline("w3")
        await w.cluster("w1", "w2", "w3")
        assert w.workers == ["1:50052", "2:50052"]
        w.ready()
        assert not await w.look()
        w.online("w3")
        w.work = ce.Work(True, ("10", "0"))
        for _ in range(100):
            assert not await w.look()
        w.work = ce.Work(False, ("10", "50"))
        for _ in range(23):  # 115 seconds
            assert not await w.look()
        w.work = ce.Work(False, ("20", "60"))  # one more answer in between
        for _ in range(24):
            assert not await w.look()
        assert await w.look()
        assert w.workers == ["1:50052", "2:50052", "3:50052"]

    world.run(story)


def test_nobody_asks_a_complete_cluster_for_its_work(world):
    async def story(w):
        three(w)
        await w.cluster("w1", "w2", "w3")
        w.ready()
        for _ in range(100):
            assert not await w.look()
        assert w.looked == 0

    world.run(story)


def test_a_computer_that_stops_gets_a_moment_for_the_answers(world):
    async def story(w):
        three(w)
        await w.cluster("w1", "w2", "w3")
        w.ready()
        await w.look()
        w.work = ce.Work(True, ("10", "0"))
        w.online("w2", draining=True)
        for _ in range(4):  # 20 seconds
            assert not await w.look()
        assert await w.look()  # it would end the engine in a few seconds
        assert w.workers == ["1:50052", "3:50052"]
        # Without answers being written: at once.
        w.ready()
        await w.look()
        w.work = ce.Work(False, ("10", "90"))
        w.online("w3", draining=True)
        w.online("w2")
        assert await w.look()
        assert w.workers == ["1:50052", "2:50052"]

    world.run(story)


def test_a_stop_that_was_called_off_leaves_the_cluster_alone(world):
    async def story(w):
        three(w)
        await w.cluster("w1", "w2", "w3")
        w.ready()
        await w.look()
        w.work = ce.Work(True, ("10", "0"))
        w.online("w2", draining=True)
        assert not await w.look()
        w.online("w2")
        for _ in range(10):
            assert not await w.look()

    world.run(story)


# =============================================================================
# Failures
# =============================================================================
def test_a_computer_that_can_not_be_reached_is_left_out_for_a_minute(world):
    async def story(w):
        three(w)
        await w.cluster("w1", "w2", "w3")
        w.failed("a computer can't be reached", ("10.0.0.2:50052",))
        assert await w.look()  # at once, with the others
        assert w.workers == ["1:50052", "3:50052"]
        w.ready()
        for _ in range(12):
            assert not await w.look()
        # A minute later it counts again, and waits for a quiet moment.
        changed = [await w.look() for _ in range(30)]
        assert changed.count(True) == 1
        assert w.workers == ["1:50052", "2:50052", "3:50052"]

    world.run(story)


def test_a_computer_that_was_away_is_tried_again_at_once(world):
    """It couldn't be reached because it was gone. When it is back, nobody
    waits for the rest of the minute."""

    async def story(w):
        three(w)
        await w.cluster("w1", "w2", "w3")
        w.failed("a computer can't be reached", ("10.0.0.2:50052", "10.0.0.3:50052"))
        assert await w.look() and w.workers == []  # one alone can't hold the model
        w.engine = ce.State(ce.OFF)
        w.offline("w2", "w3")
        assert not await w.look()
        w.online("w2", "w3")
        assert await w.look(1.0)
        assert w.workers == ["1:50052", "2:50052", "3:50052"]

    world.run(story)


def test_the_same_order_is_repeated_with_growing_pauses(world):
    async def story(w):
        three(w)
        await w.cluster("w1", "w2", "w3")
        begun, orders = w.now, []
        w.failed("the engine has ended (code 1)")
        while w.now < begun + 1500:
            if await w.look():
                orders.append(w.now - begun)
        pauses = [b - a for a, b in zip(orders, orders[1:])]
        assert orders[0] == 5
        assert pauses[:6] == [15, 25, 45, 85, 165, 305]
        assert set(pauses[6:]) == {305}
        assert w.scheduler.why == "the engine has ended (code 1)"
        # The reason counts until it is ready. Once it has worked for a
        # minute, the next failure is a new one.
        w.starting()
        await w.look()
        assert w.scheduler.why == "the engine has ended (code 1)"
        w.ready()
        await w.look()
        assert w.scheduler.why == ""
        for _ in range(15):
            await w.look()
        w.failed()
        assert await w.look()

    world.run(story)


def test_another_set_of_computers_is_not_kept_waiting(world):
    async def story(w):
        three(w)
        await w.cluster("w1", "w2", "w3")
        w.failed()
        for _ in range(10):
            await w.look()
        assert not await w.look()
        w.offline("w1")
        assert await w.look()
        assert w.workers == ["2:50052", "3:50052"]

    world.run(story)


def test_a_reason_names_the_computers(world):
    async def story(w):
        three(w)
        cid = await w.cluster("w1", "w2", "w3")

        async def why():
            c = await w.scheduler.view(await cs.get(cs.pool(), cid))
            return c["engine"]["why"]

        w.failed("a computer can't be reached", missing=("10.0.0.2:50052",))
        assert await why() == "a computer can't be reached: pc-w2"
        # The engine doesn't say which one: the one that isn't there now.
        w.failed("the engine has ended (code 1)")
        assert await why() == "the engine has ended (code 1)"
        w.offline("w3")
        assert await why() == "the engine has ended (code 1): pc-w3"

    world.run(story)


def test_too_little_free_memory_is_said_and_tried_again(world):
    async def story(w):
        three(w)
        cid = await w.cluster("w1", "w2", "w3")
        w.failed("the memory that is free now is not enough for the model")
        await w.look()
        await w.look()
        c = await w.scheduler.view(await cs.get(cs.pool(), cid))
        assert c["engine"]["state"] == ce.FAILED
        assert c["engine"]["why"].startswith("the memory that is free now")

    world.run(story)


# =============================================================================
# The administrator's changes
# =============================================================================
def test_another_model_is_loaded_at_once(world):
    async def story(w):
        w.computer("w1", 1200)
        w.online("w1")
        cid = await w.cluster("w1")
        w.ready()
        await w.look()
        await w.scheduler.check_change(cid, {"model_file": "small.gguf"})
        await cs.update(cs.pool(), cid, {"model_file": "small.gguf"}, **BY)
        assert await w.look()
        assert (ce.ordered().file, ce.ordered().model) == ("small.gguf", "small")
        # Another name for the same file is an order too: the engine answers
        # to the name it was started with.
        await cs.update(cs.pool(), cid, {"model": "acme"}, **BY)
        assert await w.look()
        assert ce.ordered().model == "acme"
        # Everything else leaves the engine alone.
        await cs.update(
            cs.pool(), cid, {"name": "x", "allow_dynamo_fallback": True}, **BY
        )
        assert not await w.look()

    world.run(story)


def test_a_running_cluster_keeps_its_model_when_the_next_one_can_not_fit(world):
    async def story(w):
        w.computer("w1", 600)
        w.online("w1")
        cid = await w.cluster("w1", file="small.gguf")
        with pytest.raises(rs.RPCSchedulerError, match="huge needs 1.2 GB"):
            await w.scheduler.check_change(
                cid, {"model_file": "big.gguf", "model": "huge"}
            )
        await w.scheduler.check_change(cid, {"name": "other"})
        with pytest.raises(cs.Invalid):
            await w.scheduler.check_change(cid, {"model_file": 7})
        # One that is stopped may be prepared for computers that come later.
        await w.scheduler.stop(cid, **BY)
        await w.scheduler.check_change(cid, {"model_file": "big.gguf"})

    world.run(story)


# =============================================================================
# The Coordinator's own start and stop
# =============================================================================
def test_a_restart_of_the_coordinator_leaves_the_engine_running(world):
    async def story(w):
        three(w)
        await w.cluster("w1", "w2", "w3")
        w.ready()
        await w.look()
        w.offline("w1", "w2", "w3")  # nobody has reported to the new process
        w.scheduler = rs.RPCScheduler()
        for _ in range(8):
            assert not await w.look()
            assert w.scheduler.running.state == ce.READY
        w.online("w1", "w2")
        w.now += rs.LOOK_EVERY_SECONDS
        assert await w.look()  # w3 had its time
        assert w.scheduler.running.state == ce.STARTING
        assert w.workers == ["1:50052", "2:50052"]

    world.run(story)


def test_a_failed_engine_is_started_again_right_after_a_restart(world):
    async def story(w):
        three(w)
        await w.cluster("w1", "w2", "w3")
        w.scheduler = rs.RPCScheduler()
        w.failed()
        assert await w.look()
        assert len(w.workers) == 3

    world.run(story)


def test_it_goes_on_after_an_error(world, monkeypatch):
    calls = []

    async def keep(self):
        calls.append(1)
        raise OSError("the database is away")

    monkeypatch.setattr(rs.RPCScheduler, "keep", keep)
    monkeypatch.setattr(rs, "LOOK_EVERY_SECONDS", 0.001)

    async def main():
        task = asyncio.create_task(world.scheduler.keep_running())
        while len(calls) < 3:
            await asyncio.sleep(0.001)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(main())


def test_a_cluster_that_is_started_is_looked_at_more_often(world, monkeypatch):
    """The sooner its end is noticed, the sooner it runs again."""

    async def story(w):
        three(w)
        assert await w.scheduler.keep() is False
        cid = await w.cluster("w1", "w2")
        assert await w.scheduler.keep() is True
        w.offline("w1", "w2")
        assert await w.scheduler.keep() is True  # it waits for them
        await w.scheduler.stop(cid, **BY)
        assert await w.scheduler.keep() is False

    world.run(story)
    started, slept = [True, True, False], []

    async def keep(self):
        return started[len(slept)]

    async def sleep(seconds):
        slept.append(seconds)
        if len(slept) == len(started):
            raise asyncio.CancelledError

    monkeypatch.setattr(rs.RPCScheduler, "keep", keep)
    clock = SimpleNamespace(**{**vars(asyncio), "sleep": sleep})
    monkeypatch.setattr(rs, "asyncio", clock)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(world.scheduler.keep_running())
    assert slept == [1.0, 1.0, 5.0]


# =============================================================================
# What others ask
# =============================================================================
def test_what_each_look_has_found(world):
    """The AI Router reads it for every request (placement.py)."""

    async def story(w):
        three(w)

        async def found():
            await w.scheduler.keep()
            return w.scheduler.running

        assert await found() is None  # there is no cluster
        cid = await w.cluster("w1", "w2", model="acme@v3", start=False)
        assert await found() is None  # it isn't started
        # Known at once, without another look:
        await w.scheduler.start(cid, **BY)
        assert w.scheduler.running == rs.Running(cid, "office", "acme@v3", "starting")
        w.starting()
        assert (await found()).state == ce.STARTING
        w.ready()
        assert await found() == rs.Running(
            cid, "office", "acme@v3", "ready", places=4, context_tokens=8192
        )
        # Its computers are told apart from its engine: one that lost its
        # power is known from its heartbeats, before the engine notices.
        w.offline("w2")
        gone = await found()
        assert (gone.state, gone.places, gone.context_tokens) == ("waiting", None, None)
        assert "Not there now: host-w2" in gone.why
        w.online("w2")
        assert (await found()).state == ce.STARTING  # ordered again
        w.failed()
        assert (await found()).state == ce.STARTING  # tried again at once
        w.failed("out of memory")
        failed = await found()
        assert (failed.state, failed.why) == ("failed", "out of memory")
        await w.scheduler.stop(cid, **BY)
        assert w.scheduler.running is None

    world.run(story)


def test_a_computer_that_stops_is_said_before_the_engine_ends(world):
    """Nobody new is sent to an engine that ends within seconds; the answers
    that are being written there may go on."""

    async def story(w):
        three(w)
        await w.cluster("w1", "w2", "w3")
        w.ready()
        await w.look()
        w.work = ce.Work(True, ("10", "0"))
        w.online("w2", draining=True)
        assert not await w.look()
        assert w.scheduler.running.state == ce.STARTING
        w.online("w2")  # it was called off
        assert not await w.look()
        assert w.scheduler.running.state == ce.READY

    world.run(story)


def test_another_cluster_that_is_started_takes_the_place(world):
    async def story(w):
        three(w)
        first = await w.cluster("w1", "w2")
        await w.scheduler.stop(first, **BY)
        c = await cs.create(
            cs.pool(), {"name": "lab", "model_file": "small.gguf"}, **BY
        )
        await cs.set_members(cs.pool(), c["id"], ["w3"], **BY)
        await w.scheduler.start(c["id"], **BY)
        assert (w.scheduler.running.id, w.scheduler.running.name) == (c["id"], "lab")

    world.run(story)


def test_without_the_database_what_was_found_last_still_counts(world):
    """The engine runs on, and so do the answers."""

    async def story(w):
        three(w)
        await w.cluster("w1", "w2")
        w.ready()
        await w.look()

    world.run(story)
    cs.configure(None)
    assert asyncio.run(world.scheduler.look()) is False
    assert world.scheduler.running.state == ce.READY
    # A new process has found nothing yet, and says so.
    fresh = rs.RPCScheduler()
    assert asyncio.run(fresh.look()) is False
    assert not fresh.known


def test_ready_within(world, monkeypatch):
    async def story(w):
        three(w)
        await w.cluster("w1")
        w.starting()
        await w.scheduler.keep()
        waited = []

        async def sleep(seconds):
            waited.append(seconds)
            w.now += seconds
            if len(waited) == 3:
                w.ready()
            await w.scheduler.keep()  # as keep_running() does meanwhile

        monkeypatch.setattr(rs.asyncio, "sleep", sleep)
        assert await w.scheduler.ready_within(20) is True
        assert waited == [1, 1, 1]
        w.starting()
        await w.scheduler.keep()
        begun = w.now
        assert await w.scheduler.ready_within(20) is False
        assert w.now - begun <= 20
        # Nobody waits for a cluster that the administrator has turned off.
        await w.scheduler.stop(w.scheduler.running.id, **BY)
        begun = w.now
        assert await w.scheduler.ready_within(20) is False
        assert w.now == begun

    world.computer = _roomy(world.computer)
    world.run(story)


def _roomy(computer):
    """Each computer holds the whole model."""
    return lambda key, *gpus_mb: computer(key, *(mb * 2 for mb in gpus_mb))


def test_the_view_for_the_administrator(world):
    async def story(w):
        w.computer("w1", 800, 400)
        w.computer("w2", 700)
        w.computer("w3", 900)
        w.online("w1", "w2")
        cid = await w.cluster("w1", "w2", "w3")
        w.ready(**{"10.0.0.1:50052": 750, "10.0.0.1:50053": 390})
        c = await w.scheduler.view(await cs.get(cs.pool(), cid))
        assert c["engine"] == {
            "state": "ready",
            "why": "",
            "since": ce.ordered().since,
            "places": 4,
            "context_tokens": 8192,
            "images": False,
        }
        assert c["memory_mb"] == 1900
        assert c["computers"] == [
            {
                "node_key": "w1",
                "name": "host-w1",
                "online": True,
                "gpus": 2,
                "memory_mb": 1200,
                "free_mb": 1140,
                "in_use": True,
            },
            {
                "node_key": "w2",
                "name": "host-w2",
                "online": True,
                "gpus": 1,
                "memory_mb": 700,
                "free_mb": None,
                "in_use": True,
            },
            {
                "node_key": "w3",
                "name": "host-w3",
                "online": False,
                "gpus": 0,
                "memory_mb": 900,  # what it offered last
                "free_mb": None,
                "in_use": False,
            },
        ]
        await w.scheduler.stop(cid, **BY)
        c = await w.scheduler.view(await cs.get(cs.pool(), cid))
        assert c["engine"]["state"] == "off" and c["engine"]["why"] == ""
        assert not any(x["in_use"] for x in c["computers"])

    world.run(story)


def test_there_is_one_scheduler_from_each_start_on():
    assert rs.running() is None  # no Coordinator runs, as in most tests
    first = rs.begin()
    assert rs.get_scheduler() is first
    second = rs.begin()
    assert second is not first and rs.get_scheduler() is second
    # Until it has looked, "no cluster" would be a guess.
    with pytest.raises(rs.Unknown, match="isn't known yet"):
        rs.running()
    second.known = True
    assert rs.running() is None
    second.running = rs.Running(1, "office", "acme@v3", "ready")
    assert rs.running() is second.running
    rs.end()
    assert rs.running() is None


def test_the_coordinator_looks_before_it_takes_requests():
    """app.py: the first request must not get another model because nobody
    has looked for the cluster yet."""
    app = (Path(rs.__file__).parent / "app.py").read_text()
    start = app[app.index("async def lifespan(") : app.index("        yield\n")]
    begin = start.index("rpc_scheduler.begin()")
    assert begin < start.index("await scheduler.look()")
    assert start.index("await scheduler.look()") < start.index("keep_running()")
    assert "rpc_scheduler.end()" in app[app.index("        yield\n") :]
