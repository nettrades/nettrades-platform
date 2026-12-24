"""NETTRADES databases are UTF-8 (#318).

schema_migrate.py refuses a database in another encoding, with the command
that fixes it, before it creates any role or object; and every database it
or db_roles.py creates is UTF-8, even when template1 is not.
"""

from __future__ import annotations

import uuid

import psycopg
import pytest

import db_roles
import schema_migrate as sm


@pytest.fixture
def latin1_database(pg_server):
    name = "nt_l1_" + uuid.uuid4().hex[:10]
    with psycopg.connect(f"{pg_server}/postgres", autocommit=True) as c:
        c.execute(
            f"CREATE DATABASE \"{name}\" TEMPLATE template0 ENCODING 'LATIN1' "
            "LC_COLLATE 'C' LC_CTYPE 'C'"
        )
    yield f"{pg_server}/{name}"
    with psycopg.connect(f"{pg_server}/postgres", autocommit=True) as c:
        c.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def _migrations(tmp_path):
    d = tmp_path / "m"
    d.mkdir()
    (d / "0001_t.sql").write_text("CREATE TABLE t_utf8 (name text);  -- “quoted”\n")
    return d


def test_migrate_refuses_a_latin1_database(
    latin1_database, tmp_path, monkeypatch, capsys
):
    monkeypatch.setenv("MIGRATIONS_DATABASE_URL", latin1_database)
    assert sm.main(["--dir", str(_migrations(tmp_path))]) == 1
    err = capsys.readouterr().err
    assert "uses the LATIN1 encoding; NETTRADES needs UTF8" in err
    assert "TEMPLATE template0 ENCODING 'UTF8'" in err
    # Nothing was created in it.
    with psycopg.connect(latin1_database) as c:
        assert c.execute("SELECT to_regclass('t_utf8')").fetchone()[0] is None
        assert (
            c.execute("SELECT to_regclass('schema_migrations')").fetchone()[0] is None
        )


def test_roles_refuses_a_latin1_database_before_any_role(
    latin1_database, pg_database, tmp_path, monkeypatch, capsys
):
    monkeypatch.setenv("MIGRATIONS_DATABASE_URL", latin1_database)
    monkeypatch.setenv("MIGRATIONS_CHECKPOINT_DATABASE_URL", pg_database())
    monkeypatch.setenv("NETTRADES_DB_PASSWORD_FILE", str(tmp_path / "pw" / "app"))
    called = []
    monkeypatch.setattr(db_roles, "ensure_roles", lambda *a, **k: called.append(a))
    assert sm.main(["--dir", str(_migrations(tmp_path)), "--roles"]) == 1
    assert "NETTRADES needs UTF8" in capsys.readouterr().err
    assert called == []


def test_a_utf8_database_migrates(pg_database, tmp_path, monkeypatch):
    dsn = pg_database()
    monkeypatch.setenv("MIGRATIONS_DATABASE_URL", dsn)
    assert sm.main(["--dir", str(_migrations(tmp_path))]) == 0


class _Conn:
    """Answers the template1 encoding query; records nothing else."""

    def __init__(self, enc):
        self.enc = enc

    def execute(self, q, *a):
        class R:
            def __init__(s, row):
                s.row = row

            def fetchone(s):
                return s.row

        return R((self.enc,))


@pytest.mark.parametrize("enc", ["SQL_ASCII", "LATIN1"])
def test_new_databases_are_utf8_when_template1_is_not(enc, pg_server):
    with psycopg.connect(f"{pg_server}/postgres") as real:
        q = sm.create_database_sql(_Conn(enc), "x", owner="o").as_string(real)
    assert q == (
        'CREATE DATABASE "x" OWNER "o" TEMPLATE template0 '
        "ENCODING 'UTF8' LC_COLLATE 'C' LC_CTYPE 'C'"
    )


def test_new_databases_copy_a_utf8_template1(pg_server):
    with psycopg.connect(f"{pg_server}/postgres") as real:
        q = sm.create_database_sql(_Conn("UTF8"), "x").as_string(real)
    assert q == 'CREATE DATABASE "x"'


def test_keycloak_refuses_a_latin1_database(latin1_database, tmp_path):
    with pytest.raises(db_roles.RoleError, match="Keycloak's database .* LATIN1"):
        db_roles.ensure_keycloak_database(
            latin1_database, tmp_path / "kc" / "pw", log=lambda *_: None
        )
