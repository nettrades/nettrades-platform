# =============================================================================
# FILE: src/core/placement.py
# PURPOSE:
#   The AI Router (#250, #435, ADR-045): which model answers a request, which
#   engines it may use, and in which order they are tried. An engine is
#     - this Coordinator's NODEs (the local endpoint),
#     - the RPC cluster that the administrator has started: one model, split
#       across several computers (rpc_scheduler.py, #480),
#     - the organisation's computers that an administrator lets answer, each
#       with the whole model that it has loaded (node_work.py, #611), or
#     - a data-centre engine registered with inference_providers (#180).
#
#   0. The model is the one that was asked for, as far as the administrator's
#      rule allows it (model_rules.py, #437): a rule can answer everything
#      with one model, or limit the choice. When neither names one, it is the
#      installation's default (installation_default()): the model of the RPC
#      cluster while one is started, because the administrator has chosen it
#      for the organisation.
#
#   1. What is allowed comes first, and no preference can widen it. An engine
#      may serve a request only if it is known to have the model
#      (ADR-007: never a silently different one), its data-class ceiling and
#      the operational mode allow the request, and it is enabled and tested.
#      Registered engines are the organisation's own computing, so they serve
#      in every mode, including 100% Sovereign AI. The marketplace and
#      external APIs are never used here.
#
#   2. The order of the engines that are left (plan()):
#        a. the previous turn's engine, which still holds the conversation's
#           cache, while it is expected to begin within the wait target and
#           is not much busier than another engine (_stays());
#        b. the NODEs, when they are free (NETTRADES_LOCAL_QUEUE_TARGET,
#           default 4 requests in flight in this process) and expected to
#           begin within the wait target;
#        c. the registered engines, the RPC cluster, the computers, and NODEs
#           that are free but slower than the target, by the expected time of
#           an answer (engine_stats.py: measured first token, speed, and
#           requests in flight);
#        d. the NODEs, the RPC cluster and the computers when they are busy
#           (all their places are taken): the request waits there;
#        e. engines that have just failed and rest, the soonest one first.
#      With nothing left, NoPlacement says why. ClusterRecovering says that
#      only the RPC cluster has the model and will be back: another model
#      never answers in its place (ADR-007).
#
#   3. The model "auto" stands for the administrator's list, the best model
#      first (router_policy.py). Entries that can't take the request (it has
#      pictures or tools, or is too long) are left out. The first model that
#      can answer within the wait target serves; when none can, the fastest.
#      No engine loads another model for a request: a choice is made among
#      what is loaded.
#
#   Every place in the order and every engine left out has its reason in
#   words. The administrator's preview (routes/routing.py) shows them for a
#   sample request (ADR-045 decision 9).
#
#   Fast: a decision reads only memory. refresh_loop() keeps the registry,
#   the keys, the routing policy, the rules for the models, the operational
#   mode and the list of the NODEs' models up to date in the background. The
#   connections to the engines are kept open and shared (engine_client());
#   making a new client costs more time than the decision.
#
#   The NODEs' models are asked of their engine (GET /v1/models), unless
#   NETTRADES_LOCAL_MODELS lists them. An engine with one model answers with
#   it whatever name a request holds, so a request for a model that the NODEs
#   are not known to have never goes there.
#
#   Each attempt is checked once more just before it is sent (address()):
#   the engine may have been disabled or moved, or the mode changed, while
#   another engine was tried.
#
#   Data classes are ADR-037's names. The older names (restricted,
#   confidential, internal, public), an unknown name or no class at all are
#   treated as "network", the most restricted class, so a guess never sends
#   data further than it may go.
#
#   A provider's key is not part of a Placement or a Plan. It is read when
#   the request is sent and goes only into the call to that provider's
#   endpoint. Placement.public() is what goes into the graph state, which is
#   checkpointed: the kind, the provider's name and the model.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import asyncio
import contextlib
import http.cookiejar
import logging
import math
import os
import time
from collections import OrderedDict
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Iterable, Optional

import httpx

import cluster_engine
import egress
import engine_errors
import engine_kinds
import engine_stats
import inference_providers
import model_rules
import node_work
import operational_mode
import platform_modules
import router_policy
import rpc_scheduler

_logger = logging.getLogger(__name__)

DEFAULT_QUEUE_TARGET = 4
DEFAULT_LOCAL_BASE = "http://llama-cpp:8080/v1"
NETWORK = inference_providers.DATA_CLASSES[0]
AUTO = router_policy.AUTO

# The names of the NODEs and of the RPC cluster in the measurements, the
# metrics and the preview. Provider names are lower case, so no provider can
# have one of them.
NODES = "NODEs"
CLUSTER = cluster_engine.NAME
COMPUTERS = node_work.COMPUTERS

# A request to an engine: 5 s to connect, and at most ten minutes for the
# next byte. A long answer that is not streamed arrives in one piece.
REQUEST_SECONDS = 600.0
REQUEST_TIMEOUT = httpx.Timeout(REQUEST_SECONDS, connect=5.0)
# Idle connections are closed before the engines close them (five seconds is
# a common limit there), so a request never starts on a dying connection.
LIMITS = httpx.Limits(
    max_connections=1000, max_keepalive_connections=200, keepalive_expiry=4.0
)

# With fewer requests in flight than this at its engine, a conversation stays
# there however idle the others are.
FEW_IN_FLIGHT = 4

# How often what routing needs is read again, and how long reading the keys
# may hold that up.
REFRESH_SECONDS = 5.0
KEYS_WITHIN_SECONDS = 15.0

# How long the NODEs' engine may take to list its models.
NODES_WITHIN_SECONDS = 3.0


class NoPlacement(Exception):
    """No NODE and no registered engine may serve the request; ``message``
    says why, for the caller, and ``excluded`` lists each engine left out
    with its reason. ``code`` is that of the caller's error."""

    code: Optional[str] = None

    def __init__(self, message: str, excluded: "tuple[Excluded, ...]" = ()):
        super().__init__(message)
        self.message = message
        self.excluded = tuple(excluded)


class Unsuitable(NoPlacement):
    """No model of the "auto" list can take this request."""


class ModelNotFound(NoPlacement):
    """Nothing here has the model that the request names. ``why`` is for the
    administrator's preview: where it was looked for."""

    code = "model_not_found"

    def __init__(self, model: str, why: str, excluded: "tuple[Excluded, ...]" = ()):
        super().__init__(f"there is no model {model!r} here", excluded)
        self.why = why


