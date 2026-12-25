"""Issue #23: the Coordinator's own databases through connection pools.

nettrades_infra (platform state) and checkpoints (LangGraph) are reached
through psycopg AsyncConnectionPools that need nothing from Odoo. Odoo is
reached only through odoo-proxy (ADR-021, ADR-027), never by a direct
database connection. A single shared AsyncConnection, as before, is not
safe for concurrent requests.
"""

from __future__ import annotations

from pathlib import Path

import psycopg
import pytest
import yaml
from fastapi.testclient import TestClient

REPO = Path(__file__).resolve().parents[3]


def test_compose_gives_the_control_plane_the_infra_database():
    svc = yaml.safe_load((REPO / "deploy/docker/docker-compose.yaml").read_text())[
        "services"
    ]["langgraph-server"]
    env = {
        e.split("=", 1)[0]: e.split("=", 1)[1] for e in svc["environment"] if "=" in e
    }
    assert env["INFRA_DATABASE_URL"].endswith("@postgres:5432/nettrades_infra")
    assert env["CHECKPOINT_DATABASE_URL"].endswith("@postgres:5432/checkpoints")


@pytest.fixture
def coordinator(monkeypatch, pg_database):
    """The real app, its lifespan run against two fresh databases, Odoo absent."""
    infra, ckpt = pg_database(), pg_database()
    monkeypatch.setenv("INFRA_DATABASE_URL", infra)
    monkeypatch.setenv("CHECKPOINT_DATABASE_URL", ckpt)
    # Odoo and odoo-proxy are stopped: nothing listens on port 9.
    monkeypatch.setenv("ODOO_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("ODOO_PROXY_URL", "http://127.0.0.1:9")
    import app as app_module

    with TestClient(app_module.app, raise_server_exceptions=False) as client:
        yield client, app_module, infra, ckpt


def test_starts_with_odoo_stopped_and_reports_both_databases(coordinator):
    client, app_module, _, _ = coordinator
    from psycopg_pool import AsyncConnectionPool

    pools = app_module.app.state.db
    assert isinstance(pools.infra, AsyncConnectionPool)
    assert isinstance(pools.checkpoints, AsyncConnectionPool)
    r = client.get("/ready")
    assert r.status_code == 200, r.text
    assert r.json()["databases"] == {"nettrades_infra": "ok", "checkpoints": "ok"}
    # The LangGraph checkpointer is on the pool, and its tables exist.
    assert client.get("/health").status_code == 200  # liveness, unchanged


def test_checkpointer_schema_is_in_the_checkpoints_database(coordinator):
    _, _, _, ckpt = coordinator
    with psycopg.connect(ckpt) as c:
        tables = {
            r[0]
            for r in c.execute(
                "SELECT tablename FROM pg_tables WHERE schemaname='public'"
            )
        }
    assert "checkpoints" in tables


def test_ready_is_503_when_a_database_goes_away(coordinator, pg_server):
    client, _, infra, _ = coordinator
    name = infra.rsplit("/", 1)[1]
    with psycopg.connect(f"{pg_server}/postgres", autocommit=True) as c:
        c.execute(f'DROP DATABASE "{name}" WITH (FORCE)')
    r = client.get("/ready")
    assert r.status_code == 503
    body = r.json()
    assert body["databases"]["nettrades_infra"] == "unavailable"
    assert body["databases"]["checkpoints"] == "ok"
    assert "postgres" not in r.text.lower()  # public endpoint: no connection details


def test_startup_fails_loudly_without_the_infra_database(
    monkeypatch, pg_server, pg_database
):
    monkeypatch.setenv(
        "INFRA_DATABASE_URL", f"{pg_server}/does_not_exist_{id(monkeypatch)}"
    )
    monkeypatch.setenv("CHECKPOINT_DATABASE_URL", pg_database())
    monkeypatch.setenv("NETTRADES_DB_CONNECT_TIMEOUT", "3")
    import app as app_module

    with pytest.raises(Exception):
        with TestClient(app_module.app):
            pass


def test_ready_is_public_and_health_stays_liveness(monkeypatch):
    # Without the lifespan there are no pools: alive, but not ready.
    monkeypatch.setenv("LANGGRAPH_API_KEY", "test-service-key")
    import app as app_module

    c = TestClient(app_module.app, raise_server_exceptions=False)
    assert c.get("/health").status_code == 200
    r = c.get("/ready")
    assert r.status_code == 503  # not 401: public, like /health
    assert r.json()["databases"] == {
        "nettrades_infra": "unavailable",
        "checkpoints": "unavailable",
    }


def test_container_healthcheck_uses_readiness():
    svc = yaml.safe_load((REPO / "deploy/docker/docker-compose.yaml").read_text())[
        "services"
    ]["langgraph-server"]
    assert "http://localhost:8000/ready" in svc["healthcheck"]["test"]


# --- review follow-ups (16 Dec 2026) -----------------------------------------


def test_no_default_credentials_in_source():
    # A fallback "odoo:password@postgres" URL would connect with a guessable
    # password whenever the environment forgot to set the real one.
    src = (REPO / "src/core/db.py").read_text()
    assert "password@" not in src


def test_missing_database_urls_fail_loudly_and_name_the_variable(monkeypatch):
    import asyncio

    import db

    for name in ("INFRA_DATABASE_URL", "CHECKPOINT_DATABASE_URL"):
        monkeypatch.setenv("INFRA_DATABASE_URL", "postgresql://u@h/nettrades_infra")
        monkeypatch.setenv("CHECKPOINT_DATABASE_URL", "postgresql://u@h/checkpoints")
        monkeypatch.delenv(name)
        with pytest.raises(RuntimeError, match=name):
            asyncio.run(db.open_pools())


def test_readiness_timeout_is_configurable(monkeypatch):
    import db

    monkeypatch.setenv("NETTRADES_DB_CHECK_TIMEOUT", "7")
    assert db.check_timeout() == 7.0
    monkeypatch.setenv("NETTRADES_DB_CHECK_TIMEOUT", "nonsense")
    assert db.check_timeout() == db.DEFAULT_CHECK_TIMEOUT
    monkeypatch.delenv("NETTRADES_DB_CHECK_TIMEOUT")
    assert db.check_timeout() == db.DEFAULT_CHECK_TIMEOUT


def test_ready_is_public_in_both_auth_layers():
    import app as app_module
    from middleware.auth import _public_paths

    assert "/ready" in _public_paths()
    assert "/ready" in app_module.PUBLIC_PATHS


def test_replicas_that_start_together_set_up_one_after_the_other(pg_database):
    """alone(): two that begin at once, and one that waits too long."""
    import asyncio

    from psycopg_pool import AsyncConnectionPool

    import db

    locks, dsn, at_it, most = pg_database(), pg_database(), [], []

    async def replica(pool):
        async with db.alone(pool, "test"):
            at_it.append(1)
            most.append(len(at_it))
            async with await psycopg.AsyncConnection.connect(
                dsn, autocommit=True
            ) as conn:
                await conn.execute("CREATE TABLE IF NOT EXISTS t (n int)")
                await conn.execute(
                    "CREATE INDEX CONCURRENTLY IF NOT EXISTS t_n ON t (n)"
                )
            at_it.pop()

    async def main():
        async with AsyncConnectionPool(locks, min_size=1) as a:
            async with AsyncConnectionPool(locks, min_size=1) as b:
                await asyncio.gather(replica(a), replica(b))
                async with db.alone(a, "test"):
                    with pytest.raises(TimeoutError):
                        async with db.alone(b, "test", within=0.3):
                            raise AssertionError("two at once")

    asyncio.run(asyncio.wait_for(main(), 30))
    assert most == [1, 1]
