"""Issue #185: the Coordinator owns the operational mode and applies it.

The three modes (ADR-045 decision 8):

    100% Sovereign AI   all requests to local GPUs; external APIs disabled
    Hybrid Mode         local first; GPU marketplace when local is exceeded
    Cloud               local -> marketplace -> external APIs

Covered here:
  - operational_mode.py without a database: which destinations each mode
    allows, how an LLM base URL is classified, and the fail-closed default;
  - supervisor routing: each mode against each failover tier, and the
    bridge to the HUB;
  - tools/llm_factory.py: a configured provider outside the organisation is
    not used unless the mode allows it;
  - operational_mode.py with PostgreSQL: migration 0004, reading, changing
    (with a change record), and a failed change;
  - app.py routes: GET and PUT /operational-mode, with what a screen needs to
    ask an administrator well (#428): who changed the mode, what is set up
    outside the organisation, and a change refused when the screen was old.

Database tests use the pg_database fixture (conftest.py): a local PostgreSQL
or NETTRADES_TEST_PG_DSN.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from urllib.parse import quote

import psycopg
import pytest
from fastapi.testclient import TestClient

import operational_mode as om
import schema_migrate as sm
import supervisor

INFRA = (
    Path(__file__).resolve().parents[3]
    / "deploy"
    / "docker"
    / "migrations"
    / "nettrades_infra"
)

LOCAL, MARKET, EXTERNAL = om.LOCAL, om.MARKETPLACE, om.EXTERNAL


@pytest.fixture(autouse=True)
def _fresh_cache():
    om.reset_cache()
    yield
    om.reset_cache()


# =============================================================================
# Modes and destinations
# =============================================================================
def test_each_mode_allows_exactly_its_destinations():
    assert om.allowed("sovereign") == {LOCAL}
    assert om.allowed("hybrid") == {LOCAL, MARKET}
    assert om.allowed("cloud") == {LOCAL, MARKET, EXTERNAL}


@pytest.mark.parametrize("mode", [None, "", "purple", "RED ", 7])
def test_an_unknown_or_unset_mode_is_sovereign(mode):
    assert om.allowed(mode) == {LOCAL}


def test_display_names_are_the_documented_ones():
    assert om.DISPLAY == {
        "sovereign": "100% Sovereign AI",
        "hybrid": "Hybrid Mode",
        "cloud": "Cloud",
    }


@pytest.mark.parametrize(
    "url",
    [
        "http://llama-cpp:8080/v1",
        "http://dynamo:8000/v1",
        "http://localhost:11434",
        "http://127.0.0.1:8080/v1",
        "http://[::1]:8080/v1",
        "http://10.8.0.5:8080/v1",
        "http://192.168.1.20/v1",
        "http://[fd00::5]:8000/v1",
    ],
)
def test_organisation_addresses_are_local(url):
    assert om.destination_of_url(url) == LOCAL


@pytest.mark.parametrize(
    "url",
    [
        "https://api.openai.com/v1",
        "https://api.anthropic.com",
        "https://8.8.8.8/v1",
        "",
        None,
        "not a url",
    ],
)
def test_other_addresses_are_external(url):
    assert om.destination_of_url(url) == EXTERNAL


def test_hosts_named_by_the_administrator_are_local(monkeypatch):
    monkeypatch.setenv(
        "NETTRADES_LOCAL_INFERENCE_HOSTS", "gpu.dc.example, h200.example"
    )
    assert om.destination_of_url("https://gpu.dc.example/v1") == LOCAL
    assert om.destination_of_url("https://H200.example:8443/v1") == LOCAL
    assert om.destination_of_url("https://other.example/v1") == EXTERNAL


def test_the_control_plane_container_receives_the_local_hosts_setting():
    import yaml

    compose = INFRA.parents[1] / "docker-compose.yaml"
    env = yaml.safe_load(compose.read_text())["services"]["langgraph-server"][
        "environment"
    ]
    assert "NETTRADES_LOCAL_INFERENCE_HOSTS=${NETTRADES_LOCAL_INFERENCE_HOSTS:-}" in env


def test_cached_mode_is_sovereign_until_read_and_after_it_expires(monkeypatch):
    assert om.cached_mode() == "sovereign"
    om._remember("cloud")
    assert om.cached_mode() == "cloud"
    monkeypatch.setattr(om, "CACHE_SECONDS", -1)
    assert om.cached_mode() == "sovereign"


def test_refresh_without_a_database_is_sovereign():
    om.configure(None)
    om._remember("cloud")
    assert asyncio.run(om.refresh()) == "sovereign"
    assert om.cached_mode() == "sovereign"


# =============================================================================
# Supervisor: each mode against each failover tier
# =============================================================================
ALL_FALLBACKS = {
    "allow_dynamo_fallback": True,
    "allow_rpc_partial_fallback": True,
    "allow_marketplace_fallback": True,
    "allow_external_api_fallback": True,
    "external_api_provider": "openai",
}


def _select(monkeypatch, mode, policy):
    """Pinned RPC, cluster unreachable, no local alternative left."""
    from rpc_scheduler import RPCScheduler

    async def unreachable(self, cluster_id):
        return False

    monkeypatch.setattr(RPCScheduler, "pre_generation_check", unreachable)
    monkeypatch.setattr(supervisor, "record_routing_event", lambda *a: None)
    hardware = {
        "dynamo_vram_mb": 0,
        "rpc_vram_mb": 0,
        "rpc_nodes": [],
        "fallback_policy": dict(policy),
    }
    if mode is not None:
        hardware["operational_mode"] = mode
    state = {"inference_track": "rpc", "rpc_cluster_id": 3, "_pin_recorded": True}
    return asyncio.run(supervisor._select_inference_track(state, hardware))


def test_sovereign_never_leaves_even_with_every_fallback_on(monkeypatch):
    with pytest.raises(supervisor.ClusterRecovering):
        _select(monkeypatch, "sovereign", ALL_FALLBACKS)


def test_unset_mode_behaves_as_sovereign(monkeypatch):
    with pytest.raises(supervisor.ClusterRecovering):
        _select(monkeypatch, None, ALL_FALLBACKS)


def test_hybrid_uses_the_marketplace(monkeypatch):
    assert _select(monkeypatch, "hybrid", ALL_FALLBACKS) == "remote_marketplace"


def test_hybrid_never_uses_an_external_api(monkeypatch):
    policy = dict(ALL_FALLBACKS, allow_marketplace_fallback=False)
    with pytest.raises(supervisor.ClusterRecovering):
        _select(monkeypatch, "hybrid", policy)


def test_cloud_follows_the_tier_order(monkeypatch):
    assert _select(monkeypatch, "cloud", ALL_FALLBACKS) == "remote_marketplace"
    policy = dict(ALL_FALLBACKS, allow_marketplace_fallback=False)
    assert _select(monkeypatch, "cloud", policy) == "remote_external"


def test_cluster_settings_only_narrow_the_mode(monkeypatch):
    none = {k: False for k in ALL_FALLBACKS if k.startswith("allow_")}
    with pytest.raises(supervisor.ClusterRecovering):
        _select(monkeypatch, "cloud", none)


@pytest.mark.parametrize(
    "mode,pinned,kept",
    [
        ("sovereign", "remote_marketplace", False),
        ("sovereign", "remote_external", False),
        ("hybrid", "remote_external", False),
        ("hybrid", "remote_marketplace", True),
        ("cloud", "remote_external", True),
    ],
)
def test_a_pin_the_mode_no_longer_allows_is_dropped(monkeypatch, mode, pinned, kept):
    monkeypatch.setattr(supervisor, "record_routing_event", lambda *a: None)
    hardware = {
        "dynamo_vram_mb": 0,
        "rpc_vram_mb": 0,
        "rpc_nodes": [],
        "fallback_policy": {},
        "operational_mode": mode,
    }
    state = {"inference_track": pinned, "_pin_recorded": True}
    track = asyncio.run(supervisor._select_inference_track(state, hardware))
    assert (track == pinned) is kept
    if not kept:
        assert track == "local"


def _bridge_route(monkeypatch, mode):
    """Run bridge_route() in ``mode`` and return the state and every URL it
    tried to reach, through httpx or aiohttp (the hardware query is faked)."""
    import aiohttp
    import httpx

    urls = []

    class Recorder:
        def __init__(self, *a, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        def _record(self, url, *a, **kw):
            urls.append(str(url))
            raise httpx.ConnectError("no network in this test")

        def __getattr__(self, name):
            if name in ("get", "post", "put", "request", "stream"):
                return self._record
            raise AttributeError(name)

    async def hardware(company_id):
        return {
            "dynamo_vram_mb": 8192,
            "rpc_vram_mb": 0,
            "rpc_nodes": [],
            "rpc_cluster_id": None,
            "fallback_policy": {},
        }

    async def refresh():
        return mode

    monkeypatch.setattr(supervisor, "_get_available_hardware", hardware)
    monkeypatch.setattr(supervisor.operational_mode, "refresh", refresh)
    monkeypatch.setattr(supervisor, "record_routing_event", lambda *a: None)
    monkeypatch.setattr(httpx, "AsyncClient", Recorder)
    monkeypatch.setattr(aiohttp, "ClientSession", Recorder)
    state = asyncio.run(
        supervisor.bridge_route({"intent": "general", "company_id": 1, "messages": []})
    )
    return state, urls


@pytest.mark.parametrize("mode", ["sovereign", "hybrid", "cloud"])
def test_no_mode_sends_the_request_anywhere_from_bridge_route(monkeypatch, mode):
    # The retired bridge (#259) is gone: in every mode the request stays on
    # the local track, and bridge_route() makes no outbound call of its own.
    # Remote placement is ADR-045's (#250), under the same mode limit.
    state, urls = _bridge_route(monkeypatch, mode)
    assert urls == []
    assert state["route_source"] == "local"
    assert not any("/api/bridge/" in u for u in urls)


# =============================================================================
# LLM factory: the local engine (#25)
# =============================================================================
def _factory(monkeypatch, base_url):
    from tools import llm_factory

    f = llm_factory.LLMFactory()
    f.clear_cache()  # the factory is shared; start each test without cached LLMs
    monkeypatch.setenv("LLM_BASE_URL", base_url)
    monkeypatch.setenv("MODEL_NAME", "test-model")
    return f


def test_an_engine_outside_the_organisation_is_refused_unless_cloud(monkeypatch):
    f = _factory(monkeypatch, "https://api.openai.com/v1")
    om._remember("sovereign")
    assert f.get_llm(company_id=1) is None
    om._remember("hybrid")
    assert f.get_llm(company_id=1) is None
    om._remember("cloud")
    assert f.get_llm(company_id=1) is not None


def test_a_cached_external_llm_is_refused_after_the_mode_tightens(monkeypatch):
    f = _factory(monkeypatch, "https://api.openai.com/v1")
    om._remember("cloud")
    assert f.get_llm(company_id=1) is not None
    om._remember("sovereign")
    assert f.get_llm(company_id=1) is None


def test_the_local_engine_works_in_every_mode(monkeypatch):
    f = _factory(monkeypatch, "http://llama-cpp:8080/v1")
    for mode in ("sovereign", "hybrid", "cloud"):
        om._remember(mode)
        assert f.get_llm(company_id=1) is not None, mode


def test_the_factory_has_no_marketplace_overflow_of_its_own(monkeypatch):
    """Overflow is placement's local queue (ADR-045); the factory only ever
    builds the local engine's model, in every mode."""
    from tools import llm_factory

    for name in ("_check_gpu_overflow", "_create_nettrades_ai_llm"):
        assert not hasattr(llm_factory.LLMFactory, name), name
    f = _factory(monkeypatch, "http://llama-cpp:8080/v1")
    om._remember("cloud")
    llm = f.get_llm(company_id=1)
    assert str(llm.openai_api_base) == "http://llama-cpp:8080/v1"


