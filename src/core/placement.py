# =============================================================================
# FILE: src/core/placement.py
# PURPOSE:
#   The AI Router (#250, #435, ADR-045): which engines a request may use,
#   and in which order they are tried. An engine is this Coordinator's NODEs
#   (the local endpoint) or a data-centre engine registered with
#   inference_providers (#180).
#
#   1. What is allowed comes first, and no preference can widen it. An engine
#      may serve a request only if it has the model that was asked for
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
#        c. the registered engines, and NODEs that are free but slower than
#           the target, by the expected time of an answer (engine_stats.py:
#           measured first token, speed, and requests in flight);
#        d. the NODEs when they are busy: the request waits there;
#        e. engines that have just failed and rest, the soonest one first.
#      With nothing left, NoPlacement says why.
#
#   3. The model "auto" stands for the administrator's list, the best model
#      first (router_policy.py). Entries that can't take the request (it has
#      pictures or tools, or is too long) are left out. The first model that
#      can answer within the wait target serves; when none can, the fastest.
#
#   Every place in the order and every engine left out has its reason in
#   words. The administrator's preview (routes/routing.py) shows them for a
#   sample request (ADR-045 decision 9).
#
#   Fast: a decision reads only memory. refresh_loop() keeps the registry,
#   the keys, the routing policy and the operational mode up to date in the
#   background. The connections to the engines are kept open and shared
#   (engine_client()); making a new client costs more time than the decision.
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
import dataclasses
import http.cookiejar
import logging
import math
import os
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

import httpx

import engine_errors
import engine_stats
import inference_providers
import operational_mode
import router_policy

_logger = logging.getLogger(__name__)

DEFAULT_QUEUE_TARGET = 4
DEFAULT_LOCAL_BASE = "http://llama-cpp:8080/v1"
NETWORK = inference_providers.DATA_CLASSES[0]
AUTO = router_policy.AUTO

# The NODEs' name in the measurements, the metrics and the preview. Provider
# names are lower case, so no provider can have it.
NODES = "NODEs"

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


class NoPlacement(Exception):
    """No NODE and no registered engine may serve the request; ``message``
    says why, for the caller, and ``excluded`` lists each engine left out
    with its reason."""

    def __init__(self, message: str, excluded: "tuple[Excluded, ...]" = ()):
        super().__init__(message)
        self.message = message
        self.excluded = tuple(excluded)


