"""#262: the Coordinator connects to PostgreSQL with least-privilege roles.

db_roles.ensure_roles() (run by infra-migrate with the bootstrap account,
before the migrations) creates:

  nettrades_app        LOGIN, no superuser, no CREATEDB/CREATEROLE/BYPASSRLS;
                       reads and writes nettrades_infra rows and owns the
                       checkpoints tables. langgraph-server connects as it.
  nettrades_migrate    NOLOGIN; owns nettrades_infra's objects. The
                       migrations run as it (SET ROLE), so tables they add
                       are granted to nettrades_app by default privileges.
  nettrades_workspace_scope
                       the Row-Level Security role of #29; nettrades_app is
                       a member, so workspace_scope() works for it.

Covered here, as nettrades_app on a real server:
  - it is not a superuser and can't bypass RLS;
  - it can't create tables or roles, or read another database's tables;
  - it can't rewrite the migration history;
  - a table added by a later migration is usable without a manual grant;
  - #29's tenancy and RLS work for it;
  - the password file is created once, mode 0600, and never printed;
  - ensure_roles() run twice changes nothing.

Database tests use the pg_server and pg_database fixtures (conftest.py).
"""

from __future__ import annotations

import asyncio
import os
import stat
from pathlib import Path

import psycopg
import pytest
from psycopg.conninfo import make_conninfo

import db_roles
import schema_migrate as sm
import tenancy

INFRA = (
    Path(__file__).resolve().parents[3]
    / "deploy"
    / "docker"
    / "migrations"
    / "nettrades_infra"
)


@pytest.fixture
def setup(pg_database, tmp_path):
    """An infra and a checkpoints database, set up as infra-migrate does."""
    infra = pg_database()
    checkpoints = pg_database()
    password_file = tmp_path / "db" / "nettrades_app_password"
    out = []
    db_roles.ensure_roles(infra, checkpoints, password_file, log=out.append)
    sm.migrate(infra, INFRA, log=out.append, as_role=db_roles.MIGRATE_ROLE)
    return {
        "infra": infra,
        "checkpoints": checkpoints,
        "password_file": password_file,
        "app_infra": make_conninfo(infra, user=db_roles.APP_ROLE),
        "app_checkpoints": make_conninfo(checkpoints, user=db_roles.APP_ROLE),
        "log": out,
    }


def test_the_app_role_has_no_special_rights(setup):
    with psycopg.connect(setup["app_infra"]) as c:
        row = c.execute(
            "SELECT rolsuper, rolbypassrls, rolcreatedb, rolcreaterole"
            " FROM pg_roles WHERE rolname = current_user"
        ).fetchone()
        assert row == (False, False, False, False)
        assert c.execute("SELECT current_user").fetchone()[0] == db_roles.APP_ROLE