class ClusterRecovering(NoPlacement):
    """Only the RPC cluster has the model of the request, and it can't answer
    at the moment: it loads the model, or computers are missing. The caller
    is told to try again; another model never answers in its place (ADR-007).
    It is a condition that passes, not a fault of this service."""

    code = engine_errors.CLUSTER_RECOVERING


def estimate_tokens(text: str) -> int:
    """About how many tokens a text has, rather too many than too few: a
    third of its bytes. English and most code need fewer; scripts with three
    bytes per character come to one token per character."""
    return (len(text) if text.isascii() else len(text.encode("utf-8", "replace"))) // 3


def normalise_data_class(value) -> str:
    """ADR-037's class names pass through; anything else is "network"."""
    if isinstance(value, str) and value in inference_providers.DATA_CLASSES:
        return value
    return NETWORK


# -----------------------------------------------------------------------------
# The local queue
# -----------------------------------------------------------------------------
class LocalQueue:
    """Requests this process has in flight on the NODEs. At ``target`` or
    more, the NODEs count as busy and a qualifying engine takes the next
    request. The count is per process: each replica of the service measures
    its own load."""

    def __init__(self, target: int = DEFAULT_QUEUE_TARGET):
        if not isinstance(target, int) or target < 1:
            raise ValueError("the local queue target must be a positive number")
        self.target = target
        self.in_flight = 0

    @classmethod
    def from_env(cls) -> "LocalQueue":
        raw = os.environ.get("NETTRADES_LOCAL_QUEUE_TARGET", "").strip()
        if not raw:
            return cls()
        try:
            target = int(raw)
        except ValueError:
            target = 0
        if target < 1:
            raise ValueError(
                f"NETTRADES_LOCAL_QUEUE_TARGET must be a positive number, not {raw!r}"
            )
        return cls(target)

    def busy(self) -> bool:
        return self.in_flight >= self.target

    @contextlib.asynccontextmanager
    async def slot(self):
        self.in_flight += 1
        try:
            yield
        finally:
            self.in_flight -= 1


# -----------------------------------------------------------------------------
# Conversations
# -----------------------------------------------------------------------------
class Conversations:
    """Which registered engine served each conversation last, or whether the
    RPC cluster did.

    The next turn of a conversation is faster on the same engine, which still
    holds its cache. Callers of the inference API send the whole conversation
    each time and no ID, so a conversation is recognised by its beginning:
    the model, the caller, the system text and the first question. Kept is
    only a number made from them (Python's hash, which has a random secret in
    each process) and the engine's name, for KEEP_SECONDS, in this process.
    """

    KEEP_SECONDS = 600.0
    MOST = 10_000
    BEGINNING = 4096  # characters of each text that count

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._last: "OrderedDict[int, tuple[str, float]]" = OrderedDict()

    @classmethod
    def _text(cls, message: Any) -> str:
        content = message.get("content") if isinstance(message, dict) else None
        if isinstance(content, list):
            texts = (p.get("text") for p in content if isinstance(p, dict))
            content = next((t for t in texts if isinstance(t, str)), "")
        return content[: cls.BEGINNING] if isinstance(content, str) else ""

    @classmethod
    def key(cls, model: Optional[str], caller: Optional[str], messages: list) -> int:
        system = first = ""
        for m in messages:
            role = m.get("role") if isinstance(m, dict) else None
            if role in ("system", "developer") and not system:
                system = cls._text(m)
            elif role == "user":
                first = cls._text(m)
                break
        return hash((model, caller, system, first))

    def engine(self, key: int) -> Optional[str]:
        """The provider that served this conversation's last turn, or None
        (a NODE did, it is long ago, or this is the first turn)."""
        found = self._last.get(key)
        if found is None:
            return None
        provider, at = found
        if self._clock() - at > self.KEEP_SECONDS:
            del self._last[key]
            return None
        return provider

    def served(self, key: int, provider: Optional[str]) -> None:
        if provider is None:
            self._last.pop(key, None)
            return
        self._last[key] = (provider, self._clock())
        self._last.move_to_end(key)
        while len(self._last) > self.MOST:
            self._last.popitem(last=False)


# -----------------------------------------------------------------------------
# The decision
# -----------------------------------------------------------------------------
@dataclass(frozen=True)
class Needs:
    """What a request asks of a model. Sizes are estimates in tokens."""

    prompt_tokens: int = 0
    answer_tokens: int = 0
    images: bool = False
    tools: bool = False


@dataclass(frozen=True)
class Placement:
    """One engine for one request."""

    kind: str  # "local", "cluster", "computers" or "provider"
    model: Optional[str]
    reason: str
    provider: Optional[str] = None  # its name; None for the NODEs
    endpoint: Optional[str] = None
    first_token_ms: Optional[int] = None  # expected; None = never measured
    answer_ms: Optional[int] = None  # expected, for an answer of usual length
    # ready    expected to begin within the wait target
    # slow     free, but expected to take longer than that
    # busy     it has no free place; the request waits for one
    # resting  it has just failed
    state: str = "ready"

    @property
    def engine(self) -> str:
        """The engine's name in the measurements and the preview."""
        return self.provider or NODES

    def public(self) -> dict:
        """What may be stored in the graph state and the logs."""
        return {"kind": self.kind, "provider": self.provider, "model": self.model}


@dataclass(frozen=True)
class Excluded:
    """An engine or a model that a request may not use, and why."""

    engine: Optional[str]
    model: Optional[str]
    reason: str


@dataclass(frozen=True)
class Plan:
    """The engines a request may use, in the order they are tried."""

    placements: tuple[Placement, ...]
    excluded: tuple[Excluded, ...] = ()
    size: int = 0  # engine_stats.size_class() of the prompt
    # Why another model than the one asked for answers; "" when it doesn't.
    replaced: str = ""
    # What the answer is written with, whatever the request says.
    settings: dict = field(default_factory=dict)

    @property
    def first(self) -> Placement:
        return self.placements[0]

    def tries(self, policy: dict) -> tuple[Placement, ...]:
        """The engines to try in turn under this policy."""
        most = policy["max_attempts"] if policy["failover"] else 1
        return self.placements[:most]


