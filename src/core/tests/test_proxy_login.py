"""odoo_proxy/auth.py: throttling, non-blocking login, session expiry."""

import asyncio
import importlib.util
import logging
import sys
import time
from datetime import timedelta

import httpx
import pytest
from fastapi import FastAPI

from conftest import REPO


@pytest.fixture()
def auth(monkeypatch):
    monkeypatch.setenv("ODOO_URL", "http://odoo.invalid:8069")
    monkeypatch.setenv("ODOO_DB", "db")
    spec = importlib.util.spec_from_file_location(
        "proxy_auth_under_test", REPO / "src/core/odoo_proxy/auth.py"
    )
    mod = importlib.util.module_from_spec(spec)
    sys.modules["proxy_auth_under_test"] = mod
    spec.loader.exec_module(mod)
    mod._valkey_client = None  # force the in-process fallback store
    mod.ODOO_URL = "http://odoo.invalid:8069"
    return mod


class _Resp:
    status_code = 200

    def __init__(self, result):
        self._r = result

    def json(self):
        return self._r


def _app(auth):
    app = FastAPI()
    app.include_router(auth.router)

    @app.get("/ping")
    async def ping():
        return {"ok": True}

    return app


def _client(app):
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://t"
    )


# ---- throttle --------------------------------------------------------------
def test_throttle_blocks_after_limit_and_recovers_after_window(auth):
    t = [0.0]
    th = auth.LoginThrottle(max_failures=3, window=60, clock=lambda: t[0])
    for _ in range(3):
        assert th.retry_after("k") == 0
        th.record_failure("k")
    assert 0 < th.retry_after("k") <= 61
    assert th.retry_after("other") == 0  # other keys unaffected
    t[0] = 61
    assert th.retry_after("k") == 0  # window passed


def test_success_resets_the_counter(auth):
    th = auth.LoginThrottle(max_failures=2, window=60, clock=lambda: 0.0)
    th.record_failure("k")
    th.record_failure("k")
    assert th.retry_after("k") > 0
    th.reset("k")
    assert th.retry_after("k") == 0


def test_throttle_memory_is_bounded(auth, monkeypatch):
    monkeypatch.setattr(auth, "_MAX_THROTTLE_KEYS", 100)
    th = auth.LoginThrottle()
    for i in range(1000):
        th.record_failure(f"k{i}")
    assert len(th._failures) <= 100


def test_endpoint_returns_429_with_retry_after_after_repeated_failures(
    auth, monkeypatch
):
    monkeypatch.setattr(auth.requests, "post", lambda *a, **k: _Resp({"result": False}))
    auth._login_throttle = auth.LoginThrottle(max_failures=5, window=300)

    async def run():
        async with _client(_app(auth)) as c:
            codes = [
                (
                    await c.post(
                        "/auth/login", json={"username": "bob", "password": "x"}
                    )
                ).status_code
                for _ in range(7)
            ]
            other = await c.post(
                "/auth/login", json={"username": "alice", "password": "x"}
            )
            blocked = await c.post(
                "/auth/login", json={"username": "bob", "password": "x"}
            )
            return codes, other.status_code, blocked

    codes, other, blocked = asyncio.run(run())
    assert codes == [401] * 5 + [429] * 2
    assert other == 401  # a different account is not locked out
    assert int(blocked.headers["retry-after"]) > 0


def test_successful_login_resets_and_creates_a_session(auth, monkeypatch):
    monkeypatch.setattr(auth.requests, "post", lambda *a, **k: _Resp({"result": 7}))
    auth._login_throttle = auth.LoginThrottle(max_failures=2, window=300)
    auth._login_throttle.record_failure("testclient|bob")

    async def run():
        async with _client(_app(auth)) as c:
            return await c.post(
                "/auth/login", json={"username": "bob", "password": "ok"}
            )

    r = asyncio.run(run())
    assert r.status_code == 200
    assert auth._get_session(r.json()["session_id"])["user_id"] == 7


# ---- the event loop must not be blocked by a slow Odoo ----------------------
def test_slow_odoo_does_not_freeze_the_event_loop(auth, monkeypatch):
    def slow_post(*a, **k):
        time.sleep(0.4)
        return _Resp({"result": 3})

    monkeypatch.setattr(auth.requests, "post", slow_post)
    auth._login_throttle = auth.LoginThrottle(max_failures=100)

    async def run():
        async with _client(_app(auth)) as c:
            logins = [
                asyncio.create_task(
                    c.post("/auth/login", json={"username": f"u{i}", "password": "p"})
                )
                for i in range(4)
            ]
            await asyncio.sleep(0.05)  # let them start
            t = time.perf_counter()
            await c.get("/ping")
            ping_latency = time.perf_counter() - t
            await asyncio.gather(*logins)
            return ping_latency

    latency = asyncio.run(run())
    assert (
        latency < 0.2
    ), f"/ping took {latency:.2f}s: the event loop was blocked by the Odoo call"


# ---- sessions --------------------------------------------------------------
def test_fallback_sessions_expire(auth, monkeypatch):
    auth._store_session("s1", {"user_id": 1})
    assert auth._get_session("s1") == {"user_id": 1}
    monkeypatch.setattr(auth, "SESSION_TTL", timedelta(seconds=-1))
    auth._store_session("s2", {"user_id": 2})
    assert auth._get_session("s2") is None  # already expired
    assert "s2" not in auth._fallback_sessions


def test_fallback_sessions_are_capped_and_oldest_evicted(auth, monkeypatch):
    monkeypatch.setattr(auth, "MAX_FALLBACK_SESSIONS", 50)
    for i in range(200):
        auth._store_session(f"s{i}", {"i": i})
    assert len(auth._fallback_sessions) <= 50
    assert auth._get_session("s199") == {"i": 199}
    assert auth._get_session("s0") is None


def test_delete_session(auth):
    auth._store_session("x", {"a": 1})
    auth._delete_session("x")
    assert auth._get_session("x") is None


def test_usernames_are_logged_escaped_not_raw(auth, monkeypatch, caplog):
    monkeypatch.setattr(auth.requests, "post", lambda *a, **k: _Resp({"result": False}))
    auth._login_throttle = auth.LoginThrottle(max_failures=100)

    async def run():
        async with _client(_app(auth)) as c:
            await c.post(
                "/auth/login",
                json={"username": "bob\nINFO forged entry", "password": "x"},
            )

    with caplog.at_level(logging.WARNING):
        asyncio.run(run())
    assert caplog.records
    assert all("\n" not in r.getMessage() for r in caplog.records)
