#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# =============================================================================
# NETTRADES.AI - LLM Factory
# =============================================================================
# FILE: src/core/tools/llm_factory.py
#
# PURPOSE:
#   The chat model for the Coordinator's own local engine: the llama.cpp,
#   vLLM or Dynamo server that phase-deploy.sh configures in .env
#   (LLM_BASE_URL, MODEL_NAME, DYNAMO_API_KEY). Only the AI Router uses it
#   (placement.nodes_model()), for the questions of the supervisor graph and
#   its agents that this engine is to answer.
#
#   It reads nothing from Odoo (#25, ADR-043). Every other provider, a
#   data-centre engine or an external API, is registered on the Coordinator
#   (inference_providers.py, keys in OpenBao) and chosen per request by
#   placement.py, so the operational mode and the data-class ceilings apply
#   to it (ADR-045). Overflow when the local engine is busy is placement's
#   local queue; this factory has no overflow path of its own.
#
# OPERATIONAL MODE (issue #185):
#   Every LLM this factory hands out is checked against the Coordinator's
#   operational mode (operational_mode.py) on every call, cached or not. The
#   engine is normally inside the organisation (LOCAL), allowed in every
#   mode; if LLM_BASE_URL is set to an address outside it, that is EXTERNAL
#   and needs Cloud, and get_llm() returns None in any other mode. The mode
#   is read with operational_mode.cached_mode(), which falls back to 100%
#   Sovereign AI when it has not been read recently.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================

import logging
import os
from typing import Any, Dict, Optional
from urllib.parse import urlsplit

from langchain_core.language_models import BaseChatModel

import operational_mode

_logger = logging.getLogger(__name__)

DEFAULT_BASE_URL = "http://llama-cpp:8080/v1"
DEFAULT_MODEL = "deepseek-7b"


# =============================================================================
# 1. LLM Factory Class
# =============================================================================


class LLMFactory:
    """
    The local engine's chat model, shared by the whole process.

    One instance (a singleton), so the cache is shared. A cached model is
    re-checked against the operational mode on every call.
    """

    _instance = None
    # cache_key -> (LLM, operational-mode destination of that LLM)
    _cache: Dict[str, tuple] = {}

    def __new__(cls):
        """Singleton pattern to share the cache across all instances."""
        if cls._instance is None:
            cls._instance = super(LLMFactory, cls).__new__(cls)
            cls._instance._cache = {}
        return cls._instance

    # -------------------------------------------------------------------------
    # 2. Public Methods
    # -------------------------------------------------------------------------

    def get_llm(
        self, company_id: int, intent: Optional[str] = None, use_fallback: bool = False
    ) -> Optional[BaseChatModel]:
        """
        The local engine's chat model, or None when the operational mode
        does not allow where it sends requests, or it cannot be built.

        company_id, intent and use_fallback are kept for the callers. One
        Coordinator is one tenant (ADR-028) with one local engine, so they
        don't change which engine is used.
        """
        mode = operational_mode.cached_mode()
        cache_key = "local"

        # A cached LLM is re-checked against the current mode, so
        # tightening the mode takes effect without clearing the cache.
        if cache_key in self._cache:
            llm, dest = self._cache[cache_key]
            if operational_mode.allows(mode, dest):
                return llm
            self._log_refused(company_id, dest, mode)
            return None

        config = self._get_config(company_id)
        dest = self._destination(config)
        if not operational_mode.allows(mode, dest):
            self._log_refused(company_id, dest, mode)
            return None

        llm = self._create_llm_from_config(config)
        if llm:
            self._cache[cache_key] = (llm, dest)
            _logger.info(
                "Local engine model ready: %s at %s",
                config["model_name"],
                config["api_base_url"],
            )
        return llm

    @staticmethod
    def _destination(config: Dict[str, Any]) -> str:
        """Where the engine's base URL sends requests (operational_mode)."""
        return operational_mode.destination_of_url(config.get("api_base_url"))

    def outside_host(self) -> Optional[str]:
        """The engine's host when it is outside the organisation, else None.

        For the screen that asks an administrator to allow it. Only the host:
        an address can hold a password or a key.
        """
        url = self._get_config(company_id=0)["api_base_url"]
        if operational_mode.destination_of_url(url) == operational_mode.LOCAL:
            return None
        try:
            return urlsplit(url).hostname
        except ValueError:
            return None

    @staticmethod
    def _log_refused(company_id: int, dest: str, mode: str) -> None:
        _logger.warning(
            "LLM for company %s not used: the local engine's address is %s, "
            "which the operational mode (%s) does not allow",
            company_id,
            dest,
            operational_mode.DISPLAY[mode],
        )

    def clear_cache(self):
        """Clear the LLM cache. Useful after configuration changes."""
        self._cache.clear()
        _logger.info("LLM cache cleared")

    # -------------------------------------------------------------------------
    # 3. Configuration
    # -------------------------------------------------------------------------

    def _get_config(self, company_id: int) -> Dict[str, Any]:
        """
        The local engine's configuration, from the environment that
        phase-deploy.sh writes to .env.

        LLM_BASE_URL and DYNAMO_API_KEY say which local backend serves
        inference. OPENAI_API_KEY is deliberately not used: it is often the
        same placeholder as DYNAMO_API_KEY, and the engine is not OpenAI.
        """
        # The wire protocol is always OpenAI-compatible, whichever local
        # backend is serving (llama.cpp, vLLM, Dynamo).
        return {
            "model_name": os.getenv("MODEL_NAME") or DEFAULT_MODEL,
            "api_key": os.getenv("DYNAMO_API_KEY") or "not-needed",
            "api_base_url": os.getenv("LLM_BASE_URL")
            or os.getenv("OPENAI_BASE_URL")
            or DEFAULT_BASE_URL,
            "temperature": 0.7,
            "request_timeout": 600,
            "max_retries": 3,
        }

    # -------------------------------------------------------------------------
    # 4. LLM Creation
    # -------------------------------------------------------------------------

    def _create_llm_from_config(
        self, config: Dict[str, Any]
    ) -> Optional[BaseChatModel]:
        """An OpenAI-compatible chat model for the engine, or None."""
        try:
            from langchain_openai import ChatOpenAI

            return ChatOpenAI(
                model=config["model_name"],
                temperature=config.get("temperature", 0.7),
                api_key=config["api_key"],
                base_url=config["api_base_url"],
                timeout=config.get("request_timeout", 600),
                max_retries=config.get("max_retries", 3),
                output_version="v0",
            )
        except ImportError:
            _logger.error("langchain-openai not installed")
            return None
        except Exception as e:
            _logger.error("Failed to create the local engine's model: %s", e)
            return None


# =============================================================================
# 5. Convenience Functions
# =============================================================================


def get_llm(company_id: int, intent: Optional[str] = None) -> Optional[BaseChatModel]:
    """
    The local engine's chat model (see LLMFactory.get_llm).

    Example:
        from tools.llm_factory import get_llm

        llm = get_llm(company_id=1, intent="classification")
        response = await llm.ainvoke(messages)
    """
    return LLMFactory().get_llm(company_id, intent)


def clear_llm_cache():
    """Clear the LLM cache."""
    LLMFactory().clear_cache()
