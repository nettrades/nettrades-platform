#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# =============================================================================
# NETTRADES.AI - Supervisor Agent
# =============================================================================
# FILE: src/core/supervisor.py
#
# PURPOSE:
#   The supervisor agent is the orchestrator for all LangGraph agents.
#   It routes requests to the appropriate sub-agent based on intent,
#   handles error recovery, and integrates with the self-improving system.
#
# KEY FUNCTIONALITY:
#   1. Intent classification (recruitment, freelance, lead_gen, gpu_management,
#      medical, legal, action, vision, general)
#   2. Medical/legal multi-turn screening with follow-up questions
#   3. Routing to sub-agents (recruitment_agent, freelance_agent, etc.)
#   4. (retired: the Hub-and-Spoke bridge route, removed in #259)
#   5. Self-improving loop integration for continuous learning
#   6. Episode recording for training data
#   7. Post-processing for self-improving loop after routing
#   8. Resolution detection: identifies when user problems are solved
#   9. What happens when the RPC cluster is away: the failover tiers of
#      ADR-007 (_instead_of_the_cluster)
#
#   Which model answers, and on which engine, is the AI Router's decision
#   (placement.py): the administrator's rule, the operational mode and the
#   engines' state count for every question that this graph and its agents
#   ask a model (placement.ask).
#
# INTEGRATION POINTS:
#   - Self-Improving: Records episodes for fine-tuning models
#   - Dynamo: Primary inference for GPU data centre nodes
#   - llama.cpp RPC: Distributed inference for office PCs
#   - Hardware detection: via the health monitor (app.py fills it from
#     nettrades_infra and the NODEs' heartbeats), the RPC cluster's
#     settings (cluster_store) and, when needed, the hardware manifest
#     on disk
#   - Node health: src/core/node_health.py
#
# UPDATES (2026-08-10):
#   - Added resolution detection in post_process
#   - Added track system integration
#   - Enhanced episode recording with full metadata
#
# UPDATES (2026-09-15):
#   - Added hardware-aware routing: the supervisor now checks whether the
#     requested model fits on a Dynamo node, an RPC cluster, or local inference.
#   - Added session-to-backend affinity (KV cache locality). Since #437 it is
#     the router's: the next turn prefers the last turn's engine.
#   - Added drain-and-restart integration: when the health monitor detects
#     that an RPC node has failed, the supervisor drains the affected cluster.
#
# UPDATES (2026-10-01):
#   - FIX: _select_inference_track is now async. The previous version
#     called asyncio.get_event_loop().run_until_complete() from inside an
#     already-running event loop, which raised RuntimeError on every
#     request to a pinned RPC session. The check is now awaited.
#   - FIX: the circuit breaker now only counts ConnectionError, TimeoutError,
#     and asyncio.TimeoutError as failures. ClusterRecovering is a
#     deliberate, transient condition and must not open the breaker and
#     block traffic to Dynamo / local / remote.
# =============================================================================
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). Patent Pending. All rights reserved.
# Licensed under LICENSE.txt (NETTRADES Source-Available License 1.0) and strictly conditioned
# upon compliance with ETHICAL-STATEMENT.md. See also LEGAL/IP-AND-PATENTS.md.
# THE FUTURE OF WORK is a registered trade mark in the United Kingdom (No. UK00004257743) of NETTRADES LIMITED.
# Distributed WITHOUT ANY WARRANTY.

import asyncio
import logging
import os
import time
from typing import Any, Dict, List, Optional

import httpx
from circuitbreaker import CircuitBreaker, CircuitBreakerError
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph import START, StateGraph

# -----------------------------------------------------------------------------
# Import resilience utilities (retry and circuit breaker)
# -----------------------------------------------------------------------------
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

# -----------------------------------------------------------------------------
# Platform modules (RPC clusters, operational mode, placement), the sub-agent
# creators and the node health monitor (src/core/node_health.py)
# -----------------------------------------------------------------------------
import cluster_engine
import cluster_store
import model_rules
import operational_mode
import placement
import rpc_scheduler
from agents.action_agent import create_action_agent
from agents.ask_someone_agent import create_ask_someone_agent
from agents.freelance_agent import create_freelance_agent
from agents.good_answer_agent import create_good_answer_agent
from agents.gpu_management_agent import create_gpu_management_agent
from agents.gpu_marketplace_agent import create_gpu_marketplace_agent
from agents.lead_gen_agent import create_lead_gen_agent
from agents.recruitment_agent import create_recruitment_agent
from agents.vision_agent import create_vision_agent
from node_health import NodeHealth, get_health_monitor
from placement import ClusterRecovering

# -----------------------------------------------------------------------------
# Import self-improving integration (continuous learning)
# -----------------------------------------------------------------------------
from self_improving_integration import EpisodeData, SelfImprovingService

# -----------------------------------------------------------------------------
# Logging setup
# -----------------------------------------------------------------------------
_logger = logging.getLogger(__name__)

# Maximum follow-up rounds for medical/legal screening.
# This prevents infinite loops when the user is not providing enough information.
MAX_FOLLOWUP_ROUNDS = 3

# Default thresholds for hardware-aware routing.
MODEL_SIZE_THRESHOLD_BYTES = 40 * 1024 * 1024 * 1024  # 40 GB
VRAM_HEADROOM_FACTOR = 0.85  # Reserve 15% VRAM

# How long a conversation waits for its RPC cluster when that is started again
# with the computers that are left (failover tier 3).
RPC_REBUILD_TIMEOUT = 20.0