def test_the_app_role_can_use_rows_but_not_change_the_schema(setup):
    with psycopg.connect(setup["app_infra"]) as c:
        c.execute("SELECT count(*) FROM nettrades_node_policy").fetchone()
        c.execute("UPDATE nettrades_node_policy SET changed_by = 'app' WHERE id = 1")
        c.rollback()
        for sql in (
            "CREATE TABLE app_made (id int)",
            "DROP TABLE nettrades_node_policy",
            "ALTER TABLE nettrades_node_policy ADD COLUMN x int",
            "CREATE ROLE app_made_role",
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                c.execute(sql)
            c.rollback()


def test_the_app_role_cant_rewrite_the_migration_history(setup):
    with psycopg.connect(setup["app_infra"]) as c:
        c.execute(f"SELECT count(*) FROM {sm.TABLE}").fetchone()
        for sql in (
            f"DELETE FROM {sm.TABLE}",
            f"UPDATE {sm.TABLE} SET checksum = 'x'",
            f"INSERT INTO {sm.TABLE} (version, name, checksum) VALUES (9999, 'x', 'x')",
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                c.execute(sql)
            c.rollback()


def test_the_app_role_cant_read_another_databases_tables(setup, pg_database):
    other = pg_database()
    with psycopg.connect(other) as c:
        c.execute("CREATE TABLE private_rows (v text)")
        c.execute("INSERT INTO private_rows VALUES ('not yours')")
        c.commit()
    with psycopg.connect(make_conninfo(other, user=db_roles.APP_ROLE)) as c:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute("SELECT * FROM private_rows")


def test_only_the_app_and_migration_roles_connect_to_the_coordinators_databases(setup):
    with psycopg.connect(setup["infra"]) as c:
        rows = c.execute(
            "SELECT datname, has_database_privilege('public', datname, 'CONNECT')"
            " FROM pg_database WHERE datname = current_database()"
        ).fetchall()
    assert rows[0][1] is False


def test_a_table_added_by_a_later_migration_is_usable_without_a_grant(setup, tmp_path):
    later = tmp_path / "later"
    later.mkdir()
    for f in sorted(INFRA.glob("*.sql")):
        (later / f.name).write_text(f.read_text())
    n = len(list(INFRA.glob("*.sql"))) + 1
    (later / f"{n:04d}_later.sql").write_text(
        "CREATE TABLE later_table (id bigserial PRIMARY KEY, v text);"
    )
    sm.migrate(
        setup["infra"], later, log=lambda *_: None, as_role=db_roles.MIGRATE_ROLE
    )
    with psycopg.connect(setup["app_infra"]) as c:
        c.execute("INSERT INTO later_table (v) VALUES ('ok')")
        assert c.execute("SELECT v FROM later_table").fetchall() == [("ok",)]
        owner = c.execute(
            "SELECT tableowner FROM pg_tables WHERE tablename = 'later_table'"
        ).fetchone()[0]
    assert owner == db_roles.MIGRATE_ROLE


def test_the_app_owns_the_checkpoints_tables_it_creates(setup):
    # LangGraph's AsyncPostgresSaver.setup() creates its own tables at start.
    with psycopg.connect(setup["app_checkpoints"], autocommit=True) as c:
        c.execute("CREATE TABLE IF NOT EXISTS checkpoints_like (id int)")
        c.execute(
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS cl_id ON checkpoints_like (id)"
        )
        assert c.execute("SELECT count(*) FROM checkpoints_like").fetchone() == (0,)


def test_tenancy_and_rls_work_for_the_app_role(setup):
    from psycopg_pool import AsyncConnectionPool

    async def go():
        pool = AsyncConnectionPool(
            setup["app_infra"], min_size=1, max_size=2, open=False
        )
        await pool.open()
        try:
            t = await tenancy.ensure_tenant(pool, name="Org")
            a = await tenancy.create_workspace(pool, "A", changed_by="t")
            p = await tenancy.create_principal(pool, "user", "Ada", changed_by="t")
            await tenancy.add_member(
                pool, a["workspace_id"], p["principal_id"], "member", changed_by="t"
            )
            await tenancy.add_member(
                pool,
                t["default_workspace_id"],
                p["principal_id"],
                "member",
                changed_by="t",
            )
            async with pool.connection() as conn:
                async with conn.transaction():
                    async with tenancy.workspace_scope(conn, a["workspace_id"]):
                        cur = await conn.execute(
                            "SELECT workspace_id FROM nettrades_workspace_membership"
                        )
                        scoped = await cur.fetchall()
                cur = await conn.execute(
                    "SELECT count(*) FROM nettrades_workspace_membership"
                )
                unscoped = (await cur.fetchone())[0]
            return a, scoped, unscoped
        finally:
            await pool.close()

    a, scoped, unscoped = asyncio.run(go())
    assert scoped == [(a["workspace_id"],)]
    assert unscoped == 2


def test_the_app_role_reaches_every_table_with_row_level_security(setup):
    # A table with Row-Level Security and no policy for the application looks
    # empty to it and takes no row. Most tests connect as a superuser,
    # for whom that doesn't count, so every table is looked at here.
    with psycopg.connect(setup["infra"]) as c:
        tables = c.execute(
            "SELECT relname, relforcerowsecurity, EXISTS (SELECT 1 FROM pg_policies p"
            " WHERE p.tablename = relname AND p.cmd = 'ALL' AND p.qual = 'true'"
            " AND p.with_check = 'true' AND p.roles @> ARRAY[%s, %s]::name[])"
            " FROM pg_class WHERE relrowsecurity AND relkind IN ('r', 'p')"
            " AND NOT relispartition",
            (db_roles.APP_ROLE, db_roles.MIGRATE_ROLE),
        ).fetchall()
    assert len(tables) > 5
    assert [name for name, forced, app in tables if not (forced and app)] == []


def test_the_password_file_is_created_once_private_and_never_printed(setup):
    f = setup["password_file"]
    assert stat.S_IMODE(f.stat().st_mode) == 0o600
    assert stat.S_IMODE(f.parent.stat().st_mode) == 0o700
    password = f.read_text()
    assert len(password) >= 32
    assert not any(password in line for line in setup["log"])
    before = f.stat().st_mtime_ns
    db_roles.ensure_roles(setup["infra"], setup["checkpoints"], f, log=lambda *_: None)
    assert f.read_text() == password and f.stat().st_mtime_ns == before


def test_ensure_roles_twice_changes_nothing(setup):
    def privileges():
        with psycopg.connect(setup["infra"]) as c:
            return c.execute(
                "SELECT table_name, privilege_type FROM information_schema.role_table_grants"
                " WHERE grantee = %s ORDER BY 1, 2",
                (db_roles.APP_ROLE,),
            ).fetchall()

    first = privileges()
    db_roles.ensure_roles(
        setup["infra"],
        setup["checkpoints"],
        setup["password_file"],
        log=lambda *_: None,
    )
    assert privileges() == first


def test_an_unreadable_or_empty_password_file_is_refused(pg_database, tmp_path):
    f = tmp_path / "db" / "nettrades_app_password"
    f.parent.mkdir(mode=0o700)
    f.write_text("")
    os.chmod(f, 0o600)
    with pytest.raises(db_roles.RoleError):
        db_roles.ensure_roles(pg_database(), pg_database(), f, log=lambda *_: None)
    f.write_text("x" * 40)
    os.chmod(f, 0o644)
    with pytest.raises(db_roles.RoleError):
        db_roles.ensure_roles(pg_database(), pg_database(), f, log=lambda *_: None)


def test_db_py_reads_the_password_from_its_file(tmp_path, monkeypatch):
    import db

    f = tmp_path / "pw"
    f.write_text("s3cret-from-file\n")
    os.chmod(f, 0o600)
    monkeypatch.setenv("NETTRADES_DB_PASSWORD_FILE", str(f))
    dsn = db.with_password("postgresql://nettrades_app@postgres:5432/nettrades_infra")
    assert "s3cret-from-file" in dsn and "\n" not in dsn
    monkeypatch.delenv("NETTRADES_DB_PASSWORD_FILE")
    plain = "postgresql://nettrades_app@postgres:5432/nettrades_infra"
    assert db.with_password(plain) == plain


# -----------------------------------------------------------------------------
# #261: Keycloak's own database and role
# -----------------------------------------------------------------------------
@pytest.fixture
def keycloak_db(pg_database, tmp_path):
    """A Keycloak database set up as infra-migrate does, beside the
    Coordinator's own (setup)."""
    dsn = pg_database()
    password_file = tmp_path / "db" / "keycloak_password"
    out = []
    db_roles.ensure_keycloak_database(dsn, password_file, log=out.append)
    return {
        "dsn": dsn,
        "as_keycloak": make_conninfo(dsn, user=db_roles.KEYCLOAK_ROLE),
        "password_file": password_file,
        "log": out,
    }


def test_keycloak_has_its_own_role_without_special_rights(keycloak_db):
    with psycopg.connect(keycloak_db["as_keycloak"]) as c:
        row = c.execute(
            "SELECT rolsuper, rolbypassrls, rolcreatedb, rolcreaterole, rolreplication"
            " FROM pg_roles WHERE rolname = current_user"
        ).fetchone()
        assert row == (False, False, False, False, False)
        # It owns its database's schema, so its own migrations can run.
        c.execute("CREATE TABLE kc_probe (id int)")
        c.execute("DROP TABLE kc_probe")
        owner = c.execute(
            "SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname = current_database()"
        ).fetchone()[0]
        assert owner == db_roles.KEYCLOAK_ROLE


def test_keycloak_and_the_coordinator_cant_reach_each_others_database(
    setup, keycloak_db
):
    with pytest.raises(psycopg.OperationalError):
        psycopg.connect(
            make_conninfo(setup["infra"], user=db_roles.KEYCLOAK_ROLE)
        ).close()
    with pytest.raises(psycopg.OperationalError):
        psycopg.connect(
            make_conninfo(keycloak_db["dsn"], user=db_roles.APP_ROLE)
        ).close()


def test_keycloak_password_file_is_private_and_setup_is_repeatable(keycloak_db):
    pf = keycloak_db["password_file"]
    mode = stat.S_IMODE(pf.stat().st_mode)
    assert mode == 0o600
    before = pf.read_text()
    out = []
    db_roles.ensure_keycloak_database(keycloak_db["dsn"], pf, log=out.append)
    assert pf.read_text() == before
    assert not any(before in line for line in keycloak_db["log"] + out)
    assert not any("created" in line for line in out)


def test_keycloak_database_is_created_when_missing(pg_server, tmp_path):
    import uuid

    name = "nt_kc_" + uuid.uuid4().hex[:10]
    dsn = f"{pg_server}/{name}"
    try:
        db_roles.ensure_keycloak_database(dsn, tmp_path / "kc", log=lambda *_: None)
        with psycopg.connect(make_conninfo(dsn, user=db_roles.KEYCLOAK_ROLE)) as c:
            assert c.execute("SELECT current_database()").fetchone()[0] == name
    finally:
        with psycopg.connect(f"{pg_server}/postgres", autocommit=True) as c:
            c.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def test_keycloak_password_file_can_be_handed_to_the_containers_user(
    pg_database, tmp_path
):
    pf = tmp_path / "kc" / "keycloak_db_password"
    me = (os.getuid(), os.getgid())
    db_roles.ensure_keycloak_database(
        pg_database(), pf, log=lambda *_: None, file_owner=me
    )
    st = pf.stat()
    assert (st.st_uid, st.st_gid) == me and stat.S_IMODE(st.st_mode) == 0o600
    assert stat.S_IMODE(pf.parent.stat().st_mode) == 0o700