class Unsuitable(NoPlacement):
    """No model of the "auto" list can take this request."""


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
    """Which registered engine served each conversation last.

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

    kind: str  # "local" or "provider"
    model: Optional[str]
    reason: str
    provider: Optional[str] = None
    endpoint: Optional[str] = None
    first_token_ms: Optional[int] = None  # expected; None = never measured
    answer_ms: Optional[int] = None  # expected, for an answer of usual length
    # ready    expected to begin within the wait target
    # slow     free, but expected to take longer than that
    # busy     the NODEs have no free place; the request waits for one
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

    @property
    def first(self) -> Placement:
        return self.placements[0]

    def tries(self, policy: dict) -> tuple[Placement, ...]:
        """The engines to try in turn under this policy."""
        most = policy["max_attempts"] if policy["failover"] else 1
        return self.placements[:most]


# The order of the groups in the file header.
_PREVIOUS, _FREE_NODES, _BY_TIME, _BUSY_NODES, _RESTING = range(5)


@dataclass(frozen=True)
class Situation:
    """Everything a decision depends on besides the request itself."""

    mode: str
    registry: inference_providers.Registry
    queue: LocalQueue
    policy: dict = field(default_factory=lambda: dict(router_policy.DEFAULTS))
    stats: engine_stats.EngineStats = field(default_factory=engine_stats.EngineStats)
    # The models the NODEs serve; None: whatever is asked for. The default
    # model is the one they are known to have in that case.
    local_models: Optional[set] = None
    local_default: Optional[str] = None
    # Why the NODEs may not be used at all, or None.
    local_refusal: Optional[str] = None
    jurisdictions: Optional[set] = None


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
        group, by, state = _BUSY_NODES, expected.answer_ms, "busy"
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


def _stays(previous: str, model: str, engines: list[dict], now: Situation) -> bool:
    """Whether a conversation stays at its engine: not when that has more
    than twice as many requests in flight as another one that works. Without
    such a bound, everything that moved to one engine while another was down
    would stay there."""
    here = now.stats.in_flight(previous, model)
    if here < FEW_IN_FLIGHT:
        return True
    others = [
        now.stats.in_flight(p["name"], model)
        for p in engines
        if p["name"] != previous and not now.stats.resting(p["name"], model)
    ]
    return not others or here <= 2 * min(others)


def _engine(
    p: dict,
    model: str,
    size: int,
    previous: Optional[str],
    before_nodes: str,
    now: Situation,
) -> tuple[_Order, Placement]:
    """A registered engine's place in the order. ``before_nodes`` says why
    the NODEs don't go first, if that is so."""
    name = p["name"]
    expected = now.stats.expect(name, model, size)
    rest = now.stats.resting(name, model)
    state = _state(expected, now.policy["wait_target_ms"])
    if rest > 0:
        group, by, state = _RESTING, rest, "resting"
        reason = f"it has just failed; it rests for {math.ceil(rest)} s"
    elif name == previous and state == "ready":
        group, by = _PREVIOUS, 0.0
        reason = "the previous turn's engine"
    else:
        group, by = _BY_TIME, expected.answer_ms
        reason = before_nodes or "a registered engine, after the free NODEs"
    placement = Placement(
        kind="provider",
        model=model,
        reason=reason,
        provider=name,
        endpoint=p["endpoint"],
        first_token_ms=_ms(expected.first_ms),
        answer_ms=_ms(expected.answer_ms),
        state=state,
    )
    return (group, by, now.stats.in_flight(name, model), name), placement


def _for_model(
    model: Optional[str],
    data_class: str,
    size: int,
    previous: Optional[str],
    now: Situation,
) -> tuple[list[Placement], list[Excluded], str]:
    """The engines for one model in the order they are tried, those that may
    not serve it, and why none may when the first list is empty."""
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

    # The NODEs, unless they don't have the model or the mode forbids their
    # address.
    ranked: list[tuple[_Order, Placement]] = []
    if None not in (model, now.local_models) and model not in now.local_models:
        before_nodes = f"no NODE serves model {model!r}"
        excluded.append(Excluded(NODES, model, before_nodes))
    elif now.local_refusal:
        before_nodes = now.local_refusal
        excluded.append(Excluded(NODES, model, before_nodes))
        no_engine = f"{now.local_refusal}; {no_engine}"
    else:
        order, placement, before_nodes = _nodes(model, size, no_engine, now)
        ranked.append((order, placement))

    if previous is not None and not _stays(previous, model, engines, now):
        previous = None
    ranked += [_engine(p, model, size, previous, before_nodes, now) for p in engines]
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
    data_class: str, needs: Needs, size: int, previous: Optional[str], now: Situation
) -> Plan:
    """The plan for the model "auto". The NODEs take part with the models
    they are known to serve, not with any name in the list."""
    if now.local_models is None:
        known = {now.local_default} if now.local_default else set()
        now = dataclasses.replace(now, local_models=known)
    groups: list[list[Placement]] = []
    excluded: list[Excluded] = []
    fits = False
    why_none = ""
    enough = 0  # engines of models that can begin in time
    for entry in now.policy["auto_models"]:
        if enough >= router_policy.ATTEMPTS_MAX:
            break  # no request tries more engines than that
        why = _misfit(entry, needs)
        if why is not None:
            excluded.append(Excluded(None, entry["model"], why))
            continue
        fits = True
        placements, left_out, why = _for_model(
            entry["model"], data_class, size, previous, now
        )
        excluded += left_out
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
        raise NoPlacement(why_none, excluded)
    # The administrator's order for the models that can begin in time; then
    # the others, the fastest first; then those whose engines all rest.
    # sort() keeps the order of equals.
    groups.sort(key=_by_readiness)
    return Plan(tuple(p for g in groups for p in g), tuple(excluded), size)