# =============================================================================
# CIRCUIT BREAKER FOR SUPERVISOR INVOCATION
# =============================================================================
class SupervisorCircuitBreaker(CircuitBreaker):
    """Custom circuit breaker for supervisor graph calls."""

    pass


# The breaker must only count *upstream* failures — a real network or
# service failure that suggests the graph invocation is genuinely broken.
#
# ClusterRecovering is a deliberate, transient state: the pinned RPC
# cluster is rebuilding and will be reachable again in tens of seconds.
# If we let it count toward the failure budget, five recovering-RPC
# requests would open the breaker and block EVERY subsequent request —
# including ones that would have routed to Dynamo or local. That defeats
# the whole point of failing loudly on the RPC track: other tracks must
# keep serving traffic while RPC recovers.
_supervisor_breaker = SupervisorCircuitBreaker(
    failure_threshold=5,
    recovery_timeout=30,
    expected_exception=(
        ConnectionError,
        TimeoutError,
        asyncio.TimeoutError,
    ),
)


import threading

# =============================================================================
# ROUTING EVENT LOG (2026-10)
# =============================================================================
# In-memory ring buffer of the last N routing decisions. The Launcher polls
# this to show a live failover timeline. Non-persistent by design: a restart
# clears it, which is what we want — the events are operational, not audit.
#
# Each entry:
#   {"ts": ISO8601, "event": str, "track": str, "detail": str}
#
# Event types emitted:
#   "selected"       - the track of a request, and why
#   "pinned"         - a remote track that the conversation stays on
#   "unpinned"       - the mode no longer allows that track, or a conversation
#                      that was on the RPC cluster goes on elsewhere
#   "failover_tier2" - RPC unreachable, routing to Dynamo
#   "failover_tier3" - partial RPC fallback
#   "failover_tier4" - marketplace fallback
#   "failover_tier5" - external API fallback
#   "failover_tier6" - ClusterRecovering raised
#   "preflight_fail" - only the RPC cluster has the model, and it can't answer
# =============================================================================
from collections import deque
from datetime import datetime, timezone

_ROUTING_EVENTS: "deque[dict]" = deque(maxlen=200)
_ROUTING_LOCK = threading.Lock()


def record_routing_event(event: str, track: str = "", detail: str = "") -> None:
    """Append a routing event to the ring buffer. Thread-safe."""
    with _ROUTING_LOCK:
        _ROUTING_EVENTS.append(
            {
                "ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                "event": event,
                "track": track,
                "detail": detail,
            }
        )


def get_routing_events(limit: int = 100) -> list:
    """Return the most recent routing events, newest last."""
    with _ROUTING_LOCK:
        events = list(_ROUTING_EVENTS)
    return events[-limit:]


# Tracks that send the request out of the organisation, and the
# operational-mode destination each one needs.
_REMOTE_TRACKS = {
    "remote_marketplace": operational_mode.MARKETPLACE,
    "remote_external": operational_mode.EXTERNAL,
}


# -----------------------------------------------------------------------------
# Helper: decide + record in one call.
# -----------------------------------------------------------------------------
# Every `return <track>` inside _select_inference_track becomes a call to
# this helper, so that no return path silently bypasses the ring buffer.
#
# The two VRAM figures are logged on every event so the Launcher's Routing
# tab can show "why did the supervisor pick this track?" without parsing
# the LangGraph container's stdout.
# -----------------------------------------------------------------------------
def _decide(track: str, reason: str, hardware: Dict[str, Any]) -> str:
    record_routing_event(
        "selected",
        track,
        f"{reason} | dynamo_vram={hardware.get('dynamo_vram_mb', 0)}MB "
        f"rpc_vram={hardware.get('rpc_vram_mb', 0)}MB "
        f"rpc_nodes={len(hardware.get('rpc_nodes', []))}",
    )
    return track


