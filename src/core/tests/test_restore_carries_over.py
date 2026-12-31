"""scripts/restore.sh carries over what was decided since the backup (#622),
end to end, with Docker and the real migrations: conversations that people
deleted, rules and holds, closed accounts, revoked keys, removed roles, and a
stricter operational mode. Nothing that was added since comes back."""

import json
import re

import pytest

import test_backup_restore
from test_backup_restore import REPO, only_backup

pytestmark = test_backup_restore.pytestmark
MIGRATIONS = REPO / "deploy/docker/migrations/nettrades_infra"
# Applies what the database lacks, as schema_migrate.py does. Nobody works with
# this database meanwhile, so an index is made in the transaction like the rest.
MIGRATE = """\
  infra-migrate:
    image: postgres:16-alpine
    restart: "no"
    environment:
      - PGPASSWORD=${POSTGRES_PASSWORD}
      - PGHOST=postgres
      - PGUSER=odoo
      - PGDATABASE=nettrades_infra
    volumes:
      - ./migrations:/m:ro
    command:
      - sh
      - -c
      - |
        set -e
        q() { psql -Xq -v ON_ERROR_STOP=1 "$$@"; }
        q -c 'CREATE TABLE IF NOT EXISTS applied (name text PRIMARY KEY)'
        for f in $$(ls /m); do
          [ -n "$$(q -tAc "SELECT 1 FROM applied WHERE name = '$$f'")" ] && continue
          { sed 's/ CONCURRENTLY / /' "/m/$$f"; echo "; INSERT INTO applied VALUES ('$$f');"; } | q -1
        done
    depends_on:
      postgres:
        condition: service_healthy
volumes:
"""

stack = test_backup_restore.stack


def platform_postgres():
    """The image that the platform's own Compose file has."""
    compose = (REPO / "deploy/docker/docker-compose.yaml").read_text()
    return re.search(r"image: (pgvector/pgvector:\S+)", compose).group(1)


def ident(prefix, n):
    return f"{prefix}_{n:026d}"


MIA, ROB, EVE, BOSS, NEW = (ident("prn", n) for n in range(1, 6))
HOME, LAW = ident("wsp", 1), ident("wsp", 2)
KEPT, GONE, ONE, OTHER, HELD = (ident("cnv", n) for n in range(1, 6))
BEFORE = f"""
INSERT INTO nettrades_tenant (tenant_id, name) VALUES ('{ident("tnt", 1)}', 'Acme');
INSERT INTO nettrades_workspace (workspace_id, tenant_id, name, created_at)
    SELECT w, '{ident("tnt", 1)}', w, now() FROM unnest(ARRAY['{HOME}', '{LAW}']) w;
"""


def people(*ids):
    return "".join(
        "INSERT INTO nettrades_principal (principal_id, tenant_id, kind,"
        f" display_name) VALUES ('{p}', '{ident('tnt', 1)}', 'user', 'x');\n"
        for p in ids
    )


def conversation(c, who, *, workspace=HOME, agents="false"):
    return (
        "INSERT INTO nettrades_conversation (conversation_id, principal_id,"
        " workspace_id, key_id, title, agents) VALUES"
        f" ('{c}', '{who}', '{workspace}', '{ident('fky', 1)}', 'x', {agents});\n"
    )


def key(n, who):
    return (
        "INSERT INTO nettrades_application_key (key_id, principal_id, workspace_id,"
        " name, key_hash, last4, scopes, created_by, expires_at) VALUES"
        f" ('{ident('key', n)}', '{who}', '{HOME}', 'k', '{n:064d}', 'abcd',"
        " '{inference}', 't', now() + interval '9 days');\n"
    )


def record(action, target, detail, by, table="conversation"):
    return (
        f"INSERT INTO nettrades_{table}_change (action, target, detail, changed_by)"
        f" VALUES ('{action}', '{target}', '{json.dumps(detail)}', '{by}');\n"
    )