# The order of the groups in the file header.
_PREVIOUS, _FREE_NODES, _BY_TIME, _BUSY, _RESTING = range(5)


@dataclass(frozen=True)
class Situation:
    """Everything a decision depends on besides the request itself."""

    mode: str
    registry: inference_providers.Registry
    queue: LocalQueue
    policy: dict = field(default_factory=lambda: dict(router_policy.DEFAULTS))
    # The administrator's rule for the models, of the request's workspace.
    rule: dict = field(default_factory=lambda: dict(model_rules.OPEN))
    stats: engine_stats.EngineStats = field(default_factory=engine_stats.EngineStats)
    # The models the NODEs are known to serve.
    local_models: frozenset[str] = frozenset()
    # Why the NODEs may not be used at all, or None.
    local_refusal: Optional[str] = None
    jurisdictions: Optional[set] = None
    # The RPC cluster that is started, or None.
    cluster: Optional[rpc_scheduler.Running] = None
    # The models that computers answer with, and how many of them each has.
    computers: dict[str, int] = field(default_factory=dict)


def _ms(value: Optional[float]) -> Optional[int]:
    return None if value is None else round(value)


def _state(expected: engine_stats.Expected, target: int) -> str:
    """Whether an engine is expected to begin within the wait target."""
    if expected.first_ms is None or expected.first_ms <= target:
        return "ready"
    return "slow"


# What the engines of one model are sorted by: the group, the expected time or
# the rest left, the requests in flight, and the name, so that equal engines
# always come in the same order.
_Order = tuple[int, float, int, str]


def _nodes(
    model: Optional[str], size: int, no_engine: str, now: Situation
) -> tuple[_Order, Placement, str]:
    """The NODEs' place in the order, and why a registered engine goes
    before them ("" when none does). ``no_engine`` says why no registered
    engine can serve, if that is so."""
    target = now.policy["wait_target_ms"]
    in_flight = now.queue.in_flight
    expected = now.stats.expect(NODES, model, size)
    rest = now.stats.resting(NODES, model)
    state = _state(expected, target)
    if rest > 0:
        group, by, state = _RESTING, rest, "resting"
        reason = f"the NODEs have just failed; they rest for {math.ceil(rest)} s"
        overtaken = "the NODEs have just failed"
    elif now.queue.busy():
        group, by, state = _BUSY, expected.answer_ms, "busy"
        busy = f"NODEs busy and {no_engine}" if no_engine else "NODEs busy"
        reason = f"{busy}; waiting for a NODE"
        overtaken = (
            f"overflow: {in_flight} requests in flight on the NODEs"
            f" (target {now.queue.target})"
        )
    elif state == "slow":
        group, by = _BY_TIME, expected.answer_ms
        reason = (
            f"a NODE is free, but needs about {_ms(expected.first_ms)} ms to the"
            f" first token (target {target} ms)"
        )
        overtaken = f"the NODEs need longer than the {target} ms target"
    else:
        group, by, overtaken = _FREE_NODES, 0.0, ""
        reason = "a NODE is free"
        if model is None:
            reason = "no model named; the NODEs' default model"
    placement = Placement(
        kind="local",
        model=model,
        reason=reason,
        first_token_ms=_ms(expected.first_ms),
        answer_ms=_ms(expected.answer_ms),
        state=state,
    )
    return (group, by, in_flight, NODES), placement, overtaken


def _stays(previous: str, model: str, engines: list[str], now: Situation) -> bool:
    """Whether a conversation stays at its engine: not when that has more
    than twice as many requests in flight as another one that works. Without
    such a bound, everything that moved to one engine while another was down
    would stay there."""
    here = now.stats.in_flight(previous, model)
    if here < FEW_IN_FLIGHT:
        return True
    others = [
        now.stats.in_flight(name, model)
        for name in engines
        if name != previous and not now.stats.resting(name, model)
    ]
    return not others or here <= 2 * min(others)


def _engine(
    kind: str,
    name: str,
    model: str,
    size: int,
    previous: Optional[str],
    reason: str,
    now: Situation,
    *,
    endpoint: Optional[str] = None,
    places: Optional[int] = None,
) -> tuple[_Order, Placement]:
    """The place in the order of a registered engine, or of the RPC cluster.
    ``reason`` says why it is asked, when nothing special is known about it;
    ``places`` is how many requests it answers at once, if that is known."""
    expected = now.stats.expect(name, model, size)
    rest = now.stats.resting(name, model)
    in_flight = now.stats.in_flight(name, model)
    state = _state(expected, now.policy["wait_target_ms"])
    group, by = _BY_TIME, expected.answer_ms
    if rest > 0:
        group, by, state = _RESTING, rest, "resting"
        reason = f"it has just failed; it rests for {math.ceil(rest)} s"
    elif places is not None and in_flight >= places:
        group, state = _BUSY, "busy"
        reason = (
            f"all its {places} places are taken; waiting for one"
            if places
            else "none of them is free at this moment; waiting for one"
        )
    elif name == previous and state == "ready":
        group, by = _PREVIOUS, 0.0
        reason = "the previous turn's engine"
    placement = Placement(
        kind=kind,
        model=model,
        reason=reason,
        provider=name,
        endpoint=endpoint,
        first_token_ms=_ms(expected.first_ms),
        answer_ms=_ms(expected.answer_ms),
        state=state,
    )
    return (group, by, in_flight, name), placement


# Why the RPC cluster doesn't answer: for the administrator, and for the
# caller.
_CLUSTER_STATES = {
    rpc_scheduler.WAITING: "it waits for its computers",
    cluster_engine.STARTING: "it is loading the model",
    cluster_engine.FAILED: "it has failed and will be started again",
}
_AWAY = {
    rpc_scheduler.WAITING: "too few of the computers that run it together are there",
    cluster_engine.STARTING: "the computers that run it together are loading it",
    cluster_engine.FAILED: "the computers that run it together have failed and"
    " will be started again",
}


def cluster_away(cluster: rpc_scheduler.Running) -> str:
    """Why the RPC cluster doesn't answer now, for the administrator; "" when
    it does."""
    if cluster.state == cluster_engine.READY:
        return ""
    says = _CLUSTER_STATES.get(cluster.state, "it doesn't answer")
    return f"{says}: {cluster.why}" if cluster.why else says


