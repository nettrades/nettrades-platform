# =============================================================================
# FILE: src/core/db_roles.py
# PURPOSE:
#   The Coordinator's least-privilege PostgreSQL roles (issue #262).
#
#   infra-migrate calls ensure_roles() with the PostgreSQL bootstrap account
#   (POSTGRES_USER) before it applies the migrations. It is idempotent: run on
#   every start, it brings an existing installation onto these roles and
#   changes nothing the second time.
#
#     nettrades_app      LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
#                        NOBYPASSRLS. langgraph-server connects as it.
#                        nettrades_infra: SELECT, INSERT, UPDATE, DELETE on
#                        the tables and USAGE on the sequences; read only on
#                        nettrades_schema_migrations. checkpoints: owns the
#                        schema's objects, because LangGraph's saver creates
#                        its own tables at start.
#     nettrades_migrate  NOLOGIN. Owns nettrades_infra's objects; the
#                        migrations run as it (schema_migrate --as-role), and
#                        default privileges grant what it creates to
#                        nettrades_app.
#     nettrades_workspace_scope
#                        #29's Row-Level Security role; nettrades_app is a
#                        member so tenancy.workspace_scope() works.
#
#   Only these roles may connect to nettrades_infra and checkpoints (CONNECT
#   is revoked from PUBLIC). The password of nettrades_app is generated once
#   into a 0600 file in a 0700 folder (deploy/docker/secrets/db), set on the
#   role on every run, and never printed. langgraph-server reads it through
#   NETTRADES_DB_PASSWORD_FILE (db.py).
#
#   Keycloak (#261) gets its own database and role, set up by
#   ensure_keycloak_database():
#     nettrades_keycloak LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
#                        NOBYPASSRLS. Owns the keycloak database and its
#                        schema, so Keycloak's own migrations run; can't
#                        connect to any other database, and no other role
#                        but the bootstrap account can connect to keycloak.
#                        Its password is a second file beside the first,
#                        read by the keycloak service at start.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import os
import secrets
import stat
from pathlib import Path
from typing import Optional

APP_ROLE = "nettrades_app"
MIGRATE_ROLE = "nettrades_migrate"
SCOPE_ROLE = "nettrades_workspace_scope"
MIGRATIONS_TABLE = "nettrades_schema_migrations"
KEYCLOAK_ROLE = "nettrades_keycloak"
# Extensions that only a superuser can make: vector keeps the meaning of the
# passages of documents (#281, migration 0038).
EXTENSIONS = ("vector",)


class RoleError(Exception):
    """The roles could not be set up; the message never holds a password."""


# -----------------------------------------------------------------------------
# Password file
# -----------------------------------------------------------------------------
def read_or_create_password(path: Path) -> str:
    """The password in ``path``, created (48 random URL-safe characters) if
    the file is missing. The folder must be 0700 and the file 0600."""
    path = Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    if not path.exists():
        value = secrets.token_urlsafe(36)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(value)
        return value
    mode = stat.S_IMODE(path.stat().st_mode)
    if mode & 0o077:
        raise RoleError(f"{path.name} must be readable by its owner only (mode 0600)")
    value = path.read_text().strip()
    if len(value) < 32:
        raise RoleError(
            f"{path.name} is empty or too short; delete it to make a new one"
        )
    return value


# -----------------------------------------------------------------------------
# Roles
# -----------------------------------------------------------------------------
def _connect(dsn: str, **kw):
    import psycopg

    return psycopg.connect(dsn, **kw)


def _ensure_role(conn, name: str, attributes: str) -> bool:
    """Create the role or reset its attributes. True if it was created."""
    from psycopg import sql

    exists = conn.execute(
        "SELECT 1 FROM pg_roles WHERE rolname = %s", (name,)
    ).fetchone()
    verb = "ALTER" if exists else "CREATE"
    conn.execute(sql.SQL(f"{verb} ROLE {{}} {attributes}").format(sql.Identifier(name)))
    return not exists


def _set_password(conn, role: str, password: str) -> None:
    from psycopg import sql

    # Sent as a literal inside the statement (ALTER ROLE takes no parameters);
    # psycopg quotes it. The statement is never logged here.
    conn.execute(
        sql.SQL("ALTER ROLE {} PASSWORD {}").format(
            sql.Identifier(role), sql.Literal(password)
        )
    )


def _owned_by_others(conn, owner: str) -> list[tuple[str, str]]:
    """(kind, name) of the public schema's tables, sequences, views and
    functions not owned by ``owner``."""
    rows = conn.execute(
        "SELECT CASE c.relkind WHEN 'S' THEN 'SEQUENCE' WHEN 'v' THEN 'VIEW'"
        " WHEN 'm' THEN 'MATERIALIZED VIEW' ELSE 'TABLE' END, c.relname"
        " FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace"
        " WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p', 'S', 'v', 'm')"
        " AND pg_get_userbyid(c.relowner) <> %s"
        # A sequence owned by a column moves with its table.
        " AND NOT (c.relkind = 'S' AND EXISTS (SELECT 1 FROM pg_depend d"
        "   WHERE d.objid = c.oid AND d.deptype IN ('a', 'i')))",
        (owner,),
    ).fetchall()
    funcs = conn.execute(
        "SELECT 'FUNCTION', p.oid::regprocedure::text FROM pg_proc p"
        " JOIN pg_namespace n ON n.oid = p.pronamespace"
        " WHERE n.nspname = 'public' AND pg_get_userbyid(p.proowner) <> %s"
        " AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.objid = p.oid AND d.deptype = 'e')",
        (owner,),
    ).fetchall()
    return [(k, n) for k, n in rows] + [(k, n) for k, n in funcs]


