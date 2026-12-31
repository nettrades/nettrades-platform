"""#240: when the last recovery kit was made, and whether it is still good.

Covered here:
  - scripts/lib/key-files.sh reads the times from the files and records each
    once; recovery-kit.sh create records the kit; without a database the kit
    is made all the same, and the script says so;
  - a row holds two times and a hash: no name, no place, no key, no
    passphrase (migration 0022 has no column for them);
  - GET /recovery-kit: none, current, outdated, current again with a new
    kit; who may read it;
  - the scripts that change key files record it.

Docker is a stand-in that carries out what psql would do, in the test's own
database.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from pathlib import Path

import pytest

import key_files
import settings
import test_application_keys as keys
from conftest import REPO
from test_application_keys import SERVICE, bearer, new_key, rows, sign_in
from test_recovery_kit import PASS, _run, _script_layout

coordinator = keys.coordinator
URL = "/recovery-kit"

# `docker compose -f FILE exec -T postgres psql ... -v name=value`, with the
# SQL on standard input. :'name' becomes a quoted text, as in psql.
DOCKER = """#!{python}
import re, sys
import psycopg
a = sys.argv[1:]
assert a[:2] == ["compose", "-f"] and a[2].endswith("docker-compose.yaml"), a
assert a[3:7] == ["exec", "-T", "postgres", "psql"], a
v = dict(x.split("=", 1) for f, x in zip(a, a[1:]) if f == "-v")
q = lambda m: "'" + v[m[1]].replace("'", "''") + "'"
with psycopg.connect("{dsn}", autocommit=True) as c:
    c.execute(re.sub(r":'(\\w+)'", q, sys.stdin.read()))