def with_migrations(s):
    """Makes the database, and returns what applies the migrations of a range."""
    compose = s.dd / "docker-compose.yaml"
    text = compose.read_text().replace("volumes:\n  postgres", MIGRATE + "  postgres")
    # The migrations need pgvector.
    compose.write_text(text.replace("postgres:16-alpine", platform_postgres()))
    (s.dd / "migrations").mkdir()

    def migrate(first, last):
        for f in sorted(MIGRATIONS.glob("*.sql")):
            if first <= int(f.name[:4]) <= last:
                (s.dd / "migrations" / f.name).write_bytes(f.read_bytes())
        s.compose("run", "--rm", "-T", "infra-migrate")

    s.psql("CREATE DATABASE nettrades_infra", db="postgres")
    for role in ("app", "migrate", "workspace_scope"):
        s.psql(f"CREATE ROLE nettrades_{role} NOLOGIN", db="postgres")
    return migrate


def test_what_was_decided_since_the_backup_still_counts(stack, tmp_path):
    s = stack
    migrate = with_migrations(s)
    # The backup is of an older version, without rules, holds and accesses.
    migrate(1, 40)
    s.psql(
        BEFORE
        + people(MIA, ROB, EVE, BOSS)
        + f"INSERT INTO nettrades_file_key (key_id, tenant_id, wrapped) VALUES ('{ident('fky', 1)}', '{ident('tnt', 1)}', '{'x' * 20}');"  # fmt: skip
        + conversation(KEPT, MIA)
        + conversation(GONE, MIA)
        + conversation(ONE, ROB)
        + conversation(OTHER, ROB, workspace=LAW)
        + conversation(HELD, ROB, agents="true")
        + key(1, MIA)
        + key(2, MIA)
        + f"INSERT INTO nettrades_tenant_role (principal_id, role, granted_by) VALUES ('{ROB}', 'admin', 't'), ('{BOSS}', 'admin', 't');"  # fmt: skip
        + f"INSERT INTO nettrades_workspace_membership (workspace_id, principal_id, role, granted_by) VALUES ('{HOME}', '{ROB}', 'admin', 't'), ('{LAW}', '{ROB}', 'member', 't'), ('{HOME}', '{MIA}', 'member', 't');"  # fmt: skip
        + "UPDATE nettrades_operational_mode SET mode = 'cloud';"
    )
    bk = tmp_path / "backups"
    r = s.script("backup.sh", "--auto", "--output-dir", str(bk))
    assert r.returncode == 0, r.stdout + r.stderr
    archive = only_backup(bk)

    migrate(41, 9999)
    s.psql(
        people(NEW)
        # Mia deletes one, Rob all with models in one workspace.
        + record("delete", GONE, {"conversations": 1}, MIA)
        + f"UPDATE nettrades_conversation SET deleted_at = now() WHERE conversation_id = '{GONE}';"  # fmt: skip
        + record("delete", ROB, {"conversations": 1, "places": [[HOME, False]]}, ROB)
        + record("rules", "organisation", {"now": 'a "quoted" \\ text'}, "boss")
        + "INSERT INTO nettrades_conversation_rules (rules, changed_by, counts_from)"
        " VALUES ('[]', 'boss', now()), ('[{\"keep_days\": 90}]', 'boss', now());"
        + "INSERT INTO nettrades_conversation_hold (hold_id, name, reason, people,"
        f" created_by) VALUES ('{ident('hld', 1)}', 'Case 7', E'A claim\\n\\tis expected', '{{{ROB}}}', 'boss');"  # fmt: skip
        + "INSERT INTO nettrades_conversation_access (access_id, reader, reason,"
        " people, given_by, ends_at) VALUES "
        + ", ".join(
            f"('{ident('acs', n)}', '{reader}', 'Audit', '{{{ROB}}}', 'boss',"
            " now() + interval '3 days')"
            for n, reader in ((1, BOSS), (2, NEW))
        )
        + ";"
        + f"UPDATE nettrades_principal SET disabled_at = now(), disabled_by = 'boss', disabled_reason = 'left' WHERE principal_id = '{EVE}';"  # fmt: skip
        + f"UPDATE nettrades_application_key SET revoked_at = now(), revoked_by = 'boss' WHERE key_id = '{ident('key', 1)}';"  # fmt: skip
        + key(3, MIA)
        + f"DELETE FROM nettrades_tenant_role WHERE principal_id = '{ROB}';"
        + record("remove_role", ROB, {"role": "admin"}, "boss", "tenancy")
        + f"DELETE FROM nettrades_workspace_membership WHERE workspace_id = '{LAW}';"
        + record("remove_member", ROB, {"workspace_id": LAW}, "boss", "tenancy")
        + f"UPDATE nettrades_workspace_membership SET role = 'member' WHERE principal_id = '{ROB}';"  # fmt: skip
        + record("add_member", ROB, {"workspace_id": HOME, "role": "member"}, "boss", "tenancy")  # fmt: skip
        + "UPDATE nettrades_operational_mode SET mode = 'sovereign';"
        # Eve asked for her data to be deleted, and they are gone.
        + "INSERT INTO nettrades_erasure (principal_id, received_on, started_by,"
        " finished_at) VALUES "
        + f"('{EVE}', '2026-12-20', 'boss', now()), ('{NEW}', '2026-12-20', 'boss', NULL);"  # fmt: skip
    )

    r = s.script("restore.sh", str(archive), "--auto")
    out = re.sub(r"\x1b\[[0-9;]*m", "", r.stdout + r.stderr)
    assert r.returncode == 0, out

    def ids(sql):
        return set(filter(None, s.psql(sql).split("\n")))

    deleted = "SELECT conversation_id FROM nettrades_conversation WHERE deleted_at IS NOT NULL"  # fmt: skip
    assert ids(deleted) == {GONE, ONE}
    assert "conversations deleted again: 2" in out
    rules = "SELECT rules FROM nettrades_conversation_rules ORDER BY version DESC LIMIT 1"  # fmt: skip
    assert json.loads(s.psql(rules)) == [{"keep_days": 90}]
    hold = "SELECT name, reason = E'A claim\\n\\tis expected', people FROM nettrades_conversation_hold"  # fmt: skip
    assert s.psql(hold) == f"Case 7|t|{{{ROB}}}"
    # Its reader isn't in the backup.
    access = "SELECT access_id FROM nettrades_conversation_access"
    assert ids(access) == {ident("acs", 1)}
    record_of = "SELECT detail->>'now' FROM nettrades_conversation_change WHERE action = 'rules'"  # fmt: skip
    assert s.psql(record_of) == 'a "quoted" \\ text'
    closed = "SELECT principal_id, disabled_reason FROM nettrades_principal WHERE disabled_at IS NOT NULL"  # fmt: skip
    assert s.psql(closed) == f"{EVE}|left"
    keys = "SELECT key_id FROM nettrades_application_key"
    assert ids(keys) == {ident("key", 1), ident("key", 2)}
    assert ids(keys + " WHERE revoked_at IS NULL") == {ident("key", 2)}
    assert ids("SELECT principal_id FROM nettrades_tenant_role") == {BOSS}
    member = "SELECT principal_id || ' ' || role FROM nettrades_workspace_membership"
    assert ids(member) == {f"{ROB} member", f"{MIA} member"}
    assert s.psql("SELECT mode FROM nettrades_operational_mode") == "sovereign"
    # The backup has them again: the job does it once more.
    erased = "SELECT principal_id, received_on, finished_at FROM nettrades_erasure"
    assert s.psql(erased) == f"{EVE}|2026-12-20|"
    assert "people whose data are deleted again: 1" in out
    # The next ones get numbers of their own.
    s.psql(record("rules", "organisation", {}, "boss"))
    s.psql(
        "INSERT INTO nettrades_conversation_rules (rules, changed_by, counts_from)"
        " VALUES ('[]', 'boss', now())"
    )

    # The database of another organisation: nothing of it is put into this one.
    s.psql(
        "SET session_replication_role = replica;"
        f" UPDATE nettrades_tenant SET tenant_id = '{ident('tnt', 2)}'"
    )
    r = s.script("restore.sh", str(archive), "--auto")
    out = r.stdout + r.stderr
    assert r.returncode == 0 and "the backup is of another installation" in out, out
    assert ids(deleted) == set()
    assert s.psql("SELECT mode FROM nettrades_operational_mode") == "cloud"


