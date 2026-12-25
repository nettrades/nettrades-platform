# -*- coding: utf-8 -*-
# =============================================================================
# NETTRADES LangGraph Agent - Durable AI Orchestration
# =============================================================================
# FILE: src/core/app.py
#
# PURPOSE:
#   Main entry point for the LangGraph service. It provides a FastAPI
#   application that exposes:
#     - /invoke   - main inference endpoint (authenticated)
#     - /health   - liveness probe for container orchestration
#     - /metrics  - Prometheus metrics endpoint
#     - /assistants - list available assistants (for agent-chat-ui)
#     - /threads  - create a new conversation thread (for agent-chat-ui)
#     - /threads/{thread_id}/state - get thread state (for agent-chat-ui)
#     - /threads/{thread_id}/runs - run a thread (for agent-chat-ui)
#     - /runs     - create a new run and return assistant response
#     - /nodes    - list GPU nodes tracked by the health monitor
#     - /nodes/heartbeat - signed heartbeat from an enrolled NODE
#     - /rpc-clusters  - RPC clusters: their model, computers, start, stop
#
# KEY FEATURES:
#   - Auto-detects inference backend (Dynamo / vLLM / llama.cpp)
#   - Uses a supervisor to dispatch to business sub-agents
#   - Exposes Prometheus metrics for observability
#   - Uses PostgresSaver for durable checkpointing
#   - Stub endpoints for agent-chat-ui compatibility
#
# IMPORTANT FIXES (2026-07-02):
#   1. Authentication Bypass: Now requires LANGGRAPH_API_KEY to be set.
#   2. Removed Dead Code: build_graph() function removed.
#   3. Prompt Injection Monitoring: Sanitises incoming requests.
#   4. Resilience: Retry logic and circuit breaker for supervisor invocation.
#   5. Database Connection: Fixed lifespan to use correct connection type.
#   6. agent-chat-ui Compatibility: Added stub endpoints for /assistants, /threads, etc.
#   7. NEW (2026-07-31): Added /runs endpoint and fixed /threads/{id}/runs.
#   8. FIX (2026-08-01): Pass config with thread_id to supervisor.
#
# ADDITIONS (2026-09-15):
#   9. Health monitor: lifespan now starts and stops the NodeHealthMonitor
#      singleton (src/core/node_health.py). This moves real-time node health
#      tracking out of Odoo cron and into the LangGraph service.
#  10. Node inventory: at startup the service queries Odoo for the list of
#      active GPU nodes and registers each one with the health monitor.
#  11. New endpoints: GET /nodes and GET /nodes/{node_id}/health expose the
#      live health state for debugging and for the Launcher's dashboard.
#
# ADDITIONS (2026-10):
#  12. POST /nodes/heartbeat — inbound signed heartbeat from enrolled NODEs.
#      The push model works behind NAT and for freelancer machines off the
#      network; the previous pull-only model could not reach either.
#  13. Periodic node inventory refresh (every 60s) in the lifespan. Before
#      this, a node added to Odoo after LangGraph started was invisible
#      until the LangGraph container was restarted.
#  14. /nodes and /nodes/{id}/health now expose vram_total_mb, gpu_count,
#      and model_cached. These are needed by the supervisor's
#      _get_available_hardware() to decide whether a model fits on the
#      RPC cluster.
# =============================================================================
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). Patent Pending. All rights reserved.
# Licensed under LICENSE.txt (NETTRADES Source-Available License 1.0) and strictly conditioned
# upon compliance with ETHICAL-STATEMENT.md. See also LEGAL/IP-AND-PATENTS.md.
# THE FUTURE OF WORK is a registered trade mark in the United Kingdom (No. UK00004257743) of NETTRADES LIMITED.
# Distributed WITHOUT ANY WARRANTY.

import asyncio
import json

# =============================================================================
# SECURITY: default-deny auth dependency.
# =============================================================================
import logging
import os
import time
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Annotated, List, Literal, Optional

from dotenv import load_dotenv
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    StringConstraints,
    ValidationError,
)

import application_keys
import cluster_models
import cluster_store
import db
import inference_providers
import model_rules
import node_enrolment
import node_policy
import node_store
import node_tls
import notifications
import operational_mode
import placement
import router_policy
import rpc_scheduler
import tenancy
from identity import access as identity_access
from identity import principals as identity_principals
from identity import tokens as identity_tokens
from middleware import metrics_middleware
from middleware.auth import ServiceKeyAuthMiddleware

# -----------------------------------------------------------------------------
# Node health monitor
# -----------------------------------------------------------------------------
from node_health import get_health_monitor
from odoo_service_user import NOT_CONFIGURED, service_credentials

# -----------------------------------------------------------------------------
# Route modules (preserved from original)
# -----------------------------------------------------------------------------
from routes import (
    assistants_router,
    health_router,
    inference_router,
    invoke_router,
    metrics_router,
    model_rules_router,
    notifications_router,
    routing_router,
    threads_router,
    wireguard_router,
)
from routes.inference import finish_cleanups
from security.prompt_injection import PromptInjectionMiddleware

# -----------------------------------------------------------------------------
# Core imports (preserved from original)
# -----------------------------------------------------------------------------
from supervisor import build_supervisor
from tools.llm_factory import LLMFactory

_logger = logging.getLogger(__name__)
from fastapi import Depends, FastAPI, Header, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

# /health, /ready and /metrics must always be reachable by the container
# orchestrator. Keep in step with middleware/auth.py _public_paths().
PUBLIC_PATHS = {"/health", "/ready", "/metrics"}

from middleware.auth import (  # noqa: E402  (shared with ServiceKeyAuthMiddleware)
    auth_bypassed,
    extract_presented_key,
    key_is_weak,
    key_matches,
)

# Administration routes accept the service key or a Keycloak access token
# (#261, identity/access.py). Reading needs one of READ_ROLES, changing
# needs admin; owner holds every role.
READ_ROLES = ("admin", "operator", "auditor")
_reader = identity_access.require_principal(*READ_ROLES)
_admin = identity_access.require_principal("admin")
_operator = identity_access.require_principal("admin", "operator")


async def require_api_key(request: Request):
    """Per-router defence in depth; same rules as ServiceKeyAuthMiddleware.

    Accepts X-API-Key or Authorization: Bearer (the UI sends Bearer), refuses
    weak/placeholder keys, and honours the explicit dev-only opt-out.
    """
    if request.url.path in PUBLIC_PATHS or auth_bypassed():
        return
    expected = os.environ.get("LANGGRAPH_API_KEY", "")
    presented = extract_presented_key(request.scope.get("headers", []))
    if key_is_weak(expected) or not key_matches(presented, expected):
        raise HTTPException(status_code=401, detail="Unauthorized")


# -----------------------------------------------------------------------------
# Load environment variables (preserved from original)
# -----------------------------------------------------------------------------
load_dotenv()

# =============================================================================
# LOGGING (must be before anything that logs)
# =============================================================================
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
# httpx writes a line for every request it makes, and the engines are asked
# every few seconds, the RPC cluster's every second.
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)


# =============================================================================
# SECURITY VALIDATION (FAIL FAST) — preserved from original
# =============================================================================
if os.getenv("DISABLE_AUTH", "false").lower() == "true":
    logger.critical("DISABLE_AUTH is TRUE – authentication is disabled!")
    logger.critical("This is UNSAFE for production. Set DISABLE_AUTH=false in .env")
    if os.getenv("ENVIRONMENT", "development") == "production":
        raise RuntimeError("DISABLE_AUTH=true is not allowed in production")

if not os.getenv("LANGGRAPH_API_KEY"):
    logger.critical(
        "LANGGRAPH_API_KEY is not set. The /invoke endpoint will not function."
    )
    if os.getenv("ENVIRONMENT", "development") == "production":
        raise RuntimeError("LANGGRAPH_API_KEY must be set in production")

# =============================================================================
# CONFIGURATION (preserved from original)
# =============================================================================

# Database connections: see db.py (issue #23). The checkpoints and
# nettrades_infra databases are reached through connection pools opened in
# the lifespan; Odoo only through odoo-proxy.

# Global dictionary to hold the compiled graph (preserved from original)
ml_models = {}


