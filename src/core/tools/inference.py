#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# =============================================================================
# NETTRADES.AI - Inference Backend Detection
# =============================================================================
# FILE: src/core/tools/inference.py
#
# PURPOSE:
#   This module provides a unified interface for detecting the available
#   inference backend (GPU via NVIDIA Dynamo or CPU via llama.cpp).
#   It runs a background health check thread and returns the current
#   backend status as a dictionary.
#
# USAGE:
#   from tools import get_inference_backend
#
#   backend = get_inference_backend()
#   if backend["type"] == "gpu":
#       # Use GPU backend
#   else:
#       # Use CPU fallback
#
# =============================================================================
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). Patent Pending. All rights reserved.
# Licensed under LICENSE.txt (NETTRADES Source-Available License 1.0) and strictly conditioned
# upon compliance with ETHICAL-STATEMENT.md. See also LEGAL/IP-AND-PATENTS.md.
# THE FUTURE OF WORK is a registered trade mark in the United Kingdom (No. UK00004257743) of NETTRADES LIMITED.
# Distributed WITHOUT ANY WARRANTY.

import logging
import os
import threading
import time
from typing import Any, Dict

import httpx

import cluster_engine

_logger = logging.getLogger(__name__)

# -----------------------------------------------------------------------------
# Global health status (updated by background thread)
# -----------------------------------------------------------------------------
_health_status = {"gpu_healthy": False, "last_checked": 0}
_health_lock = threading.Lock()


def _health_check_loop():
    """
    Background thread that periodically checks Dynamo health.
    Runs every 30 seconds, completely independent of user requests.
    """
    gpu_url = os.getenv("LLM_BASE_URL", "http://dynamo:8000/v1")
    gpu_api_key = os.getenv("DYNAMO_API_KEY", os.getenv("OPENAI_API_KEY", "dummy"))

    while True:
        try:
            with httpx.Client(timeout=5.0) as client:
                response = client.get(
                    f"{gpu_url}/models",
                    headers={"Authorization": f"Bearer {gpu_api_key}"},
                )
                is_healthy = response.status_code == 200
        except Exception as e:
            _logger.debug(f"Dynamo health check failed: {e}")
            is_healthy = False

        with _health_lock:
            _health_status["gpu_healthy"] = is_healthy
            _health_status["last_checked"] = time.time()

        _logger.debug(f"Dynamo health status updated: {is_healthy}")
        time.sleep(30)
    pass


# -----------------------------------------------------------------------------
# Start the background thread when the module loads
# -----------------------------------------------------------------------------
_thread = threading.Thread(target=_health_check_loop, daemon=True)
_thread.start()
_logger.info("Dynamo health check background thread started.")


# -----------------------------------------------------------------------------
# Public API: get_inference_backend (Zero-Latency)
# -----------------------------------------------------------------------------
def get_inference_backend() -> Dict[str, Any]:
    """
    Returns the best available inference backend.

    The cached status is refreshed synchronously if it is stale (>60 s)
    so the first request after startup does not report "CPU fallback"
    when vLLM is actually up.
    """
    gpu_url = os.getenv("LLM_BASE_URL", "http://dynamo:8000/v1")
    gpu_api_key = os.getenv("DYNAMO_API_KEY", os.getenv("OPENAI_API_KEY", "dummy"))
    cpu_url = os.getenv("LLM_CPU_URL", "http://llama-cpp:8080/v1")
    cpu_api_key = os.getenv("LLM_CPU_API_KEY", "dummy")

    with _health_lock:
        is_gpu_healthy = _health_status["gpu_healthy"]
        last_checked = _health_status["last_checked"]

    # If the cache has never been populated, or is more than 60 s old,
    # do a synchronous probe now. This makes the very first request
    # after startup see the correct backend.
    if (not last_checked) or (time.time() - last_checked > 60):
        try:
            with httpx.Client(timeout=3.0) as client:
                r = client.get(
                    f"{gpu_url}/models",
                    headers={"Authorization": f"Bearer {gpu_api_key}"},
                )
                is_gpu_healthy = r.status_code == 200
        except Exception:
            is_gpu_healthy = False
        with _health_lock:
            _health_status["gpu_healthy"] = is_gpu_healthy
            _health_status["last_checked"] = time.time()

    if is_gpu_healthy:
        return {
            "type": "gpu",
            "base_url": gpu_url,
            "api_key": gpu_api_key,
            "model_name": os.getenv("MODEL_NAME", "Qwen2.5-1.5B-Instruct"),
        }
    else:
        return {
            "type": "cpu",
            "base_url": cpu_url,
            "api_key": cpu_api_key,
            "model_name": "llama-cpp-model",
        }


# -----------------------------------------------------------------------------
# Public API: make_llm_for_track (per-invocation backend selection)
# -----------------------------------------------------------------------------
def make_llm_for_track(track: str = None, temperature: float = 0.1, model: str = None):
    """
    Construct a ChatOpenAI client for the given inference track.

    Agents call this per-invocation (inside their node functions), so that
    the supervisor's track selection — state["inference_track"] — actually
    determines which backend serves the request.

    If track is None or unknown, falls back to the currently healthy backend
    reported by get_inference_backend().

    Tracks:
      - 'dynamo' : NVIDIA Dynamo / vLLM (data centre GPU)
      - 'rpc'    : llama.cpp RPC master (office distributed cluster)
      - 'local'  : llama.cpp single-node (CPU or single GPU)
      - None     : whatever get_inference_backend() currently returns

    Args:
        track: the inference track selected by the supervisor.
        temperature: sampling temperature; 0.1 is suitable for structured
            extraction and low-variance ranking.
        model: optional model name override. When provided, it takes
            precedence over the track's default model. The action agent
            uses this to select a specific VLA model within whichever
            track the supervisor chose.
    """
    import os

    from langchain_openai import ChatOpenAI

    if track == "dynamo":
        return ChatOpenAI(
            base_url=os.getenv("LLM_BASE_URL", "http://dynamo:8000/v1"),
            api_key=os.getenv("DYNAMO_API_KEY", "dummy"),
            model=model or os.getenv("MODEL_NAME", "deepseek-7b"),
            temperature=temperature,
            output_version="v0",
        )
    if track == "rpc":
        return ChatOpenAI(
            base_url=f"{cluster_engine.URL}/v1",
            api_key="dummy",
            # The cluster runs one model, the administrator's choice.
            model=model or cluster_engine.ordered().model,
            temperature=temperature,
            output_version="v0",
            # A cluster that has lost a computer needs some seconds to start
            # again: the client's own repeats would end before that, and only
            # delay the word to the caller.
            max_retries=0,
        )
    if track == "local":
        return ChatOpenAI(
            base_url=os.getenv("LLM_CPU_URL", "http://llama-cpp:8080/v1"),
            api_key="dummy",
            model=model or "llama-cpp-model",
            temperature=temperature,
            output_version="v0",
        )

    # Fallback: current health state.
    backend = get_inference_backend()
    return ChatOpenAI(
        base_url=backend["base_url"],
        api_key=backend["api_key"],
        model=model or backend["model_name"],
        temperature=temperature,
        output_version="v0",
    )