# =============================================================================
# Store (PostgreSQL)
# =============================================================================
@pytest.fixture
def infra(pg_database):
    dsn = pg_database()
    sm.migrate(dsn, INFRA, log=lambda *_: None)
    return dsn


def run(dsn, coro_fn):
    from psycopg_pool import AsyncConnectionPool

    async def main():
        pool = AsyncConnectionPool(dsn, min_size=1, max_size=2, open=False)
        await pool.open(wait=True)
        try:
            return await coro_fn(pool)
        finally:
            await pool.close()

    return asyncio.run(main())


def q(dsn, sql, *args):
    with psycopg.connect(dsn) as c:
        return c.execute(sql, args).fetchall()


def execute(dsn, sql, *args):
    with psycopg.connect(dsn) as c:
        c.execute(sql, args)


def test_0004_applies_on_top_of_0003_and_starts_sovereign(pg_database, tmp_path):
    dsn = pg_database()
    upto3 = tmp_path / "m"
    upto3.mkdir()
    for name in ("0001_baseline.sql", "0002_node_state.sql", "0003_node_enrolment.sql"):
        (upto3 / name).write_text((INFRA / name).read_text())
    sm.migrate(dsn, upto3, log=lambda *_: None)
    sm.migrate(dsn, INFRA, log=lambda *_: None)
    assert q(dsn, "SELECT mode FROM nettrades_operational_mode") == [("sovereign",)]
    # Applying again changes nothing (the runner records 0004 once).
    sm.migrate(dsn, INFRA, log=lambda *_: None)
    assert q(dsn, "SELECT count(*) FROM nettrades_operational_mode") == [(1,)]