def _reassign(conn, owner: str) -> int:
    from psycopg import sql

    moved = 0
    for kind, name in _owned_by_others(conn, owner):
        target = sql.SQL(name) if kind == "FUNCTION" else sql.Identifier(name)
        conn.execute(
            sql.SQL(f"ALTER {kind} {{}} OWNER TO {{}}").format(
                target, sql.Identifier(owner)
            )
        )
        moved += 1
    return moved


def _database_of(conn) -> str:
    return conn.execute("SELECT current_database()").fetchone()[0]


def _limit_connect(conn, allowed: tuple[str, ...]) -> None:
    from psycopg import sql

    db = sql.Identifier(_database_of(conn))
    conn.execute(
        sql.SQL("REVOKE CONNECT, TEMPORARY ON DATABASE {} FROM PUBLIC").format(db)
    )
    for role in allowed:
        conn.execute(
            sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                db, sql.Identifier(role)
            )
        )


def ensure_roles(
    infra_dsn: str, checkpoints_dsn: str, password_file, log=print
) -> None:
    """Set up the roles and their rights on both databases. Both DSNs use the
    bootstrap account. Raises RoleError (or a psycopg error) on failure."""
    from psycopg import sql

    password = read_or_create_password(Path(password_file))
    app, mig, scope = (sql.Identifier(r) for r in (APP_ROLE, MIGRATE_ROLE, SCOPE_ROLE))

    with _connect(infra_dsn) as conn:
        with conn.transaction():
            is_super = conn.execute(
                "SELECT rolsuper OR rolcreaterole FROM pg_roles WHERE rolname = current_user"
            ).fetchone()[0]
            if not is_super:
                raise RoleError(
                    "setting up the roles needs the PostgreSQL bootstrap account"
                )
            # Roles belong to the whole server; take a lock so two starts don't race.
            conn.execute("SELECT pg_advisory_xact_lock(hashtext('nettrades_db_roles'))")
            if _ensure_role(
                conn,
                APP_ROLE,
                "LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS NOREPLICATION",
            ):
                log(f"[db-roles] created role {APP_ROLE}")
            _set_password(conn, APP_ROLE, password)
            if _ensure_role(
                conn,
                MIGRATE_ROLE,
                "NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS NOREPLICATION",
            ):
                log(f"[db-roles] created role {MIGRATE_ROLE}")
            if _ensure_role(
                conn,
                SCOPE_ROLE,
                "NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS NOREPLICATION NOINHERIT",
            ):
                log(f"[db-roles] created role {SCOPE_ROLE}")
            conn.execute(sql.SQL("GRANT {} TO {}").format(scope, app))

            # nettrades_infra: nettrades_migrate owns the schema and its objects.
            _limit_connect(conn, (APP_ROLE, MIGRATE_ROLE))
            # The migrations add trusted extensions such as pgcrypto, which
            # needs CREATE on this database (and only this one).
            conn.execute(
                sql.SQL("GRANT CREATE ON DATABASE {} TO {}").format(
                    sql.Identifier(_database_of(conn)), mig
                )
            )
            # An extension that isn't trusted is made here, by the bootstrap
            # account. The migration that needs it finds it there.
            for name in EXTENSIONS:
                conn.execute(
                    sql.SQL("CREATE EXTENSION IF NOT EXISTS {}").format(
                        sql.Identifier(name)
                    )
                )
            conn.execute(sql.SQL("ALTER SCHEMA public OWNER TO {}").format(mig))
            moved = _reassign(conn, MIGRATE_ROLE)
            if moved:
                log(
                    f"[db-roles] {moved} nettrades_infra objects now owned by {MIGRATE_ROLE}"
                )
            conn.execute(sql.SQL("REVOKE CREATE ON SCHEMA public FROM PUBLIC"))
            conn.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(app))
            conn.execute(
                sql.SQL(
                    "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {}"
                ).format(app)
            )
            conn.execute(
                sql.SQL(
                    "GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {}"
                ).format(app)
            )
            conn.execute(
                sql.SQL(
                    "ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA public"
                    " GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {}"
                ).format(mig, app)
            )
            conn.execute(
                sql.SQL(
                    "ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA public"
                    " GRANT USAGE, SELECT ON SEQUENCES TO {}"
                ).format(mig, app)
            )
            # The migration history is read only for the application.
            exists = conn.execute(
                "SELECT to_regclass(%s)", (MIGRATIONS_TABLE,)
            ).fetchone()[0]
            if exists is None:
                conn.execute(
                    sql.SQL(
                        "CREATE TABLE {} (version integer PRIMARY KEY, name text NOT NULL,"
                        " checksum text NOT NULL, applied_at timestamptz NOT NULL DEFAULT now())"
                    ).format(sql.Identifier(MIGRATIONS_TABLE))
                )
                conn.execute(
                    sql.SQL("ALTER TABLE {} OWNER TO {}").format(
                        sql.Identifier(MIGRATIONS_TABLE), mig
                    )
                )
            conn.execute(
                sql.SQL("REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON {} FROM {}").format(
                    sql.Identifier(MIGRATIONS_TABLE), app
                )
            )
            conn.execute(
                sql.SQL("GRANT SELECT ON {} TO {}").format(
                    sql.Identifier(MIGRATIONS_TABLE), app
                )
            )

    # checkpoints: the application owns it, because LangGraph's saver runs its
    # own CREATE TABLE and CREATE INDEX CONCURRENTLY at start.
    with _connect(checkpoints_dsn) as conn:
        with conn.transaction():
            _limit_connect(conn, (APP_ROLE,))
            conn.execute(sql.SQL("ALTER SCHEMA public OWNER TO {}").format(app))
            moved = _reassign(conn, APP_ROLE)
            if moved:
                log(f"[db-roles] {moved} checkpoints objects now owned by {APP_ROLE}")
            conn.execute(sql.SQL("REVOKE CREATE ON SCHEMA public FROM PUBLIC"))
    log(f"[db-roles] {APP_ROLE}, {MIGRATE_ROLE} and {SCOPE_ROLE} are set up")