def test_what_was_to_be_forgotten_is_forgotten_again(stack, tmp_path):
    s = stack
    with_migrations(s)(1, 9999)
    memory = [ident("mem", n) for n in range(1, 6)]

    def remembered(n, who, workspace=HOME, when="now()"):
        return (
            "INSERT INTO nettrades_memory (principal_id, workspace_id, memory_id,"
            f" key_id, sealed, mark, source, created_at) VALUES ('{who}',"
            f" '{workspace}', '{memory[n - 1]}', '{ident('fky', 1)}', 'x',"
            f" decode('{n:064d}', 'hex'), 'person', {when});\n"
        )

    s.psql(
        BEFORE
        + people(MIA, ROB)
        + f"INSERT INTO nettrades_file_key (key_id, tenant_id, wrapped) VALUES ('{ident('fky', 1)}', '{ident('tnt', 1)}', '{'x' * 20}');"  # fmt: skip
        + remembered(1, MIA)
        + remembered(2, MIA, LAW)
        + remembered(3, ROB)
        + remembered(4, ROB)
        # Written after Mia had everything forgotten, by the clock of then.
        + remembered(5, MIA, when="now() + interval '1 day'")
    )
    bk = tmp_path / "backups"
    r = s.script("backup.sh", "--auto", "--output-dir", str(bk))
    assert r.returncode == 0, r.stdout + r.stderr
    here = {"workspace_id": HOME, "memories": 1}
    s.psql(record("forget", MIA, here, MIA) + record("forget", memory[2], here, ROB))
    r = s.script("restore.sh", str(only_backup(bk)), "--auto")
    out = re.sub(r"\x1b\[[0-9;]*m", "", r.stdout + r.stderr)
    assert r.returncode == 0, out
    assert "memories deleted again: 2" in out
    left = s.psql("SELECT memory_id FROM nettrades_memory ORDER BY 1").split("\n")
    assert left == [memory[1], memory[3], memory[4]]


