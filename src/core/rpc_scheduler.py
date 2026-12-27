# =============================================================================
# FILE: src/core/rpc_scheduler.py
# PURPOSE:
#   Keeps the Coordinator's RPC cluster running (ADR-024, #24, #480): one
#   model, split by llama.cpp across the GPU workers of several computers.
#
#   Who does what:
#     cluster_store.py    what the administrator wants: the cluster, its
#                         model, its computers, and whether it should run
#     node_health.py      which computers are online now, and the memory each
#                         of their GPUs offers (their heartbeats)
#     cluster_engine.py   the engine: takes an order, says what became of it
#     this file           compares them every second and gives the order that
#                         is due
#
#   What it does (RPCScheduler.keep):
#     - The cluster should run and doesn't: order it, with every computer of
#       the cluster that is online.
#     - A computer it uses goes offline, is taken out of the cluster or is
#       about to stop: order it again without that one. llama.cpp can't go on
#       without a part of the model, so the answers it is writing are lost;
#       the callers get an error, never a different model's answer (ADR-007).
#       A computer that announces its stop gets a moment for the answers
#       that are being written.
#     - The computers that are left can't hold the model: the engine is
#       turned off, and the reason is kept for the administrator. It is
#       started again as soon as enough of them are online.
#     - The engine fails: a computer it couldn't reach is left out for a
#       minute, or until it has been offline and is back. The same order is
#       given again after 0, 10, 20, 40 ... 300 seconds.
#     - A computer that comes online later, or comes back, waits until the
#       engine has had nothing to do for two minutes. Then the cluster is
#       started again with it. An administrator can do that at once (start).
#     - The administrator chooses another model: order that one.
#
#   The model is split in proportion to the memory of the workers. The
#   engine's program measures what is free there just before the start.
#
#   What each look has found is kept in memory (running()): the AI Router
#   (placement.py) decides by it whether the cluster can answer a request,
#   and never has to ask the database or the engine for that.
#
#   This runs in the Coordinator's one process (app.py starts keep_running),
#   and only here: the state below is in memory. After a restart of the
#   Coordinator the engine keeps running with its last order, and nothing is
#   changed until the computers have had time to report again.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
from __future__ import annotations

import asyncio
import logging
import math
import time
from dataclasses import dataclass, replace
from typing import Iterable, Mapping, Optional

import httpx

import cluster_engine
import cluster_models
import cluster_store
from cluster_engine import FAILED, OFF, READY, STARTING, State
from node_health import NodeHealth, get_health_monitor

_logger = logging.getLogger(__name__)

# The cluster should run, but too few of its computers are online.
WAITING = "waiting"

LOOK_EVERY_SECONDS = 5.0
# While a cluster is started: the sooner its end is noticed, the sooner it
# runs again.
WATCH_EVERY_SECONDS = 1.0
# How long to wait before the same order is given again.
AGAIN_AFTER_SECONDS = (0, 10, 20, 40, 80, 160, 300)
# An engine that has been ready for this long counts as one that works.
WORKS_AFTER_SECONDS = 60.0
# How long a computer that couldn't be reached is left out, while it goes on
# sending heartbeats.
LEFT_OUT_SECONDS = 60.0
# How long the engine must have had nothing to do before it is started again
# with the computers that wait.
IDLE_SECONDS = 120.0
# A GPU worker that stops keeps its part running for 30 seconds after it has
# said so (nettrades-node/drain.go).
FINISH_WITHIN_SECONDS = 20.0
# After a start of the Coordinator: a heartbeat every 10 seconds, and the
# health monitor's look at them.
REPORT_WITHIN_SECONDS = 45.0


class RPCSchedulerError(Exception):
    """Why a cluster can't run; ``message`` is for the administrator."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class Unknown(Exception):
    """The Coordinator has just started, and the scheduler hasn't looked yet;
    ``message`` says so, for the caller."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


@dataclass(frozen=True)
class Running:
    """The cluster that the administrator has started, as the scheduler's last
    look has found it."""

    id: int
    name: str
    model: str  # the name it answers to
    state: str  # waiting, starting, ready or failed
    why: str = ""  # why it isn't ready, for the administrator
    # Of a ready engine:
    places: Optional[int] = None  # requests it answers at once
    context_tokens: Optional[int] = None  # the longest conversation
    images: bool = False  # it reads pictures