# =============================================================================
# LOAD NODE INVENTORY INTO THE HEALTH MONITOR
# =============================================================================
async def _copy_odoo_inventory(pool) -> Optional[int]:
    """
    Copy the GPU node inventory from Odoo (gpu.node) into nettrades_infra
    (node_store.upsert_inventory). READ-ONLY for Odoo: nothing is written
    back. Returns the number of nodes copied, or None when Odoo could not be
    read (the Coordinator then keeps the nodes it already has; issue #24).

    NODEs still register through Odoo until NODE enrolment moves to the
    Coordinator (roadmap M2). Odoo is being removed from the Coordinator:
    this copy is switched off with NETTRADES_ODOO_NODE_IMPORT=off (or
    USE_ODOO_PROXY=false), and deleted with the last Odoo dependency.

    Field names are deliberately minimal. `gpu.node` has `id`, `hostname`,
    `endpoint`, `gpus`, `compute_profile`, and `inference_capability`.
    It does **not** have `node_id` or `gpu_pool`. Requesting a field that
    does not exist makes `search_read` raise `Invalid field`, which would
    abort the entire inventory load and leave the `dynamo_worker` invisible
    to the supervisor. That would disable Tier 2 failover.
    """
    try:
        import aiohttp
    except ImportError:
        logger.warning(
            "aiohttp not installed — cannot copy the node inventory from Odoo. "
            "The health monitor uses the nodes saved in nettrades_infra."
        )
        return None

    # Only the scoped service user, never an administrator (#3).
    creds = service_credentials()
    if creds is None:
        logger.warning("Node inventory not copied from Odoo: %s", NOT_CONFIGURED)
        return None
    odoo_user, odoo_password = creds
    odoo_url = os.getenv("ODOO_PROXY_URL", "http://odoo-proxy:8080")
    api_key = os.getenv("ODOO_API_KEY", "")
    odoo_db = os.getenv("ODOO_DB", "odoo")

    payload = {
        "jsonrpc": "2.0",
        "method": "call",
        "params": {
            "service": "object",
            "method": "execute_kw",
            "args": [
                odoo_db,
                odoo_user,
                odoo_password,
                "gpu.node",
                "search_read",
                [[("state", "=", "active")]],
                {
                    "fields": [
                        "id",
                        "hostname",
                        "endpoint",
                        "wireguard_ip",
                        "gpus",
                        "compute_profile",
                        "inference_capability",
                    ]
                },
            ],
        },
        "id": 1,
    }
    headers = {"X-API-Key": api_key, "Content-Type": "application/json"}

    try:
        timeout = aiohttp.ClientTimeout(total=10)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(
                f"{odoo_url}/jsonrpc",
                json=payload,
                headers=headers,
            ) as resp:
                if resp.status != 200:
                    logger.warning(f"Node inventory fetch failed: HTTP {resp.status}")
                    return None
                body = await resp.json()
                if "error" in body:
                    logger.error("Node inventory RPC failed: %s", body["error"])
                    return None
                nodes = body.get("result", [])
                copied = []
                for n in nodes:
                    # Canonical key: the Odoo record id as a string.
                    # This is the same key the heartbeat endpoint uses.
                    node_key = str(n["id"])

                    gpus = n.get("gpus") or []
                    if isinstance(gpus, str):
                        import json as _json

                        try:
                            gpus = _json.loads(gpus)
                        except Exception:
                            gpus = []
                    total_vram_mb = sum(int(g.get("memory_mb") or 0) for g in gpus)

                    profile = n.get("compute_profile") or {}
                    if isinstance(profile, str):
                        import json as _json

                        try:
                            profile = _json.loads(profile)
                        except Exception:
                            profile = {}
                    model_cached = bool(profile.get("model_cached", False))
                    role = n.get("inference_capability") or "rpc_worker"
                    ip = n.get("wireguard_ip") or n.get("endpoint") or ""
                    # Only RPC worker nodes expose rpc_backends. A dynamo_worker
                    # is a single vLLM/OpenAI-compatible HTTP endpoint, not a
                    # set of ggml RPC servers. Building host:port probes for it
                    # produces garbage like "http://host:8001:50052" that
                    # always fails, and it pollutes /nodes for the Launcher.
                    rpc_backends = []
                    if role == "rpc_worker" and ip and "://" not in ip:
                        for i, g in enumerate(gpus):
                            port = int(g.get("rpc_port") or (50052 + i))
                            rpc_backends.append(f"{ip}:{port}")

                    # If this machine has a hub manifest (written by phase-deploy.sh from
                    # scripts/lib/detect.py), use its per-GPU list to override the values
                    # read from gpu.node. The gpu.node record is a snapshot from the last
                    # time configure-hub-for-spokes.sh ran; the manifest is regenerated on
                    # every deploy. For the local node only — a spoke's heartbeat is the
                    # authoritative source for that spoke's hardware.
                    _HUB_MANIFEST = "/app/hub-manifest.json"
                    if os.path.isfile(_HUB_MANIFEST):
                        try:
                            with open(_HUB_MANIFEST) as _f:
                                _manifest = json.load(_f)
                            _m_gpus = _manifest.get("gpus") or []
                            _m_host = _manifest.get("hostname") or ""
                            # Match: this node's hostname matches the manifest hostname,
                            # OR the endpoint points at the local inference container.
                            # A manifest without a "gpus" list ({} when the
                            # installer's hardware detection failed) says nothing.
                            if (
                                isinstance(_manifest, dict)
                                and "gpus" in _manifest
                                and (
                                    (n.get("hostname") == _m_host)
                                    or ("llama-cpp" in (n.get("endpoint") or ""))
                                )
                            ):
                                gpus = _m_gpus
                                total_vram_mb = sum(
                                    int(g.get("memory_mb") or 0) for g in gpus
                                )
                                if _manifest.get("recommended_role"):
                                    role = _manifest["recommended_role"]
                                # Use the manifest's hostname so /nodes shows the
                                # machine's real name rather than whatever the Odoo
                                # record held at last registration. Cosmetic — the
                                # health monitor and supervisor key on node_id, not
                                # hostname — but avoids confusion in the Launcher.
                                if _m_host:
                                    n["hostname"] = _m_host
                                logger.info(
                                    "Hub manifest override: node %s -> %d GPU(s), %d MB",
                                    node_key,
                                    len(gpus),
                                    total_vram_mb,
                                )
                        except Exception as _e:
                            logger.warning("Hub manifest read failed: %s", _e)

                    copied.append(
                        {
                            "node_key": node_key,
                            "hostname": n.get("hostname", "unknown"),
                            "role": role,
                            "endpoint": n.get("endpoint") or "",
                            "wg_ip": n.get("wireguard_ip") or "",
                            "gpus": gpus,
                            "vram_total_mb": total_vram_mb,
                            "gpu_count": len(gpus),
                            "model_cached": model_cached,
                            "rpc_backends": rpc_backends,
                        }
                    )

        count = await node_store.upsert_inventory(pool, copied)
        logger.info(f"Copied {count} nodes from Odoo into nettrades_infra")
        return count
    except Exception as e:
        logger.warning(f"Could not copy the node inventory from Odoo: {e}")
        return None


async def _load_node_inventory_into_monitor(pool=None):
    """
    Fill the health monitor from nettrades_infra, the Coordinator's own
    record of its nodes (issue #24). Odoo's inventory is copied in first
    when Odoo answers; with Odoo stopped, the saved nodes are used as they
    are, so the control plane keeps routing.

    Called once at startup, and then once every 60 seconds by
    _node_inventory_loop().
    """
    pool = pool if pool is not None else _infra_pool()
    if pool is None:
        logger.warning("No nettrades_infra pool: node inventory not loaded")
        return
    if _odoo_node_import_enabled():
        copied = await _copy_odoo_inventory(pool)
        # Log a lost Odoo once, not every minute.
        global _odoo_copy_ok
        if copied is None and _odoo_copy_ok:
            logger.warning(
                "Odoo node inventory unavailable: using the nodes saved in nettrades_infra"
            )
        _odoo_copy_ok = copied is not None
    try:
        rows = await node_store.load_active(pool)
    except Exception as e:
        logger.error("Could not read nodes from nettrades_infra: %s", e)
        return
    monitor = get_health_monitor()
    for r in rows:
        monitor.register_node(
            node_id=r["node_key"],
            hostname=r["hostname"] or r["node_key"],
            role=r["role"],
            endpoint=r["endpoint"] or "",
            vram_total_mb=r["vram_total_mb"],
            gpu_count=r["gpu_count"],
            model_cached=r["model_cached"],
            rpc_backends=r["rpc_backends"] or [],
        )
    logger.info(
        f"Registered {len(rows)} nodes from nettrades_infra with the health monitor"
    )


_odoo_copy_ok = True


def _odoo_node_import_enabled() -> bool:
    """Whether to copy gpu.node from Odoo (transitional; Odoo is leaving)."""
    if os.getenv("NETTRADES_ODOO_NODE_IMPORT", "on").strip().lower() in (
        "off",
        "false",
        "0",
        "no",
    ):
        return False
    return os.getenv("USE_ODOO_PROXY", "true").strip().lower() != "false"


def _infra_pool():
    """The nettrades_infra pool opened by the lifespan, or None before it."""
    pools = getattr(app.state, "db", None)
    return pools.infra if pools is not None else None


# =============================================================================
# PERIODIC NODE INVENTORY REFRESH
# =============================================================================
async def _node_inventory_loop(interval_seconds: int = 60):
    """
    Refresh the health monitor's node list from Odoo every 60 seconds.

    The lifespan calls _load_node_inventory_into_monitor() once directly
    before starting this task. Sleeping first here means the first refresh
    happens 60 s after startup, not 0 s — avoiding a duplicate call 19 ms
    after the lifespan's call.
    """
    while True:
        await asyncio.sleep(interval_seconds)
        try:
            await _load_node_inventory_into_monitor()
        except Exception as e:
            logger.warning(f"Node inventory refresh failed: {e}")


