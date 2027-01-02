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
#     - /nodes/models - the models that an enrolled NODE gets from here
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
#      singleton (src/core/node_health.py). It follows the health
#      of the NODEs in real time.
#  10. Node inventory: at startup the service reads the list of active NODEs
#      from nettrades_infra and registers each one with the health monitor.
#  11. New endpoints: GET /nodes and GET /nodes/{node_id}/health expose the
#      live health state for debugging and for the Launcher's dashboard.
#
# ADDITIONS (2026-10):
#  12. POST /nodes/heartbeat — inbound signed heartbeat from enrolled NODEs.
#      The push model works behind NAT and for freelancer machines off the
#      network; the previous pull-only model could not reach either.
#  13. Periodic node inventory refresh (every 60s) in the lifespan. So
#      a NODE that is added later appears without a restart.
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

# =============================================================================
# SECURITY: default-deny auth dependency.
# =============================================================================
import logging
import os
import time
from contextlib import asynccontextmanager
from datetime import datetime
from typing import List, Literal, Optional

from dotenv import load_dotenv
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    ValidationError,
)

import agent_memory
import agent_packages
import agent_stop
import alerts
import application_keys
import audit_chain
import changes
import cluster_models
import cluster_store
import connected_changes
import connections
import conversations
import db
import document_search
import documents
import egress
import embeddings
import files
import inference_providers
import jobs
import key_files
import learning_rounds
import mail
import model_rules
import node_enrolment
import node_models
import node_policy
import node_store
import node_tls
import node_work
import notifications
import operational_mode
import own_access
import placement
import ratings
import retention
import reviews
import router_policy
import rpc_scheduler
import support_files
import tenancy
import usage
import workflow_runs
from governance import fairness
from identity import access as identity_access
from identity import accounts as identity_accounts
from identity import erasure as identity_erasure
from identity import joining as identity_joining
from identity import keycloak_admin
from identity import tokens as identity_tokens
from middleware import metrics_middleware
from middleware.auth import ServiceKeyAuthMiddleware

# -----------------------------------------------------------------------------
# Node health monitor
# -----------------------------------------------------------------------------
from node_health import get_health_monitor

# -----------------------------------------------------------------------------
# Route modules (preserved from original)
# -----------------------------------------------------------------------------
from routes import (
    api_description_router,
    application_keys_router,
    applications_router,
    assistants_router,
    audit_router,
    backups_router,
    connected_changes_router,
    connected_tools_router,
    connections_router,
    conversation_access_router,
    conversation_rules_router,
    conversations_router,
    diagnosis_router,
    documents_router,
    egress_router,
    fairness_router,
    files_router,
    first_page_router,
    groups_router,
    health_router,
    inference_router,
    invoke_router,
    jobs_router,
    joining_router,
    key_files_router,
    knowledge_router,
    mail_router,
    mcp_router,
    memories_router,
    metrics_router,
    model_rules_router,
    model_store_router,
    my_connections_router,
    notifications_router,
    people_router,
    projects_router,
    providers_router,
    ratings_router,
    reviews_router,
    routing_router,
    runs_router,
    service_accounts_router,
    service_desk_router,
    settings_router,
    sign_in_router,
    studio_router,
    workflows_router,
    threads_router,
    training_router,
    updates_router,
    usage_router,
    wireguard_router,
    working_hours_router,
    workspaces_router,
)
from routes.inference import finish_cleanups, messages_router
from security.prompt_injection import PromptInjectionMiddleware

# -----------------------------------------------------------------------------
# Core imports (preserved from original)
# -----------------------------------------------------------------------------
from supervisor import build_supervisor
from tools.llm_factory import LLMFactory

