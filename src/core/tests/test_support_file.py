"""#893: one file for somebody who helps, and what never gets into it.

scripts/support-file.py with stand-ins for Docker and the other scripts, and
src/core/support_facts.py with a real database. Every place that the program
reads holds marked values here, and none of them may be in the file.
"""

from __future__ import annotations

import ast
import datetime as dt
import importlib.util
import json
import os
import re
import subprocess
import sys

import pytest

import support_facts
from conftest import REPO
from test_application_keys import execute, infra, run

__all__ = ["infra"]  # the fixture

SCRIPT = REPO / "scripts" / "support-file.py"
SENTENCE = "Grandmother Ottilie owes the violinist ninety-four marmalades"
MARKED = {
    "key": "sk-live-Zq81mPx04LrT77vKw2Nd93Hb",
    "password": "password=Hunter2-Marmalade!",
    "token": "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJvdHRpbGllIn0.c2lnbmF0dXJl",
    "address": "ottilie.maier@example.org",
    "sentence": SENTENCE,
    "computer": "203.0.113.77",
}
ALL = " ".join(MARKED.values())
NEVER = [*MARKED.values(), "Hunter2", "ttilie", "iolinist", "armalade", "sk-live"]

# Stands for docker, git, nvidia-smi, compose.sh and verify-deployment.sh.
STAND_IN = """import json, os, sys
from pathlib import Path
folder, name, args = Path({folder!r}), sys.argv[1], sys.argv[2:]
with open(folder / "ran", "a") as ran:
    print(json.dumps([name, *args]), file=ran)
away = (folder / "away").read_text().split()
if name in away or (args and args[0] in away):
    sys.exit({all!r})
if name == "verify-deployment.sh":
    Path(os.environ["RESULTS_TO"]).write_text((folder / "results").read_text())
file = folder / "-".join([name, *args[:1]])
print(file.read_text() if file.exists() else {all!r})
"""


class Server:
    def __init__(self, folder, monkeypatch):
        self.folder = folder
        root, bin_ = folder / "nettrades", folder / "bin"
        for path in (root / "scripts/lib", root / "deploy/docker", root / "src", bin_):
            path.mkdir(parents=True)
        stand_in = folder / "stand-in.py"
        stand_in.write_text(STAND_IN.format(folder=str(folder), all=ALL))
        call = f'exec "{sys.executable}" "{stand_in}"'
        for name in ("docker", "git", "nvidia-smi"):
            (bin_ / name).write_text(f'#!/bin/bash\n{call} {name} "$@"\n')
            (bin_ / name).chmod(0o755)
        monkeypatch.setenv("PATH", f"{bin_}:{os.environ['PATH']}")
        for name in ("compose.sh", "verify-deployment.sh"):
            words = "# the database answers. port is taken by\n"
            (root / "scripts" / name).write_text(f'{words}{call} {name} "$@"\n')
        (root / "scripts/lib/doctor-hints.sh").write_text("")
        (root / "scripts/service-console.py").write_bytes(
            (REPO / "scripts/service-console.py").read_bytes()
        )
        (root / "src/jobs.py").touch()
        (root / "deploy/docker/docker-compose.yaml").write_text(
            "services:\n  postgres:\n  grafana:\n"
        )
        self.put("away", "")
        self.put("compose.sh-ps", "c1")
        self.put("compose.sh-config", "postgres\ngrafana")
        self.container()
        self.put(
            "results",
            f"pass\tfine {ALL}\t\nfail\tthe database {ALL} answers 94\t{ALL}\n",
        )
        self.put("compose.sh-logs", ALL)
        self.put("compose.sh-exec", self.facts())
        spec = importlib.util.spec_from_file_location("support_file_script", SCRIPT)
        m = self.program = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        m.ROOT, m.FOLDER = root, folder / "support"

    def put(self, name, text):
        (self.folder / name).write_text(text)

    def container(self, image="postgres:16@sha256:1", **state):
        labels = {"com.docker.compose.service": "postgres", "note": ALL}
        has = {
            "Config": {"Labels": labels, "Image": image, "Env": [ALL]},
            "State": {
                "Status": "running",
                "Health": {"Status": "healthy", "Log": [{"Output": ALL}]},
                "ExitCode": 0,
                "Running": True,
                "StartedAt": "2027-01-02T00:00:00.123Z",
                "Error": ALL,
            }
            | state,
            "RestartCount": 3,
            "HostConfig": {"RestartPolicy": {"Name": "unless-stopped"}},
        }
        self.put("docker-inspect", json.dumps([has]))

    @staticmethod
    def facts(**more):
        check = {"id": "mail", "outcome": "fails", "because": None}
        at = "2027-01-02T00:00:00+00:00"
        return json.dumps(
            {
                "versions": {"postgres": "16.9"},
                "checks": [{**check, "at": at, **more}],
                "migrations": [{"version": 81, "at": at}],
            }
        )

    @property
    def ran(self):
        lines = (self.folder / "ran").read_text().splitlines()
        return [json.loads(line) for line in lines]


