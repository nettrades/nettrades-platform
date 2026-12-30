"""The Hub-and-Spoke bridge is gone from the Coordinator's code (ADR-043).

The bridge was an Odoo route, ``/api/bridge/route``, that the supervisor
once used to send a request to a "remote brain". The supervisor's bridge
route was removed in #259 and the odoo-proxy has no ``/api/bridge/*``
route, so what was left could only fail, or, if someone pointed its URL at
a server that answers, send a request around the routing that applies the
operational mode and data classes (ADR-045). These tests keep it gone:

- ``bridge_integration.py`` (``BridgeService``) is deleted and nothing
  imports it;
- the vision agent answers from its own processing and makes no HTTP call
  for an image (it called the bridge first, by default, on every request).
"""

import asyncio
import re
from pathlib import Path

import httpx
import numpy as np
import pytest

import egress

REPO = Path(__file__).resolve().parents[3]
CORE = REPO / "src" / "core"


def test_bridge_service_is_deleted_and_not_imported():
    assert not (CORE / "bridge_integration.py").exists()
    pattern = re.compile(r"\bbridge_integration\b|\bBridgeService\b")
    users = [
        p.relative_to(REPO).as_posix()
        for p in CORE.rglob("*.py")
        if "tests" not in p.parts and pattern.search(p.read_text(encoding="utf-8"))
    ]
    assert not users, users


def test_no_code_calls_the_bridge_route():
    # The route never existed on the proxy; a caller would only fail, or
    # reach whatever server its URL was pointed at.
    users = [
        p.relative_to(REPO).as_posix()
        for p in CORE.rglob("*.py")
        if "tests" not in p.parts
        and "/api/bridge/route" in p.read_text(encoding="utf-8")
    ]
    assert not users, users


def test_the_vision_agent_makes_no_http_call_for_an_image(monkeypatch):
    from agents import vision_agent as va

    calls = []

    class _NoNetwork:
        def __init__(self, *a, **k):
            calls.append((a, k))
            raise AssertionError("the vision agent opened an HTTP session")

    monkeypatch.setattr(egress, "Client", _NoNetwork)
    monkeypatch.setattr(httpx, "AsyncClient", _NoNetwork)

    # Every option at its default, as create_vision_agent() builds it,
    # except the two that record results for training, which are not what
    # this test is about.
    agent = va.VisionAgent(
        config={"self_improving_enabled": False, "fine_tuning_enabled": False}
    )
    assert not hasattr(agent, "bridge_url")
    assert not hasattr(agent, "bridge_enabled")

    image = np.zeros((8, 8, 3), dtype=np.uint8)
    out = asyncio.run(
        agent.process(
            va.VisionInput(
                image=image,
                text_query="what is this?",
                mode=va.VisionMode.CLASSIFICATION,
            )
        )
    )
    assert calls == []
    assert (out.metadata or {}).get("source") != "remote_bridge"
