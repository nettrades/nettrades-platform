import asyncio
import logging

import pytest
from fastapi import HTTPException

API_KEY = "invoke-log-hygiene-test-key"
PRESENTED = "sk-live-SECRETPREFIX-0123456789"


def _call_invoke(monkeypatch, presented):
    # Call the route directly: ServiceKeyAuthMiddleware rejects a bad key
    # before the route runs, and this tests the route's own check.
    import routes.invoke as invoke_route

    monkeypatch.setenv("DISABLE_AUTH", "false")
    monkeypatch.setattr(invoke_route, "LANGGRAPH_API_KEY", API_KEY)
    return asyncio.run(invoke_route.invoke(request=None, x_api_key=presented))


def test_invalid_api_key_is_rejected_without_logging_any_of_it(monkeypatch, caplog):
    with caplog.at_level(logging.DEBUG), pytest.raises(HTTPException) as exc:
        _call_invoke(monkeypatch, PRESENTED)

    assert exc.value.status_code == 401
    logged = "\n".join(r.getMessage() for r in caplog.records)
    assert "Invalid API key attempt" in logged
    assert PRESENTED[:4] not in logged


def test_non_ascii_api_key_is_rejected_not_crashed(monkeypatch):
    with pytest.raises(HTTPException) as exc:
        _call_invoke(monkeypatch, "ключ")
    assert exc.value.status_code == 401