def _cluster_misfit(
    cluster: rpc_scheduler.Running, model: Optional[str], needs: Optional[Needs]
) -> Optional[str]:
    """Why the RPC cluster can't serve this model now, or None. ``needs`` is
    what the request asks of a model that the router chooses; one that is
    asked for by name is tried, because the sizes are estimates."""
    if model != cluster.model:
        return f"it runs the model {cluster.model!r}"
    away = cluster_away(cluster)
    if away or needs is None:
        return away or None
    longest = cluster.context_tokens
    if longest is not None and needs.prompt_tokens + needs.answer_tokens > longest:
        return f"the conversation is longer than its {longest} tokens"
    if needs.images and not cluster.images:
        return "it can't read pictures"
    return None


def _nothing(
    models: Iterable[Optional[str]],
    why: str,
    excluded: list[Excluded],
    now: Situation,
) -> NoPlacement:
    """What to raise when no engine may serve one of these models."""
    cluster = now.cluster
    if cluster is None or cluster.model not in models or cluster.state not in _AWAY:
        return NoPlacement(why, excluded)
    return ClusterRecovering(
        f"The model {cluster.model!r} can't answer now: {_AWAY[cluster.state]}."
        " Please try again in about 30 seconds.",
        excluded,
    )


def _is_nowhere(model: str, now: Situation) -> bool:
    """Whether it is known that nothing here has this model: not a NODE, not the
    RPC cluster, not another computer, and no registered engine, not even one
    that is switched off or may not get this request. Nor has the
    administrator's rule named it: then it belongs here, for example as the
    model of a cluster that is off. While the NODEs or the registry haven't
    said what they have, it isn't known."""
    nodes_known = now.local_models or now.local_refusal == NO_LOCAL_ENGINE
    return bool(
        nodes_known
        and model not in now.local_models
        and (now.cluster is None or now.cluster.model != model)
        and model not in now.computers
        and now.registry.known()
        and not now.registry.serving(model)
        and model not in (now.rule["default_model"], *now.rule["models"])
    )


def _for_model(
    model: Optional[str],
    data_class: str,
    size: int,
    previous: Optional[str],
    now: Situation,
    needs: Optional[Needs] = None,
) -> tuple[list[Placement], list[Excluded], str]:
    """The engines for one model in the order they are tried, those that may
    not serve it, and why none may when the first list is empty. ``needs`` is
    given when the router chooses the model (_cluster_misfit())."""
    # The registered engines that may serve it. Without a model name only the
    # NODEs' own default model can serve: engines are chosen by model.
    engines: list[dict] = []
    left_out: dict[str, str] = {}
    no_engine = "" if model is not None else "no model is named"
    if model is not None:
        try:
            engines, left_out = inference_providers.usable(
                now.registry,
                model=model,
                data_class=data_class,
                mode=now.mode,
                jurisdictions=now.jurisdictions,
            )
        except inference_providers.NoProvider as e:
            no_engine, left_out = e.message, e.excluded
    excluded = [Excluded(name, model, why) for name, why in left_out.items()]

    cluster = now.cluster
    if cluster is not None:
        why = _cluster_misfit(cluster, model, needs)
        if why:
            excluded.append(Excluded(CLUSTER, model, why))
            cluster = None
        else:
            no_engine = ""
    computers = model is not None and model in now.computers
    if computers:
        no_engine = ""

    # The NODEs, unless they don't have the model or the mode forbids their
    # address. Without a model name their engine's own default answers.
    ranked: list[tuple[_Order, Placement]] = []
    not_installed = now.local_refusal == NO_LOCAL_ENGINE
    if model is not None and model not in now.local_models and not not_installed:
        before_nodes = f"no NODE serves model {model!r}"
        excluded.append(Excluded(NODES, model, before_nodes))
    elif now.local_refusal:
        before_nodes = now.local_refusal
        excluded.append(Excluded(NODES, model, before_nodes))
        no_engine = f"{now.local_refusal}; {no_engine}"
    else:
        order, placement, before_nodes = _nodes(model, size, no_engine, now)
        ranked.append((order, placement))

    names = [p["name"] for p in engines] + ([CLUSTER] if cluster else [])
    names += [COMPUTERS] if computers else []
    if previous is not None and not _stays(previous, model, names, now):
        previous = None
    for p in engines:
        reason = before_nodes or "a registered engine, after the free NODEs"
        ranked.append(
            _engine(
                "provider",
                p["name"],
                model,
                size,
                previous,
                reason,
                now,
                endpoint=p["endpoint"],
            )
        )
    if cluster is not None:
        reason = "the RPC cluster runs this model"
        ranked.append(
            _engine(
                "cluster",
                CLUSTER,
                model,
                size,
                previous,
                reason,
                now,
                places=cluster.places,
            )
        )
    if computers:
        reason = "computers of the organisation have this model loaded"
        ranked.append(
            _engine(
                "computers",
                COMPUTERS,
                model,
                size,
                previous,
                reason,
                now,
                places=now.computers[model],
            )
        )
    ranked.sort(key=lambda r: r[0])
    placements = [placement for _order, placement in ranked]
    return placements, excluded, "" if placements else no_engine


def _misfit(entry: dict, needs: Needs) -> Optional[str]:
    """Why a model of the "auto" list can't take a request, or None."""
    if needs.images and not entry["images"]:
        return "it can't read pictures"
    if needs.tools and not entry["tools"]:
        return "it can't call tools"
    longest = entry["context_tokens"]
    if longest is not None and needs.prompt_tokens + needs.answer_tokens > longest:
        return f"the conversation is longer than its {longest} tokens"
    return None


def _by_readiness(group: list[Placement]) -> tuple[int, int]:
    """Where a model stands in the automatic choice, by its best engine."""
    best = group[0]
    if best.state == "ready":
        return 0, 0
    expected = best.first_token_ms or best.answer_ms or 0
    return (2 if best.state == "resting" else 1), expected