# =============================================================================
# APPLICATION LIFESPAN (Startup / Shutdown)
# =============================================================================
async def _notification_prune_loop(pool, every_seconds: int = 24 * 3600) -> None:
    """Delete notifications older than NETTRADES_NOTIFICATION_DAYS: once at
    start, then daily (#266). A failure is logged and tried again next time."""
    while True:
        try:
            await notifications.prune(pool)
        except Exception as e:
            logger.error("old notifications not deleted: %s", e)
        await asyncio.sleep(every_seconds)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Lifespan context manager - runs on startup and shutdown.

    Startup:
      1. Open the connection pools for nettrades_infra and checkpoints
         (db.py). Fails loudly if a database cannot be reached.
      2. The checkpoints pool uses autocommit, so the checkpointer's
         CREATE INDEX CONCURRENTLY can run.
      3. Create an AsyncPostgresSaver on that pool and call setup() to
         initialise the checkpoint schema.
      4. Build the supervisor graph and attach the checkpointer.
      5. Store the compiled graph in ml_models.
      6. Load node inventory and start the health monitor.
      7. Start the periodic node inventory refresh loop.

    Shutdown:
      Stop the health monitor, cancel the inventory loop, clear ml_models,
      close the pools.
    """
    # Connection pools for the checkpoints and nettrades_infra databases
    # (db.py, issue #23). Neither needs Odoo. Startup fails loudly if a
    # database cannot be reached.
    pools = await db.open_pools()
    app.state.db = pools
    # The operational mode is read from nettrades_infra (issue #185), and so
    # is the rest of the NODEs' policy (issue #184).
    operational_mode.configure(pools.infra)
    node_policy.configure(pools.infra)
    # RPC clusters (#24): the scheduler and the supervisor read them here.
    cluster_store.configure(pools.infra)
    # Data-centre inference providers (#180): their keys are in OpenBao under
    # the provider token; their hosts count as the organisation's own.
    inference_providers.configure(
        inference_providers.OpenBaoCredentialStore.from_env(os.environ)
    )
    # The AI Router (#250, #435): a wrong NETTRADES_LOCAL_QUEUE_TARGET stops
    # the start. What it needs for a decision (the registered engines and
    # their keys, the routing policy, the administrator's rules for the
    # models, the operational mode) is read now and then every few seconds,
    # so that no request waits for it. Until the rules were read once,
    # nothing is answered (#437).
    placement.configure()
    model_rules.expect()
    await placement.refresh(pools.infra)
    # Notifications (#266): the NODE health callbacks write with this pool.
    notifications.configure(pools.infra)
    # This Coordinator's tenant and default workspace (#29, ADR-028), created
    # at first start. A failure is logged, not fatal: nothing needs it yet,
    # and it is created at the next start.
    try:
        await tenancy.ensure_tenant(
            pools.infra, name=os.environ.get("NETTRADES_TENANT_NAME", "")
        )
    except Exception as e:
        logger.error("tenant not created: %s", type(e).__name__)
    # Keycloak sign-in (#261): tokens are checked offline against the
    # realm's keys. Not configured -> service key only. A wrong setting
    # stops the start, so it is noticed.
    app.state.token_verifier = identity_tokens.TokenVerifier.from_env()
    if app.state.token_verifier is None:
        logger.info(
            "sign-in not configured (NETTRADES_OIDC_ISSUER unset): service key only"
        )
    try:
        # The checkpointer shares the checkpoints pool (autocommit, dict rows,
        # no prepared statements: what AsyncPostgresSaver needs from a pool).
        checkpointer = AsyncPostgresSaver(pools.checkpoints)
        await checkpointer.setup()
        logger.info("AsyncPostgresSaver setup complete")

        # LangGraph raised NotImplementedError because the graph's checkpointer does not implement the async interface that ainvoke requires. (Bug in LangGraph)
        # Attach the checkpointer by RECOMPILING the graph with it.
        # Assigning `graph.checkpointer = checkpointer` post-compile
        # does not work: Pregel captures the checkpointer reference at
        # compile time. The correct pattern is to pass it to .compile().

        graph = build_supervisor(checkpointer=checkpointer)
        ml_models["graph"] = graph
        logger.info("Supervisor graph compiled with async checkpointer")

        # Load initial inventory and start the health monitor.
        await _load_node_inventory_into_monitor()
        monitor = get_health_monitor()
        monitor.start()
        logger.info("Node health monitor started")
        # Admins and operators are told when a NODE goes offline and when
        # it is back (#266). Registered once per process.
        notifications.watch_node_health(monitor)
        prune_task = asyncio.create_task(_notification_prune_loop(pools.infra))
        app.state.routing_task = asyncio.create_task(
            placement.refresh_loop(pools.infra)
        )
        # The RPC cluster that the administrator has started (#480): the
        # scheduler keeps it running. It looks once before the first request
        # comes, because the AI Router has to know whether there is one.
        scheduler = rpc_scheduler.begin()
        await scheduler.look()
        app.state.cluster_task = asyncio.create_task(scheduler.keep_running())

        # Start the periodic inventory refresh (every 60 seconds).
        inventory_task = asyncio.create_task(_node_inventory_loop())

        # NODE traffic over TLS with the pinned NODE certificate (#192,
        # node_tls.py). Only when NODE_TLS_DIR holds a server certificate;
        # without it NODEs can enrol from this computer only.
        tls_dir = node_tls.configured_dir()
        if tls_dir is not None:
            port = int(os.getenv("NODE_TLS_PORT", str(node_tls.DEFAULT_PORT)))
            host = os.getenv("NODE_TLS_HOST", "0.0.0.0")
            app.state.node_listener = node_tls.start_node_listener(
                app, tls_dir, host, port
            )
            logger.info("NODE TLS listener on %s:%d", host, port)
        else:
            logger.warning(
                "NODE_TLS_DIR is not set up: NODEs on other computers cannot enrol "
                "or send heartbeats (node_tls.py init)"
            )

        # Store in app state for route access.
        app.state.ml_models = ml_models
        app.state.health_monitor = monitor
        app.state.inventory_task = inventory_task
        app.state.notification_prune_task = prune_task

        yield

    except Exception as e:
        logger.error(f"Lifespan startup failed: {e}")
        raise
    finally:
        # Stop the health monitor before closing the DB.
        try:
            await get_health_monitor().stop()
            logger.info("Node health monitor stopped")
        except Exception as e:
            logger.warning(f"Error stopping health monitor: {e}")

        # Stop the NODE TLS listener before the pools it uses are closed.
        listener = getattr(app.state, "node_listener", None)
        if listener is not None:
            try:
                await node_tls.stop_node_listener(*listener)
            except Exception as e:
                logger.warning(f"Error stopping NODE TLS listener: {e}")

        # Stop reading the routing data and looking after the RPC cluster. Its
        # engine keeps running.
        for name in ("routing_task", "cluster_task"):
            task = getattr(app.state, name, None)
            if task is not None:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

        # Stop deleting old notifications.
        task = getattr(app.state, "notification_prune_task", None)
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

        # Cancel the periodic inventory loop.
        try:
            if hasattr(app.state, "inventory_task"):
                app.state.inventory_task.cancel()
                try:
                    await app.state.inventory_task
                except asyncio.CancelledError:
                    pass
        except Exception as e:
            logger.warning(f"Error stopping inventory loop: {e}")

        # Streamed requests write their records when they end: let the last
        # ones finish before the pools are closed.
        try:
            await finish_cleanups()
        except Exception as e:
            logger.warning(f"Error finishing streamed requests: {e}")

        ml_models.clear()
        operational_mode.configure(None)
        node_policy.configure(None)
        cluster_store.configure(None)
        inference_providers.configure(None)
        router_policy.reset()
        model_rules.reset()
        rpc_scheduler.end()
        placement.configure()
        await placement.close()
        notifications.configure(None)
        operational_mode.set_registered_hosts(set())
        await db.close_pools(pools)
        logger.info("LangGraph agent shutdown complete")


# =============================================================================
# FASTAPI APPLICATION (preserved from original)
# =============================================================================
app = FastAPI(
    title="NETTRADES LangGraph Agent",
    description="AI orchestration service for autonomous enterprise platform",
    version="1.0.0",
    lifespan=lifespan,
)

# Middleware.  Starlette's add_middleware() makes the LAST one added the
# OUTERMOST, so inner -> outer is:
#   PromptInjection (also enforces the 413 body cap) -> ServiceKeyAuth -> metrics -> CORS
# ServiceKeyAuthMiddleware protects EVERY route, including the ones declared
# directly on `app` below (/nodes, /cluster/{id}, /routing/events,
# /rpc-clusters), which a per-router Depends() cannot cover.  The per-router
# dependencies further down stay as defence in depth.
app.add_middleware(PromptInjectionMiddleware)
app.add_middleware(ServiceKeyAuthMiddleware)
app.middleware("http")(metrics_middleware)

# CORS is closed by default.  It was allow_origins=["*"] with credentials, which
# lets any web page script this API from a visitor's browser.  List trusted
# browser origins explicitly in CORS_ALLOW_ORIGINS.
_cors_origins = [
    o.strip() for o in os.getenv("CORS_ALLOW_ORIGINS", "").split(",") if o.strip()
]
if _cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "X-API-Key",
            "X-NETTRADES-Workspace",
        ],
    )

# Public routers — no API key required
app.include_router(health_router)
app.include_router(metrics_router)

# The agent routers callers use: an application key with the "agents" scope
# (#179), or the service key. identity_access.require_access checks the key,
# its scope, its workspace and its quota; the caller is kept on
# request.state.caller for the route.
_agents = identity_access.require_access("agents")
app.include_router(invoke_router, dependencies=[Depends(_agents)])
app.include_router(threads_router, dependencies=[Depends(_agents)])
app.include_router(assistants_router, dependencies=[Depends(_agents)])

# The OpenAI-compatible inference API (#26): each route declares
# require_access with its own scope (inference, models:read).
app.include_router(inference_router)

# WireGuard peers (#265): each route declares require_principal with its
# roles, so a signed-in administrator or operator, or the service key, may
# use them.
app.include_router(wireguard_router)
# Notifications (#266): each route declares require_principal.
app.include_router(notifications_router)
# The AI Router's settings, engines and preview (#435): each route declares
# require_principal, so application keys never reach them.
app.include_router(routing_router)
app.include_router(model_rules_router)


# =============================================================================
# NODE HEALTH ENDPOINTS
# =============================================================================
@app.get("/nodes")
async def list_nodes():
    """
    List every node registered with the health monitor, with its current
    health state and metrics.
    """
    monitor = get_health_monitor()
    return {
        "nodes": [
            {
                "node_id": n.node_id,
                "hostname": n.hostname,
                "role": n.role,
                "endpoint": n.endpoint,
                "is_healthy": n.is_healthy,
                "draining": n.draining,
                "last_heartbeat": (
                    n.last_heartbeat.replace(tzinfo=None).isoformat()
                    if n.last_heartbeat
                    else None
                ),
                "consecutive_failures": n.consecutive_failures,
                "gpu_utilization": n.gpu_utilization,
                "cpu_utilization": n.cpu_utilization,
                # NEW (2026-10): VRAM totals needed by the supervisor.
                "vram_total_mb": n.vram_total_mb,
                "gpu_count": n.gpu_count,
                "model_cached": n.model_cached,
                "rpc_backends": n.rpc_backends,
            }
            for n in monitor._nodes.values()
        ]
    }


@app.get("/nodes/{node_id}/health")
async def get_node_health(node_id: str):
    """Get the health status of a single node by its node_id."""
    monitor = get_health_monitor()
    node = monitor._nodes.get(node_id)
    if not node:
        raise HTTPException(status_code=404, detail=f"Node {node_id} not found")
    return {
        "node_id": node.node_id,
        "hostname": node.hostname,
        "role": node.role,
        "endpoint": node.endpoint,
        "is_healthy": node.is_healthy,
        "draining": node.draining,
        "last_heartbeat": (
            node.last_heartbeat.replace(tzinfo=None).isoformat()
            if node.last_heartbeat
            else None
        ),
        "consecutive_failures": node.consecutive_failures,
        "consecutive_successes": node.consecutive_successes,
        "gpu_utilization": node.gpu_utilization,
        "cpu_utilization": node.cpu_utilization,
        "vram_total_mb": node.vram_total_mb,
        "gpu_count": node.gpu_count,
        "model_cached": node.model_cached,
    }


# =============================================================================
# PUSH HEARTBEAT ENDPOINT (NEW 2026-10)
# =============================================================================
# Spoke agents POST here every 10 seconds with their current VRAM, GPU count,
# utilisation, and model-cached state. This is the primary health signal for
# RPC worker spokes and for freelancer machines behind NAT.
#
# Authentication (issue #162; ADR-047): only the signed form.
# `Authorization: Bearer <JWS>`, a short-lived token signed with the NODE's
# own Ed25519 key (node_enrolment.py). The node is the one named in the
# verified token; a node_id in the body must match it or is refused.
# rpc_backends are kept only on the NODE's recorded worker address. Any
# other token is refused with 401: a NODE that is not enrolled enrols first
# (nettrades-netsvc enrol).
#
# When a machine is being switched off the spoke agent should send "draining": true
# in its heartbeat for 30 seconds before being switched off, therefore the
# supervisor agent in LangGraph on the hub will see the node as "unhealthy"
# during the 30-second grace period and will not sending it  new requests.
# =============================================================================
_heartbeat_throttle = node_store.HeartbeatThrottle()

# Token ids (jti) of signed heartbeats already accepted: each token works once.
_heartbeat_replay = node_enrolment.ReplayCache()

# Enrolled NODEs' credentials, cached so a heartbeat (every ~10 s per NODE)
# does not read the database each time. Only found credentials are cached:
# caching "not found" would let made-up node keys fill the memory. A revoke
# on this process removes the entry at once; on other Coordinator processes
# it takes effect within _CREDENTIAL_CACHE_SECONDS.
_credential_cache: dict[str, tuple[float, dict]] = {}
_CREDENTIAL_CACHE_SECONDS = 30.0


async def _node_credential(pool, node_key: str) -> Optional[dict]:
    """The active credential of `node_key`, through _credential_cache."""
    now = time.monotonic()
    hit = _credential_cache.get(node_key)
    if hit is not None and now - hit[0] < _CREDENTIAL_CACHE_SECONDS:
        return hit[1]
    cred = await node_enrolment.active_credential(pool, node_key)
    if cred is not None:
        _credential_cache[node_key] = (now, cred)
    else:
        _credential_cache.pop(node_key, None)
    return cred


class _HeartbeatRequest(BaseModel):
    # Optional; if given it must equal the node_key in the signed token.
    node_id: Optional[int] = None
    vram_total_mb: int = 0
    gpu_count: int = 0
    gpu_utilization: float = 0.0
    memory_utilization: float = 0.0
    temperature: float = 0.0
    model_cached: bool = False
    timestamp: Optional[str] = None
    rpc_backends: Optional[List[str]] = None
    per_gpu_vram_mb: Optional[List[int]] = None
    draining: bool = False  # draining field


@app.post("/nodes/heartbeat")
async def node_heartbeat(
    req: _HeartbeatRequest,
    request: Request,
    authorization: Optional[str] = Header(None),
):
    """
    Record an inbound heartbeat from a NODE.

    Sent every 10 seconds by enrolled NODEs (the Go daemon's coordlink).
    Updates the in-memory NodeHealth entry for this node. Which node it is
    comes from the verified, signed token (see the section comment above).
    """
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Bearer token",
        )
    _token = authorization.split(" ", 1)[1]

    if not node_enrolment.looks_signed(_token):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Only signed heartbeats are accepted: enrol this NODE "
            "(nettrades-netsvc enrol)",
        )
    _require_node_transport(request)
    node_key, rpc_backends = await _verify_signed_heartbeat(request, req, _token)

    monitor = get_health_monitor()

    monitor.record_heartbeat(
        node_id=node_key,
        hostname="",  # keep existing; register_node set it
        vram_total_mb=req.vram_total_mb,
        gpu_count=req.gpu_count,
        gpu_utilization=req.gpu_utilization,
        memory_utilization=req.memory_utilization,
        temperature=req.temperature,
        model_cached=req.model_cached,
        rpc_backends=rpc_backends,
        per_gpu_vram_mb=req.per_gpu_vram_mb,
        draining=req.draining,  # NEW: Pass the draining flag
    )

    # Save it in nettrades_infra (issue #24), throttled: the first heartbeat,
    # any change, and otherwise at most one a minute per node. A database
    # failure never refuses a heartbeat: the node is alive in memory either
    # way; the failure is logged and /ready reports the database.
    sig = node_store.HeartbeatThrottle.signature(
        req.vram_total_mb,
        req.gpu_count,
        req.model_cached,
        rpc_backends,
        req.draining,
    )
    now = time.monotonic()
    pool = _infra_pool()
    if pool is not None and _heartbeat_throttle.due(node_key, now, sig):
        try:
            await node_store.record_heartbeat(
                pool,
                node_key,
                vram_total_mb=req.vram_total_mb,
                gpu_count=req.gpu_count,
                model_cached=req.model_cached,
                rpc_backends=rpc_backends,
                draining=req.draining,
                metrics={
                    "gpu_utilization": req.gpu_utilization,
                    "memory_utilization": req.memory_utilization,
                    "temperature": req.temperature,
                    "per_gpu_vram_mb": req.per_gpu_vram_mb,
                },
            )
            _heartbeat_throttle.saved(node_key, now, sig)
        except Exception as e:
            logger.error("Could not save the heartbeat of node %s: %s", node_key, e)

    # node_id: the node_key the Coordinator assigned.
    # policy: what the NODE must follow (#184, #185, ADR-045 decision 8),
    # each part read the fail-closed way: an unreadable mode is sovereign,
    # an unreadable API-format policy is every format off.
    return {
        "status": "ok",
        "node_id": node_key,
        "policy": {
            "operational_mode": await operational_mode.refresh(),
            **(await node_policy.for_nodes()),
        },
    }


async def _verify_signed_heartbeat(
    request: Request, req: _HeartbeatRequest, token: str
) -> tuple[str, Optional[List[str]]]:
    """Check a signed heartbeat; return (node_key, rpc_backends to keep).

    Refuses with 401 when the token is not valid for an enrolled, unrevoked
    NODE, and 403 when the body names a different node. Every refusal is
    logged with the reason; the reason is also returned to the caller
    (it reveals nothing about other NODEs).
    """
    pool = _infra_pool()
    if pool is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Node credentials are not available yet",
        )
    # Which key to check with. Nothing in the token is trusted until
    # verify_heartbeat() has checked the signature with that key.
    node_key = node_enrolment.unverified_issuer(token)
    cred = await _node_credential(pool, node_key) if node_key else None
    if cred is None:
        _logger.warning("Rejected signed heartbeat: unknown or revoked node")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unknown or revoked node",
        )
    # The exact bytes the NODE signed (the token holds their SHA-256).
    body = await request.body()
    try:
        node_enrolment.verify_heartbeat(
            token, body, cred["public_key"], node_key, _heartbeat_replay
        )
    except node_enrolment.HeartbeatAuthError as e:
        _logger.warning("Rejected signed heartbeat from %s: %s", node_key, e)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail=str(e)
        ) from None
    if req.node_id is not None and str(req.node_id) != node_key:
        _logger.warning(
            "Rejected signed heartbeat from %s: body names node %s",
            node_key,
            req.node_id,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="node_id does not match the signed token",
        )
    if req.rpc_backends is None:
        return node_key, None
    kept, dropped = node_enrolment.filter_backends(req.rpc_backends, cred["endpoint"])
    if dropped:
        _logger.warning(
            "Node %s: ignored rpc_backends %s (not on its worker address %s)",
            node_key,
            dropped,
            cred["endpoint"],
        )
    return node_key, kept


# =============================================================================
# NODE ENROLMENT (issue #162, ADR-034 decision 9)
# =============================================================================
# How a NODE gets its own credential; the whole flow is described at the top
# of node_enrolment.py.
#
#   POST /nodes/enrolment-tokens   service key, or a signed-in admin or
#                                  operator (#261). Returns a single-use
#                                  token, once; only its hash is stored.
#   GET  /nodes/enrolment-tokens   the same callers (#337). The open tokens
#                                  (?include_closed=true: all), never the
#                                  token itself.
#   POST /nodes/enrolment-tokens/{id}/revoke
#                                  the same callers (#337). An open token
#                                  can no longer be used; 404 if it isn't
#                                  open.
#   POST /nodes/enrol              the token is the authentication
#                                  (middleware/auth.py
#                                  SELF_AUTHENTICATED_PATHS). Records the
#                                  NODE's public key; returns its node_key.
#   POST /nodes/{node_key}/revoke  service key, or a signed-in admin or
#                                  operator (#261). The NODE's signed
#                                  heartbeats are refused from then on.
#
# The service-key routes are protected twice: by ServiceKeyAuthMiddleware,
# like every route, and by their dependency (require_api_key, or
# identity_access.require_principal, which also accepts the service key).
# =============================================================================
class _EnrolmentTokenRequest(BaseModel):
    ttl_seconds: int = node_enrolment.TOKEN_TTL_DEFAULT_SECONDS
    role: str = "rpc_worker"


class _EnrolRequest(BaseModel):
    # Lengths: a token is 43 characters, a public key 43, a hostname at most
    # 253 (DNS). The limits only stop oversized input early.
    token: str = Field(min_length=1, max_length=200)
    public_key: str = Field(min_length=1, max_length=100)
    hostname: str = Field(default="", max_length=253)


def _require_node_transport(request: Request) -> None:
    """403 unless the request came over the NODE TLS listener, or from this
    computer (#192). A NODE elsewhere must use the TLS address, whose
    certificate it pinned at enrolment."""
    if node_tls.came_over_node_tls(request.scope):
        return
    if node_tls.plain_node_request_allowed(
        request.client.host if request.client else None
    ):
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="NODEs connect over TLS: use the Coordinator's NODE address "
        f"(port {node_tls.DEFAULT_PORT} unless changed)",
    )


def _require_infra_pool():
    """The nettrades_infra pool, or 503 while it is not open."""
    pool = _infra_pool()
    if pool is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="nettrades_infra is not available yet",
        )
    return pool


@app.post(
    "/nodes/enrolment-tokens",
    status_code=status.HTTP_201_CREATED,
)
async def create_enrolment_token(
    req: _EnrolmentTokenRequest, caller: identity_access.Caller = Depends(_operator)
):
    """Create a single-use enrolment token for one NODE.

    The token is in this response only; it cannot be read back later.
    """
    pool = _require_infra_pool()
    try:
        issued = await node_enrolment.issue_token(
            pool,
            created_by=caller.changed_by,
            ttl_seconds=req.ttl_seconds,
            role=req.role,
        )
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    token, expires_at = issued["token"], issued["expires_at"]
    # The token is never logged: only which one was made, by whom.
    _logger.info(
        "Enrolment token %s (%s) created by %s, expires %s",
        issued["id"],
        issued["role"],
        caller.changed_by,
        expires_at.isoformat(),
    )
    out = {
        "id": issued["id"],
        "role": issued["role"],
        "token": token,
        "expires_at": expires_at.isoformat(),
    }
    # With NODE TLS set up, also hand out the join token: the token and the
    # NODE authority's certificate in one string, which is what
    # `nettrades-node enrol` takes (#192). ca_pin is the authority's
    # fingerprint, for the administrator to compare with the NODE's.
    tls_dir = node_tls.configured_dir()
    if tls_dir is not None:
        out["ca_pin"] = node_tls.pin_of(tls_dir)
        out["join_token"] = node_tls.join_token(token, node_tls.ca_cert_der(tls_dir))
    return out


def _token_row(row: dict) -> dict:
    return {
        k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in row.items()
    }


@app.get("/nodes/enrolment-tokens")
async def list_enrolment_tokens(
    include_closed: bool = False,
    caller: identity_access.Caller = Depends(_operator),
):
    """The enrolment tokens, newest first: the open ones (not used, expired
    or revoked), or with include_closed=true every one. Never the token,
    which is not stored."""
    pool = _require_infra_pool()
    rows = await node_enrolment.list_tokens(pool, include_closed=include_closed)
    return {"tokens": [_token_row(r) for r in rows]}


@app.post("/nodes/enrolment-tokens/{token_id}/revoke")
async def revoke_enrolment_token(
    token_id: int, caller: identity_access.Caller = Depends(_operator)
):
    """Revoke an open enrolment token, so no NODE can enrol with it; 404 if
    it isn't open. A NODE that already joined is revoked with
    POST /nodes/{node_key}/revoke."""
    pool = _require_infra_pool()
    if not await node_enrolment.revoke_token(
        pool, token_id, revoked_by=caller.changed_by
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No open enrolment token with this id",
        )
    _logger.warning("Enrolment token %s revoked by %s", token_id, caller.changed_by)
    return {"status": "revoked", "id": token_id}


@app.post("/nodes/enrol", status_code=status.HTTP_201_CREATED)
async def enrol_node(req: _EnrolRequest, request: Request):
    """Enrol a NODE with an enrolment token and its Ed25519 public key.

    The worker address recorded for the NODE is the address this request
    comes from (the NODE's WireGuard address when it enrols through the
    tunnel). The NODE cannot choose it. Behind a reverse proxy, uvicorn
    must be started with --proxy-headers and --forwarded-allow-ips set to
    that proxy only, or every NODE would get the proxy's address.
    """
    _require_node_transport(request)
    pool = _require_infra_pool()
    endpoint = request.client.host if request.client else ""
    try:
        node_key = await node_enrolment.enrol(
            pool,
            token=req.token,
            public_key=req.public_key,
            hostname=req.hostname,
            endpoint=endpoint,
        )
    except node_enrolment.EnrolmentError as e:
        _logger.warning("Refused NODE enrolment from %s: %s", endpoint, e)
        raise HTTPException(status_code=e.status, detail=str(e)) from None
    _logger.info(
        "NODE %s enrolled (hostname %r, worker address %s)",
        node_key,
        req.hostname,
        endpoint,
    )
    return {
        "node_key": node_key,
        "endpoint": endpoint,
        # What the NODE needs to sign its heartbeats.
        "audience": node_enrolment.AUDIENCE,
        "heartbeat_token_seconds": node_enrolment.HEARTBEAT_TOKEN_SECONDS,
    }


# =============================================================================
# OPERATIONAL MODE (issue #185, ADR-045 decision 8)
# =============================================================================
#   GET /operational-mode   the mode in force: {mode, name, allows,
#                           changed_by, changed_by_name, changed_at,
#                           connected}
#   PUT /operational-mode   {"mode": "sovereign" | "hybrid" | "cloud"}
#                           Stores the mode and a change record in one
#                           transaction. 503 if it could not be saved; the
#                           response then names the mode still in force.
#
# For the screens with the three buttons (the Launcher and the admin
# console, #428):
#   - connected lists what is set up outside the organisation, so a screen can
#     say what a looser mode would use before an administrator allows it:
#     {"marketplace": [names], "external": [names]}.
#   - "previous_mode" (optional) is the mode the change was decided on: 409,
#     with the mode in force, when another administrator has changed it since.
#   - "on_behalf_of" (optional, only with the service key) is the name of the
#     person who pressed the button on a screen that uses the service key. The
#     change record then says "service:<name>".
#
# Both need the service key or a signed-in administrator. Step-up sign-in
# (ADR-034) will be added for the change.
# =============================================================================
class _OperationalModeRequest(BaseModel):
    mode: Literal["sovereign", "hybrid", "cloud"]
    previous_mode: Optional[Literal["sovereign", "hybrid", "cloud"]] = None
    on_behalf_of: Optional[
        Annotated[
            str,
            StringConstraints(
                strip_whitespace=True,
                min_length=1,
                max_length=120,
                pattern=r"^[^\x00-\x1f\x7f]+$",
            ),
        ]
    ] = None


async def _changed_by_name(pool, changed_by: str) -> str:
    """The person's name for a screen, or "" when there is none to show."""
    kind, _, name = changed_by.partition(":")
    if kind == "service":
        return name
    if not changed_by.startswith("prn_"):
        return ""
    try:
        person = await tenancy.resolve_principal(pool, changed_by)
    except Exception as e:
        _logger.warning("No name for %s: %s", changed_by, type(e).__name__)
        return ""
    return person["display_name"] if person else ""


async def _mode_body(pool, row: dict) -> dict:
    body = operational_mode.describe(row["mode"])
    body["changed_by"] = row.get("changed_by", "")
    body["changed_by_name"] = await _changed_by_name(pool, body["changed_by"])
    at = row.get("changed_at")
    body["changed_at"] = at.isoformat() if at else None
    engine = LLMFactory().outside_host()
    body["connected"] = {"marketplace": [], "external": [engine] if engine else []}
    return body


@app.get("/operational-mode", dependencies=[Depends(_reader)])
async def get_operational_mode():
    """The operational mode in force. Unreadable means 100% Sovereign AI."""
    pool = _require_infra_pool()
    try:
        row = await operational_mode.read(pool)
    except Exception as e:
        _logger.error("Operational mode unreadable: %s", e)
        row = {"mode": operational_mode.DEFAULT, "changed_by": "", "changed_at": None}
    return await _mode_body(pool, row)


@app.put("/operational-mode")
async def put_operational_mode(
    req: _OperationalModeRequest, caller: identity_access.Caller = Depends(_admin)
):
    """Change the operational mode; the response is the mode now in force."""
    pool = _require_infra_pool()
    changed_by = caller.changed_by
    if req.on_behalf_of is not None:
        if caller.principal_id is not None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="on_behalf_of is for services with the service key",
            )
        changed_by = f"service:{req.on_behalf_of}"

    def problem(code: int, error: str, in_force: str) -> HTTPException:
        return HTTPException(
            status_code=code,
            detail={
                "error": error,
                "mode_in_force": in_force,
                "name": operational_mode.DISPLAY[in_force],
            },
        )

    try:
        row = await operational_mode.set_mode(
            pool, req.mode, changed_by=changed_by, expected=req.previous_mode
        )
    except operational_mode.ModeChanged as e:
        raise problem(
            status.HTTP_409_CONFLICT, "the mode was changed in the meantime", e.in_force
        ) from None
    except Exception as e:
        _logger.error("Operational mode change to %s not saved: %s", req.mode, e)
        raise problem(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "the operational mode change was not saved",
            await operational_mode.refresh(),
        ) from None
    return await _mode_body(pool, row)


# =============================================================================
# NODE POLICY (issue #184, ADR-045 decision 8)
# =============================================================================
#   GET /node-policy   {api_formats: {chat_completions, responses, messages},
#                       mode_lapse_seconds, model_source, changed_by,
#                       changed_at}
#   PUT /node-policy   {api_formats: {...all three...}, mode_lapse_seconds,
#                       model_source}
#                      model_source (#310): internet, catalogue or cache,
#                      where the NODEs may get models.
#                      Stores the policy and a change record in one
#                      transaction; 503 if it could not be saved.
# The NODEs receive it with each heartbeat answer and apply "stricter wins"
# with their local settings. Both need the service key.
# =============================================================================
class _APIFormats(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    chat_completions: bool
    responses: bool
    messages: bool


class _NodePolicyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    api_formats: _APIFormats
    mode_lapse_seconds: int = Field(ge=node_policy.LAPSE_MIN, le=node_policy.LAPSE_MAX)
    model_source: Literal["internet", "catalogue", "cache"]


def _node_policy_body(p: dict) -> dict:
    at = p.get("changed_at")
    return {
        "api_formats": p["api_formats"],
        "mode_lapse_seconds": p["mode_lapse_seconds"],
        "model_source": p["model_source"],
        "changed_by": p.get("changed_by", ""),
        "changed_at": at.isoformat() if at else None,
    }


@app.get("/node-policy", dependencies=[Depends(_reader)])
async def get_node_policy():
    """The NODEs' policy. 503 if it can't be read (the NODEs then get every
    API format off)."""
    pool = _require_infra_pool()
    try:
        return _node_policy_body(await node_policy.read(pool))
    except Exception as e:
        _logger.error("NODE policy unreadable: %s", e)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "the NODE policy can't be read"},
        ) from None