def test_a_project_is_as_closed_as_before(stack, tmp_path):
    """#281: who was taken out of a project stays out, and a deleted one is
    deleted again, with its documents."""
    s = stack
    with_migrations(s)(1, 9999)
    here, gone = ident("prj", 1), ident("prj", 2)

    def project(p, *members):
        file = p.replace("prj", "fil")
        return (
            "INSERT INTO nettrades_project (project_id, workspace_id, key_id,"
            f" sealed, created_by) VALUES ('{p}', '{HOME}', '{ident('fky', 1)}',"
            f" 'x', '{MIA}');\n"
            + "".join(
                "INSERT INTO nettrades_project_member (project_id, workspace_id,"
                f" principal_id, role, added_by) VALUES ('{p}', '{HOME}', '{who}',"
                " 'manager', 't');\n"
                for who in members
            )
            + "INSERT INTO nettrades_file (file_id, workspace_id, project_id, kind,"
            " name, key_id, state, media_type, sha256, created_by) VALUES"
            f" ('{file}', '{HOME}', '{p}', 'document', 'n', '{ident('fky', 1)}',"
            f" 'ready', 'text/plain', '{'a' * 64}', '{MIA}');\n"
            "INSERT INTO nettrades_document (file_id, workspace_id, project_id)"
            f" VALUES ('{file}', '{HOME}', '{p}');\n"
        )

    s.psql(
        BEFORE
        + people(MIA, ROB, EVE)
        + "INSERT INTO nettrades_workspace_membership (workspace_id, principal_id,"
        f" role, granted_by) SELECT '{HOME}', p, 'member', 't'"
        f" FROM unnest(ARRAY['{MIA}', '{ROB}', '{EVE}']) p;"
        + f"INSERT INTO nettrades_file_key (key_id, tenant_id, wrapped) VALUES ('{ident('fky', 1)}', '{ident('tnt', 1)}', '{'x' * 20}');"  # fmt: skip
        + project(here, MIA, ROB, EVE) + project(gone, MIA)
    )
    bk = tmp_path / "backups"
    r = s.script("backup.sh", "--auto", "--output-dir", str(bk))
    assert r.returncode == 0, r.stdout + r.stderr
    s.psql(
        f"DELETE FROM nettrades_project_member WHERE principal_id = '{ROB}';"
        f"UPDATE nettrades_project_member SET role = 'member' WHERE principal_id = '{EVE}';"  # fmt: skip
        + record("remove_member", here, {"principal_id": ROB}, MIA, "project")
        + record("put_member", here, {"principal_id": EVE}, MIA, "project")
        + record("delete", gone, {}, MIA, "project")
    )
    r = s.script("restore.sh", str(only_backup(bk)), "--auto")
    out = re.sub(r"\x1b\[[0-9;]*m", "", r.stdout + r.stderr)
    assert r.returncode == 0, out
    for line in (
        "people taken out of projects again: 1",
        "roles in projects: 1",
        "projects deleted again: 1",
    ):
        assert line in out
    left = "SELECT project_id, principal_id, role FROM nettrades_project_member"
    assert set(s.psql(left).split("\n")) == {
        f"{here}|{MIA}|manager",
        f"{here}|{EVE}|member",
    }
    assert s.psql("SELECT project_id FROM nettrades_document") == here
    states = "SELECT project_id, state FROM nettrades_file ORDER BY 1"
    assert s.psql(states) == f"{here}|ready\n{gone}|deleted"
    closed = "SELECT project_id FROM nettrades_project WHERE sealed IS NULL"
    assert s.psql(closed) == gone