def _auto(
    entries: tuple[dict, ...],
    data_class: str,
    needs: Needs,
    size: int,
    previous: Optional[str],
    now: Situation,
) -> tuple[list[Placement], list[Excluded]]:
    """The engines for the model "auto", which stands for these entries."""
    groups: list[list[Placement]] = []
    excluded: list[Excluded] = []
    fits = False
    why_none = ""
    enough = 0  # engines of models that can begin in time
    for entry in entries:
        if enough >= router_policy.ATTEMPTS_MAX:
            break  # no request tries more engines than that
        why = _misfit(entry, needs)
        if why is not None:
            excluded.append(Excluded(None, entry["model"], why))
            continue
        placements, left_out, why = _for_model(
            entry["model"], data_class, size, previous, now, needs
        )
        excluded += left_out
        # An RPC cluster that is there and has the model is left out only
        # when the request is too much for it.
        cluster = now.cluster
        too_much = cluster is not None and cluster.model == entry["model"]
        too_much = too_much and not placements and not cluster_away(cluster)
        fits = fits or not too_much
        if placements:
            groups.append(placements)
            enough += len(placements) if placements[0].state == "ready" else 0
        else:
            why_none = why_none or why
    if not fits:
        reasons = "; ".join(f"{e.model}: {e.reason}" for e in excluded)
        raise Unsuitable(
            f"no model of the automatic choice can take this request ({reasons})."
            " Name a model from GET /v1/models, or ask your administrator.",
            excluded,
        )
    if not groups:
        raise _nothing([e["model"] for e in entries], why_none, excluded, now)
    # The administrator's order for the models that can begin in time; then
    # the others, the fastest first; then those whose engines all rest.
    # sort() keeps the order of equals.
    groups.sort(key=_by_readiness)
    return [p for g in groups for p in g], excluded


def plan(
    *,
    model: Optional[str],
    data_class,
    now: Situation,
    needs: Needs = Needs(),
    previous: Optional[str] = None,
) -> Plan:
    """Which engines may serve a request, in the order they are tried; see
    the file header. ``previous`` is the engine that served the previous turn
    (Placement.provider), or None. Raises NoPlacement, Unsuitable,
    ModelNotFound, ClusterRecovering, or model_rules.NotAllowed when the rule
    refuses the model."""
    data_class = normalise_data_class(data_class)
    size = engine_stats.size_class(needs.prompt_tokens)
    decision = model_rules.decide(
        now.rule, model, now.policy["auto_models"], installation_default(now.cluster)
    )
    if decision.model == AUTO:
        placements, excluded = _auto(
            decision.entries, data_class, needs, size, previous, now
        )
    else:
        placements, excluded, why_none = _for_model(
            decision.model, data_class, size, previous, now
        )
        if not placements:
            if model and model == decision.model and _is_nowhere(model, now):
                raise ModelNotFound(model, why_none, excluded)
            raise _nothing([decision.model], why_none, excluded, now)
    return Plan(
        tuple(placements),
        tuple(excluded),
        size,
        decision.replaced,
        model_rules.settings(now.rule),
    )


# -----------------------------------------------------------------------------
# Module state
# -----------------------------------------------------------------------------
_queue: Optional[LocalQueue] = None
_stats = engine_stats.EngineStats()
_conversations = Conversations()
_transport = None  # httpx transport for engine calls; None = the network
_client: Optional[httpx.AsyncClient] = None
_client_for: Optional[tuple] = None  # the event loop and transport it is for
_nodes_models: Optional[frozenset[str]] = None  # what ask_nodes() found out
ASK_OUTSIDE_SECONDS = 300
_asked_outside_at = -ASK_OUTSIDE_SECONDS * 1.0


def configure(*, transport=None) -> None:
    """Start with nothing measured. Reads NETTRADES_LOCAL_QUEUE_TARGET, so a
    wrong value stops the start. ``transport`` is for tests."""
    global _queue, _stats, _conversations, _transport, _nodes_models
    _queue = LocalQueue.from_env()
    _stats = engine_stats.EngineStats()
    _conversations = Conversations()
    _transport = transport
    _nodes_models = None


def queue() -> LocalQueue:
    global _queue
    if _queue is None:
        _queue = LocalQueue.from_env()
    return _queue


def stats() -> engine_stats.EngineStats:
    return _stats


def conversations() -> Conversations:
    return _conversations


def default_model() -> Optional[str]:
    """NETTRADES_DEFAULT_MODEL: the model of a request that names none, when
    the administrator's rule doesn't say. It can be "auto"."""
    return os.environ.get("NETTRADES_DEFAULT_MODEL", "").strip() or None


def installation_default(cluster: Optional[rpc_scheduler.Running]) -> Optional[str]:
    """The model of a request that names none, when the administrator's rule
    doesn't say: NETTRADES_DEFAULT_MODEL, or else the model of this RPC
    cluster, the one that is started. None: the model the NODEs have."""
    return default_model() or (cluster.model if cluster is not None else None)


def default_now() -> tuple[Optional[str], str]:
    """installation_default() as it is now, and where it comes from:
    "setting", "cluster" or "nodes"; for the administrator."""
    if default_model():
        return default_model(), "setting"
    with contextlib.suppress(rpc_scheduler.Unknown):
        started = rpc_scheduler.running()
        if started is not None:
            return started.model, "cluster"
    return None, "nodes"


NO_LOCAL_ENGINE = (
    "this computer has no models of its own (the module models is off):"
    " add an AI server or an RPC cluster"
)


def without_local_engine() -> bool:
    """Whether the address is that of the built-in engine, and it isn't
    installed. An administrator's own model server needs no module."""
    return local_endpoint()[0] == DEFAULT_LOCAL_BASE and not platform_modules.on(
        "models"
    )


def local_models() -> frozenset[str]:
    """The models the NODEs are known to serve: those NETTRADES_LOCAL_MODELS
    lists, comma-separated; else what their engine answered when it was asked
    (ask_nodes()); before that, MODEL_NAME, the model it was set up with."""
    if without_local_engine():
        return frozenset()
    listed = os.environ.get("NETTRADES_LOCAL_MODELS", "").split(",")
    names = frozenset(m.strip() for m in listed if m.strip())
    if names:
        return names
    if _nodes_models is not None:
        return _nodes_models
    configured = os.environ.get("MODEL_NAME", "").strip()
    return frozenset({configured} if configured else ())


def _names_in(answer: Any) -> frozenset[str]:
    """The model names in an OpenAI model list, with their other names."""
    names = []
    for entry in answer["data"]:
        aliases = entry.get("aliases")
        names += [entry.get("id"), *(aliases if isinstance(aliases, list) else ())]
    valid = router_policy.MODEL_NAME.fullmatch
    return frozenset(n for n in names if isinstance(n, str) and valid(n) and n != AUTO)