@app.put("/node-policy")
async def put_node_policy(
    req: _NodePolicyRequest, caller: identity_access.Caller = Depends(_admin)
):
    """Change the NODEs' policy; it reaches each NODE with its next heartbeat."""
    pool = _require_infra_pool()
    try:
        row = await node_policy.set_policy(
            pool, req.model_dump(), changed_by=caller.changed_by
        )
    except Exception as e:
        _logger.error("NODE policy change not saved: %s", e)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "the NODE policy change was not saved"},
        ) from None
    return _node_policy_body(row)


# =============================================================================
# INFERENCE PROVIDERS (issue #180, ADR-045 decision 1)
# =============================================================================
#   GET    /inference-providers               the providers (never their keys)
#   POST   /inference-providers               register: {name, kind, endpoint,
#                                             models: [{name, identity}],
#                                             data_class_ceiling, jurisdiction,
#                                             api_key}. 201; 422 if a check
#                                             fails (an endpoint that answers
#                                             without a key, or with a made-up
#                                             one, is refused); 409 if the name
#                                             is taken.
#   POST   /inference-providers/{name}/test   auth, model list, one completion
#   POST   /inference-providers/{name}/enable | /disable
#   DELETE /inference-providers/{name}        the provider, then its key
# All need the service key, and answer 503 while OpenBao's provider token is
# not configured. The key goes to OpenBao and never into the database or logs.
# =============================================================================
class _ProviderModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str
    identity: str


