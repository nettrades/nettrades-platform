# =============================================================================
# FILE: src/core/cluster_engine.py
# PURPOSE:
#   The engine of the RPC cluster, as the Coordinator sees it (#480,
#   ADR-024): llama.cpp's server in the llama-rpc-master container, which
#   splits one model across the GPU workers.
#
#   Orders. The Coordinator has no access to Docker, so it can't start or stop
#   that container. order() writes what is wanted into rpc.env, which the
#   container reads every second (deploy/docker/cluster-engine/run.py): the
#   workers with the memory each of them offers, and the model. The
#   container's program splits the model by the memory that is free there at
#   that moment. Each order has a number and starts the engine once.
#
#   State. look() says what has become of the last order:
#     off       no engine is wanted
#     starting  the order was given; the engine loads the model
#     ready     it answers, and look() says under which name, how many
#               requests at once, and how long a conversation may be
#     failed    it has ended, with the reason in words
#   The container's program is asked first (port 8083), then the engine
#   itself (port 8082).
#
#   rpc_scheduler.py decides what to order, and when to try again.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import ipaddress
import logging
import os
import re
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Mapping, Optional

import httpx

import cluster_models
import egress

_logger = logging.getLogger(__name__)

ORDER_FILE = Path(os.environ.get("RPC_ENV_FILE", "/app/deploy/docker/rpc.env"))
URL = os.environ.get("RPC_MASTER_URL", "http://llama-rpc-master:8082").rstrip("/")
STATE_URL = os.environ.get("RPC_STATE_URL", "http://llama-rpc-master:8083").rstrip("/")

# What it is called where an answer says who gave it. The names of registered
# engines are in lower case, so none of them can be the same.
NAME = "RPC cluster"

OFF, STARTING, READY, FAILED = "off", "starting", "ready", "failed"

# The container looks at the order every second, and ends an engine within
# ten. One that hasn't taken up an order after this long doesn't run.
TAKEN_UP_WITHIN_SECONDS = 20.0
_TIMEOUT = httpx.Timeout(3.0)

_HEADER = """\
# The Coordinator's order for the engine of its RPC cluster. The Coordinator
# writes this file (src/core/cluster_engine.py), and the llama-rpc-master
# container follows it: don't change it by hand. The cluster, its workers and
# its model are chosen with /rpc-clusters (docs/developer/rpc-clusters.md).
"""


@dataclass(frozen=True)
class State:
    state: str = OFF
    model: Optional[str] = None  # the name it answers to
    since: Optional[float] = None  # time.time() of the order
    why: str = ""  # failed: the reason, for the administrator
    missing: tuple[str, ...] = ()  # failed: the workers it couldn't reach
    # The memory that was free on each worker just before the start, in MiB.
    free: Mapping[str, int] = field(default_factory=dict)
    # Of a ready engine:
    places: Optional[int] = None  # requests it answers at once
    context_tokens: Optional[int] = None  # the longest conversation
    images: bool = False  # it reads pictures


# -----------------------------------------------------------------------------
# Orders
# -----------------------------------------------------------------------------
def is_address(address) -> bool:
    """Whether this is a worker's "IPv4:port". A worker names its own address
    when it enrols, so it is checked before it goes into an order."""
    host, _, port = str(address).partition(":")
    try:
        ipaddress.IPv4Address(host)
    except ValueError:
        return False
    return port.isascii() and port.isdigit() and 1 <= int(port) <= 65535


def _write(values: dict[str, str]) -> None:
    """Replace the order. The file is written in place, because a container
    that has it mounted keeps seeing the same file."""
    number = str(time.time_ns())
    lines = [f"{k}={v}" for k, v in values.items()]
    if any("\n" in line or "\r" in line for line in lines):
        raise ValueError("a value of the order has a line break")
    text = _HEADER + "\n".join([*lines, f"RPC_GENERATION={number}"]) + "\n"
    with open(ORDER_FILE, "w", encoding="utf-8") as f:
        f.write(text)


def order(workers: Mapping[str, int], *, model: str, file: str, needs_mb: int) -> None:
    """Start the engine with these workers, or start it again with them.
    ``workers`` are their addresses with the memory each one offers, in MiB;
    ``file`` is below the models folder. Raises ValueError for anything that
    can't be part of an order, and OSError when it can't be written."""
    if not workers:
        raise ValueError("an order needs workers")
    for address, memory_mb in workers.items():
        if not is_address(address):
            raise ValueError(f"{address!r} is not a worker's address")
        if memory_mb < 1:
            raise ValueError(f"{address} offers no memory")
    if not cluster_models.FILE.fullmatch(file):
        raise ValueError("the model file's name is not valid")
    _write(
        {
            "RPC_BACKENDS": ",".join(workers),
            "RPC_MEMORY": ",".join(str(int(mb)) for mb in workers.values()),
            "RPC_NEEDS": str(int(needs_mb)),
            "RPC_MODEL_FILE": file,
            "RPC_MODEL_NAME": model,
        }
    )
    _logger.info("RPC cluster ordered: %s on %s", model, ", ".join(workers))


def order_off() -> None:
    """End the engine, if it is ordered to run."""
    if ordered().workers:
        _write({"RPC_BACKENDS": ""})
        _logger.info("RPC cluster ordered: off")