async def _nodes_answer() -> Optional[frozenset[str]]:
    """The models that the NODEs' engine names now; empty when it names none
    that a request could use. None: no answer."""
    base, key = local_endpoint()
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    try:
        async with asyncio.timeout(NODES_WITHIN_SECONDS):
            with egress.because("engine.models"):
                response = await engine_client().get(base + "/models", headers=headers)
            return _names_in(response.json()) if response.status_code == 200 else None
    except Exception as e:  # not up yet, or not a model list
        _logger.debug("the NODEs' models are not known: %s", type(e).__name__)
        return None


async def nodes_there() -> Optional[bool]:
    """Whether the NODEs' engine answers at this moment, for the page
    "Diagnosis" (diagnosis.py). None: it isn't asked, because there is none,
    the mode doesn't allow it, or each question leaves the organisation."""
    outside = operational_mode.destination_of_url(local_endpoint()[0])
    if without_local_engine() or nodes_refusal(operational_mode.cached_mode()):
        return None
    if outside != operational_mode.LOCAL:
        return None
    return await _nodes_answer() is not None


async def ask_nodes() -> None:
    """Ask the NODEs' engine which models it serves. Without an answer, or
    when it lists no name that a request could use, what was known stays."""
    global _nodes_models, _asked_outside_at
    base, _ = local_endpoint()
    if os.environ.get("NETTRADES_LOCAL_MODELS", "").strip():
        return
    if nodes_refusal(operational_mode.cached_mode()):
        return
    # An engine outside is asked seldom: each time leaves the organisation.
    if operational_mode.destination_of_url(base) != operational_mode.LOCAL:
        if time.monotonic() - _asked_outside_at < ASK_OUTSIDE_SECONDS:
            return
        _asked_outside_at = time.monotonic()
    names = await _nodes_answer()
    if names and names != _nodes_models:
        _logger.info("the NODEs serve: %s", ", ".join(sorted(names)))
        _nodes_models = names


def cluster() -> Optional[rpc_scheduler.Running]:
    """The RPC cluster that is started, as it was a moment ago, or None.
    Raises NoPlacement as long as that isn't known."""
    try:
        return rpc_scheduler.running()
    except rpc_scheduler.Unknown as e:
        raise NoPlacement(e.message) from None


def _measured(described: dict) -> dict:
    """The measurements, with their list under a name of its own: "models"
    is what the engine serves."""
    return {
        "in_flight": described["in_flight"],
        "resting_seconds": described["resting_seconds"],
        "measured": described["models"],
    }


def engines() -> dict:
    """Every engine with its state, its load and what was measured, for the
    administrator: {"engines": [...], "unknown", "kinds"}."""
    measured, waiting = stats(), queue()
    registry = inference_providers.registry()
    refusal = nodes_refusal(operational_mode.cached_mode())
    said = [
        {
            "engine": NODES,
            "kind": "local",
            # None: it isn't known yet which models they serve.
            "models": sorted(local_models()) or None,
            "usable": refusal is None,
            "why_not": refusal,
            "queue": {"in_flight": waiting.in_flight, "target": waiting.target},
            **_measured(measured.describe(NODES)),
        }
    ]
    started, unknown = None, ""
    try:
        started = cluster()
    except NoPlacement as e:
        unknown = e.message
    if started is not None:
        why = cluster_away(started)
        said.append(
            {
                "engine": CLUSTER,
                "kind": "cluster",
                "name": started.name,
                "models": [started.model],
                "usable": not why,
                "why_not": why or None,
                "places": started.places,
                "context_tokens": started.context_tokens,
                "images": started.images,
                **_measured(measured.describe(CLUSTER)),
            }
        )
    computers = node_work.computers.places()
    if computers:
        places = sum(computers.values())
        said.append(
            {
                "engine": COMPUTERS,
                "kind": "computers",
                "models": sorted(computers),
                "usable": places > 0,
                "why_not": None if places else "none of them is there",
                "places": places,
                **_measured(measured.describe(COMPUTERS)),
            }
        )
    for p in registry.providers:
        why = None
        if not registry.known():
            why = "the provider registry is not available"
        elif not p["enabled"]:
            why = "it is disabled"
        elif p["status"] != "ok":
            why = "it failed its last test"
        said.append(
            {
                "engine": p["name"],
                "kind": p["kind"],
                "models": [m["name"] for m in p["models"]],
                "usable": why is None,
                "why_not": why,
                "data_class_ceiling": p["data_class_ceiling"],
                "jurisdiction": p["jurisdiction"],
                **_measured(measured.describe(p["name"])),
            }
        )
    return {
        "engines": said,
        # Said while the Coordinator has just started; else "".
        "unknown": unknown,
        "kinds": engine_kinds.public(),
    }


def served_models() -> set[str]:
    """The models that something can serve now, as far as is known: the
    NODEs', the RPC cluster's while it is started (it may be loading), those
    of the computers that answer, and those of registered engines that are
    enabled and tested."""
    names = set(local_models()) | set(node_work.computers.places())
    with contextlib.suppress(rpc_scheduler.Unknown):
        started = rpc_scheduler.running()
        if started is not None:
            names.add(started.model)
    registry = inference_providers.registry()
    mode = operational_mode.cached_mode()
    if registry.known() and operational_mode.allows(mode, operational_mode.LOCAL):
        names |= registry.models()
    return names


def allowed_models(workspace_id: Optional[str] = None) -> set[str]:
    """The names a caller of this workspace may ask for now, "auto" with
    them. Raises NoPlacement while the administrator's rule isn't known."""
    return model_rules.allowed(
        _rule(workspace_id), served_models(), router_policy.current()["auto_models"]
    )


def default_for(workspace_id: Optional[str] = None) -> Optional[str]:
    """The model that answers a caller of this workspace who names none: a
    name, "auto", or None while it isn't known which model the NODEs have
    loaded. Raises NoPlacement while the administrator's rule isn't known."""
    default, _ = default_now()
    policy = router_policy.current()
    decision = model_rules.decide(
        _rule(workspace_id), None, policy["auto_models"], default
    )
    names = local_models()
    if decision.model or len(names) != 1:
        return decision.model
    return next(iter(names))