def test_a_rollback_to_the_previous_release_is_accepted(infra, tmp_path):
    # ADR-041: after a rollback, the previous release's runner (0001-0003)
    # starts against a database that already has 0004. It must accept it,
    # and the previous release's tables keep working (0004 only adds tables).
    prev = tmp_path / "prev"
    prev.mkdir()
    for name in ("0001_baseline.sql", "0002_node_state.sql", "0003_node_enrolment.sql"):
        (prev / name).write_text((INFRA / name).read_text())
    lines = []
    assert sm.migrate(infra, prev, log=lines.append) == 0
    assert any("ahead of this release" in line for line in lines)
    execute(
        infra,
        "INSERT INTO nettrades_node_enrolment_token (token_hash, expires_at)"
        " VALUES ('h', now() + interval '1 hour')",
    )
    assert q(infra, "SELECT count(*) FROM nettrades_node_enrolment_token") == [(1,)]


def test_only_known_modes_and_one_row_can_be_stored(infra):
    with pytest.raises(psycopg.errors.CheckViolation):
        execute(infra, "UPDATE nettrades_operational_mode SET mode='purple'")
    with pytest.raises(psycopg.errors.CheckViolation):
        execute(
            infra,
            "INSERT INTO nettrades_operational_mode (id, mode) VALUES (2, 'cloud')",
        )