class _ProviderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str
    kind: str
    endpoint: str
    models: list[_ProviderModel]
    data_class_ceiling: str
    jurisdiction: str
    api_key: SecretStr


def _provider_store():
    s = inference_providers.store()
    if s is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "OpenBao's provider token is not configured"},
        )
    return s


def _provider_error(e: Exception) -> HTTPException:
    """The HTTP answer for a provider error; the message never holds a key."""
    ip = inference_providers
    code = {
        ip.Invalid: status.HTTP_422_UNPROCESSABLE_ENTITY,
        ip.Refused: status.HTTP_422_UNPROCESSABLE_ENTITY,
        ip.Exists: status.HTTP_409_CONFLICT,
        ip.NotFound: status.HTTP_404_NOT_FOUND,
        ip.CredentialStoreError: status.HTTP_503_SERVICE_UNAVAILABLE,
    }.get(type(e))
    if code is None:
        _logger.error("inference provider change not saved: %s", type(e).__name__)
        return HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "the change was not saved"},
        )
    return HTTPException(status_code=code, detail={"error": str(e)})


@app.get("/inference-providers", dependencies=[Depends(_reader)])
async def list_inference_providers():
    pool = _require_infra_pool()
    try:
        return {"providers": await inference_providers.list_providers(pool)}
    except Exception as e:
        raise _provider_error(e) from None