@dataclass(frozen=True)
class Order:
    workers: tuple[str, ...] = ()  # none: the engine is ordered off
    model: str = ""
    file: str = ""
    number: str = ""

    @property
    def since(self) -> float:
        """When it was given (time.time())."""
        n = self.number
        return int(n) / 1e9 if n.isascii() and n.isdigit() else 0.0


def ordered() -> Order:
    """The last order. Without one: an order without workers."""
    try:
        text = ORDER_FILE.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return Order()
    pairs = (l.split("=", 1) for l in text.splitlines() if "=" in l and l[0] != "#")
    told = {key.strip(): value.strip() for key, value in pairs}
    return Order(
        workers=tuple(w for w in told.get("RPC_BACKENDS", "").split(",") if w),
        model=told.get("RPC_MODEL_NAME", ""),
        file=told.get("RPC_MODEL_FILE", ""),
        number=told.get("RPC_GENERATION", ""),
    )


# -----------------------------------------------------------------------------
# State
# -----------------------------------------------------------------------------
# What the engine's last lines mean, for the reasons that an administrator can
# do something about. The first one found counts.
_REASONS = (
    (
        ("Remote RPC server crashed", "recv failed", "send failed"),
        "the connection to a computer of the cluster broke",
    ),
    (
        ("version mismatch", "RPC protocol version"),
        "a computer of the cluster has another release of llama.cpp than this"
        " Coordinator: install the GPU worker there again",
    ),
    (
        ("Failed to connect to", "failed to connect"),
        "a computer of the cluster can't be reached",
    ),
    (
        ("unknown model architecture",),
        "the engine doesn't know this kind of model",
    ),
    (
        ("Not enough free memory", "failed to allocate", "unable to allocate"),
        "the memory that is free on the cluster's computers now is not enough"
        " for the model",
    ),
)
_MISSING = re.compile(r"Failed to connect to (\d[\d.]+:\d+)")


def _why(told: dict) -> tuple[str, tuple[str, ...]]:
    """Why an engine has ended, from its last lines, and the workers that it
    couldn't reach."""
    log = [l for l in told.get("log") or [] if isinstance(l, str)]
    missing = tuple(dict.fromkeys(w for l in log for w in _MISSING.findall(l)))
    for signs, meaning in _REASONS:
        if any(sign in line for line in log for sign in signs):
            return meaning, missing
    for line in reversed(log):
        if "error" in line.lower() or "failed" in line.lower():
            return f"the engine has ended: {line.strip()[:300]}", missing
    if told.get("code") == -1 and log:  # it wasn't started
        return log[-1][:300], missing
    return f"the engine has ended (code {told.get('code')})", missing


async def _facts(client: httpx.AsyncClient) -> Optional[State]:
    """What a ready engine says about itself; None while it isn't ready."""
    listed = await client.get(f"{URL}/v1/models")
    if listed.status_code != 200:
        return None  # 503: it loads the model
    entry = listed.json()["data"][0]
    props = (await client.get(f"{URL}/props")).json()
    context = props["default_generation_settings"]["n_ctx"]
    return State(
        READY,
        model=entry["id"],
        places=int(props["total_slots"]),
        context_tokens=int(context),
        images=bool(props.get("modalities", {}).get("vision")),
    )


# An answer that isn't what was asked for, or none.
_NO_ANSWER = (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError)


async def look(client: Optional[httpx.AsyncClient] = None) -> State:
    """What has become of the last order. Never raises. ``client`` is for
    callers that ask often, and for tests."""
    if client is None:
        async with egress.Client(installation=True, timeout=_TIMEOUT) as own:
            return await look(own)
    wanted = ordered()
    if not wanted.workers:
        return State()
    here = State(STARTING, model=wanted.model, since=wanted.since)
    try:
        told = dict((await client.get(STATE_URL)).json())
    except _NO_ANSWER:
        told = {}
    if told.get("generation") != wanted.number:
        if time.time() - wanted.since < TAKEN_UP_WITHIN_SECONDS:
            return here
        return replace(
            here,
            state=FAILED,
            why="the cluster's engine service (llama-rpc-master) doesn't run",
        )
    here = replace(here, free=told.get("free") or {})
    if told.get("state") == "ended":
        why, missing = _why(told)
        return replace(here, state=FAILED, why=why, missing=missing)
    try:
        ready = await _facts(client)
    except _NO_ANSWER:
        ready = None  # it has just begun, or ends at this moment
    if ready is None:
        return here
    return replace(ready, since=wanted.since, free=here.free)


@dataclass(frozen=True)
class Work:
    busy: bool  # it answers a request at this moment
    done: tuple[str, ...]  # its counters; two equal ones: nothing in between


_BUSY = re.compile(r"^llamacpp:requests_(?:processing|deferred) (\S+)$", re.M)
_DONE = re.compile(r"^llamacpp:(?:prompt_tokens|tokens_predicted)_total (\S+)$", re.M)


async def work(client: Optional[httpx.AsyncClient] = None) -> Optional[Work]:
    """What a ready engine has to do; None when it can't be asked."""
    if client is None:
        async with egress.Client(installation=True, timeout=_TIMEOUT) as own:
            return await work(own)
    try:
        answer = await client.get(f"{URL}/metrics")
        answer.raise_for_status()
        busy = any(float(n) > 0 for n in _BUSY.findall(answer.text))
    except (httpx.HTTPError, ValueError):
        return None
    return Work(busy, tuple(_DONE.findall(answer.text)))