def test_change_is_stored_recorded_and_read_back(infra):
    async def go(pool):
        om.configure(pool)
        assert await om.refresh() == "sovereign"
        row = await om.set_mode(pool, "hybrid", changed_by="service")
        assert row["mode"] == "hybrid"
        assert om.cached_mode() == "hybrid"
        om.reset_cache()
        return await om.refresh()

    assert run(infra, go) == "hybrid"
    assert q(
        infra,
        "SELECT previous_mode, mode, changed_by FROM nettrades_operational_mode_change",
    ) == [("sovereign", "hybrid", "service")]


def test_an_unknown_mode_is_refused_and_nothing_changes(infra):
    async def go(pool):
        with pytest.raises(ValueError):
            await om.set_mode(pool, "purple", changed_by="service")
        return await om.read(pool)

    assert run(infra, go)["mode"] == "sovereign"


def test_a_failed_save_leaves_the_previous_mode(infra):
    async def go(pool):
        await om.set_mode(pool, "hybrid", changed_by="service")
        async with pool.connection() as conn:
            await conn.execute("DROP TABLE nettrades_operational_mode_change")
        with pytest.raises(psycopg.Error):
            await om.set_mode(pool, "cloud", changed_by="service")
        return await om.read(pool)

    assert run(infra, go)["mode"] == "hybrid"


def test_an_unreadable_mode_is_sovereign(infra):
    async def go(pool):
        await om.set_mode(pool, "cloud", changed_by="service")
        async with pool.connection() as conn:
            await conn.execute("DROP TABLE nettrades_operational_mode")
        om.configure(pool)
        return await om.refresh()

    assert run(infra, go) == "sovereign"


# =============================================================================
# Routes (app.py)
# =============================================================================
SERVICE_KEY = "test-service-key-0123456789"
KEY = {"X-API-Key": SERVICE_KEY}


def _client(monkeypatch, infra, pg_database):
    monkeypatch.setenv("INFRA_DATABASE_URL", infra)
    monkeypatch.setenv("CHECKPOINT_DATABASE_URL", pg_database())
    monkeypatch.setenv("NETTRADES_ODOO_NODE_IMPORT", "off")
    monkeypatch.setenv("LANGGRAPH_API_KEY", SERVICE_KEY)
    import app as app_module

    return TestClient(app_module.app, raise_server_exceptions=False)


def test_routes_need_the_service_key(monkeypatch, infra, pg_database):
    with _client(monkeypatch, infra, pg_database) as c:
        assert c.get("/operational-mode").status_code == 401
        assert c.put("/operational-mode", json={"mode": "cloud"}).status_code == 401