def local_endpoint() -> tuple[str, Optional[str]]:
    """The NODEs' OpenAI base URL (ending in /v1) and its key, if any."""
    base = (
        os.environ.get("LLM_BASE_URL", "").strip()
        or os.environ.get("OPENAI_BASE_URL", "").strip()
        or DEFAULT_LOCAL_BASE
    )
    key = os.environ.get("DYNAMO_API_KEY", "").strip() or None
    return base.rstrip("/"), key


def refusal(mode: str, url: str) -> Optional[str]:
    """Why the operational mode doesn't allow a request to this engine
    address, or None if it does."""
    destination = operational_mode.destination_of_url(url)
    if operational_mode.allows(mode, destination):
        return None
    return (
        f"the engine's address is {destination} and the"
        f" {operational_mode.DISPLAY[mode]} mode does not allow it"
    )


def nodes_refusal(mode: str) -> Optional[str]:
    """Why the NODEs can't be used in this mode, or None."""
    if without_local_engine():
        return NO_LOCAL_ENGINE
    return refusal(mode, local_endpoint()[0])


async def address(p: Placement) -> tuple[str, Optional[str]]:
    """The base URL (ending in /v1) and the key for a request to this engine,
    to be used at once. Raises EngineFailure when the engine may no longer be
    used, or its key can't be read."""
    if p.kind == "cluster":
        started = cluster()
        if started is None or started.model != p.model:
            raise engine_errors.not_allowed(
                f"the RPC cluster doesn't run the model {p.model!r} any more", "gone"
            )
        base, key = cluster_engine.URL + "/v1", None
    elif p.kind == "computers":
        if p.model not in node_work.computers.places():
            raise engine_errors.not_allowed(
                f"no computer has the model {p.model!r} any more", "gone"
            )
        base, key = node_work.URL, None
    elif p.kind == "provider":
        try:
            key = await inference_providers.api_key(p.provider, p.endpoint)
        except inference_providers.CredentialStoreError as e:
            _logger.error("the key of engine %s can't be read: %s", p.provider, e)
            raise engine_errors.cannot_answer("key") from None
        base = p.endpoint.rstrip("/") + "/v1"
        if not inference_providers.registry().still_serves(p.provider, p.endpoint):
            raise engine_errors.not_allowed("the engine is no longer in use", "gone")
    else:
        base, key = local_endpoint()
    forbidden = refusal(operational_mode.cached_mode(), base)
    if forbidden:
        raise engine_errors.not_allowed(forbidden, "mode")
    return base, key


def _rule(workspace_id: Optional[str]) -> dict:
    """The administrator's rule for a workspace's requests."""
    try:
        return model_rules.rule_for(workspace_id)
    except model_rules.Unknown as e:
        raise NoPlacement(e.message) from None


def situation(workspace_id: Optional[str] = None) -> Situation:
    """What a decision depends on right now, for a request from this
    workspace. Only memory is read. Raises NoPlacement while the
    administrator's rule, or whether an RPC cluster runs, isn't known."""
    mode = operational_mode.cached_mode()
    return Situation(
        mode=mode,
        registry=inference_providers.registry(),
        queue=queue(),
        policy=router_policy.current(),
        rule=_rule(workspace_id),
        stats=_stats,
        local_models=local_models(),
        local_refusal=nodes_refusal(mode),
        cluster=cluster(),
        computers=node_work.computers.places(),
    )


# What administrators set, by the name that the database announces a change of
# it with (migration 0024).
_SETTINGS = {
    "inference_provider": lambda pool: inference_providers.refresh(pool),
    "router_policy": lambda pool: router_policy.refresh(pool),
    "model_rule": lambda pool: model_rules.refresh(pool),
    "operational_mode": lambda pool: operational_mode.refresh(),
}


async def read_settings(pool, changed: Optional[set[str]] = None) -> None:
    """Read again what administrators set: the registered engines, the
    routing policy, the rules for the models and the operational mode; with
    ``changed``, only those. Never raises; each part says itself what happens
    while it can't be read."""
    for name, read in _SETTINGS.items():
        if changed is None or name in changed:
            await read(pool)


async def refresh(pool) -> None:
    """read_settings(), and the engines' keys. Never raises."""
    await read_settings(pool)
    registry = inference_providers.registry()
    _stats.keep([NODES, CLUSTER, COMPUTERS, *(p["name"] for p in registry.providers)])
    try:
        async with asyncio.timeout(KEYS_WITHIN_SECONDS):
            await inference_providers.warm_keys()
    except TimeoutError:
        _logger.error("reading the inference providers' keys took too long")


async def refresh_loop(pool) -> None:
    """refresh() and ask_nodes(), every REFRESH_SECONDS, until it is
    cancelled. The NODEs' engine is asked here only, so the service starts
    without waiting for it; until then MODEL_NAME says what it has."""
    while True:
        await asyncio.sleep(REFRESH_SECONDS)
        try:
            await refresh(pool)
            await ask_nodes()
        except Exception as e:
            _logger.error("routing data not refreshed: %s", type(e).__name__)


def engine_client(p: Optional[Placement] = None) -> httpx.AsyncClient:
    """The HTTP client for this engine; the computers that answer have one of
    their own (node_work.py). All others share one for the whole service: its
    connections stay open between requests, and nothing a request brings
    stays in it (no cookies are kept). Redirects are not followed, so a key is
    sent to the registered endpoint only."""
    global _client, _client_for
    if p is not None and p.kind == "computers":
        return node_work.client()
    wanted = (asyncio.get_running_loop(), _transport)
    if _client is None or _client.is_closed or _client_for != wanted:
        _client = egress.Client(
            transport=_transport,
            timeout=REQUEST_TIMEOUT,
            limits=LIMITS,
            cookies=http.cookiejar.CookieJar(
                http.cookiejar.DefaultCookiePolicy(allowed_domains=[])
            ),
        )
        _client_for = wanted
    return _client


async def close() -> None:
    """Close the connections to the engines; the service stops."""
    global _client, _client_for
    client, _client, _client_for = _client, None, None
    if client is not None:
        await client.aclose()


# -----------------------------------------------------------------------------
# The supervisor graph
# -----------------------------------------------------------------------------
def nodes_model():
    """The chat client for the NODEs (tools/llm_factory.py), or None when the
    operational mode doesn't allow their address."""
    from tools.llm_factory import get_llm

    return get_llm()