@pytest.fixture
def server(tmp_path, monkeypatch):
    return Server(tmp_path, monkeypatch)


def clean(text):
    assert [x for x in NEVER if x.lower() in text.lower()] == []
    return text


# -----------------------------------------------------------------------------
# What is in it, and what never is
# -----------------------------------------------------------------------------
def test_it_says_what_somebody_needs_to_help(server):
    text = clean(server.program.make(True))
    assert "postgres: running | healthy | restarts-3 | postgres:16 |" in text
    assert "grafana: missing" in text
    assert "1 passed" in text and "fail: the database … the … answers 94" in text
    assert "mail: fails | 2027-01-02T00:00:00" in text and "migration 81:" in text
    assert "Missing: nothing" in text
    assert "Checks of the installation that failed: 1" in text


@pytest.mark.parametrize("field", ["id", "outcome", "because", "at"])
def test_a_field_with_something_else_in_it_is_left_out(server, field):
    server.put("compose.sh-exec", server.facts(**{field: ALL}))
    assert "…" in clean(server.program.make(False))


def test_the_same_for_a_service(server):
    server.container(image=ALL, Status=ALL, StartedAt=ALL)
    clean(server.program.make(False))


LOG = [
    f"2027-01-02 01:00:00,5 - jobs - ERROR - the job of {ALL}",
    f"2027-01-02 02:00:00,5 - jobs - ERROR - another one {ALL}",
    f"2027-01-02 01:00:00,5 - ottilie - WARNING - {SENTENCE}",
    f"psycopg.errors.OperationalError: {ALL}",
    f'File "/app/jobs.py", line 3, in {ALL}',
    f'10.0.0.1 - "POST /chat/{ALL} HTTP/1.1" 502 Bad Gateway',
    f"2027-01-02 00:00:01 WARN  [org.keycloak.events] (main) {ALL}",
    f't=2027-01-02T00:00:02Z level=error msg="{ALL}"',
    f"2027-01-02 00:00:03 UTC [7] ERROR:  {ALL}",
    f"2027-01-02T00:00:04Z [WARN]  storage: {ALL}",
    f"2027-01-02 - jobs - INFO - {ALL}",
]


def test_a_log_gives_faults_and_none_of_its_words(server):
    server.put("compose.sh-logs", "\n".join(LOG))
    text = clean(server.program.make(True))
    times = "from 2027-01-02 01:00:00 to 2027-01-02 02:00:00"
    assert f"2x error | jobs | {times}" in text
    assert "1x error | OperationalError | time not known" in text
    assert "1x error | 502 | time not known" in text
    assert "1x warning | org.keycloak.events | from 2027-01-02 00:00:01" in text
    found = server.program.faults("\n".join(LOG), {"jobs"})
    # All but the line of a file, and the one that is no fault.
    assert sum(count for count, _ in found) == len(LOG) - 2
    # Only when it is chosen.
    before = len(server.ran)
    assert "were not chosen" in server.program.make(False)
    assert not [r for r in server.ran[before:] if r[:2] == ["compose.sh", "logs"]]


def test_credentials_are_taken_out_whatever_brought_them(server):
    """The last net, for what an allowed field could hold one day."""
    key = "-----BEGIN PRIVATE KEY-----\nMIIabc\n-----END PRIVATE KEY-----"
    secrets = {k: v for k, v in MARKED.items() if k != "sentence"}
    for one in [*secrets.values(), key, "postgres://a:b@db/x", "Bearer abcdefgh12"]:
        assert server.program.clean(f"a {one} b") == "a [taken out] b"
    for fine in ("6.18.5.1-generic", "16.9", "org.keycloak.events", "postgres:16"):
        assert server.program.clean(fine) == fine


# -----------------------------------------------------------------------------
# When much is away, or very long
# -----------------------------------------------------------------------------
def test_without_the_coordinator_it_says_what_is_missing(server):
    server.put("away", "exec")
    text = clean(server.program.make(True))
    assert "Missing: The Coordinator\n" in text and "postgres: running" in text


def test_without_docker_there_is_still_a_file(server):
    server.put("away", "docker compose.sh verify-deployment.sh nvidia-smi git")
    text = clean(server.program.make(True))
    assert "Missing: The services, " in text and "The Coordinator" in text
    assert "NETTRADES: not known" in text and "Memory: " in text
    assert "They didn't come to their end." in text