def test_get_and_put(monkeypatch, infra, pg_database):
    with _client(monkeypatch, infra, pg_database) as c:
        r = c.get("/operational-mode", headers=KEY)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["mode"] == "sovereign"
        assert body["name"] == "100% Sovereign AI"
        assert body["allows"] == {
            "local": True,
            "marketplace": False,
            "external": False,
        }

        r = c.put("/operational-mode", headers=KEY, json={"mode": "cloud"})
        assert r.status_code == 200, r.text
        assert r.json()["mode"] == "cloud"
        assert r.json()["allows"]["external"] is True
        assert c.get("/operational-mode", headers=KEY).json()["mode"] == "cloud"

        assert (
            c.put("/operational-mode", headers=KEY, json={"mode": "purple"}).status_code
            == 422
        )


def test_a_put_that_cannot_be_saved_returns_an_error_and_the_mode_in_force(
    monkeypatch, infra, pg_database
):
    with _client(monkeypatch, infra, pg_database) as c:
        assert (
            c.put("/operational-mode", headers=KEY, json={"mode": "hybrid"}).status_code
            == 200
        )
        execute(infra, "DROP TABLE nettrades_operational_mode_change")
        r = c.put("/operational-mode", headers=KEY, json={"mode": "cloud"})
        assert r.status_code == 503
        assert r.json()["detail"]["mode_in_force"] == "hybrid"
        assert c.get("/operational-mode", headers=KEY).json()["mode"] == "hybrid"


def test_a_change_decided_on_an_old_screen_is_refused(monkeypatch, infra, pg_database):
    # Two administrators see 100% Sovereign AI. One switches to Hybrid Mode.
    # The other was asked about the step from 100% Sovereign AI, so the
    # answer no longer counts: the screen has to ask again.
    with _client(monkeypatch, infra, pg_database) as c:

        def switch(mode, previous):
            return c.put(
                "/operational-mode",
                headers=KEY,
                json={"mode": mode, "previous_mode": previous},
            )

        assert switch("hybrid", "sovereign").status_code == 200
        r = switch("cloud", "sovereign")
        assert r.status_code == 409, r.text
        assert r.json()["detail"]["mode_in_force"] == "hybrid"
        assert r.json()["detail"]["name"] == "Hybrid Mode"
        assert c.get("/operational-mode", headers=KEY).json()["mode"] == "hybrid"
        assert switch("cloud", "purple").status_code == 422
    assert q(
        infra, "SELECT previous_mode, mode FROM nettrades_operational_mode_change"
    ) == [("sovereign", "hybrid")]


def test_a_screen_with_the_service_key_says_who_pressed_the_button(
    monkeypatch, infra, pg_database
):
    with _client(monkeypatch, infra, pg_database) as c:

        def switch(name):
            who = {"X-NETTRADES-On-Behalf-Of": name}
            return c.put(
                "/operational-mode", headers={**KEY, **who}, json={"mode": "hybrid"}
            )

        assert c.get("/operational-mode", headers=KEY).json()["changed_by_name"] == ""
        r = switch(" Ada%20L. ")
        assert r.status_code == 200, r.text
        assert (r.json()["changed_by"], r.json()["changed_by_name"]) == (
            "service:Ada L.",
            "Ada L.",
        )
        seen = c.get("/operational-mode", headers=KEY).json()
        assert seen["changed_by_name"] == "Ada L."
        # A header holds only ASCII; a name can have any letters.
        r = switch(quote("آدا"))
        assert r.json()["changed_by_name"] == "آدا"
        for bad in ("", "%20", "a%0Ab", "x" * 121, "%FF"):
            assert switch(bad).status_code == 400, bad
    assert q(infra, "SELECT changed_by FROM nettrades_operational_mode_change") == [
        ("service:Ada L.",),
        ("service:آدا",),
    ]


def test_the_answer_names_what_is_set_up_outside_the_organisation(
    monkeypatch, infra, pg_database
):
    # A screen says it before an administrator allows a looser mode. The
    # name of the host is enough: an address can hold a password.
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    monkeypatch.setenv("LLM_BASE_URL", "https://user:pw@api.example.com/v1?key=k")
    with _client(monkeypatch, infra, pg_database) as c:

        def connected():
            return c.get("/operational-mode", headers=KEY).json()["connected"]

        assert connected() == {"marketplace": [], "external": ["api.example.com"]}
        monkeypatch.setenv("LLM_BASE_URL", "http://llama-cpp:8080/v1")
        assert connected() == {"marketplace": [], "external": []}