@dataclass(frozen=True)
class Worker:
    """One GPU of a computer: an rpc-server with its own port."""

    node: str  # the computer's node_key
    address: str  # "10.0.0.5:50052"
    memory_mb: int  # what the computer offers of it


def offers(node: NodeHealth) -> list[Worker]:
    """The workers of a computer. A heartbeat names one address for each
    rpc-server and the memory of each GPU, in the same order. When these
    don't match (GPUs that share one rpc-server), the memory is divided."""
    addresses = node.rpc_backends
    memory = node.per_gpu_vram_mb
    if len(memory) != len(addresses):
        memory = [node.vram_total_mb // max(1, len(addresses))] * len(addresses)
    return [
        Worker(node.node_id, address, mb)
        for address, mb in zip(addresses, memory)
        if mb > 0 and cluster_engine.is_address(address)
    ]


def layers(memory: list[int], count: int) -> list[int]:
    """How many of a model's ``count`` layers each worker gets, as llama.cpp
    divides them: it counts the output layer too, and gives layer i to the
    first worker whose part of the whole ends after i / (count + 1)."""
    total, ends, end = sum(memory), [], 0
    for mb in memory:
        end += mb
        ends.append(end)
    got = [0] * len(memory)
    for i in range(count):
        got[next(n for n, e in enumerate(ends) if e * (count + 1) > i * total)] += 1
    return got


def _gb(mb: float, round_=math.floor) -> str:
    """What there is, rounded down; math.ceil for what is needed. So a model
    that doesn't fit never seems to need just as much as there is."""
    return f"{round_(mb / 102.4) / 10:.1f} GB"


class RPCScheduler:
    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._started = time.monotonic()
        # What the last look has found (running()), and whether there was one.
        self.running: Optional[Running] = None
        self.known = False
        self._forget()

    def _forget(self) -> None:
        """Drop what was learnt about the last orders."""
        self.why = ""  # why the cluster doesn't run, for the administrator
        self._tries = 0  # failures in a row
        self._again_at = 0.0
        self._counted = ""  # the number of the last order that failed
        self._left_out: dict[str, float] = {}  # address: until
        self._works: Optional[tuple[str, float]] = None  # order, ready since
        self._quiet: Optional[tuple[cluster_engine.Work, float]] = None
        self._leaving: Optional[float] = None  # since when a computer stops

    # -------------------------------------------------------------------------
    # The computers and the plan
    # -------------------------------------------------------------------------
    @staticmethod
    def _nodes(cluster: dict) -> list[NodeHealth]:
        monitor = get_health_monitor()
        nodes = (monitor.get(key) for key in cluster["members"])
        return [n for n in nodes if n is not None]

    def _online(self, cluster: dict) -> list[Worker]:
        """The workers of the cluster's computers that are online."""
        return [w for n in self._nodes(cluster) if n.is_healthy for w in offers(n)]

    async def _model(
        self, cluster: dict, workers: list[Worker]
    ) -> cluster_models.ModelFile:
        """The cluster's model. Raises RPCSchedulerError when these workers
        can't hold it."""
        try:
            model = await asyncio.to_thread(cluster_models.read, cluster["model_file"])
        except cluster_models.BadFile as e:
            raise RPCSchedulerError(
                f"{cluster['model_file']} can't be used: {e.message}"
            ) from None
        there = sum(w.memory_mb for w in workers)
        if there >= model.needs_mb:
            return model
        needed = _gb(model.needs_mb, math.ceil)
        needs = f"{cluster['model']} needs {needed} of graphics memory."
        members = await cluster_store.workers(cluster_store.pool(), cluster["id"])
        if not members:
            raise RPCSchedulerError(f"{needs} The cluster has no computers yet.")
        here = {w.node for w in workers}
        away = [m["name"] for m in members if m["node_key"] not in here]
        if not away:
            raise RPCSchedulerError(
                f"{needs} The cluster's computers have {_gb(there)} together."
            )
        if not workers:
            raise RPCSchedulerError(
                f"{needs} None of the cluster's computers is there now:"
                f" {', '.join(away)}."
            )
        raise RPCSchedulerError(
            f"{needs} The computers that are there have {_gb(there)} together."
            f" Not there now: {', '.join(away)}."
        )

    def _order(self, cluster: dict, model, workers: list[Worker]) -> None:
        cluster_engine.order(
            {w.address: w.memory_mb for w in workers},
            model=cluster["model"],
            file=model.file,
            needs_mb=model.needs_mb,
        )
        self._quiet = self._leaving = None

    # -------------------------------------------------------------------------
    # Keep it running
    # -------------------------------------------------------------------------
    async def keep(self) -> bool:
        """Give the order that is due, if one is. Says whether a cluster is
        started."""
        async with self._lock:
            return await self._keep()

    async def _keep(self) -> bool:
        cluster = await cluster_store.running_cluster(cluster_store.pool())
        if cluster is None:
            cluster_engine.order_off()
            self._forget()
            self._found(None)
        else:
            self._found(cluster, await self._keep_up(cluster))
        return cluster is not None

    def _found(self, cluster: Optional[dict], engine: State = State()) -> None:
        """Remember what this look has found."""
        self.known = True
        self.running = cluster and Running(
            id=cluster["id"],
            name=cluster["name"],
            model=cluster["model"],
            state=engine.state,
            why="" if engine.state == READY else engine.why or self.why,
            places=engine.places,
            context_tokens=engine.context_tokens,
            images=engine.images,
        )

    async def _keep_up(self, cluster: dict) -> State:
        """Give the order that is due to this cluster's engine. Returns what
        becomes of a request that comes now."""
        now = time.monotonic()
        order = cluster_engine.ordered()
        engine = self._named(cluster, await cluster_engine.look())
        same = (order.file, order.model) == (cluster["model_file"], cluster["model"])
        runs = same and engine.state in (STARTING, READY)
        if runs and now - self._started < REPORT_WITHIN_SECONDS:
            return engine  # the Coordinator has just started; nobody has reported yet
        online = self._online(cluster)
        here = {w.address for w in online}
        # One that went offline couldn't be reached because it was gone. When
        # it is back, it is worth a try at once.
        self._left_out = {a: t for a, t in self._left_out.items() if a in here}
        if runs and set(order.workers) <= here:
            self._leaving = None
            if engine.state == READY:
                await self._works_now(cluster, order, engine, online, now)
            waiting = any(w.address not in order.workers for w in online)
            if not waiting or not await self._idle(now):
                return engine
        elif runs and await self._finishing(cluster, order, now):
            return State(STARTING, why="a computer of the cluster stops")
        elif same and engine.state == FAILED:
            self._failed(order.number, engine, now)
        workers = [w for w in online if self._left_out.get(w.address, 0.0) <= now]
        try:
            model = await self._model(cluster, workers)
        except RPCSchedulerError as e:
            if self.why != e.message:
                _logger.warning("RPC cluster %s waits: %s", cluster["name"], e.message)
            self.why = e.message
            cluster_engine.order_off()
            return State(WAITING)
        again = same and engine.state == FAILED and now < self._again_at
        if again and set(order.workers) == {w.address for w in workers}:
            return engine
        if not order.workers:
            self.why = ""  # it waited for computers, and they are there now
        self._order(cluster, model, workers)
        return State(STARTING)

    def _named(self, cluster: dict, engine: State) -> State:
        """The engine's state, with the names of the computers in the reason:
        those that it couldn't reach, or else those that aren't there now."""
        if engine.state != FAILED:
            return engine
        used = cluster_engine.ordered().workers
        nodes = [(n, {w.address for w in offers(n)}) for n in self._nodes(cluster)]
        gone = [n for n, its in nodes if its & set(engine.missing)] or [
            n for n, its in nodes if its & set(used) and not n.is_healthy
        ]
        if not gone:
            return engine
        names = ", ".join(sorted({n.hostname for n in gone}))
        return replace(engine, why=f"{engine.why}: {names}")

    async def _works_now(self, cluster, order, engine, online, now: float) -> None:
        """The engine is ready: keep what it uses, the first time, and forget
        earlier failures once it has worked for a while."""
        self.why = ""
        if self._works is None or self._works[0] != order.number:
            self._works = (order.number, now)
            used = {w.address: w for w in online}
            await cluster_store.save_assignment(
                cluster_store.pool(),
                cluster["id"],
                await self._assignment(
                    cluster, [used[a] for a in order.workers], engine.free
                ),
            )
        elif now - self._works[1] > WORKS_AFTER_SECONDS:
            self._tries = 0
            self._left_out.clear()

    async def _assignment(
        self, cluster: dict, workers: Iterable[Worker], free: Mapping[str, int]
    ) -> dict:
        """Which computer holds which layers of the model."""
        model = await asyncio.to_thread(cluster_models.read, cluster["model_file"])
        names = {n.node_id: n.hostname for n in self._nodes(cluster)}
        workers = list(workers)
        # As the engine's program split it: by what was free, at most by what
        # the computer offers.
        memory = [min(w.memory_mb, free.get(w.address, w.memory_mb)) for w in workers]
        out, first = {}, 0
        for w, mb, n in zip(workers, memory, layers(memory, model.layers)):
            host, _, port = w.address.partition(":")
            out[f"{w.node}:{port}"] = {
                "hostname": names[w.node],
                "wg_ip": host,
                "rpc_port": int(port),
                "start_layer": first,
                "end_layer": first + n - 1,
                "share": round(mb / sum(memory), 6),
                "memory_mb": mb,
            }
            first += n
        return out

    def _failed(self, number: str, engine: cluster_engine.State, now: float) -> None:
        """Remember a failure, once for each order."""
        if number == self._counted:
            return
        wait = AGAIN_AFTER_SECONDS[min(self._tries, len(AGAIN_AFTER_SECONDS) - 1)]
        self._counted = number
        self._tries += 1
        self._again_at = now + wait
        self.why = engine.why
        for address in engine.missing:
            self._left_out[address] = now + LEFT_OUT_SECONDS
        _logger.warning(
            "RPC cluster failed: %s %s", engine.why, ", ".join(engine.missing)
        )

    async def _idle(self, now: float) -> bool:
        """Whether the engine has had nothing to do for IDLE_SECONDS."""
        work = await cluster_engine.work()
        if work is None or work.busy:
            self._quiet = None
            return False
        if self._quiet is None or self._quiet[0] != work:
            self._quiet = (work, now)
        return now - self._quiet[1] >= IDLE_SECONDS

    async def _finishing(self, cluster: dict, order, now: float) -> bool:
        """Whether to leave the engine a last moment: a computer that it uses
        has said that it stops, and the engine is still writing answers."""
        nodes = [n for n in self._nodes(cluster) if n.is_healthy or n.draining]
        if not set(order.workers) <= {w.address for n in nodes for w in offers(n)}:
            return False
        if self._leaving is None:
            self._leaving = now
        work = await cluster_engine.work()
        busy = work is not None and work.busy
        return busy and now - self._leaving < FINISH_WITHIN_SECONDS

    async def look(self) -> bool:
        """keep(), with a failure in the log instead of an exception. What the
        last look has found stays as it is then."""
        try:
            return await self.keep()
        except Exception as e:
            _logger.error("RPC cluster not looked after: %s", type(e).__name__)
            return False

    async def keep_running(self) -> None:
        """look(), again and again, for as long as the Coordinator runs."""
        while True:
            started = await self.look()
            await asyncio.sleep(WATCH_EVERY_SECONDS if started else LOOK_EVERY_SECONDS)

    # -------------------------------------------------------------------------
    # What the administrator does
    # -------------------------------------------------------------------------
    async def start(self, cluster_id: int, *, changed_by: str) -> dict:
        """Run this cluster with every computer of it that is online; one that
        runs is started again. When too few are online it starts as soon as
        there are enough. Raises RPCSchedulerError when they couldn't hold
        the model even all together."""
        async with self._lock:
            cluster = await cluster_store.get(cluster_store.pool(), cluster_id)
            if cluster["model_file"]:
                await self.check(cluster)
            cluster = await cluster_store.set_running(
                cluster_store.pool(), cluster_id, True, changed_by=changed_by
            )
            self._forget()
            workers = self._online(cluster)
            state = STARTING
            try:
                self._order(cluster, await self._model(cluster, workers), workers)
            except RPCSchedulerError as e:
                self.why, state = e.message, WAITING
                cluster_engine.order_off()
            self._found(cluster, State(state))
        return cluster

    async def stop(self, cluster_id: int, *, changed_by: str) -> dict:
        """Turn this cluster's engine off, until it is started again."""
        async with self._lock:
            cluster = await cluster_store.set_running(
                cluster_store.pool(), cluster_id, False, changed_by=changed_by
            )
            await self._keep()
        return cluster

    async def check_change(self, cluster_id: int, spec: dict) -> None:
        """Raises RPCSchedulerError when a cluster that runs is to get a model
        that its computers can't hold: it goes on with the one it has."""
        fields = cluster_store.validate(spec, partial=True)
        cluster = await cluster_store.get(cluster_store.pool(), cluster_id)
        file = fields.get("model_file")
        if cluster["running"] and file and file != cluster["model_file"]:
            name = fields.get("model") or file
            await self.check({**cluster, "model_file": file, "model": name})

    async def check(self, cluster: dict) -> None:
        """Raises RPCSchedulerError when the cluster's computers couldn't hold
        its model even with all of them online."""
        members = await cluster_store.workers(cluster_store.pool(), cluster["id"])
        now = {n.node_id: n.vram_total_mb for n in self._nodes(cluster)}
        await self._model(
            cluster,
            [
                Worker(key, "", now.get(key) or m["vram_total_mb"])
                for m in members
                for key in [m["node_key"]]
            ],
        )

    # -------------------------------------------------------------------------
    # What others ask
    # -------------------------------------------------------------------------
    async def ready_within(self, seconds: float) -> bool:
        """Whether the cluster can answer now, or within this time. It looks
        at what keep_running() finds in the meantime."""
        end = time.monotonic() + seconds
        while self.running is not None:
            if self.running.state == READY:
                return True
            if time.monotonic() + 1 > end:
                break
            await asyncio.sleep(1)
        return False

    async def view(
        self, cluster: dict, client: Optional[httpx.AsyncClient] = None
    ) -> dict:
        """The cluster's record with its computers and its engine as they are
        now, for the API."""
        order, engine = cluster_engine.Order(), cluster_engine.State()
        if cluster["running"]:
            order = cluster_engine.ordered()
            engine = self._named(cluster, await cluster_engine.look(client))
        live = {n.node_id: n for n in self._nodes(cluster)}
        computers = []
        for m in await cluster_store.workers(cluster_store.pool(), cluster["id"]):
            node = live.get(m["node_key"])
            mine = offers(node) if node else []
            free = [engine.free[w.address] for w in mine if w.address in engine.free]
            computers.append(
                {
                    "node_key": m["node_key"],
                    "name": m["name"],
                    "online": node is not None and node.is_healthy,
                    "gpus": len(mine),
                    "memory_mb": sum(w.memory_mb for w in mine) or m["vram_total_mb"],
                    # just before the engine's last start
                    "free_mb": sum(free) if free else None,
                    "in_use": any(w.address in order.workers for w in mine),
                }
            )
        ready = engine.state == READY
        state = WAITING if cluster["running"] and engine.state == OFF else engine.state
        why = "" if ready or not cluster["running"] else engine.why or self.why
        return {
            **cluster,
            "engine": {
                "state": state,
                "why": why,
                "since": engine.since,
                "places": engine.places,
                "context_tokens": engine.context_tokens,
                "images": engine.images if ready else None,
            },
            "computers": computers,
            "memory_mb": sum(c["memory_mb"] for c in computers if c["online"]),
        }


_scheduler: Optional[RPCScheduler] = None


def begin() -> RPCScheduler:
    """A new scheduler: the Coordinator starts (app.py)."""
    global _scheduler
    _scheduler = RPCScheduler()
    return _scheduler


def end() -> None:
    """No scheduler any more: the Coordinator stops."""
    global _scheduler
    _scheduler = None


def get_scheduler() -> RPCScheduler:
    """The Coordinator's one scheduler."""
    return _scheduler or begin()


def running() -> Optional[Running]:
    """The cluster that the administrator has started, as it was a moment ago;
    None when none is started. Raises Unknown between the start of the
    Coordinator and the scheduler's first look: a request must not get another
    model only because nobody knows of the cluster yet."""
    if _scheduler is None:
        return None
    if not _scheduler.known:
        raise Unknown("the state of the RPC cluster isn't known yet")
    return _scheduler.running