_logger = logging.getLogger(__name__)
from fastapi import (
    Depends,
    FastAPI,
    Header,
    HTTPException,
    Query,
    Request,
    Response,
    status,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.requests import ClientDisconnect

from middleware.auth import (  # noqa: E402  (shared with ServiceKeyAuthMiddleware)
    WHERE_TO_SIGN_IN,
    WHERE_TO_SIGN_IN_FOR_MCP,
    auth_bypassed,
    extract_presented_key,
    key_is_weak,
    key_matches,
)

# /health, /ready and /metrics must always be reachable by the container
# orchestrator. Keep in step with middleware/auth.py _public_paths().
PUBLIC_PATHS = {
    "/health",
    "/ready",
    "/metrics",
    WHERE_TO_SIGN_IN,
    WHERE_TO_SIGN_IN_FOR_MCP,
}

# Administration routes accept the service key or a Keycloak access token
# (#261, identity/access.py). Reading needs one of READ_ROLES, changing
# needs admin; owner holds every role.
READ_ROLES = ("admin", "operator", "auditor")
_reader = identity_access.require_principal(*READ_ROLES)
_admin = identity_access.require_principal("admin")
_operator = identity_access.require_principal("admin", "operator")
# The most sensitive steps need a recent sign-in as well (#571).
_admin_confirmed = identity_access.require_principal("admin", recent=True)
_operator_confirmed = identity_access.require_principal(
    "admin", "operator", recent=True
)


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
# the lifespan.

# Global dictionary to hold the compiled graph (preserved from original)
ml_models = {}


# =============================================================================
# LOAD NODE INVENTORY INTO THE HEALTH MONITOR
# =============================================================================
async def _load_node_inventory_into_monitor(pool=None):
    """
    Fill the health monitor from nettrades_infra, the Coordinator's own
    record of its nodes: NODEs and GPU workers enrol here and send signed
    heartbeats (issue #24, ADR-047).

    Called once at startup, and then once every 60 seconds by
    _node_inventory_loop().
    """
    pool = pool if pool is not None else _infra_pool()
    if pool is None:
        logger.warning("No nettrades_infra pool: node inventory not loaded")
        return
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


# The modules whose background jobs (@jobs.job) this service does. Importing
# one makes its jobs known.
JOB_MODULES = (
    retention,
    audit_chain,
    alerts,
    files,
    reviews,
    ratings,
    identity_accounts,
    identity_joining,
    identity_erasure,
    application_keys,
    fairness,
    usage,
    connections,
    connected_changes,
    own_access,
    mail,
    document_search,
    conversations,
    agent_memory,
    key_files,
    support_files,
    learning_rounds,
    workflow_runs,
)


def _infra_pool():
    """The nettrades_infra pool opened by the lifespan, or None before it."""
    pools = getattr(app.state, "db", None)
    return pools.infra if pools is not None else None


# =============================================================================
# PERIODIC NODE INVENTORY REFRESH
# =============================================================================
async def _node_inventory_loop(interval_seconds: int = 60):
    """
    Refresh the health monitor's node list from nettrades_infra every minute.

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
    # (db.py, issue #23). Startup fails loudly if a
    # database cannot be reached.
    pools = await db.open_pools()
    app.state.db = pools
    # The operational mode is read from nettrades_infra (issue #185), and so
    # is the rest of the NODEs' policy (issue #184).
    operational_mode.configure(pools.infra)
    # What leaves the organisation is recorded there (#623), or stays.
    egress.configure(pools.infra)
    node_policy.configure(pools.infra)
    agent_stop.configure(pools.infra)
    # RPC clusters (#24): the scheduler and the supervisor read them here.
    cluster_store.configure(pools.infra)
    # The file store (#274): its folder, and the key in OpenBao.
    files.configure_from_env(os.environ)
    # Data-centre inference providers (#180): their keys are in OpenBao under
    # the provider token; their hosts count as the organisation's own.
    inference_providers.configure(
        inference_providers.OpenBaoCredentialStore.from_env(os.environ)
    )
    # The organisation's business systems (#267), asked through the Connector
    # Gateway. Nothing waits for it here.
    connections.configure_from(os.environ)
    # Signs the record of changes (#621). Nothing waits for it here.
    audit_chain.configure_from(os.environ)
    # Signs the assistants that people save as a file (#288), likewise.
    agent_packages.configure_from(os.environ)
    # The alerts of the monitoring (#624), when that module is on.
    alerts.configure_from(os.environ)
    # The document reader (#281). Nothing waits for it here either.
    documents.configure_from(os.environ)
    # The engine that finds passages by what they mean, and this one neither.
    embeddings.configure_from(os.environ)
    # The AI Router (#250, #435): a wrong NETTRADES_LOCAL_QUEUE_TARGET stops
    # the start. What it needs for a decision (the registered engines and
    # their keys, the routing policy, the administrator's rules for the
    # models, the operational mode) is read now and then every few seconds,
    # so that no request waits for it. Until the rules were read once,
    # nothing is answered (#437).
    #
    # First the listener (#275): from here on, a change made on another
    # replica is applied here at once, also one made while these are read.
    app.state.change_listener = changes.Listener(pools.infra.conninfo, _apply_changes)
    await app.state.change_listener.start()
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
    # Tokens for the MCP server name another audience (routes/mcp.py).
    app.state.mcp_token_verifier = identity_tokens.TokenVerifier.from_env(
        audience=keycloak_admin.MCP_AUDIENCE
    )
    # And those that Grafana gets (routes/applications.py).
    app.state.grafana_token_verifier = identity_tokens.TokenVerifier.from_env(
        audience=keycloak_admin.GRAFANA_AUDIENCE
    )
    if app.state.token_verifier is None:
        logger.info(
            "sign-in not configured (NETTRADES_OIDC_ISSUER unset): service key only"
        )
    try:
        # The checkpointer shares the checkpoints pool (autocommit, dict rows,
        # no prepared statements: what AsyncPostgresSaver needs from a pool).
        checkpointer = AsyncPostgresSaver(pools.checkpoints)
        # One replica at a time: they may all start on a new database.
        async with db.alone(pools.infra, "checkpointer setup"):
            await checkpointer.setup()
            await agent_memory.configure(pools.checkpoints)
        logger.info("AsyncPostgresSaver setup complete")

        # LangGraph raised NotImplementedError because the graph's checkpointer does not implement the async interface that ainvoke requires. (Bug in LangGraph)
        # Attach the checkpointer by RECOMPILING the graph with it.
        # Assigning `graph.checkpointer = checkpointer` post-compile
        # does not work: Pregel captures the checkpointer reference at
        # compile time. The correct pattern is to pass it to .compile().

        # How far the runs of workflows are is kept there too.
        workflow_runs.configure(checkpointer)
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
        # Regular and queued work (#273), shared with the other replicas.
        runner = jobs.Runner(pools.infra, slots=jobs.slots_from_env())
        await runner.start()
        app.state.job_runner = runner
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
        node_work.computers.open()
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

        # Stop the NODE TLS listener before the pools it uses are closed. The
        # NODEs that wait for a question are sent away first.
        node_work.computers.close()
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

        change_listener = getattr(app.state, "change_listener", None)
        if change_listener is not None:
            await change_listener.stop()
            app.state.change_listener = None

        # Take no more background work; what isn't done goes to the others.
        runner = getattr(app.state, "job_runner", None)
        if runner is not None:
            await runner.stop()
            app.state.job_runner = None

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
        await egress.stop()
        egress.configure(None)
        operational_mode.configure(None)
        node_policy.configure(None)
        agent_stop.configure(None)
        cluster_store.configure(None)
        inference_providers.configure(None)
        await connections.close()
        await documents.close()
        await embeddings.close()
        files.configure(None)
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
    # FastAPI's own pages load their scripts from another site. The web
    # interface has a page for this (/developer), and routes/api_description.py
    # decides who may read what is on it.
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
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
app.include_router(sign_in_router)

# The agent routers callers use: an application key with the "agents" scope
# (#179), or the service key. identity_access.require_access checks the key,
# its scope, its workspace and its quota; the caller is kept on
# request.state.caller for the route.
_agents = identity_access.require_access("agents")
app.include_router(invoke_router, dependencies=[Depends(_agents)])
app.include_router(threads_router, dependencies=[Depends(_agents)])
app.include_router(
    runs_router,
    dependencies=[Depends(identity_access.require_access("agents", people=True))],
)
app.include_router(assistants_router, dependencies=[Depends(_agents)])

# The OpenAI-compatible inference API (#26): each route declares
# require_access with its own scope (inference, models:read).
app.include_router(inference_router)
app.include_router(messages_router)
# Other AI programs, over the Model Context Protocol (#31)
app.include_router(mcp_router)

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
# When the last recovery kit was made (#240): the route declares
# require_principal.
app.include_router(key_files_router)
# Background jobs (#273): each route declares require_principal.
app.include_router(jobs_router)
app.include_router(audit_router)
app.include_router(backups_router)
app.include_router(model_store_router)

# Training a model with the organisation's own examples (#945).
app.include_router(training_router)
app.include_router(service_desk_router)
app.include_router(diagnosis_router)
app.include_router(settings_router)
# What this API can do (#637): the route declares require_principal.
app.include_router(api_description_router)
app.include_router(first_page_router)
# The files of the workspaces (#274): each route declares require_principal.
app.include_router(files_router)
# The text of a document (#281): the route declares require_principal.
app.include_router(documents_router)
# People's own conversations (#643): each route declares require_principal.
app.include_router(conversations_router)
# What the assistant remembers about a person (#282): likewise.
app.include_router(memories_router)
app.include_router(studio_router)
app.include_router(workflows_router)
# Projects, for the people who are in them (#281): likewise.
app.include_router(projects_router)
# How long they are kept, and holds (#622).
app.include_router(conversation_rules_router)
# Reading those of others, with a right that one person gets for a time (#622).
app.include_router(conversation_access_router)
# Questions to the organisation's experts (#238): each route declares
# require_principal.
app.include_router(reviews_router)
app.include_router(knowledge_router)
app.include_router(ratings_router)
# Service accounts, the owners of machines' application keys (#378): each
# route declares require_principal.
app.include_router(service_accounts_router)
app.include_router(application_keys_router)
# The people, their roles and invitations (#272): each route declares
# require_principal.
app.include_router(people_router)
app.include_router(groups_router)
app.include_router(applications_router)
app.include_router(workspaces_router)
app.include_router(working_hours_router)
# Whether models treat people alike (#276): each route declares
# require_principal.
app.include_router(fairness_router)
# How much the models are used (#272): each route declares require_principal.
app.include_router(usage_router)
app.include_router(egress_router)
# The updates of this Coordinator (#602): each route declares require_principal.
app.include_router(updates_router)
# The organisation's business systems (#267): each route declares
# require_principal.
app.include_router(connections_router)
# The same systems for the model on a person's computer (#829): each route
# declares require_principal.
app.include_router(connected_tools_router)
# What such a model may change there, after its person's yes (#293): each route
# declares require_principal.
app.include_router(connected_changes_router)
# A person's own access to them (#844): each route declares require_principal.
app.include_router(my_connections_router)
# The mail server for the notifications (#624): each route declares
# require_principal.
app.include_router(mail_router)
# The organisation's own sign-in (#638): each route declares require_principal.
app.include_router(joining_router)
app.include_router(providers_router)


# =============================================================================
# NODE HEALTH ENDPOINTS
# =============================================================================
@app.get("/nodes", dependencies=[Depends(_reader)])
async def list_nodes():
    """
    List every node registered with the health monitor, with its current
    health state and metrics, whether it answers for other people (#611), and
    with which model it is kept ready for that (#939). models: those that a
    computer can keep ready.
    """
    monitor = get_health_monitor()
    answering, models = None, []  # not known: the list itself needs no database
    pool = _infra_pool()
    if pool is not None:
        try:
            answering = await node_enrolment.answering(pool)
            models = await node_models.shelf.offered(pool)
        except Exception as e:
            logger.error("Could not read which computers answer: %s", e)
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
                "answers": (None if answering is None else str(n.node_id) in answering),
                **(answering or {}).get(
                    str(n.node_id), {"keeps_model": None, "standby": None}
                ),
            }
            for n in monitor._nodes.values()
        ],
        "models": [{"sha256": m["sha256"], "name": m["asked_as"]} for m in models],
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
# (nettrades-node enrol).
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
# removes the entry at once, on every Coordinator process (_apply_changes);
# on one that can't hear of it, within _CREDENTIAL_CACHE_SECONDS.
_credential_cache: dict[str, tuple[float, dict]] = {}
_CREDENTIAL_CACHE_SECONDS = 30.0
# Counts the removals, so that a credential whose reading began before one is
# not put back.
_credentials_forgotten = 0


def _forget_credential(node_key: Optional[str]) -> None:
    """Read this NODE's credential again, or every NODE's (None)."""
    global _credentials_forgotten
    _credentials_forgotten += 1
    if node_key is None:
        _credential_cache.clear()
    else:
        _credential_cache.pop(node_key, None)


async def _apply_changes(announced: Optional[set[str]]) -> None:
    """Apply here what was changed, perhaps on another replica
    (changes.Listener). None: anything may have changed."""
    if announced is None:
        _forget_credential(None)
        node_work.computers.forget(None)
    else:
        for change in announced:
            kind, _, node_key = change.partition(":")
            if kind == "node":
                _forget_credential(node_key)
                node_work.computers.forget(node_key)
                get_health_monitor().unregister_node(node_key)
            elif kind == "node_answers":
                _forget_credential(node_key)
                node_work.computers.forget(node_key)
    pool = _infra_pool()
    if pool is not None:
        await placement.read_settings(pool, announced)


async def _node_credential(pool, node_key: str) -> Optional[dict]:
    """The active credential of `node_key`, through _credential_cache."""
    now = time.monotonic()
    hit = _credential_cache.get(node_key)
    if hit is not None and now - hit[0] < _CREDENTIAL_CACHE_SECONDS:
        return hit[1]
    forgotten = _credentials_forgotten
    cred = await node_enrolment.active_credential(pool, node_key)
    if cred is not None and forgotten == _credentials_forgotten:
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
    standby: str = Field(default="", max_length=40)  # node_enrolment.STANDBY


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
    node_key, cred = await _signed_node(request, authorization)
    rpc_backends = _heartbeat_backends(req, node_key, cred)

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
        standby := req.standby if req.standby in node_enrolment.STANDBY else "",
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
                    "standby": standby,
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
            # Whether this computer answers for other people (#611).
            "answers": cred["answers"],
            # The model that it keeps ready for them (#939).
            "keeps_model": (cred["answers"] and cred["keeps_model"]) or "",
        },
    }


async def _signed_node(
    request: Request, authorization: Optional[str]
) -> tuple[str, dict]:
    """The NODE that signed this request, and its credential.

    Refuses with 401 when the token is not valid for an enrolled, unrevoked
    NODE and this body, and 403 for a request that came neither over the NODE
    listener nor from this computer. Every refusal is logged with the reason;
    the reason is also returned to the caller (it reveals nothing about other
    NODEs).
    """
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Bearer token",
        )
    token = authorization.split(" ", 1)[1]
    if not node_enrolment.looks_signed(token):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Only signed heartbeats are accepted: enrol this NODE "
            "(nettrades-node enrol)",
        )
    _require_node_transport(request)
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
    return node_key, cred


def _heartbeat_backends(
    req: _HeartbeatRequest, node_key: str, cred: dict
) -> Optional[List[str]]:
    """The rpc_backends of a heartbeat to keep. 403 when its body names a
    different node."""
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
        return None
    kept, dropped = node_enrolment.filter_backends(req.rpc_backends, cred["endpoint"])
    if dropped:
        _logger.warning(
            "Node %s: ignored rpc_backends %s (not on its worker address %s)",
            node_key,
            dropped,
            cred["endpoint"],
        )
    return kept


# =============================================================================
# MODELS FOR NODES (#617, ADR-048 decision 5)
# =============================================================================
# A NODE gets its models from the Coordinator (node_models.py), signed like a
# heartbeat, on the NODE listener.
#
#   POST /nodes/models       {}               {"models": [{sha256, filename,
#                                             name, quant, licence, size_bytes}]}
#   POST /nodes/models/file  {sha256, start}  the file from the byte start on:
#                            200, or 206 with Content-Range for a later start
#                            404 no such model for NODEs, 416 nothing after
#                            start, 503 with Retry-After: many at once
# =============================================================================
class _NodeModelsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _NodeModelFileRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    start: int = Field(0, ge=0)


@app.post("/nodes/models")
async def node_model_list(
    _: _NodeModelsRequest,
    request: Request,
    authorization: Optional[str] = Header(None),
):
    """The models that this NODE can get from the Coordinator."""
    await _signed_node(request, authorization)
    offered = await node_models.shelf.offered(_require_infra_pool())
    ours = ("file", "asked_as")
    return {"models": [{k: v for k, v in m.items() if k not in ours} for m in offered]}


@app.post("/nodes/models/file", response_class=StreamingResponse)
async def node_model_file(
    req: _NodeModelFileRequest,
    request: Request,
    authorization: Optional[str] = Header(None),
):
    """A model, from the byte `start` on."""
    node_key, _ = await _signed_node(request, authorization)
    try:
        return await node_models.shelf.send(
            _require_infra_pool(), node_key, req.sha256, req.start
        )
    except node_models.Unknown:
        raise HTTPException(
            status_code=404, detail="the Coordinator has no such model for this NODE"
        ) from None
    except node_models.BadStart as e:
        raise HTTPException(
            status_code=416,
            detail="there is nothing after this byte",
            headers={"Content-Range": f"bytes */{e.size}"},
        ) from None
    except node_models.Busy:
        raise HTTPException(
            status_code=503,
            detail="many computers are getting models now: come back in a moment",
            headers={"Retry-After": str(node_models.COME_BACK_SECONDS)},
        ) from None


# =============================================================================
# COMPUTERS THAT ANSWER FOR THE ORGANISATION (#611, ADR-024)
# =============================================================================
# The whole protocol is at the top of node_work.py. A NODE that an
# administrator lets answer (PUT /nodes/{node_key}/answers) waits for questions
# here, on the NODE listener.
# =============================================================================
class _NodeWorkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


async def _has_gone(request: Request) -> None:
    """Returns when the caller of this request has closed it."""
    while (await request.receive())["type"] != "http.disconnect":
        pass


@app.post("/nodes/work", responses={204: {"description": "no question came in time"}})
async def node_work_offer(
    req: _NodeWorkRequest,
    request: Request,
    authorization: Optional[str] = Header(None),
    x_nettrades_busy: int = Header(0, ge=0, le=1000),
):
    """The next question for this NODE, which has loaded the model. The header
    X-NETTRADES-Busy says how many answers it writes already."""
    node_key, _ = await _signed_node(request, authorization)
    pool = _require_infra_pool()
    model = await node_models.shelf.asked_as(pool, req.sha256)
    # Read last: from here on, a change reaches the NODE that waits.
    cred = await _node_credential(pool, node_key)
    if cred is None or not cred["answers"]:
        raise HTTPException(
            status_code=403,
            detail="this computer isn't one of those that answer for other people",
        )
    if model is None:
        raise HTTPException(
            status_code=409, detail="the Coordinator has no such model for this NODE"
        )
    job = await node_work.computers.offer(
        node_key, model, lambda: _has_gone(request), busy=x_nettrades_busy
    )
    if job is None:
        return Response(status_code=204)
    return {"job": job.id, "request": job.request}


@app.post("/nodes/work/answer", status_code=204)
async def node_work_answer(
    request: Request, x_nettrades_job: str = Header(max_length=100)
):
    """What the NODE answers, while it is written. The job's ID, which only this
    NODE got, says which question it is for."""
    _require_node_transport(request)
    try:
        await node_work.computers.take(x_nettrades_job, request.stream())
    except node_work.NobodyWaits:
        raise HTTPException(
            status_code=410, detail="nobody waits for this answer"
        ) from None
    except node_work.BadFrames as e:
        raise HTTPException(status_code=400, detail=str(e)) from None
    except ClientDisconnect:  # node_work has told who waits
        pass
    return Response(status_code=204)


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
    req: _EnrolmentTokenRequest,
    caller: identity_access.Caller = Depends(_operator_confirmed),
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
    names = await tenancy.names_of(pool, {r["created_by"] for r in rows})
    return {
        "tokens": [
            {**_token_row(r), "created_by_name": names.get(r["created_by"], "")}
            for r in rows
        ]
    }


@app.post("/nodes/enrolment-tokens/{token_id}/revoke")
async def revoke_enrolment_token(
    token_id: int, caller: identity_access.Caller = Depends(_operator_confirmed)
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
#   - A screen that uses the service key names the person who pressed the
#     button in X-NETTRADES-On-Behalf-Of (identity/access.py).
#
# Both need the service key or a signed-in administrator. Step-up sign-in
# (ADR-034) will be added for the change.
# =============================================================================
class _OperationalModeRequest(BaseModel):
    mode: Literal["sovereign", "hybrid", "cloud"]
    previous_mode: Optional[Literal["sovereign", "hybrid", "cloud"]] = None


async def _mode_body(pool, row: dict) -> dict:
    body = operational_mode.describe(row["mode"])
    changed_by = row.get("changed_by", "")
    body["changed_by"] = changed_by
    body["changed_by_name"] = (await tenancy.names_of(pool, [changed_by]))[changed_by]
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
            pool, req.mode, changed_by=caller.changed_by, expected=req.previous_mode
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
#                       mode_lapse_seconds, model_source, own_models,
#                       agent_tools, agent_changes, agent_servers,
#                       changed_by, changed_at}
#   PUT /node-policy   {api_formats: {...all three...}, mode_lapse_seconds,
#                       model_source, own_models, agent_tools,
#                       agent_changes, agent_servers}
#                      model_source (#310): internet, catalogue or cache,
#                      where the NODEs may get models.
#                      own_models (#616): which models people may run there,
#                      {choice: any, listed or fixed, models: [{name,
#                      sha256}]}. Left out, it stays as it is.
#                      agent_tools (#645): whether a model on a NODE may
#                      look into the folders that the person there chose.
#                      agent_changes (#645): whether it may also propose
#                      changes to files there, which the person allows one
#                      by one. Left out, both stay as they are; 422 for
#                      changes without looking.
#                      agent_servers (#646): the programs with tools that
#                      people may add there: [{command, args: [...]}], each
#                      exactly. Left out, it stays as it is.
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


class _OwnModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str = Field(min_length=1, max_length=200)
    sha256: str = Field(pattern="^[0-9a-fA-F]{64}$")


class _OwnModels(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    choice: Literal["any", "listed", "fixed"]
    models: List[_OwnModel] = Field(max_length=node_policy.OWN_MODELS_MAX)


class _AgentServer(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    command: str = Field(min_length=1, max_length=4096)
    args: List[str] = Field(max_length=node_policy.AGENT_SERVER_ARGS_MAX)


class _NodePolicyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    api_formats: _APIFormats
    mode_lapse_seconds: int = Field(ge=node_policy.LAPSE_MIN, le=node_policy.LAPSE_MAX)
    model_source: Literal["internet", "catalogue", "cache"]
    own_models: Optional[_OwnModels] = None
    agent_tools: Optional[bool] = None
    agent_changes: Optional[bool] = None
    agent_servers: Optional[List[_AgentServer]] = Field(
        default=None, max_length=node_policy.AGENT_SERVERS_MAX
    )


def _node_policy_body(p: dict) -> dict:
    at = p.get("changed_at")
    return {
        "api_formats": p["api_formats"],
        "mode_lapse_seconds": p["mode_lapse_seconds"],
        "model_source": p["model_source"],
        "own_models": p["own_models"],
        "agent_tools": p["agent_tools"],
        "agent_changes": p["agent_changes"],
        "agent_servers": p["agent_servers"],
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
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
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
    request: Request, caller: identity_access.Caller = Depends(_admin_confirmed)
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
    name: str, caller: identity_access.Caller = Depends(_admin_confirmed)
):
    pool = _require_infra_pool()
    store = _provider_store()
    try:
        return await inference_providers.remove(
            pool, store, name, changed_by=caller.changed_by
        )
    except Exception as e:
        raise _provider_error(e) from None


class _NodeAnswers(BaseModel):
    model_config = ConfigDict(extra="forbid")

    on: bool
    # The SHA-256 of the model that it keeps ready; null for none. Left out: as
    # it is.
    model: Optional[str] = Field(default=None, pattern=r"^[0-9a-f]{64}$")


@app.put("/nodes/{node_key}/answers")
async def set_node_answers(
    node_key: str,
    body: _NodeAnswers,
    caller: identity_access.Caller = Depends(_admin_confirmed),
):
    """Whether this computer answers questions of other people in the
    organisation (node_work.py), and the model that it keeps ready for them,
    with nobody at it (#939). Whoever manages it could read them."""
    pool = _require_infra_pool()
    change = {}
    if "model" in body.model_fields_set:
        change["model"] = body.model
        if body.model and not await node_models.shelf.asked_as(pool, body.model):
            raise HTTPException(
                status_code=409,
                detail="The Coordinator has no such model for its NODEs."
                " Choose one from its folder that your rule allows.",
            )
    if not await node_enrolment.set_answers(
        pool, node_key, body.on, changed_by=caller.changed_by, **change
    ):
        raise HTTPException(
            status_code=404, detail="No active credential for this node"
        )
    _forget_credential(node_key)
    if not body.on:
        node_work.computers.forget(node_key)
    return {"node_key": node_key, "on": body.on}


@app.post("/nodes/{node_key}/revoke")
async def revoke_node(
    node_key: str, caller: identity_access.Caller = Depends(_operator_confirmed)
):
    """Revoke one NODE's credential; 404 if it has none or is already revoked."""
    pool = _require_infra_pool()
    revoked = await node_enrolment.revoke(pool, node_key, revoked_by=caller.changed_by)
    # Forget it here at once, and stop routing work to it.
    _forget_credential(node_key)
    node_work.computers.forget(node_key)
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
#                                             name, roles, workspaces with
#                                             their names. 403 for
#                                             the service key (no principal).
# The people, their roles and their invitations are in routes/people.py.
# =============================================================================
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
    pool = _require_infra_pool()
    return p | {
        "workspace_names": await tenancy.workspace_names(pool, p["workspaces"]),
        "default_workspace_id": (await tenancy.get_tenant(pool))[
            "default_workspace_id"
        ],
    }


# =============================================================================
# ROUTING EVENTS ENDPOINT (NEW 2026-10)
# =============================================================================
# Returns the supervisor's recent routing decisions so the Launcher can
# show a live failover timeline. Ring-buffer backed; not persisted.
# =============================================================================
@app.get("/routing/events", dependencies=[Depends(_reader)])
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


@app.get("/rpc-clusters")
async def list_rpc_clusters(caller: identity_access.Caller = Depends(_reader)):
    pool = _require_infra_pool()
    may_change = caller.kind != "principal" or identity_access.has_role(
        caller.roles, ("admin",)
    )
    try:
        clusters = await cluster_store.list_clusters(pool)
        return {
            "clusters": [await _rpc_cluster_now(c) for c in clusters],
            "may_change": may_change,
        }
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