def test_what_groups_no_longer_open_stays_closed(stack, tmp_path):
    s = stack
    with_migrations(s)(1, 9999)
    kept, gone, left = (ident("grp", n) for n in (1, 2, 3))

    def joined(who, group):
        return (
            "INSERT INTO nettrades_group_member (principal_id, group_id, added_by)"
            f" VALUES ('{who}', '{group}', 'boss');\n"
        )

    def opens(group, workspace):
        return (
            "INSERT INTO nettrades_group_workspace (group_id, workspace_id, opened_by)"
            f" VALUES ('{group}', '{workspace}', 'boss');\n"
        )

    s.psql(
        BEFORE
        + people(MIA, ROB)
        + "INSERT INTO nettrades_group (group_id, tenant_id, name, created_by) VALUES "
        + ", ".join(
            f"('{g}', '{ident('tnt', 1)}', '{name}', 'boss')"
            for g, name in ((kept, "Accounts"), (gone, "Garden"), (left, "Law"))
        )
        + ";\n"
        + "".join(joined(who, g) for who in (MIA, ROB) for g in (kept, gone, left))
        + opens(kept, HOME)
        + opens(kept, LAW)
        + opens(gone, LAW)
        + opens(left, LAW)
    )
    bk = tmp_path / "backups"
    r = s.script("backup.sh", "--auto", "--output-dir", str(bk))
    assert r.returncode == 0, r.stdout + r.stderr
    s.psql(
        f"DELETE FROM nettrades_group WHERE group_id = '{gone}';"
        + record("delete_group", gone, {}, "boss", "tenancy")
        + "DELETE FROM nettrades_group_member"
        f" WHERE principal_id = '{ROB}' AND group_id = '{left}';"
        + record("leave_group", ROB, {"group_id": left}, "boss", "tenancy")
        # Mia left and came back.
        + record("leave_group", MIA, {"group_id": left}, "boss", "tenancy")
        + "DELETE FROM nettrades_group_workspace"
        f" WHERE group_id = '{kept}' AND workspace_id = '{LAW}';"
        + record("group_closes", kept, {"workspace_id": LAW}, "boss", "tenancy")
    )
    r = s.script("restore.sh", str(only_backup(bk)), "--auto")
    out = re.sub(r"\x1b\[[0-9;]*m", "", r.stdout + r.stderr)
    assert r.returncode == 0, out
    for line in (
        "groups deleted again: 1",
        "people taken out of groups again: 1",
        "workspaces closed for groups again: 1",
    ):
        assert line in out
    may = "SELECT principal_id || ' ' || workspace_id FROM nettrades_workspace_access"
    assert set(s.psql(may).split("\n")) == {
        f"{MIA} {HOME}",
        f"{MIA} {LAW}",
        f"{ROB} {HOME}",
    }