@app.post(
    "/inference-providers",
    status_code=status.HTTP_201_CREATED,
)
async def register_inference_provider(
    request: Request, caller: identity_access.Caller = Depends(_admin)
):
    # Validated here, not by FastAPI: its 422 answer would echo the body,
    # and the body holds the provider's API key.
    try:
        req = _ProviderRequest.model_validate(await request.json())
    except ValidationError as e:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "error": "the provider is not valid",
                "fields": e.errors(
                    include_input=False, include_url=False, include_context=False
                ),
            },
        ) from None
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"error": "the body must be JSON"},
        ) from None
    pool = _require_infra_pool()
    store = _provider_store()
    spec = req.model_dump(exclude={"api_key"})
    try:
        return await inference_providers.register(
            pool,
            store,
            spec,
            req.api_key.get_secret_value(),
            changed_by=caller.changed_by,
            transport=inference_providers.transport(),
        )
    except Exception as e:
        raise _provider_error(e) from None


@app.post("/inference-providers/{name}/test")
async def test_inference_provider(
    name: str, caller: identity_access.Caller = Depends(_operator)
):
    pool = _require_infra_pool()
    store = _provider_store()
    try:
        return await inference_providers.test(
            pool,
            store,
            name,
            changed_by=caller.changed_by,
            transport=inference_providers.transport(),
        )
    except Exception as e:
        raise _provider_error(e) from None


