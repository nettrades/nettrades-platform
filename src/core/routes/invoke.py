# -*- coding: utf-8 -*-
# FILE: src/core/routes/invoke.py
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). Patent Pending. All rights reserved.
# Licensed under LICENSE.txt (NETTRADES Source-Available License 1.0) and strictly conditioned
# upon compliance with ETHICAL-STATEMENT.md. See also LEGAL/IP-AND-PATENTS.md.
# THE FUTURE OF WORK is a registered trade mark in the United Kingdom (No. UK00004257743) of NETTRADES LIMITED.
# Distributed WITHOUT ANY WARRANTY.
"""Main inference endpoint."""

import hmac
import logging
import os
import traceback
from typing import Optional

from fastapi import APIRouter, Header, HTTPException, Request, status

from agents import asker
from routes._shared import cluster_recovering, get_graph, record_metrics
from supervisor import ClusterRecovering, invoke_supervisor_with_retry

logger = logging.getLogger(__name__)
router = APIRouter(tags=["invoke"])

LANGGRAPH_API_KEY = os.getenv("LANGGRAPH_API_KEY")


@router.post("/invoke")
async def invoke(
    request: Request,
    x_api_key: Optional[str] = Header(None, description="API key for authentication"),
):
    """
    Main inference endpoint.

    This endpoint receives a user message, processes it through the LangGraph
    supervisor, and returns the result.

    Authentication:
    - An application key with the "agents" scope (#179), checked by the
      router's identity.access.require_access dependency, which keeps the
      caller on request.state.caller. The run is then in the key's
      workspace, whatever the body says.
    - Or the service key in 'X-API-Key', which must match the
      LANGGRAPH_API_KEY environment variable.

    Error responses:
    - 400: malformed JSON body
    - 401: missing or invalid API key
    - 422: missing required field
    - 500: unexpected failure inside the graph
    - 503: only the RPC cluster has the model of this request, and it is
           away for a moment. The Retry-After header says when to ask again.

    While the RPC cluster is away, no other model answers in its place
    unless the administrator allows it: people couldn't tell, and would take
    a different answer for a fault. The cluster is usually back within a
    minute, because it starts again with the computers that are left. The
    conversation is kept: the same thread_id goes on after its last complete
    answer.
    """
    DISABLE_AUTH = os.getenv("DISABLE_AUTH", "false").lower() == "true"
    state_of_request = getattr(request, "state", None)
    caller = getattr(state_of_request, "caller", None)
    by_application_key = (
        caller is not None
        and getattr(caller, "kind", None) == "application_key"
        and "agents" in getattr(caller, "scopes", ())
    )

    # =========================================================================
    # STEP 1: AUTHENTICATION
    # =========================================================================
    if DISABLE_AUTH:
        logger.warning(
            "Authentication is disabled (DISABLE_AUTH=true) - allowing all requests."
        )
    elif by_application_key:
        # require_access checked the key, its scope, workspace and quota.
        pass
    else:
        if not LANGGRAPH_API_KEY:
            logger.error("LANGGRAPH_API_KEY is not configured")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="LANGGRAPH_API_KEY is not configured.",
            )
        if not x_api_key or not hmac.compare_digest(
            x_api_key.encode("utf-8"), LANGGRAPH_API_KEY.encode("utf-8")
        ):
            # Never log any part of the presented key: it may be a real
            # key for another service, sent here by mistake.
            logger.warning(
                "Invalid API key attempt (%s)",
                "key present" if x_api_key else "no key",
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid API key"
            )

    # =========================================================================
    # STEP 2: PARSE REQUEST BODY
    # =========================================================================
    try:
        # Retrieve sanitised body if available, else fallback to original
        if hasattr(request.state, "_sanitised_body"):
            body = request.state._sanitised_body
        else:
            body = await request.json()
    except Exception as e:
        logger.error(f"Failed to parse request body: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid JSON body: {str(e)}",
        )

    if "input" not in body:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Missing 'input' field in request body",
        )

    if not isinstance(body["input"], dict):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="'input' must be an object",
        )

    state = body["input"]
    # Callers had to send the number of a company. A Coordinator belongs to one
    # organisation (ADR-028), so it says nothing: accepted, and left out.
    state.pop("company_id", None)
    if by_application_key:
        state["workspace_id"] = caller.workspace_id
    config = body.get("config", {})
    if config.get("configurable", {}).get("thread_id"):
        state["thread_id"] = config["configurable"]["thread_id"]

    # A rehearsal may ask for a track (scripts/rehearse-demo.sh). Only a
    # remote one is a wish of its own, and the operational mode decides about
    # it. The others are names for what the AI Router decides by the model.
    _force = state.pop("_force_track", None)
    if _force and not state.get("inference_track"):
        state["inference_track"] = _force

    # =========================================================================
    # STEP 3: INVOKE THE SUPERVISOR GRAPH
    # =========================================================================
    graph = get_graph(request.app)
    if not graph:
        logger.error("Graph not initialized")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Graph not initialized. Please check the server logs.",
        )

    try:
        with asker.asking(caller):
            result = await invoke_supervisor_with_retry(
                graph, state, config=config if config else None
            )

        # Record the intent for metrics
        intent = result.get("intent", "unknown")
        record_metrics(intent)
        logger.info(f"Request completed with intent: {intent}")

        return result

    except ClusterRecovering as e:
        # Only the RPC cluster has the model, and it is away. A page that
        # shows this lets the person ask again after Retry-After seconds,
        # with the same thread_id: the conversation is kept.
        logger.warning(f"Cluster recovering: {e}")
        raise cluster_recovering(e)

    except Exception as e:
        # str(e) is sometimes empty (StopIteration, CancelledError, custom
        # exceptions with no message). Log the type and repr along with the
        # full formatted traceback so the real cause is always captured.
        logger.error(
            "Graph invocation failed: %s: %r",
            type(e).__name__,
            e,
        )
        logger.error("Traceback:\n%s", traceback.format_exc())
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"{type(e).__name__}: {e}" if str(e) else type(e).__name__,
        )