# -----------------------------------------------------------------------------
# Keycloak's database (#261)
# -----------------------------------------------------------------------------
def ensure_keycloak_database(
    keycloak_dsn: str, password_file, log=print, file_owner: Optional[tuple] = None
) -> None:
    """Create Keycloak's role and database, or bring them back to this setup.
    keycloak_dsn names the Keycloak database and uses the bootstrap account.
    file_owner (uid, gid) hands the password file and its folder to the user
    the keycloak container runs as. Idempotent; the password is never
    printed."""
    from psycopg import errors, sql
    from psycopg.conninfo import conninfo_to_dict, make_conninfo

    password = read_or_create_password(Path(password_file))
    if file_owner is not None:
        uid, gid = file_owner
        os.chown(Path(password_file).parent, uid, gid)
        os.chown(password_file, uid, gid)
    dbname = conninfo_to_dict(keycloak_dsn).get("dbname")
    if not dbname:
        raise RoleError("the Keycloak database URL names no database")
    role, db = sql.Identifier(KEYCLOAK_ROLE), sql.Identifier(dbname)

    with _connect(
        make_conninfo(keycloak_dsn, dbname="postgres"), autocommit=True
    ) as conn:
        is_super = conn.execute(
            "SELECT rolsuper OR rolcreaterole FROM pg_roles WHERE rolname = current_user"
        ).fetchone()[0]
        if not is_super:
            raise RoleError(
                "setting up the roles needs the PostgreSQL bootstrap account"
            )
        with conn.transaction():
            conn.execute("SELECT pg_advisory_xact_lock(hashtext('nettrades_db_roles'))")
            if _ensure_role(
                conn,
                KEYCLOAK_ROLE,
                "LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS NOREPLICATION",
            ):
                log(f"[db-roles] created role {KEYCLOAK_ROLE}")
            _set_password(conn, KEYCLOAK_ROLE, password)
        exists = conn.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s", (dbname,)
        ).fetchone()
        if not exists:
            try:
                # CREATE DATABASE can't run inside a transaction. Always
                # UTF-8, whatever template1's encoding (schema_migrate).
                from schema_migrate import create_database_sql

                conn.execute(create_database_sql(conn, dbname, owner=KEYCLOAK_ROLE))
                log(f"[db-roles] created database {dbname}")
            except errors.DuplicateDatabase:
                pass  # another runner created it first
        conn.execute(sql.SQL("ALTER DATABASE {} OWNER TO {}").format(db, role))

    with _connect(keycloak_dsn) as conn:
        from schema_migrate import MigrationError, check_utf8

        try:
            check_utf8(conn, "Keycloak's database")
        except MigrationError as e:
            raise RoleError(str(e)) from None
        with conn.transaction():
            _limit_connect(conn, (KEYCLOAK_ROLE,))
            conn.execute(sql.SQL("ALTER SCHEMA public OWNER TO {}").format(role))
            moved = _reassign(conn, KEYCLOAK_ROLE)
            if moved:
                log(f"[db-roles] {moved} {dbname} objects now owned by {KEYCLOAK_ROLE}")
            conn.execute(sql.SQL("REVOKE CREATE ON SCHEMA public FROM PUBLIC"))
    log(f"[db-roles] {KEYCLOAK_ROLE} and its database are set up")