async def chat_model(p: Placement):
    """A chat client for a placement. The key of a registered engine goes
    only into this client, which sends it only to the engine's endpoint."""
    if p.kind == "local":
        llm = nodes_model()
        if not llm:
            raise engine_errors.not_allowed("no local model is available", "none")
        return llm
    from langchain_openai import ChatOpenAI

    base, key = await address(p)
    return ChatOpenAI(
        model=p.model,
        base_url=base,
        api_key=key or "none",
        http_async_client=engine_client(p),
        max_retries=0,
    )


_ROLES = {
    "system": "system",
    "user": "user",
    "human": "user",  # LangChain's names
    "assistant": "assistant",
    "ai": "assistant",
}


def conversation(state: dict) -> list[dict]:
    """What was said up to the question that is to be answered, for a chat
    model: without what the graph has added behind the question, and without
    messages of other kinds (a tool's, or an empty one)."""
    said = []
    for m in state.get("messages") or []:
        role = _ROLES.get(m.get("role") or m.get("type") or "user")
        if role and m.get("content"):
            said.append({"role": role, "content": m["content"]})
    while said and said[-1]["role"] != "user":
        said.pop()
    return said


def text_of(content) -> str:
    """The text of a message; its content may be a list of parts."""
    if isinstance(content, str):
        return content
    parts = [p for p in content or [] if isinstance(p, dict)]
    return "\n".join(p["text"] for p in parts if isinstance(p.get("text"), str))


def _with(llm, model: Optional[str], settings: dict):
    """The chat client, with this model and these settings in place of its
    own."""
    if model is not None and model != getattr(llm, "model_name", None):
        settings = {"model": model, **settings}
    return llm.bind(**settings) if settings else llm


def _tokens(prompt: Any) -> int:
    """About how many tokens a prompt has: a text, or a conversation."""
    if isinstance(prompt, str):
        return estimate_tokens(prompt)
    return sum(estimate_tokens(text_of(m["content"])) for m in prompt)


def look(
    state: dict, prompt: Any = None, *, checking: bool = False
) -> tuple[Plan, Situation]:
    """Where a prompt of the supervisor graph would be answered now; without
    one, the conversation of this state. The model is the one the state
    names, as far as the rule of the state's workspace allows. Raises what
    plan() raises."""
    now = situation(state.get("workspace_id"))
    if checking:
        now = replace(now, rule=dict(model_rules.OPEN))
    if state.get("without_cluster"):  # the supervisor's failover, tier 2
        now = replace(now, cluster=None)
    prompt = conversation(state) if prompt is None else prompt
    decided = plan(
        model=state.get("model"),
        data_class=state.get("data_class"),
        now=now,
        needs=Needs(prompt_tokens=_tokens(prompt)),
        previous=state.get("inference_provider"),
    )
    return decided, now


def own_models() -> list[str]:
    """The models that may answer now with the most protected data (the class
    "network"): those on the organisation's own computers, and on an engine
    that an administrator has cleared for that. Whether people may ask for them
    doesn't matter here."""
    now = replace(situation(), rule=dict(model_rules.OPEN))
    found = []
    for name in sorted(served_models()):
        with contextlib.suppress(NoPlacement):
            plan(model=name, data_class=NETWORK, now=now)
            found.append(name)
    return found


async def ask(
    state: dict,
    prompt: Any,
    settings: Optional[dict] = None,
    *,
    checking: bool = False,
) -> str:
    """The answer to one prompt of the supervisor graph (a text, or a
    conversation), by the first engine of its plan that can give one (look()).
    Every question of the graph and of its agents to a model goes through
    here, so the administrator's rule holds for all of them. ``settings`` go
    with the request; those of the rule come first. ``checking``: the platform
    checks a model, maybe before people may ask for it, so the rule doesn't
    bind it.

    Records in the state the ADR-037 data class, the engine's name (None for
    a NODE) and the model that has answered, never a key. Raises what plan()
    raises, ClusterRecovering when the RPC cluster breaks and no other engine
    has its model, and otherwise the last engine's error when every engine
    tried has failed.
    """
    state["data_class"] = normalise_data_class(state.get("data_class"))
    decided, now = look(state, prompt, checking=checking)
    tries = decided.tries(now.policy)
    settings = {**(settings or {}), **decided.settings}
    back_soon = ""
    for n, p in enumerate(tries, 1):
        _logger.info("placement: %s (%s)", p.public(), p.reason)
        state["inference_provider"] = p.provider
        attempt = _stats.start(p.engine, p.model, decided.size)
        place = queue().slot() if p.kind == "local" else contextlib.nullcontext()
        try:
            llm = _with(await chat_model(p), p.model, settings)
            why = egress.because(
                "inference",
                data_class=state["data_class"],
                by=state.get("principal_id") or "",
                workspace_id=state.get("workspace_id"),
            )
            async with place:
                with why:
                    response = await llm.ainvoke(prompt)
        except Exception as e:
            failure = engine_errors.of_client(e)
            if failure is None:
                raise
            failure.tell(attempt)
            _logger.warning("placement: %s failed (%s)", p.engine, failure.why)
            back_soon = back_soon or lost(p, failure)
            if not failure.elsewhere:
                raise
            if n < len(tries):
                continue
            if back_soon:
                raise ClusterRecovering(back_soon) from e
            raise
        finally:
            attempt.end()
        usage = getattr(response, "usage_metadata", None) or {}
        attempt.answered(usage.get("output_tokens"))
        # Without a model name the engine says which one it has.
        said = getattr(response, "response_metadata", None) or {}
        state["model_used"] = p.model or said.get("model_name")
        return response.content
    raise NoPlacement("no engine was tried")  # not reached: a plan is never empty


def lost(p: Placement, failure: engine_errors.EngineFailure) -> str:
    """What to tell the caller when this failure means that the RPC cluster
    is away for a moment, because it has lost a computer or starts again; else
    "". It isn't away when it has refused the request (too long, for
    example), or needs longer for the answer than anyone waits."""
    if p.kind != "cluster" or not failure.rests or failure.why == "slow":
        return ""
    return (
        f"The computers that run the model {p.model!r} together have lost one of"
        " them, or start again at this moment. Please ask again in about 30"
        " seconds."
    )


async def answer(state: dict) -> dict:
    """Answer a general request, with the conversation before it (ask())."""
    return {"analysis": await ask(state, conversation(state) or "")}