async def _set_provider_enabled(name: str, enabled: bool, changed_by: str):
    pool = _require_infra_pool()
    try:
        return await inference_providers.set_enabled(
            pool, name, enabled, changed_by=changed_by
        )
    except Exception as e:
        raise _provider_error(e) from None


@app.post("/inference-providers/{name}/enable")
async def enable_inference_provider(
    name: str, caller: identity_access.Caller = Depends(_admin)
):
    return await _set_provider_enabled(name, True, caller.changed_by)


@app.post("/inference-providers/{name}/disable")
async def disable_inference_provider(
    name: str, caller: identity_access.Caller = Depends(_admin)
):
    return await _set_provider_enabled(name, False, caller.changed_by)


@app.delete("/inference-providers/{name}")
async def remove_inference_provider(
    name: str, caller: identity_access.Caller = Depends(_admin)
):
    pool = _require_infra_pool()
    store = _provider_store()
    try:
        return await inference_providers.remove(
            pool, store, name, changed_by=caller.changed_by
        )
    except Exception as e:
        raise _provider_error(e) from None


@app.post("/nodes/{node_key}/revoke")
async def revoke_node(
    node_key: str, caller: identity_access.Caller = Depends(_operator)
):
    """Revoke one NODE's credential; 404 if it has none or is already revoked."""
    pool = _require_infra_pool()
    revoked = await node_enrolment.revoke(pool, node_key)
    # Forget it here at once, and stop routing work to it.
    _credential_cache.pop(node_key, None)
    if not revoked:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No active credential for this node",
        )
    get_health_monitor().unregister_node(node_key)
    _logger.warning("NODE %s revoked by %s", node_key, caller.changed_by)
    return {"status": "revoked", "node_key": node_key}


# =============================================================================
# IDENTITY (issue #261, ADR-034)
# =============================================================================
#   GET    /identity/me                       the signed-in principal: ID,
#                                             name, roles, workspaces. 403 for
#                                             the service key (no principal).
#   GET    /identity/invitations              open invitations (admin)
#   POST   /identity/invitations              {email, role, days?} -> 201
#                                             (admin). Replaces an open
#                                             invitation for the same address.
#   DELETE /identity/invitations/{id}         revoke an open one -> 204, or 404
# An invited person signs in through Keycloak; their first request with a
# verified e-mail address that matches uses the invitation (identity/
# principals.py). There is no automatic sign-up.
# =============================================================================
class _InvitationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    email: str = Field(min_length=3, max_length=320)
    role: Literal[
        "owner", "admin", "operator", "developer", "reviewer", "member", "auditor"
    ]
    days: int = Field(
        default=identity_principals.INVITATION_DAYS,
        ge=1,
        le=identity_principals.MAX_INVITATION_DAYS,
    )


def _invitation_body(row: dict) -> dict:
    return {
        k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in row.items()
    }


@app.get("/identity/me")
async def identity_me(
    request: Request,
    caller: identity_access.Caller = Depends(identity_access.require_principal()),
):
    if caller.principal_id is None:
        raise HTTPException(status_code=403, detail="no principal: sign in to use this")
    p = await tenancy.resolve_principal(_require_infra_pool(), caller.principal_id)
    if p is None:
        raise HTTPException(status_code=401, detail="Unauthorized")
    return p


@app.get("/identity/invitations")
async def list_invitations(caller: identity_access.Caller = Depends(_admin)):
    rows = await identity_principals.list_invitations(_require_infra_pool())
    return [_invitation_body(r) for r in rows]


@app.post("/identity/invitations", status_code=status.HTTP_201_CREATED)
async def create_invitation(
    req: _InvitationRequest, caller: identity_access.Caller = Depends(_admin)
):
    # Only an owner may invite another owner.
    if (
        req.role == "owner"
        and "owner" not in caller.roles
        and caller.kind == "principal"
    ):
        raise HTTPException(status_code=403, detail="only an owner may invite an owner")
    try:
        row = await identity_principals.create_invitation(
            _require_infra_pool(),
            req.email,
            req.role,
            invited_by=caller.changed_by,
            days=req.days,
        )
    except tenancy.Invalid as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    _logger.info("invitation %s created by %s", row["invitation_id"], caller.changed_by)
    return _invitation_body(row)


@app.delete(
    "/identity/invitations/{invitation_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def revoke_invitation(
    invitation_id: str, caller: identity_access.Caller = Depends(_admin)
):
    try:
        await identity_principals.revoke_invitation(
            _require_infra_pool(), invitation_id, revoked_by=caller.changed_by
        )
    except (tenancy.NotFound, tenancy.Invalid):
        raise HTTPException(status_code=404, detail="no open invitation") from None


# =============================================================================
# APPLICATION KEYS (#179, ADR-044)
# =============================================================================
# Keys for the public API (application_keys.py). Managing them needs a
# signed-in principal or the service key, never an application key
# (require_principal refuses one with 403).
#
#   POST /application-keys               make a key; the key is in this answer
#                                        only, and is never shown again
#   GET  /application-keys               the caller's keys; an administrator
#                                        or auditor sees every key
#   POST /application-keys/{id}/revoke   the key's owner or an administrator
#
# A person makes keys for themselves. A key for a machine belongs to a
# service account, made by an administrator (principal_id names it).
# =============================================================================
_signed_in = identity_access.require_principal()


class _ApplicationKeyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str = Field(min_length=1, max_length=application_keys.MAX_NAME)
    scopes: list[Literal["inference", "models:read", "agents", "review"]] = Field(
        min_length=1, max_length=4
    )
    workspace_id: Optional[str] = None
    principal_id: Optional[str] = None
    expires_in_days: Optional[int] = Field(
        default=None, ge=1, le=application_keys.MAX_DAYS
    )
    quota_per_minute: Optional[int] = Field(
        default=None, ge=1, le=application_keys.MAX_PER_MINUTE
    )
    quota_per_day: Optional[int] = Field(
        default=None, ge=1, le=application_keys.MAX_PER_DAY
    )


class _RevokeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    reason: str = Field(default="", max_length=500)


def _administers_keys(caller: identity_access.Caller) -> bool:
    """The service key, the development opt-out, or an administrator."""
    return caller.kind != "principal" or identity_access.has_role(
        caller.roles, ("admin",)
    )


@app.post("/application-keys", status_code=status.HTTP_201_CREATED)
async def create_application_key(
    req: _ApplicationKeyRequest,
    caller: identity_access.Caller = Depends(_signed_in),
):
    pool = _require_infra_pool()
    owner = req.principal_id or caller.principal_id
    if owner is None:
        raise HTTPException(
            status_code=422,
            detail="principal_id is needed: name the service account the key is for",
        )
    if owner != caller.principal_id:
        # Only an administrator makes a key for someone else, and only for a
        # service account: a person's key is made by that person.
        if not _administers_keys(caller):
            raise HTTPException(
                status_code=403, detail="only an administrator makes keys for others"
            )
        try:
            target = await tenancy.resolve_principal(pool, owner)
        except tenancy.Invalid as e:
            raise HTTPException(status_code=422, detail=str(e)) from None
        if target is None:
            raise HTTPException(status_code=404, detail=f"no principal {owner}")
        if target["kind"] != "service_account":
            raise HTTPException(
                status_code=403,
                detail="a key for a person is made by that person; keys for "
                "machines belong to a service account",
            )
    try:
        key, record = await application_keys.create(
            pool,
            principal_id=owner,
            workspace_id=req.workspace_id,
            name=req.name,
            scopes=list(req.scopes),
            expires_in_days=req.expires_in_days,
            quota_per_minute=req.quota_per_minute,
            quota_per_day=req.quota_per_day,
            created_by=caller.changed_by,
        )
    except (application_keys.Invalid, tenancy.Invalid) as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    except application_keys.NotFound as e:
        raise HTTPException(status_code=404, detail=str(e)) from None
    body = application_keys.public(record)
    body["key"] = key  # shown once; the Coordinator keeps only its hash
    return JSONResponse(
        status_code=status.HTTP_201_CREATED,
        content=body,
        headers={"Cache-Control": "no-store"},
    )


@app.get("/application-keys")
async def list_application_keys(
    principal_id: Optional[str] = None,
    caller: identity_access.Caller = Depends(_signed_in),
):
    sees_all = _administers_keys(caller) or identity_access.has_role(
        caller.roles, ("auditor",)
    )
    if not sees_all:
        if principal_id not in (None, caller.principal_id):
            raise HTTPException(status_code=403, detail="you can list only your keys")
        principal_id = caller.principal_id
    rows = await application_keys.list_keys(
        _require_infra_pool(), principal_id=principal_id
    )
    return [application_keys.public(r) for r in rows]