def plan(
    *,
    model: Optional[str],
    data_class,
    now: Situation,
    needs: Needs = Needs(),
    previous: Optional[str] = None,
) -> Plan:
    """Which engines may serve a request, in the order they are tried; see
    the file header. ``previous`` is the provider that served the previous
    turn, or None. Raises NoPlacement or Unsuitable."""
    data_class = normalise_data_class(data_class)
    model = model or os.environ.get("NETTRADES_DEFAULT_MODEL", "").strip() or None
    size = engine_stats.size_class(needs.prompt_tokens)
    if model == AUTO:
        if now.policy["auto_models"]:
            return _auto(data_class, needs, size, previous, now)
        # No list: the default model, whatever it is.
        model = os.environ.get("NETTRADES_DEFAULT_MODEL", "").strip() or None
        model = None if model == AUTO else model
    placements, excluded, why_none = _for_model(model, data_class, size, previous, now)
    if not placements:
        raise NoPlacement(why_none, excluded)
    return Plan(tuple(placements), tuple(excluded), size)


# -----------------------------------------------------------------------------
# Module state
# -----------------------------------------------------------------------------
_queue: Optional[LocalQueue] = None
_stats = engine_stats.EngineStats()
_conversations = Conversations()
_transport = None  # httpx transport for engine calls; None = the network
_client: Optional[httpx.AsyncClient] = None
_client_for: Optional[tuple] = None  # the event loop and transport it is for


def configure(*, transport=None) -> None:
    """Start with nothing measured. Reads NETTRADES_LOCAL_QUEUE_TARGET, so a
    wrong value stops the start. ``transport`` is for tests."""
    global _queue, _stats, _conversations, _transport
    _queue = LocalQueue.from_env()
    _stats = engine_stats.EngineStats()
    _conversations = Conversations()
    _transport = transport


def queue() -> LocalQueue:
    global _queue
    if _queue is None:
        _queue = LocalQueue.from_env()
    return _queue


def stats() -> engine_stats.EngineStats:
    return _stats


def conversations() -> Conversations:
    return _conversations


def local_models() -> Optional[set]:
    """NETTRADES_LOCAL_MODELS: the models the NODEs serve, comma-separated.
    Unset means the NODEs serve whatever is asked."""
    raw = os.environ.get("NETTRADES_LOCAL_MODELS", "")
    names = {m.strip() for m in raw.split(",") if m.strip()}
    return names or None


def local_default() -> Optional[str]:
    """The model the NODEs are known to serve when no list is set."""
    for variable in ("NETTRADES_DEFAULT_MODEL", "MODEL_NAME"):
        model = os.environ.get(variable, "").strip()
        if model and model != AUTO:
            return model
    return None


def served_models() -> set[str]:
    """The models that something can serve now, as far as is known: the
    NODEs' and those of registered engines that are enabled and tested."""
    default = local_default()
    names = set(local_models() or ({default} if default else ()))
    registry = inference_providers.registry()
    mode = operational_mode.cached_mode()
    if registry.known() and operational_mode.allows(mode, operational_mode.LOCAL):
        names |= registry.models()
    return names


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


async def address(p: Placement) -> tuple[str, Optional[str]]:
    """The base URL (ending in /v1) and the key for a request to this engine,
    to be used at once. Raises EngineFailure when the engine may no longer be
    used, or its key can't be read."""
    if p.kind == "provider":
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


def situation() -> Situation:
    """What a decision depends on right now. Only memory is read."""
    mode = operational_mode.cached_mode()
    return Situation(
        mode=mode,
        registry=inference_providers.registry(),
        queue=queue(),
        policy=router_policy.current(),
        stats=_stats,
        local_models=local_models(),
        local_default=local_default(),
        local_refusal=refusal(mode, local_endpoint()[0]),
    )


