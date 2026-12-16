"""Coordinator schema migrations run automatically on upgrade (ADR-041).

The first group needs no database. The second needs PostgreSQL: either
NETTRADES_TEST_PG_DSN (a superuser DSN for a throwaway server), or the
`initdb`/`pg_ctl` binaries, which GitHub's ubuntu-24.04 runners include.
"""

from __future__ import annotations

import glob
import os
import shutil
import socket
import subprocess
import threading
import uuid
from pathlib import Path

import pytest
import yaml

import schema_migrate as sm
from schema_migrate import MigrationError

CORE = Path(__file__).resolve().parents[1]
REPO = CORE.parents[1]
INFRA = REPO / "deploy/docker/migrations/nettrades_infra"
COMPOSE = REPO / "deploy/docker/docker-compose.yaml"


def write(folder: Path, files: dict[str, str]) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for name, body in files.items():
        (folder / name).write_text(body)
    return folder


# --- wiring: the migrations actually run on every start ----------------------


def services():
    return yaml.safe_load(COMPOSE.read_text())["services"]


def test_control_plane_waits_for_migrations():
    deps = services()["langgraph-server"]["depends_on"]
    assert isinstance(deps, dict), "depends_on must be a map to carry conditions"
    assert deps["infra-migrate"]["condition"] == "service_completed_successfully"


def test_migrate_service_runs_the_runner_on_the_infra_folder():
    svc = services()["infra-migrate"]
    cmd = svc["command"]
    assert cmd[:2] == ["python", "schema_migrate.py"]
    assert (
        cmd[cmd.index("--dir") + 1] == "/app/deploy/docker/migrations/nettrades_infra"
    )
    env = {e.split("=", 1)[0]: e.split("=", 1)[1] for e in svc["environment"]}
    assert env["MIGRATIONS_DATABASE_URL"].endswith("@postgres:5432/nettrades_infra")
    assert svc["restart"] == "no"
    assert svc["depends_on"]["postgres"]["condition"] == "service_healthy"


def test_image_contains_the_migrations():
    dockerfile = (REPO / "deploy/docker/Dockerfile.langgraph").read_text()
    assert "COPY deploy/docker/migrations/ /app/deploy/docker/migrations/" in dockerfile


def test_installer_script_applies_the_baseline_from_its_new_place():
    script = (REPO / "scripts/init-databases.sh").read_text()
    assert (
        'INIT_INFRA="$DEPLOY_DIR/migrations/nettrades_infra/0001_baseline.sql"'
        in script
    )
    assert not (REPO / "deploy/docker/init-infra.sql").exists()


# --- files and planning (no database) ----------------------------------------


def test_repository_migrations_are_valid():
    ms = sm.load_migrations(INFRA)
    assert ms[0].version == 1 and ms[0].name == "baseline"


def test_loads_in_order_and_ignores_non_sql(tmp_path):
    d = write(
        tmp_path,
        {
            "0002_b.sql": "B",
            "0001_a.sql": "A",
            "README.md": "x",
            "0001_a.sql:Zone.Identifier": "x",
        },
    )
    assert [(m.version, m.name) for m in sm.load_migrations(d)] == [(1, "a"), (2, "b")]


@pytest.mark.parametrize(
    "files,msg",
    [
        ({"1_a.sql": ""}, "bad migration file name"),
        ({"0001_A.sql": ""}, "bad migration file name"),
        ({"0001_a.sql": "", "0001_b.sql": ""}, "two migrations numbered 0001"),
        ({"0001_a.sql": "", "0003_c.sql": ""}, "no gaps"),
        ({"0002_b.sql": ""}, "no gaps"),
    ],
)
def test_rejects_bad_folders(tmp_path, files, msg):
    with pytest.raises(MigrationError, match=msg):
        sm.load_migrations(write(tmp_path, files))


def test_checksum_ignores_windows_line_endings():
    assert sm.checksum(b"a;\r\nb;\r\n") == sm.checksum(b"a;\nb;\n")
    assert sm.checksum(b"a;\n") != sm.checksum(b"b;\n")


def test_plan(tmp_path):
    ms = sm.load_migrations(write(tmp_path, {"0001_a.sql": "A", "0002_b.sql": "B"}))
    pending, ahead = sm.plan(ms, {1: ms[0].checksum})
    assert [m.version for m in pending] == [2] and ahead == []