@app.post("/application-keys/{key_id}/revoke")
async def revoke_application_key(
    key_id: str,
    req: Optional[_RevokeRequest] = None,
    caller: identity_access.Caller = Depends(_signed_in),
):
    owner = None if _administers_keys(caller) else caller.principal_id
    try:
        row = await application_keys.revoke(
            _require_infra_pool(),
            key_id,
            reason=req.reason if req else "",
            changed_by=caller.changed_by,
            owner=owner,
        )
    except (application_keys.NotFound, tenancy.Invalid):
        raise HTTPException(status_code=404, detail="no such application key") from None
    except application_keys.Invalid as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    return application_keys.public(row)


# =============================================================================
# ROUTING EVENTS ENDPOINT (NEW 2026-10)
# =============================================================================
# Returns the supervisor's recent routing decisions so the Launcher can
# show a live failover timeline. Ring-buffer backed; not persisted.
# =============================================================================
@app.get("/routing/events")
async def routing_events(limit: int = 100):
    """Return the most recent routing events from the supervisor."""
    from supervisor import get_routing_events

    return {"events": get_routing_events(limit)}


# =============================================================================
# RPC CLUSTERS (#24, #480, ADR-024, ADR-043)
# =============================================================================
# The Coordinator's own records in nettrades_infra (cluster_store.py,
# migrations 0012 and 0018). Reading needs a READ_ROLES principal; every
# change, and starting and stopping, needs admin. Each change is kept in
# nettrades_rpc_cluster_change with the caller.
#
#   GET    /rpc-models                   the model files a cluster can run
#   GET    /rpc-clusters                 every cluster, with its computers
#                                        and its engine as they are now
#   POST   /rpc-clusters                 {"name", "model_file", settings...}
#                                        -> 201
#   GET    /rpc-clusters/{id}
#   PATCH  /rpc-clusters/{id}            {"model_file", "model", settings...}
#   PUT    /rpc-clusters/{id}/members    {"node_keys": [...]}
#   POST   /rpc-clusters/{id}/start      run it, or start it again -> 202
#   POST   /rpc-clusters/{id}/stop
#   DELETE /rpc-clusters/{id}            its workers stay, in no cluster
#   GET    /cluster/{id}                 a cluster and the live node state
#                                        (the Launcher's Cluster tab; the
#                                        service key only, as before)
#
# A cluster runs one model, a file of the Coordinator's models folder
# (cluster_models.py). The scheduler (rpc_scheduler.py) starts it, keeps it
# running and follows each change made here. The settings are
# cluster_store.SETTINGS: the failover choices, which the operational mode
# still limits (operational_mode.py), the external API's provider and model,
# and the WireGuard mesh subnet.
# =============================================================================
def _cluster_error(e: Exception) -> HTTPException:
    code = {
        cluster_store.Invalid: status.HTTP_422_UNPROCESSABLE_ENTITY,
        cluster_store.NotFound: status.HTTP_404_NOT_FOUND,
        cluster_store.Conflict: status.HTTP_409_CONFLICT,
        rpc_scheduler.RPCSchedulerError: status.HTTP_409_CONFLICT,
        cluster_store.Unavailable: status.HTTP_503_SERVICE_UNAVAILABLE,
    }.get(type(e))
    if code is None:
        _logger.error("RPC cluster change not saved: %s", type(e).__name__)
        return HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "the change was not saved"},
        )
    return HTTPException(status_code=code, detail={"error": str(e)})


async def _json_object(request: Request) -> dict:
    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"error": "the body must be JSON"},
        ) from None
    if not isinstance(body, dict):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"error": "the body must be a JSON object"},
        )
    return body


async def _rpc_clusters_changed() -> None:
    """The engine follows a change at once. If that fails, the scheduler
    tries again by itself within seconds: the change is saved."""
    try:
        await rpc_scheduler.get_scheduler().keep()
    except Exception as e:
        _logger.error("RPC cluster not looked after: %s", type(e).__name__)


async def _rpc_cluster_now(cluster: dict, *, changed: bool = False) -> dict:
    """A cluster with its computers and its engine as they are now."""
    if changed:
        await _rpc_clusters_changed()
    return await rpc_scheduler.get_scheduler().view(cluster)


@app.get("/rpc-models", dependencies=[Depends(_reader)])
async def list_rpc_models():
    models, unusable = await asyncio.to_thread(cluster_models.files)
    return {"models": [m.public() for m in models], "unusable": unusable}


@app.get("/rpc-clusters", dependencies=[Depends(_reader)])
async def list_rpc_clusters():
    pool = _require_infra_pool()
    try:
        clusters = await cluster_store.list_clusters(pool)
        return {"clusters": [await _rpc_cluster_now(c) for c in clusters]}
    except Exception as e:
        raise _cluster_error(e) from None


@app.post("/rpc-clusters", status_code=status.HTTP_201_CREATED)
async def create_rpc_cluster(
    request: Request, caller: identity_access.Caller = Depends(_admin)
):
    body = await _json_object(request)
    pool = _require_infra_pool()
    try:
        cluster = await cluster_store.create(pool, body, changed_by=caller.changed_by)
        return await _rpc_cluster_now(cluster)
    except Exception as e:
        raise _cluster_error(e) from None


@app.get("/rpc-clusters/{cluster_id}", dependencies=[Depends(_reader)])
async def get_rpc_cluster(cluster_id: int):
    pool = _require_infra_pool()
    try:
        return await _rpc_cluster_now(await cluster_store.get(pool, cluster_id))
    except Exception as e:
        raise _cluster_error(e) from None


@app.patch("/rpc-clusters/{cluster_id}")
async def update_rpc_cluster(
    cluster_id: int,
    request: Request,
    caller: identity_access.Caller = Depends(_admin),
):
    body = await _json_object(request)
    pool = _require_infra_pool()
    try:
        await rpc_scheduler.get_scheduler().check_change(cluster_id, body)
        cluster = await cluster_store.update(
            pool, cluster_id, body, changed_by=caller.changed_by
        )
        return await _rpc_cluster_now(cluster, changed=True)
    except Exception as e:
        raise _cluster_error(e) from None


@app.put("/rpc-clusters/{cluster_id}/members")
async def set_rpc_cluster_members(
    cluster_id: int,
    request: Request,
    caller: identity_access.Caller = Depends(_admin),
):
    body = await _json_object(request)
    if set(body) != {"node_keys"}:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"error": 'the body must be {"node_keys": [...]}'},
        )
    pool = _require_infra_pool()
    try:
        cluster = await cluster_store.set_members(
            pool, cluster_id, body["node_keys"], changed_by=caller.changed_by
        )
        return await _rpc_cluster_now(cluster, changed=True)
    except Exception as e:
        raise _cluster_error(e) from None


@app.post("/rpc-clusters/{cluster_id}/start", status_code=status.HTTP_202_ACCEPTED)
async def start_rpc_cluster(
    cluster_id: int, caller: identity_access.Caller = Depends(_admin)
):
    _require_infra_pool()
    try:
        cluster = await rpc_scheduler.get_scheduler().start(
            cluster_id, changed_by=caller.changed_by
        )
        return await _rpc_cluster_now(cluster)
    except Exception as e:
        raise _cluster_error(e) from None


@app.post("/rpc-clusters/{cluster_id}/stop")
async def stop_rpc_cluster(
    cluster_id: int, caller: identity_access.Caller = Depends(_admin)
):
    _require_infra_pool()
    try:
        cluster = await rpc_scheduler.get_scheduler().stop(
            cluster_id, changed_by=caller.changed_by
        )
        return await _rpc_cluster_now(cluster)
    except Exception as e:
        raise _cluster_error(e) from None


@app.delete("/rpc-clusters/{cluster_id}")
async def delete_rpc_cluster(
    cluster_id: int, caller: identity_access.Caller = Depends(_admin)
):
    pool = _require_infra_pool()
    try:
        cluster = await cluster_store.delete(
            pool, cluster_id, changed_by=caller.changed_by
        )
        await _rpc_clusters_changed()
        return cluster
    except Exception as e:
        raise _cluster_error(e) from None


@app.get("/cluster/{cluster_id}")
async def cluster_state(cluster_id: int):
    """Return the layer assignment and topology for a cluster, with the
    health monitor's live node state."""
    pool = _require_infra_pool()
    try:
        cluster = await _rpc_cluster_now(await cluster_store.get(pool, cluster_id))
    except Exception as e:
        raise _cluster_error(e) from None

    # Attach live node state from the health monitor.
    monitor = get_health_monitor()
    live_nodes = []
    for n in monitor._nodes.values():
        live_nodes.append(
            {
                "node_id": n.node_id,
                "hostname": n.hostname,
                "role": n.role,
                "is_healthy": n.is_healthy,
                "vram_total_mb": n.vram_total_mb,
                "gpu_count": n.gpu_count,
                "model_cached": n.model_cached,
                "rpc_backends": n.rpc_backends,
                "last_heartbeat": (
                    n.last_heartbeat.replace(tzinfo=None).isoformat()
                    if n.last_heartbeat
                    else None
                ),
            }
        )

    return {
        "cluster": cluster,
        "live_nodes": live_nodes,
    }