async def refresh(pool) -> None:
    """Read again what routing needs: the registered engines, the routing
    policy, the operational mode, and the engines' keys. Never raises; each
    part says itself what happens while it can't be read."""
    await inference_providers.refresh(pool)
    await router_policy.refresh(pool)
    await operational_mode.refresh()
    registry = inference_providers.registry()
    _stats.keep([NODES, *(p["name"] for p in registry.providers)])
    try:
        async with asyncio.timeout(KEYS_WITHIN_SECONDS):
            await inference_providers.warm_keys()
    except TimeoutError:
        _logger.error("reading the inference providers' keys took too long")


async def refresh_loop(pool) -> None:
    """refresh(), every REFRESH_SECONDS, until it is cancelled."""
    while True:
        await asyncio.sleep(REFRESH_SECONDS)
        try:
            await refresh(pool)
        except Exception as e:
            _logger.error("routing data not refreshed: %s", type(e).__name__)


def engine_client() -> httpx.AsyncClient:
    """The HTTP client for the engines. One for the whole service: its
    connections stay open between requests, and nothing a request brings
    stays in it (no cookies are kept). Redirects are not followed, so a key is
    sent to the registered endpoint only."""
    global _client, _client_for
    wanted = (asyncio.get_running_loop(), _transport)
    if _client is None or _client.is_closed or _client_for != wanted:
        _client = httpx.AsyncClient(
            transport=_transport,
            timeout=REQUEST_TIMEOUT,
            limits=LIMITS,
            follow_redirects=False,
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
# The general route of the supervisor graph
# -----------------------------------------------------------------------------
async def chat_model(p: Placement):
    """A chat client for a placement on an engine. The key goes only into
    this client, which sends it only to the engine's endpoint."""
    if p.kind != "provider":
        raise ValueError("chat_model() is for a placement on a registered engine")
    from langchain_openai import ChatOpenAI

    base, key = await address(p)
    return ChatOpenAI(
        model=p.model,
        base_url=base,
        api_key=key,
        http_async_client=engine_client(),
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


async def answer(state: dict, local_llm: Callable[[], object]) -> dict:
    """Answer a general request on the first engine of its plan that can,
    with the conversation before it.

    Records in the state only the ADR-037 data class and the provider's name
    (None for a NODE). Raises NoPlacement when nothing may serve, and the
    last engine's error when every engine tried has failed.
    """
    data_class = normalise_data_class(state.get("data_class"))
    state["data_class"] = data_class
    talk = conversation(state)
    size = sum(estimate_tokens(text_of(m["content"])) for m in talk)
    decided = plan(
        model=state.get("model"),
        data_class=data_class,
        now=situation(),
        needs=Needs(prompt_tokens=size),
        previous=state.get("inference_provider"),
    )
    tries = decided.tries(router_policy.current())
    for n, p in enumerate(tries, 1):
        _logger.info("placement: %s (%s)", p.public(), p.reason)
        state["inference_provider"] = p.provider
        attempt = _stats.start(p.engine, p.model, decided.size)
        try:
            if p.kind == "provider":
                response = await (await chat_model(p)).ainvoke(talk or "")
            else:
                llm = local_llm()
                if not llm:
                    raise engine_errors.not_allowed(
                        "no local model is available", "none"
                    )
                async with queue().slot():
                    response = await llm.ainvoke(talk or "")
        except Exception as e:
            failure = engine_errors.of_client(e)
            if failure is None:
                raise
            failure.tell(attempt)
            _logger.warning("placement: %s failed (%s)", p.engine, failure.why)
            if n == len(tries) or not failure.elsewhere:
                raise
            continue
        finally:
            attempt.end()
        usage = getattr(response, "usage_metadata", None) or {}
        attempt.answered(usage.get("output_tokens"))
        return {"analysis": response.content}
    raise NoPlacement("no engine was tried")  # not reached: a plan is never empty