def test_plan_refuses_an_edited_migration(tmp_path):
    ms = sm.load_migrations(write(tmp_path, {"0001_a.sql": "A"}))
    with pytest.raises(MigrationError, match="changed after it was applied"):
        sm.plan(ms, {1: sm.checksum(b"something else")})


def test_plan_accepts_a_database_ahead_of_the_code(tmp_path):
    # A rollback to the previous images: expand/contract makes this safe.
    ms = sm.load_migrations(write(tmp_path, {"0001_a.sql": "A"}))
    pending, ahead = sm.plan(ms, {1: ms[0].checksum, 2: "x"})
    assert pending == [] and ahead == [2]


def test_main_needs_a_dsn(monkeypatch, tmp_path, capsys):
    monkeypatch.delenv("MIGRATIONS_DATABASE_URL", raising=False)
    assert sm.main(["--dir", str(tmp_path)]) == 2


# --- against PostgreSQL ------------------------------------------------------


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def pg_server(tmp_path_factory):
    """Yield a superuser DSN (without dbname) for a throwaway server."""
    if os.environ.get("NETTRADES_TEST_PG_DSN"):
        yield os.environ["NETTRADES_TEST_PG_DSN"]
        return
    bins = sorted(glob.glob("/usr/lib/postgresql/*/bin/initdb"))
    initdb = shutil.which("initdb") or (bins[-1] if bins else None)
    if not initdb:
        pytest.skip("no PostgreSQL: set NETTRADES_TEST_PG_DSN or install initdb")
    bindir = Path(initdb).parent
    root = tmp_path_factory.mktemp("pg")
    data, sock = root / "data", root / "sock"
    sock.mkdir()
    subprocess.run(
        [str(bindir / "initdb"), "-D", str(data), "-U", "postgres", "-A", "trust"],
        check=True,
        capture_output=True,
    )
    port = _free_port()
    subprocess.run(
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
        subprocess.run(
            [str(bindir / "pg_ctl"), "-D", str(data), "-m", "fast", "stop"],
            capture_output=True,
        )


@pytest.fixture
def dsn(pg_server):
    """A DSN for a database that does not exist yet; dropped afterwards."""
    import psycopg

    name = "nt_mig_" + uuid.uuid4().hex[:12]
    yield f"{pg_server.rstrip('/')}/{name}"
    with psycopg.connect(f"{pg_server.rstrip('/')}/postgres", autocommit=True) as c:
        c.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def q(dsn, sql, *args):
    import psycopg

    with psycopg.connect(dsn) as c:
        return c.execute(sql, args or None).fetchall()


def tables(dsn):
    return {
        r[0]
        for r in q(dsn, "SELECT tablename FROM pg_tables WHERE schemaname='public'")
    }


def test_fresh_install_creates_database_and_applies_the_baseline(dsn):
    # Exactly the migrations in the repository folder (it grows: 0002, ...).
    shipped = sm.load_migrations(INFRA)
    assert sm.migrate(dsn, INFRA, log=lambda *_: None) == len(shipped)
    t = tables(dsn)
    assert {"nettrades_rpc_node", "nettrades_admin_audit", sm.TABLE} <= t
    assert len(t - {sm.TABLE}) >= 10
    assert q(dsn, f"SELECT version, name FROM {sm.TABLE} ORDER BY version") == [
        (m.version, m.name) for m in shipped
    ]
    assert shipped[0].name == "baseline"
    assert sm.migrate(dsn, INFRA, log=lambda *_: None) == 0  # idempotent


def test_existing_installation_adopts_the_baseline_and_keeps_its_data(dsn):
    # What scripts/init-databases.sh did before: psql < init-infra.sql.
    import psycopg

    sm.ensure_database(dsn)
    with psycopg.connect(dsn) as c:
        c.execute((INFRA / "0001_baseline.sql").read_text())
        c.execute(
            "INSERT INTO nettrades_rpc_cluster (odoo_cluster_id, name) VALUES (1, 'kept')"
        )
    # The baseline is adopted (re-run, idempotent) and every later migration applied.
    assert sm.migrate(dsn, INFRA, log=lambda *_: None) == len(sm.load_migrations(INFRA))
    assert q(dsn, "SELECT name FROM nettrades_rpc_cluster") == [("kept",)]


def test_upgrade_applies_only_the_new_migration(dsn, tmp_path):
    d = write(tmp_path, {"0001_t.sql": "CREATE TABLE t (id int PRIMARY KEY);"})
    sm.migrate(dsn, d, log=lambda *_: None)
    q_ins = "INSERT INTO t VALUES (1) RETURNING id"
    assert q(dsn, q_ins) == [(1,)]
    write(
        d,
        {"0002_t_note.sql": "ALTER TABLE t ADD COLUMN note text NOT NULL DEFAULT 'n';"},
    )
    assert sm.migrate(dsn, d, log=lambda *_: None) == 1
    assert q(dsn, "SELECT id, note FROM t") == [(1, "n")]


def test_a_failing_migration_changes_nothing(dsn, tmp_path):
    d = write(tmp_path, {"0001_t.sql": "CREATE TABLE t (id int);"})
    sm.migrate(dsn, d, log=lambda *_: None)
    write(
        d,
        {
            "0002_bad.sql": "ALTER TABLE t ADD COLUMN a int;\nALTER TABLE missing ADD COLUMN b int;"
        },
    )
    with pytest.raises(Exception, match="missing"):
        sm.migrate(dsn, d, log=lambda *_: None)
    cols = {
        r[0]
        for r in q(
            dsn,
            "SELECT column_name FROM information_schema.columns WHERE table_name='t'",
        )
    }
    assert cols == {"id"}
    assert q(dsn, f"SELECT max(version) FROM {sm.TABLE}") == [(1,)]


def test_an_edited_migration_stops_the_upgrade(dsn, tmp_path):
    d = write(tmp_path, {"0001_t.sql": "CREATE TABLE t (id int);"})
    sm.migrate(dsn, d, log=lambda *_: None)
    write(d, {"0001_t.sql": "CREATE TABLE t (id bigint);"})
    with pytest.raises(MigrationError, match="changed after it was applied"):
        sm.migrate(dsn, d, log=lambda *_: None)


def test_previous_release_starts_against_a_newer_database(dsn, tmp_path):
    new = write(
        tmp_path / "new",
        {
            "0001_t.sql": "CREATE TABLE t (id int);",
            "0002_u.sql": "CREATE TABLE u (id int);",
        },
    )
    sm.migrate(dsn, new, log=lambda *_: None)
    old = write(tmp_path / "old", {"0001_t.sql": "CREATE TABLE t (id int);"})
    lines = []
    assert sm.migrate(dsn, old, log=lines.append) == 0
    assert "ahead of this release" in lines[0]


def test_concurrent_runners_apply_each_migration_once(dsn, tmp_path):
    d = write(
        tmp_path,
        {
            "0001_t.sql": "CREATE TABLE t (id int);",
            "0002_seed.sql": "INSERT INTO t VALUES (1);",
        },
    )
    sm.ensure_database(dsn)
    results, errors = [], []

    def run():
        try:
            results.append(sm.migrate(dsn, d, log=lambda *_: None))
        except Exception as e:  # pragma: no cover - reported below
            errors.append(e)

    threads = [threading.Thread(target=run) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert errors == []
    assert sorted(results) == [0, 0, 0, 2]
    assert q(dsn, "SELECT count(*) FROM t") == [(1,)]


def test_status_changes_nothing(dsn, tmp_path):
    d = write(tmp_path, {"0001_t.sql": "CREATE TABLE t (id int);"})
    sm.ensure_database(dsn)
    lines = []
    sm.migrate(dsn, d, status_only=True, log=lines.append)
    assert "1 pending" in lines[0]
    assert tables(dsn) == set()


def test_failure_output_never_contains_the_password(
    pg_server, tmp_path, monkeypatch, capsys
):
    secret = "s3cr3t-" + uuid.uuid4().hex[:8]
    host_port = pg_server.split("@", 1)[1].split("/")[0]
    monkeypatch.setenv(
        "MIGRATIONS_DATABASE_URL",
        f"postgresql://nobody_{uuid.uuid4().hex[:6]}:{secret}@{host_port}/nettrades_infra",
    )
    rc = sm.main(["--dir", str(INFRA)])
    out = capsys.readouterr()
    assert rc == 1
    assert secret not in out.out + out.err