# =============================================================================
# RESILIENT INVOCATION WRAPPER
# =============================================================================
async def _remember_the_engine(
    supervisor, state: Dict[str, Any], config: Optional[Dict[str, Any]]
) -> None:
    """The next turn of a conversation is faster on the engine that answered
    the last one, which still holds it in memory. The input of a turn replaces
    what the last one saved, so the engine's name is taken over here; the
    router prefers it as long as it may serve the request (ADR-045 decision
    4)."""
    thread_id = ((config or {}).get("configurable") or {}).get("thread_id")
    remembers = getattr(supervisor, "checkpointer", None) is not None
    if not thread_id or not remembers or state.get("inference_provider"):
        return
    before = (await supervisor.aget_state(config)).values
    if isinstance(before, dict) and before.get("inference_provider"):
        state["inference_provider"] = before["inference_provider"]


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=2, max=10),
    retry=retry_if_exception_type(
        (
            ConnectionError,
            TimeoutError,
            asyncio.TimeoutError,
            httpx.ConnectError,
            httpx.TimeoutException,
            httpx.ReadError,
        )
    ),
    reraise=True,
)
async def invoke_supervisor_with_retry(
    supervisor,
    state: Dict[str, Any],
    config: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Wrapper that adds retries and circuit breaker protection to supervisor.ainvoke.

    Args:
        supervisor: The compiled LangGraph supervisor graph.
        state: The state dictionary to pass to the graph.
        config: Optional config dictionary (e.g., {"configurable": {"thread_id": "..."}}).

    Returns:
        Dict[str, Any]: The result from the supervisor graph.

    Raises:
        CircuitBreakerError: If the circuit breaker is open.
        ClusterRecovering: If only the RPC cluster has the model and it can't
            answer now. This is NOT retried by tenacity — it propagates
            immediately to the caller, which returns 503 + Retry-After to
            the client.
    """

    await _remember_the_engine(supervisor, state, config)

    async def _invoke():
        return await supervisor.ainvoke(state, config=config)

    try:
        result = await _supervisor_breaker.call_async(_invoke)
        return result
    except CircuitBreakerError:
        _logger.error(
            "Circuit breaker is open - supervisor invocation temporarily blocked."
        )
        raise


# =============================================================================
# CREATE SUB-AGENTS
# =============================================================================
# The supervisor uses these sub-agents to handle specific domains.
# Each sub-agent is created by its factory function and returns a compiled
# graph with an .ainvoke() method.
recruitment_agent = create_recruitment_agent()
freelance_agent = create_freelance_agent()
lead_gen_agent = create_lead_gen_agent()
gpu_management_agent = create_gpu_management_agent()
vision_agent = create_vision_agent()
action_agent = create_action_agent()
ask_someone_agent = create_ask_someone_agent()
good_answer_agent = create_good_answer_agent()
gpu_marketplace_agent = create_gpu_marketplace_agent()

_logger.info("All sub-agents loaded successfully")


# =============================================================================
# HARDWARE-AWARE ROUTING HELPERS
# =============================================================================


async def _get_available_hardware(company_id: int) -> Dict[str, Any]:
    """
    Query the available hardware.

    Returns a dict with:
        dynamo_vram_mb  : total VRAM on Dynamo clusters
        rpc_vram_mb     : total VRAM across RPC worker nodes
        rpc_nodes       : list of node ids the health monitor considers healthy
        fallback_policy : the failover settings of the RPC cluster that runs

    The cluster and its settings are the Coordinator's own records in
    nettrades_infra (cluster_store, #24); nothing here calls Odoo. One
    Coordinator is one tenant (ADR-028), so company_id no longer selects
    the cluster; it is kept for callers. When the database can't be read,
    every failover setting stays off, and the operational mode is still
    the outer limit on each one (_select_inference_track).
    """

    result = {
        "dynamo_vram_mb": 0,
        "rpc_vram_mb": 0,
        "rpc_nodes": [],
        "fallback_policy": cluster_store.off_policy(),
    }

    try:
        pool = cluster_store.pool()
    except cluster_store.Unavailable:
        pool = None
        _logger.warning("RPC cluster settings not read: nettrades_infra is not open")
    if pool is not None:
        try:
            _id, result["fallback_policy"] = await cluster_store.failover_policy(pool)
        except Exception as e:
            _logger.warning(
                "RPC cluster settings not read (%s): every failover stays off",
                type(e).__name__,
            )

    monitor = get_health_monitor()
    for node in monitor.get_healthy_nodes_by_role("rpc_worker"):
        result["rpc_nodes"].append(node.node_id)
        if node.vram_total_mb > 0:
            result["rpc_vram_mb"] += node.vram_total_mb
    for node in monitor.get_healthy_nodes_by_role("dynamo_worker"):
        if node.vram_total_mb > 0:
            result["dynamo_vram_mb"] += node.vram_total_mb

    # The health monitor may not hold a dynamo_worker yet (just after a
    # restart, before the inventory is loaded into it); its row in
    # nettrades_infra already gives the VRAM, so Tier 2 is available on the
    # first request.
    if result["dynamo_vram_mb"] == 0 and pool is not None:
        try:
            result["dynamo_vram_mb"] = await cluster_store.active_vram_mb(
                pool, "dynamo_worker"
            )
        except Exception as e:
            _logger.warning("Dynamo worker lookup failed: %s", type(e).__name__)

    return result


def _model_fits_in_vram(model_size_bytes: int, available_vram_mb: int) -> bool:
    """Check whether a model fits in the available VRAM with headroom."""
    if available_vram_mb <= 0:
        return False
    available_bytes = available_vram_mb * 1024 * 1024 * VRAM_HEADROOM_FACTOR
    return model_size_bytes <= available_bytes


async def _select_inference_track(state: dict, hardware: Dict[str, Any]) -> str:
    """
    Which inference track answers this request.

    The model is what the administrator's rule and the request say, and the
    AI Router knows which engine serves it now (placement.look). The track is
    the name of that decision, for the event log and the screens:

      "rpc"      the RPC cluster that the administrator has started
      "dynamo"   the organisation's Dynamo workers, behind the local endpoint
      "local"    this Coordinator's own engine, or a registered one

    When only the RPC cluster has the model and it can't answer, the failover
    tiers decide (_instead_of_the_cluster).
    """
    # Only this decision may leave the cluster out, and only for this turn.
    state.pop("without_cluster", None)

    pinned = state.get("inference_track")
    destination = _REMOTE_TRACKS.get(pinned)
    if destination:
        if operational_mode.allows(hardware.get("operational_mode"), destination):
            if not state.get("_pin_recorded"):
                record_routing_event(
                    "pinned", pinned, f"thread {state.get('thread_id', '?')} pinned"
                )
                state["_pin_recorded"] = True
            return pinned
        # The administrator has since tightened the operational mode.
        record_routing_event(
            "unpinned", pinned, "not allowed by the current operational mode"
        )
        state["inference_track"] = None

    try:
        decided, _now = placement.look(state)
    except ClusterRecovering as e:
        return await _instead_of_the_cluster(state, hardware, e)
    except (placement.NoPlacement, model_rules.NotAllowed) as e:
        return _decide("local", f"nothing may answer: {e.message}", hardware)
    first = decided.first
    if first.kind == "cluster":
        return _decide("rpc", first.reason, hardware)
    if state.get("inference_provider") == cluster_engine.NAME:
        record_routing_event(
            "unpinned", "rpc", f"the conversation goes on with {first.engine}"
        )
    if first.kind == "local" and _model_fits_in_vram(
        state.get("model_size_bytes", 0), hardware.get("dynamo_vram_mb", 0)
    ):
        return _decide("dynamo", "the model fits in the Dynamo workers", hardware)
    return _decide("local", f"{first.engine}: {first.reason}", hardware)


async def _instead_of_the_cluster(
    state: dict, hardware: Dict[str, Any], recovering: ClusterRecovering
) -> str:
    """
    Only the RPC cluster has this request's model, and it can't answer: what
    its failover settings allow instead (ADR-007), in the order of the tiers.

    The operational mode is the outer limit: a setting is used only for a
    destination the mode allows, and a missing mode is 100% Sovereign AI. The
    administrator's rule for the models is one too: Dynamo workers answer
    only when the rule lets their model answer. When nothing helps, the
    request fails, and never silently gets another model.
    """
    policy = hardware.get("fallback_policy") or {}
    mode = hardware.get("operational_mode")
    record_routing_event("preflight_fail", "rpc", recovering.message)
    _logger.warning("RPC cluster: %s Policy: %s", recovering.message, policy)

    if policy.get("allow_dynamo_fallback") and hardware.get("dynamo_vram_mb", 0) > 0:
        # Without the cluster, a request that names no model gets the one
        # that the Dynamo workers have.
        state["without_cluster"] = True
        try:
            placement.look(state)
        except (placement.NoPlacement, model_rules.NotAllowed) as e:
            _logger.info("Failover: Dynamo can't answer: %s", e.message)
            del state["without_cluster"]
        else:
            record_routing_event(
                "failover_tier2", "dynamo", "RPC unreachable, hub fallback"
            )
            return "dynamo"

    # The scheduler starts the cluster again with the computers that are left,
    # if they can hold the model. Wait for it, instead of sending the request
    # to an engine that is still loading.
    if (
        policy.get("allow_rpc_partial_fallback")
        and hardware.get("rpc_nodes")
        and await rpc_scheduler.get_scheduler().ready_within(RPC_REBUILD_TIMEOUT)
    ):
        record_routing_event("failover_tier3", "rpc", "RPC partial rebuild")
        return "rpc"

    if policy.get("allow_marketplace_fallback") and operational_mode.allows(
        mode, operational_mode.MARKETPLACE
    ):
        record_routing_event(
            "failover_tier4",
            "remote_marketplace",
            "RPC unreachable, marketplace fallback",
        )
        return "remote_marketplace"

    if policy.get("allow_external_api_fallback") and operational_mode.allows(
        mode, operational_mode.EXTERNAL
    ):
        record_routing_event(
            "failover_tier5",
            "remote_external",
            f"RPC unreachable, {policy.get('external_api_provider')}",
        )
        return "remote_external"

    record_routing_event(
        "failover_tier6",
        "cluster_recovering",
        "no fallback allowed by the cluster settings and the operational mode"
        f" ({operational_mode.DISPLAY[operational_mode.normalise(mode)]})",
    )
    raise recovering


async def _on_rpc_node_failure(node: NodeHealth) -> None:
    """
    Callback fired by the health monitor when an RPC node becomes unhealthy.
    The scheduler starts the running cluster again without it, if the node
    is one of its computers. It looks every few seconds anyway; this only
    makes it look at once.
    """
    _logger.warning(f"RPC node {node.node_id} ({node.hostname}) failed")
    try:
        await rpc_scheduler.get_scheduler().keep()
    except Exception as e:
        _logger.error("RPC cluster not looked after: %s", type(e).__name__)


# Register the callback with the global health monitor.
try:
    get_health_monitor().on_node_unhealthy(_on_rpc_node_failure)
except Exception as e:
    _logger.warning(f"Could not register drain-and-restart callback: {e}")


# =============================================================================
# NODE 2: CLASSIFY INTENT
# =============================================================================
# What a message can be about, in the words of the prompt: route() sends each
# topic to its agent. "general" comes first and takes everything else, because
# a small model that isn't told so sends ordinary questions to an agent.
TOPICS = {
    "general": "any other question or task, such as knowledge, writing, "
    "translating, computing, code, planning, greetings",
    "recruitment": "find or rank applicants for a job",
    "freelance": "find a freelancer for a project",
    "lead_gen": "collect sales leads",
    "gpu_management": "the state of this organisation's computers and graphics cards",
    "gpu_marketplace": "rent or offer a GPU",
    "medical": "somebody's own symptoms or treatment",
    "legal": "somebody's own legal case",
    "action": "move a robot",
    "ask_someone": "the person asks for a human expert",
    "good_answer": "the person praises an answer or wants it marked as good",
}

# A message is sorted by its beginning and its end: a long text would
# otherwise be read twice, here and for the answer.
TOPIC_CHARACTERS = 500

# For a step that needs a few words on the way to the answer. A model that
# thinks first would let the person wait for them, a small one for minutes.
# The limit is for the models that always think.
FEW_WORDS = {
    "max_tokens": 512,
    "extra_body": {"chat_template_kwargs": {"enable_thinking": False}},
}


def _topic_prompt(message: str) -> str:
    if len(message) > 2 * TOPIC_CHARACTERS:
        message = f"{message[:TOPIC_CHARACTERS]} ... {message[-TOPIC_CHARACTERS:]}"
    topics = "\n".join(f"{name}: {about}" for name, about in TOPICS.items())
    return (
        f"Sort this message by topic. The topics:\n{topics}\n\n"
        f'Message:\n"""\n{message}\n"""\n\n'
        "If no topic clearly fits, it is general. "
        "Reply with the topic's name only."
    )


def _topic(reply: str) -> str:
    """The topic that the model has named. Anything else counts as general:
    a sentence about the topics isn't an answer."""
    word = reply.strip().strip("\"'`*.:").lower()
    return word if word in TOPICS else "general"


async def classify(state: dict) -> dict:
    """
    Classify the user's intent.

    This node:
    1. Extracts the last user message from the state
    2. Checks if an image was uploaded (for vision agent)
    3. Constructs a prompt for intent classification
    4. Asks the model that the request gets (placement.ask)
    5. Stores the intent and initialises followup_count in the state

    The possible intents are:
    - recruitment: job recruitment and candidate search
    - freelance: freelance project matching
    - lead_gen: lead generation from external feeds
    - gpu_management: GPU cluster management
    - medical: medical consultation (requires screening)
    - legal: legal consultation (requires screening)
    - action: robotic action control (VLA)
    - ask_someone, good_answer: a human expert is wanted, or an answer praised
    - gpu_marketplace: renting or offering a GPU
    - vision: image analysis (VLM), only for a message with an image
    - general: general conversation (fallback)

    If an image is present in state, route directly to 'vision' without
    calling the LLM.

    Returns:
        dict: Updated state with 'intent' and 'followup_count' keys.
    """
    # The question: the last thing the person has said. state["messages"]
    # holds the whole conversation, as the caller sent it.
    talk = placement.conversation(state)
    user_msg = placement.text_of(talk[-1]["content"]) if talk else ""

    # Check if an image was uploaded (from the chat UI via base64 encoding)
    has_image = bool(state.get("image_base64", ""))

    # If an image is present, route directly to the vision agent without classification
    if has_image:
        state["intent"] = "vision"
        state["followup_count"] = 0
        _logger.info("Image detected - routing to vision agent")
        return state

    # -------------------------------------------------------------------------
    # Deterministic keyword override.
    #
    # Small instruction-tuned models (DeepSeek-R1-Distill-Qwen-7B in
    # particular) frequently misclassify short questions. We observed
    # "do you have access to odoo" being classified as "good_answer"
    # because the model's embeddings put "access" close to "answer" and
    # the classifier picked the wrong side of that boundary.
    #
    # A small keyword table makes the demo deterministic without
    # narrowing the model's overall ability: if no override matches, the
    # LLM classifier runs exactly as before. This is the same pattern
    # production systems use — ML classifiers are advisory, and a short
    # deterministic rule set sits in front of them for cases where
    # misclassification is known and costly.
    # -------------------------------------------------------------------------
    user_lower = user_msg.lower()
    _KEYWORD_OVERRIDES = (
        # (keywords, intent) — first match wins. Order is deliberate:
        # more specific phrases first, broader ones last.
        (("what model", "who are you", "your name", "who built you"), "general"),
        (("ask someone", "ask_someone", "human expert"), "ask_someone"),
        (("good answer", "mark good", "upvote answer"), "good_answer"),
        (("gpu marketplace", "rent gpu", "book gpu", "buy gpu"), "gpu_marketplace"),
        (
            ("gpu cluster", "gpu node", "cluster status", "cluster health"),
            "gpu_management",
        ),
        (("odoo",), "gpu_management"),
        (("recruit", "hiring", "candidate"), "recruitment"),
        (("freelancer", "freelance project"), "freelance"),
        (("lead generation", "lead gen", "sales lead"), "lead_gen"),
    )
    for keywords, override_intent in _KEYWORD_OVERRIDES:
        if any(kw in user_lower for kw in keywords):
            state["intent"] = override_intent
            state["followup_count"] = 0
            state["screening_done"] = True
            _logger.info(
                f"Keyword override: {override_intent} " f"(matched one of {keywords})"
            )
            return state

    # With a copy of the state: where this step ran is not where the answer
    # comes from.
    try:
        reply = await placement.ask(dict(state), _topic_prompt(user_msg), FEW_WORDS)
        state["intent"] = _topic(reply)
        _logger.info("Classified intent: %s", state["intent"])
    except ClusterRecovering:
        raise  # the answer would fail as well: say so now
    except Exception as e:
        _logger.error(f"Intent classification failed: {e}")
        state["intent"] = "general"

    # Initialise follow-up count for medical/legal screening
    state["followup_count"] = 0
    state["screening_done"] = False
    return state


# =============================================================================
# NODE 3: MEDICAL SCREENING
# =============================================================================
# What an answer to such a question depends on, for the prompt.
_MAY_BE_MISSING = {
    "medical": "other illnesses, medicines they take, their age, a pregnancy",
    "legal": "the country, and what was agreed in writing",
}


def _screening_prompt(intent: str, talk: list) -> str:
    said = "\n".join(
        f"{'assistant' if m['role'] == 'assistant' else 'person'}: "
        f"{placement.text_of(m['content'])}"
        for m in talk
        if m["role"] != "system"
    )
    return (
        f"Somebody asks an assistant a {intent} question. Before it is "
        "answered: is something missing that the answer depends on, such as "
        f"{_MAY_BE_MISSING[intent]}?\n\nThe conversation:\n{said}\n\n"
        "If something important is missing and the assistant has not asked for "
        "it yet, reply with one short question to the person that asks for all "
        "of it, in their language. In every other case, also when the person "
        "has already replied to such a question, reply with the word "
        "SUFFICIENT only."
    )


async def medical_screening(state: dict) -> dict:
    """
    Ask back before a medical or legal question is answered, when something is
    missing that the answer depends on.

    The question back is the answer of this turn: the graph goes on to its
    end (should_continue_screening), and the person's reply comes with the
    next turn, in the conversation. Then:
    1. Another intent than medical or legal needs no screening.
    2. After MAX_FOLLOWUP_ROUNDS answers in the conversation nobody is asked
       again.
    3. The model says 'SUFFICIENT', or what to ask.

    Returns:
        dict: Updated state with 'screening_done' and possibly a follow-up message.
    """
    intent = state.get("intent", "general")

    # Only screen medical and legal intents
    if intent not in ("medical", "legal"):
        state["screening_done"] = True
        return state

    # Check if we've reached the maximum allowed follow-up rounds
    talk = placement.conversation(state)
    followup_count = sum(m["role"] == "assistant" for m in talk)
    if followup_count >= MAX_FOLLOWUP_ROUNDS:
        state["screening_done"] = True
        _logger.info(f"Maximum follow-up rounds reached ({MAX_FOLLOWUP_ROUNDS})")
        return state

    try:
        reply = await placement.ask(state, _screening_prompt(intent, talk), FEW_WORDS)
        answer = reply.strip()

        if not answer or "SUFFICIENT" in answer.upper():
            # The question is complete; mark screening as done
            state["screening_done"] = True
            _logger.info("Medical screening complete - sufficient information")
        else:
            # More information is needed: this turn's answer is the question
            state["messages"].append({"role": "assistant", "content": answer})
            state["analysis"] = answer
            state["followup_count"] = followup_count + 1
            state["screening_done"] = False
            _logger.info(f"Medical screening follow-up {state['followup_count']}")
    except ClusterRecovering:
        raise
    except Exception as e:
        _logger.error(f"Medical screening failed: {e}")
        # On error, mark screening as done to avoid infinite loops
        state["screening_done"] = True

    return state


# =============================================================================
# NODE 1: BRIDGE ROUTE (hardware-aware)
# =============================================================================
async def bridge_route(state: dict) -> dict:
    """
    Decide which inference track should handle the request, within the
    operational mode. The name is kept for the graph; the retired bridge
    route it once called is gone (#259).
    """
    company_id = state.get("company_id")
    if "model_size_bytes" not in state:
        state["model_size_bytes"] = int(
            os.getenv("MODEL_SIZE_BYTES", str(4 * 1024 * 1024 * 1024))
        )

    # The administrator's operational mode, read once per request. Every
    # decision below that could send the request out of the organisation
    # checks it; an unreadable mode is 100% Sovereign AI.
    mode = await operational_mode.refresh()

    # --- Hardware-aware inference track selection ---
    try:
        hardware = await _get_available_hardware(company_id)
        hardware["operational_mode"] = mode

        track = await _select_inference_track(state, hardware)
        state["inference_track"] = track

        _logger.info(
            f"Selected inference track: {track} "
            f"(dynamo_vram={hardware['dynamo_vram_mb']}MB, "
            f"rpc_vram={hardware['rpc_vram_mb']}MB, "
            f"rpc_nodes={len(hardware['rpc_nodes'])})"
        )
    except ClusterRecovering:
        # Fail loudly, do not downgrade. The invoke route turns this
        # into a 503 with Retry-After so the client UI can show a clear
        # message and a retry button.
        raise
    except httpx.HTTPError as e:
        _logger.error(f"Hardware query failed: {e}")
        raise ClusterRecovering(
            f"Cannot reach the control plane to verify inference " f"capacity: {e}"
        )
    except Exception as e:
        _logger.warning(f"Hardware-aware routing failed, defaulting to local: {e}")
        state["inference_track"] = "local"

    # The request stays on the local tracks chosen above. The retired
    # Hub-and-Spoke bridge no longer exists (#259); remote placement (the
    # marketplace, other providers) is ADR-045's, under the same mode limit.
    state["route_source"] = "local"
    state["bridge_response"] = None
    return state


# =============================================================================
# NODE 4: ROUTE (Dispatch to Sub-Agent)
# =============================================================================
async def route(state: dict) -> dict:
    """
    Route the request to the appropriate sub-agent based on intent.

    This node is the main dispatcher: it calls the sub-agent of the intent.
    A question to a model, here or in a sub-agent, goes to the engine that
    the AI Router chooses for it (placement.ask).

    The mapping of intents to sub-agents is:
    - recruitment -> Recruitment Agent
    - freelance -> Freelance Agent
    - lead_gen -> Lead Gen Agent
    - gpu_management -> GPU Management Agent
    - vision -> Vision Agent
    - action -> Action Agent
    - medical/legal -> General LLM (after screening)
    - general -> General LLM (fallback)

    Returns:
        dict: Updated state with the result from the sub-agent.
    """
    intent = state.get("intent", "general")
    track = state.get("inference_track", "local")

    _logger.info(f"Routing intent: {intent} on track: {track}")

    try:
        # Dispatch to the appropriate sub-agent based on intent
        # The gpu_marketplace check MUST come before the gpu_management check.
        if "marketplace" in intent or ("gpu" in intent and "book" in intent):
            result = await gpu_marketplace_agent.ainvoke(state)
        elif "recruit" in intent:
            result = await recruitment_agent.ainvoke(state)
        elif "freelance" in intent or "project" in intent:
            result = await freelance_agent.ainvoke(state)
        elif "lead" in intent:
            result = await lead_gen_agent.ainvoke(state)
        elif "gpu" in intent or "cluster" in intent:
            result = await gpu_management_agent.ainvoke(state)
        elif "vision" in intent:
            result = await vision_agent.ainvoke(state)
        elif "action" in intent:
            result = await action_agent.ainvoke(state)
        elif "ask" in intent and ("someone" in intent or "expert" in intent):
            result = await ask_someone_agent.ainvoke(state)
        elif "good" in intent and "answer" in intent:
            result = await good_answer_agent.ainvoke(state)
        else:
            # General requests are placed by placement.answer() (#250): on a
            # NODE, on the RPC cluster or on a registered data-centre engine,
            # whichever has the request's model, never on the marketplace or
            # an external API. It records the engine's name, the model and
            # the ADR-037 data class in the state; NoPlacement (nothing may
            # serve) is reported by the handler below, with its reason.
            result = await placement.answer(state)

        # Merge the result into the state.
        #
        # `result` may be None: the sub-agents are StateGraph(dict)
        # graphs whose node functions mutate `state` in place, and
        # LangGraph 1.x returns None from ainvoke when there is no
        # state schema to transform.
        if result:
            state.update(result)
        _logger.info(f"Routing completed for intent: {intent} on track: {track}")

        # If the sub-agent produced no user-facing summary, promote
        # whatever it did produce into `analysis`. The invoke route and
        # the UI both read `analysis` as the answer field, so a missing
        # `analysis` looks like an empty response to the user even when
        # the agent worked correctly.
        if not state.get("analysis"):
            recs = state.get("recommendations")
            if isinstance(recs, dict):
                state["analysis"] = (
                    "GPU cluster recommendations:\n\n"
                    f"• Scaling: {recs.get('scaling', 'N/A')}\n"
                    f"• Maintenance: {recs.get('maintenance', 'N/A')}\n"
                    f"• Optimisation: {recs.get('optimisation', 'N/A')}\n"
                    f"• Priority actions: "
                    f"{', '.join(recs.get('priority_actions', [])) or 'N/A'}"
                )
            elif isinstance(recs, str):
                state["analysis"] = recs
            else:
                # No analysis and no recommendations. Fall back to general LLM.
                try:
                    reply_text = (await placement.answer(state))["analysis"]
                except ClusterRecovering:
                    raise
                except Exception as _e:
                    _logger.warning(f"Fallback LLM call failed: {_e}")
                    reply_text = f"Fallback Error: {_e}"

                state["analysis"] = reply_text

                # CRITICAL: Append to messages so the Web UI sees it
                if "messages" not in state:
                    state["messages"] = []
                state["messages"].append({"role": "assistant", "content": reply_text})

    except ClusterRecovering:
        raise  # the routes answer it with 503 and the time to try again
    except Exception as e:
        _logger.error(f"Routing failed: {e}")
        state["error"] = str(e)
        state["analysis"] = f"An error occurred: {str(e)}"

    return state


# =============================================================================
# NODE 5: POST-PROCESS (Self-Improving Loop Integration)
# =============================================================================
async def post_process(state: dict) -> dict:
    """
    Post-process the response and record for the self-improving loop.

    This node records every interaction episode for the self-improving loop.
    It:
    1. Skips recording if the request was handled remotely (no local data)
    2. Calculates a quality score based on confidence or analysis length
    3. Detects if the problem was resolved based on conversation patterns
    4. Records the episode via SelfImprovingService with full metadata

    The recorded episodes are used to:
    - Build training datasets for fine-tuning
    - Detect edge cases and low-quality responses
    - Trigger the self-improving loop when thresholds are met

    Returns:
        dict: Updated state (unchanged, but episode is recorded asynchronously).

    It also records which inference_track was used, so the loop can
    learn which track works best for which intent.

    """
    intent = state.get("intent", "general")

    # Calculate a quality score (simplified heuristic)
    quality_score = 0.5  # Default
    if "confidence" in state:
        quality_score = state.get("confidence", 0.5)
    elif "analysis" in state:
        # Simple heuristic: longer analysis = higher confidence
        analysis = state.get("analysis", "")
        if len(analysis) > 100:
            quality_score = 0.7
        elif len(analysis) > 50:
            quality_score = 0.5
        else:
            quality_score = 0.3

    # Refuse to record episodes for anonymous requests. They pollute the
    # training dataset under __system__ and are not useful training data.
    partner_id = state.get("user_id")
    if not partner_id:
        _logger.info(
            "Skipping episode recording: no user_id in state. "
            "Anonymous requests are not training data."
        )
        return state

    # =========================================================================
    # NEW: Detect resolution
    # =========================================================================
    thread_id = state.get("thread_id", "")
    resolution_status = None
    conversation = state.get("messages", [])

    if thread_id and conversation:
        self_improving = SelfImprovingService()
        if self_improving.detect_resolution(thread_id, conversation):
            resolution_status = "resolved"
            _logger.info(f"Problem resolved for thread: {thread_id}")
        else:
            resolution_status = "unresolved"

    # =========================================================================
    # NEW: Determine track and data classification
    # =========================================================================
    track = state.get("track", "community")
    data_classification = state.get("data_classification", "public")

    # Auto-classify if not set
    if not state.get("track"):
        intent = state.get("intent", "general")
        regulated_intents = ["medical", "legal", "financial"]
        track = "regulated" if intent in regulated_intents else "community"

    if not state.get("data_classification"):
        if track == "regulated":
            data_classification = "restricted"
        elif "gpu" in intent or "cluster" in intent:
            data_classification = "confidential"
        else:
            data_classification = "public"

    # =========================================================================
    # Record the episode with full metadata
    # =========================================================================
    self_improving = SelfImprovingService()

    try:
        # Get the last user message
        messages = state.get("messages", [])
        input_text = ""
        output_text = state.get("analysis", "")

        if messages:
            last_user_msg = None
            for msg in reversed(messages):
                if msg.get("role") == "user":
                    last_user_msg = msg
                    break
            if last_user_msg:
                input_text = last_user_msg.get("content", "")

        # Create episode data
        episode = EpisodeData(
            partner_id=state.get("user_id", 1),
            field_id=state.get("field_id"),
            input_text=input_text,
            output_text=output_text,
            quality_score=quality_score,
            context_data={
                "intent": intent,
                "route_source": state.get("route_source", "local"),
                "inference_track": state.get("inference_track", "local"),
                # Where placement.ask() ran the request (#250): the
                # engine's name, or None for a NODE, and the ADR-037 class.
                "inference_provider": state.get("inference_provider"),
                "data_class": state.get("data_class"),
                "thread_id": thread_id,
            },
            source="auto",
            track=track,
            data_classification=data_classification,
            is_verified=state.get("is_verified", False),
            resolution_status=resolution_status,
            model_used=state.get("model_used"),
            inference_time_ms=state.get("inference_time_ms"),
            token_count=state.get("token_count"),
        )

        # Record the episode
        episode_id = await self_improving.record_episode(
            intent=intent,
            input_data={"messages": messages, "user_id": state.get("user_id")},
            output_data={"analysis": output_text},
            quality_score=quality_score,
            feedback=state.get("feedback", {}),
            partner_id=state.get("user_id"),
            track=track,
            data_classification=data_classification,
        )

        if episode_id:
            _logger.info(
                f"Episode recorded for self-improving loop "
                f"(intent: {intent}, track: {state.get('inference_track')}, "
                f"quality: {quality_score:.2f}, resolution: {resolution_status})"
                #  f"(intent: {intent}, quality: {quality_score:.2f}, "
                #  f"resolution: {resolution_status}, track: {track})"
            )
        else:
            _logger.warning("Failed to record episode for self-improving")

    except Exception as e:
        _logger.warning(f"Failed to record episode for self-improving: {e}")

    return state


# =============================================================================
# CONDITIONAL EDGE FOR MEDICAL SCREENING
# =============================================================================
def should_continue_screening(state: dict) -> str:
    """
    Determine whether the question can be answered now.

    This conditional edge is used by the LangGraph workflow to decide whether
    to proceed to route (if screening is complete), or to end the turn with
    the question that medical_screening asks the person.

    Args:
        state: The current state dictionary.

    Returns:
        str: 'post_process' to end the turn, or 'route' to proceed.
    """
    if state.get("screening_done", True):
        return "route"
    return "post_process"


# =============================================================================
# BUILD THE WORKFLOW
# =============================================================================
def build_supervisor_workflow():
    """
    Build the complete LangGraph workflow for the supervisor.

    The workflow flow:
    1. bridge_route -> choose the inference track within the operational mode
    2. classify -> classify the user's intent
    3. medical_screening -> asks back before a medical/legal answer, if needed
    4. route -> route to appropriate sub-agent
    5. post_process -> record for self-improving loop

    The track comes first: a request whose RPC cluster is away is told at
    once, before anything else is asked.

    The graph uses a conditional edge from medical_screening to either end the
    turn (a question back) or proceed to route.

    Returns:
        StateGraph: The compiled LangGraph workflow.
    """
    workflow = StateGraph(dict)

    # Add nodes
    workflow.add_node("bridge_route", bridge_route)
    workflow.add_node("classify", classify)
    workflow.add_node("medical_screening", medical_screening)
    workflow.add_node("route", route)
    workflow.add_node("post_process", post_process)

    # Set entry point
    workflow.add_edge(START, "bridge_route")

    # bridge_route -> classify
    workflow.add_edge("bridge_route", "classify")

    # classify -> medical_screening
    workflow.add_edge("classify", "medical_screening")

    # medical_screening conditional: a question back, or done
    workflow.add_conditional_edges(
        "medical_screening",
        should_continue_screening,
        {
            "post_process": "post_process",
            "route": "route",
        },
    )

    # route -> post_process
    workflow.add_edge("route", "post_process")

    # post_process -> END
    workflow.add_edge("post_process", "__end__")

    return workflow


# =============================================================================
# PUBLIC API: build_supervisor (for app.py)
# =============================================================================
def build_supervisor(checkpointer=None):
    """
    Public API for building the supervisor.

    Args:
        checkpointer: Optional checkpointer instance. If provided, it is
                      passed to compile(). If None, the graph is compiled
                      without a checkpointer.

    Returns:
        StateGraph: The compiled supervisor workflow.
    """
    workflow = build_supervisor_workflow()  # this returns an UNCOMPILED StateGraph
    return workflow.compile(checkpointer=checkpointer)


# =============================================================================
# MAIN ENTRY POINT (for testing)
# =============================================================================
if __name__ == "__main__":
    # Simple test to verify the supervisor builds
    print("Building supervisor...")
    supervisor = build_supervisor()
    print("Supervisor built successfully!")