def test_very_long_logs_make_no_long_file(server):
    lines = [
        f"2027-01-02 01:00:00 - ERROR - x\na{i}.Abc{chr(97 + i % 26) * (i // 26 + 1)}Error: x"
        for i in range(1000)
    ]
    server.put("compose.sh-logs", "\n".join(lines))
    text = server.program.make(True)
    assert "more kinds" in text and len(text) < 20_000
    server.program.MOST_BYTES = 300
    cut = server.program.make(True)
    assert len(cut.encode()) < 400 and cut.endswith("is left out.\n")


def test_it_speaks_to_nothing_but_this_server(server):
    server.program.make(True)
    assert {r[0] for r in server.ran} == {
        *("docker", "git", "nvidia-smi", "compose.sh", "verify-deployment.sh")
    }
    did = {r[1] for r in server.ran if r[0] == "compose.sh"}
    assert did == {"ps", "config", "logs", "exec"}
    tree = ast.parse(SCRIPT.read_text(encoding="utf-8"), feature_version=(3, 9))
    used = {
        name.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for name in [getattr(node, "module", None) or node.names[0].name]
    }
    assert not used & {"socket", "urllib", "http", "ssl", "smtplib", "ftplib"}


# -----------------------------------------------------------------------------
# Saving it
# -----------------------------------------------------------------------------
def start(server, monkeypatch, *arguments, answer=None):
    monkeypatch.setattr(sys, "argv", ["support-file.py", *arguments])
    monkeypatch.setattr(sys.stdin, "isatty", lambda: answer is not None, raising=False)
    monkeypatch.setattr("builtins.input", lambda _: answer)
    code = server.program.main()
    folder = server.program.FOLDER
    return code, sorted(folder.iterdir()) if folder.exists() else []


def test_the_person_sees_it_first_and_decides(server, monkeypatch, capsys):
    assert start(server, monkeypatch, "--show") == (0, [])
    assert start(server, monkeypatch, answer="") == (0, [])
    assert start(server, monkeypatch) == (1, [])  # nobody there to ask
    capsys.readouterr()
    code, (file,) = start(server, monkeypatch, "--days", "3", answer="y")
    assert code == 0 and file.stat().st_mode & 0o777 == 0o600
    assert file.parent.stat().st_mode & 0o777 == 0o700
    assert file.read_text() in capsys.readouterr().out
    until = dt.date.today() + dt.timedelta(days=3)
    assert file.name.endswith(f"-until-{until}.txt")


@pytest.mark.parametrize("days", ["0", "366", "x"])
def test_it_stays_for_a_year_at_most(server, monkeypatch, days):
    with pytest.raises(SystemExit):
        start(server, monkeypatch, "--days", days)


def test_it_is_deleted_on_its_day_and_nothing_else_is(tmp_path, monkeypatch):
    """By the program that comes every minute."""
    folder = tmp_path / ".nettrades" / "support"
    folder.mkdir(parents=True)
    today = dt.date.today()
    names = {
        f"support-2027-01-02T01-00-00-until-{today}.txt": False,
        f"support-2027-01-02T01-00-00-until-{today + dt.timedelta(days=1)}.txt": True,
        "support-of-mine.txt": True,
        "notes.txt": True,
    }
    for name in names:
        (folder / name).touch()
    path = REPO / "scripts" / "service-console.py"
    spec = importlib.util.spec_from_file_location("service_console_deletes", path)
    console = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(console)
    console.STATE = tmp_path / ".nettrades" / "service-console"
    monkeypatch.setattr(console, "visit", lambda: False)
    monkeypatch.setattr(sys, "argv", ["service-console.py"])
    assert console.main() == 0
    assert {f.name for f in folder.iterdir()} == {
        n for n, stays in names.items() if stays
    }


def test_the_command_is_there():
    assert subprocess.run(["test", "-x", str(SCRIPT)]).returncode == 0
    said = (REPO / "scripts" / "nettrades").read_text()
    assert re.search(
        r"support-file\)\n\s+shift\n\s+exec python3 .*support-file.py", said
    )


# -----------------------------------------------------------------------------
# The Coordinator's part
# -----------------------------------------------------------------------------
def test_the_facts_of_the_coordinator_hold_no_text_of_a_person(infra):
    import diagnosis
    from db import Pools

    execute(
        infra,
        "UPDATE nettrades_diagnosis SET details_by = %s, details_until = now()"
        " + interval '1 hour'",
        ALL,
    )
    said = run(infra, lambda pool: support_facts.facts(Pools(pool, pool)))
    clean(json.dumps(said))
    assert [c["id"] for c in said["checks"]] == [c.id for c in diagnosis.CHECKS]
    assert {k for c in said["checks"] for k in c} == {"id", "outcome", "because", "at"}
    numbers = [m["version"] for m in said["migrations"]]
    assert len(numbers) == 10 and numbers == sorted(numbers, reverse=True)
    assert set(said["versions"]) == {"postgres", "python"}