"""


@pytest.fixture
def installation(coordinator, tmp_path):
    """The app, its database, and a folder with key files whose scripts
    reach that database."""
    client, dsn = coordinator
    proj = _script_layout(tmp_path)
    docker = tmp_path / "bin" / "docker"
    docker.write_text(DOCKER.format(python=sys.executable, dsn=dsn))
    docker.chmod(0o755)
    for f in _key_files(proj):
        os.utime(f, (1_700_000_000, 1_700_000_000))
    return client, dsn, proj


def _key_files(proj):
    d = proj / "deploy" / "docker"
    return [d / ".env", d / "secrets", *(d / "secrets").rglob("*")]


def make_kit(proj, tmp_path):
    pf = tmp_path / "pass"
    pf.write_text(PASS + "\n")
    out = tmp_path / "kits"
    before = set(out.glob("*.ntkit")) if out.exists() else set()
    r = _run(
        proj, tmp_path, "create", "--output-dir", str(out), "--passphrase-file", str(pf)
    )
    assert r.returncode == 0, r.stderr
    (kit,) = set(out.glob("*.ntkit")) - before
    return kit, r.stdout


def record(proj, tmp_path):
    """What init-openbao.sh, init-node-tls.sh and backup.sh do at their end."""
    return subprocess.run(
        [
            "bash",
            "-euc",
            'source "$1/scripts/lib/key-files.sh";'
            ' nettrades_record_key_files "$1/deploy/docker"',
            "-",
            str(proj),
        ],
        env={"PATH": f"{tmp_path / 'bin'}:/usr/bin:/bin"},
        capture_output=True,
        text=True,
        timeout=60,
    ).returncode


def test_from_no_kit_to_a_kit_to_one_that_is_out_of_date(installation, tmp_path):
    client, dsn, proj = installation
    nothing = {
        "state": "none",
        "last_kit_at": None,
        "last_kit_sha256": None,
        "keys_changed_at": None,
    }
    assert client.get(URL, headers=SERVICE).json() == nothing
    assert record(proj, tmp_path) == 0
    now = client.get(URL, headers=SERVICE).json()
    assert now == {**nothing, "keys_changed_at": "2023-11-14T22:13:20+00:00"}

    kit, _ = make_kit(proj, tmp_path)
    now = client.get(URL, headers=SERVICE).json()
    assert now["state"] == "current"
    assert now["last_kit_sha256"] == hashlib.sha256(kit.read_bytes()).hexdigest()

    # A key file changes, and a script records it.
    later = kit.stat().st_mtime + 60
    os.utime(proj / "deploy/docker/secrets/node-tls-ca/ca.key", (later, later))
    assert record(proj, tmp_path) == 0
    now = client.get(URL, headers=SERVICE).json()
    assert now["state"] == "outdated" and now["keys_changed_at"] > now["last_kit_at"]

    # Until there is a new kit. Here all of that was an hour ago.
    keys.execute(
        dsn,
        "UPDATE nettrades_key_file_event SET happened_at = happened_at"
        " - interval '1 hour'",
    )
    for f in _key_files(proj):
        os.utime(f, (1_700_000_000, 1_700_000_000))
    assert client.get(URL, headers=SERVICE).json()["state"] == "outdated"
    kit.unlink()
    make_kit(proj, tmp_path)
    assert client.get(URL, headers=SERVICE).json()["state"] == "current"


def test_recording_again_writes_nothing_more(installation, tmp_path):
    _, dsn, proj = installation
    for _ in range(3):
        assert record(proj, tmp_path) == 0
    # An older time, for example of files that came back from a kit.
    for f in _key_files(proj):
        os.utime(f, (1_600_000_000, 1_600_000_000))
    assert record(proj, tmp_path) == 0
    assert rows(dsn, "SELECT count(*) FROM nettrades_key_file_event") == [(1,)]


def test_a_row_holds_times_and_a_hash_and_nothing_else(installation, tmp_path):
    _, dsn, proj = installation
    kit, _ = make_kit(proj, tmp_path)
    columns = "SELECT column_name FROM information_schema.columns WHERE table_name = %s"
    assert {c for (c,) in rows(dsn, columns, "nettrades_key_file_event")} == {
        "id",
        "event",
        "kit_sha256",
        "happened_at",
        "recorded_at",
    }
    stored = str(rows(dsn, "SELECT * FROM nettrades_key_file_event"))
    for private in (PASS, "unseal-key", "s.token", kit.name, str(kit.parent)):
        assert private not in stored


def test_a_kit_without_a_database_is_made_and_the_script_says_so(tmp_path):
    proj = _script_layout(tmp_path)
    docker = tmp_path / "bin" / "docker"
    docker.write_text("#!/bin/sh\nexit 1\n")
    docker.chmod(0o755)
    kit, said = make_kit(proj, tmp_path)
    assert kit.exists() and "doesn't show this kit yet" in said
    assert record(proj, tmp_path) == 1


@pytest.mark.parametrize(
    "role, status",
    [("admin", 200), ("operator", 200), ("auditor", 200), ("member", 403)],
)
def test_who_may_read_it(coordinator, role, status):
    client, dsn = coordinator
    h, _ = sign_in(client, dsn, "pat", role)
    assert client.get(URL, headers=h).status_code == status
    assert client.get(URL).status_code == 401
    if role == "admin":
        key = new_key(client, h)["key"]
        assert client.get(URL, headers=bearer(key)).status_code == 403


@pytest.mark.parametrize(
    "script", ["init-openbao.sh", "init-node-tls.sh", "backup.sh", "recovery-kit.sh"]
)
def test_the_scripts_that_change_key_files_record_it(script):
    text = (Path(REPO) / "scripts" / script).read_text()
    assert 'source "$SCRIPT_DIR/lib/key-files.sh"' in text
    # After the change: the call is in the last part of the script, and a
    # database that is away never makes the script fail.
    call = text.index("nettrades_record_key_files ")
    assert call > len(text) * 0.6
    assert "||" in text[call - 40 : call + 160]


# -----------------------------------------------------------------------------
# The reminder (#670)
# -----------------------------------------------------------------------------
@pytest.fixture
def remind(pg_database):
    """Runs the job once in a database of its own; returns what it told."""
    dsn = pg_database()
    keys.sm.migrate(dsn, keys.INFRA, log=lambda *_: None)

    def once():
        return keys.run(dsn, key_files.remind)

    once.dsn = dsn
    return once


def _event(dsn, event, ago="0 days"):
    keys.execute(
        dsn,
        "INSERT INTO nettrades_key_file_event (event, kit_sha256, happened_at,"
        " recorded_at) SELECT %s, %s, now() - i, now() - i"
        " FROM (SELECT %s::interval AS i) x",
        event,
        "a" * 64 if event == "kit_created" else None,
        ago,
    )


def _days_pass(dsn, days):
    for table, times in {
        "nettrades_notification": ["created_at"],
        "nettrades_key_file_event": ["happened_at", "recorded_at"],
    }.items():
        moved = ", ".join(f"{t} = {t} - make_interval(days => {days})" for t in times)
        keys.execute(dsn, f"UPDATE {table} SET {moved}")


def test_without_a_kit_the_administrators_are_told_until_there_is_one(remind):
    assert remind() == "none"
    told = "SELECT kind, severity, roles, title, body, link FROM nettrades_notification"
    ((kind, severity, roles, title, body, link),) = rows(remind.dsn, told)
    assert (kind, severity, roles) == ("security", "warning", ["admin"])
    assert title == "There is no recovery kit yet" and link == "/admin?tab=backup"
    assert "./scripts/recovery-kit.sh create" in body
    assert remind() is None  # once, not every day
    _days_pass(remind.dsn, 6)
    assert remind() is None
    _days_pass(remind.dsn, 1)
    assert remind() == "none"
    _event(remind.dsn, "kit_created")
    _days_pass(remind.dsn, 30)
    assert remind() is None
    assert len(rows(remind.dsn, told)) == 2


def test_a_kit_that_is_out_of_date_is_told_of_again_with_each_change(remind):
    _event(remind.dsn, "kit_created", "2 days")
    assert remind() is None
    _event(remind.dsn, "keys_changed", "1 day")
    assert remind() == "outdated"
    assert remind() is None
    _event(remind.dsn, "keys_changed")
    assert remind() == "outdated"
    _event(remind.dsn, "kit_created")
    assert remind() is None


def test_the_administrator_says_how_often(remind):
    keys.run(
        remind.dsn,
        lambda pool: settings.change(
            pool, "backup.kit_reminder_days", 2, changed_by="ada"
        ),
    )
    assert remind() == "none"
    _days_pass(remind.dsn, 2)
    assert remind() == "none"
    with pytest.raises(settings.Invalid):  # it can't be switched off
        settings.SETTINGS["backup.kit_reminder_days"].check(0)


def test_the_coordinator_does_this_job(coordinator):
    client, _ = coordinator
    names = {j["name"] for j in client.get("/jobs", headers=SERVICE).json()}
    assert "backup.kit" in names
