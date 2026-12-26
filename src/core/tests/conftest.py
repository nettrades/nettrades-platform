"""Shared pytest setup.

The service uses bare imports (``from supervisor import ...``) because the
Docker image runs with ``src/core`` as the working directory.  Mirror that here
so the modules can be imported without installing a package.
"""

import os
import sys
from pathlib import Path

CORE = Path(__file__).resolve().parents[1]
REPO = CORE.parents[1]
for p in (str(CORE),):
    if p not in sys.path:
        sys.path.insert(0, p)

# Safe defaults for importing the app; individual tests override as needed.
os.environ.setdefault("LANGGRAPH_API_KEY", "test-service-key")
os.environ.setdefault("ODOO_API_KEY", "x")
os.environ.setdefault("PROXY_API_KEY", "y")
os.environ.setdefault("ENVIRONMENT", "production")


# ---------------------------------------------------------------------------
# A throwaway PostgreSQL server for tests that need a real database.
# NETTRADES_TEST_PG_DSN (a superuser DSN, no database name) wins; otherwise
# the initdb/pg_ctl binaries, which GitHub's ubuntu-24.04 runners include.
# Tests that use it are skipped, with the reason, when neither is available.
# ---------------------------------------------------------------------------
import glob as _glob
import shutil as _shutil
import socket as _socket
import subprocess as _subprocess

import pytest as _pytest


@_pytest.fixture(scope="session")
def pg_server(tmp_path_factory):
    if os.environ.get("NETTRADES_TEST_PG_DSN"):
        yield os.environ["NETTRADES_TEST_PG_DSN"].rstrip("/")
        return
    bins = sorted(_glob.glob("/usr/lib/postgresql/*/bin/initdb"))
    initdb = _shutil.which("initdb") or (bins[-1] if bins else None)
    if not initdb:
        _pytest.skip("no PostgreSQL: set NETTRADES_TEST_PG_DSN or install initdb")
    bindir = Path(initdb).parent
    root = tmp_path_factory.mktemp("pgsrv")
    data, sock = root / "data", root / "sock"
    sock.mkdir()
    _subprocess.run(
        [str(bindir / "initdb"), "-D", str(data), "-U", "postgres", "-A", "trust"],
        check=True,
        capture_output=True,
    )
    with _socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    _subprocess.run(
        [
            str(bindir / "pg_ctl"),
            "-D",
            str(data),
            "-w",
            "-l",
            str(root / "log"),
            "-o",
            f"-p {port} -k {sock} -c listen_addresses=127.0.0.1",
            "start",
        ],
        check=True,
        capture_output=True,
    )
    try:
        yield f"postgresql://postgres@127.0.0.1:{port}"
    finally:
        _subprocess.run(
            [str(bindir / "pg_ctl"), "-D", str(data), "-m", "fast", "stop"],
            capture_output=True,
        )


@_pytest.fixture
def pg_database(pg_server):
    """Factory: pg_database() creates a new empty database and returns its DSN."""
    import uuid

    import psycopg

    made = []

    def make():
        name = "nt_t_" + uuid.uuid4().hex[:12]
        with psycopg.connect(f"{pg_server}/postgres", autocommit=True) as c:
            c.execute(f'CREATE DATABASE "{name}"')
        made.append(name)
        return f"{pg_server}/{name}"

    yield make
    import psycopg

    with psycopg.connect(f"{pg_server}/postgres", autocommit=True) as c:
        for name in made:
            c.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


@_pytest.fixture(autouse=True)
def _no_rpc_cluster_is_left():
    """What a test has said about the RPC cluster (a_cluster.py) ends with
    it."""
    yield
    if "rpc_scheduler" in sys.modules:
        sys.modules["rpc_scheduler"].end()
