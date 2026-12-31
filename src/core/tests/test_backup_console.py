"""#636: the server's side of the backup page (scripts/backup-console.py).

It runs as a program of its own, in a copy of the folders that it uses, with
its own home. The Coordinator's container is replaced by its real program
server_console.py and a real database, so the whole way is tested: what an
administrator enters, the encrypted order, what the server does, the answer.

restic is a stand-in (restic_standin.py), or the real one with
NETTRADES_TEST_RESTIC=/usr/bin/restic."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

import backups
from conftest import REPO
from test_application_keys import infra, rows, run

__all__ = ["infra"]  # the fixture
REAL = os.environ.get("NETTRADES_TEST_RESTIC")
CORE = Path(backups.__file__).parent
PASSWORD = "correct-horse-battery-$(id)-staple"


def load():
    path = REPO / "scripts" / "backup-console.py"
    spec = importlib.util.spec_from_file_location("backup_console_script", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


script = load()


class Server:
    """A server: its installation, its home, and the way to its Coordinator."""

    def __init__(self, folder: Path, dsn: str):
        self.dsn, self.root, self.home = dsn, folder / "nettrades", folder / "home"
        self.tools, self.away = folder / "tools", folder / "away"
        (self.root / "scripts").mkdir(parents=True)
        (self.root / "deploy" / "docker").mkdir(parents=True)
        self.backups = self.home / ".nettrades" / "backups"
        self.backups.mkdir(parents=True)
        self.tools.mkdir()
        shutil.copy(REPO / "scripts" / "backup-console.py", self.root / "scripts")
        (self.root / "scripts" / "lib").mkdir()
        shutil.copy(
            REPO / "scripts" / "lib" / "key-files.sh", self.root / "scripts" / "lib"
        )
        # "docker compose exec postgres psql -v changed=TIME": the time is kept.
        self.changes = folder / "changes"
        self.script(
            self.tools / "docker",
            f'for a in "$@"; do [[ "$a" != changed=* ]] || echo "$a" >> "{self.changes}"; done\n'
            f'[ ! -e "{self.away}" ]\n',
        )
        self.env.write_text("DOMAIN=ai.example.org\n# a note\nEMPTY=\n")
        # "docker compose exec langgraph-server python server_console.py backups"
        self.script(
            self.root / "scripts" / "compose.sh",
            f'[ ! -e "{self.away}" ] || {{ echo "it is away" >&2; exit 1; }}\n'
            f'cd "{CORE}" && exec "{sys.executable}" "${{@: -2}}"\n',
        )
        self.backup("echo made")
        # No other program of this computer is asked.
        for name in ("systemctl", "crontab"):
            self.script(self.tools / name, "exit 1\n")
        if REAL:
            (self.tools / "restic").symlink_to(REAL)
        else:
            shutil.copy(CORE / "tests" / "restic_standin.py", self.tools / "restic")
            (self.tools / "restic").chmod(0o755)

    @property
    def env(self) -> Path:
        return self.root / "deploy" / "docker" / ".env"

    @staticmethod
    def script(path: Path, text: str) -> None:
        path.write_text("#!/usr/bin/env bash\n" + text)
        path.chmod(0o755)

    def backup(self, text: str) -> None:
        self.script(self.root / "scripts" / "backup.sh", text + "\n")

    def come(self, *args, fails=False) -> str:
        env = {
            "PATH": f"{self.tools}:{os.environ['PATH']}",
            "HOME": str(self.home),
            "INFRA_DATABASE_URL": self.dsn,
        }
        done = subprocess.run(
            [sys.executable, str(self.root / "scripts" / "backup-console.py"), *args],
            env=env,
            capture_output=True,
            text=True,
            timeout=100,
        )
        assert (done.returncode != 0) == fails, done.stderr
        return done.stderr if fails else done.stdout

    def order(self, what, place=None, own=True, **entered):
        """An administrator asks for it, and the server comes."""
        given = {"place": str(place), "own": own} if place else {}
        run(
            self.dsn,
            lambda p: backups.ask(
                p, what, **given, entered=entered or None, changed_by="ada"
            ),
        )
        self.come()
        result = self.look()["result"]
        print(result)  # why, when a test expected something else
        return result

    def look(self):
        return run(self.dsn, backups.overview)

    def settings(self):
        """The .env as bash reads it."""
        said = subprocess.run(
            ["env", "-i", "bash", "-c", 'set -a; . "$1"; env -0', "_", str(self.env)],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        return dict(line.split("=", 1) for line in said.split("\0") if line)


@pytest.fixture
def server(tmp_path, infra):
    made = Server(tmp_path, infra)
    made.come()
    return made


@pytest.fixture
def place(tmp_path):
    folder = tmp_path / "drive"
    folder.mkdir()
    return folder


def test_both_sides_know_the_same_places():
    assert script.PLACE.pattern == backups.PLACE.pattern


def test_the_report(server):
    (server.backups / "nettrades-backup-1.tar.gz").write_bytes(b"x" * 10)
    (server.backups / "nettrades-backup-2.tar.gz.gpg").write_bytes(b"x" * 20)
    (server.backups / "nettrades-recovery-kit-1.ntkit").write_bytes(b"secret")
    os.utime(server.backups / "nettrades-backup-1.tar.gz", (1, 1))
    said = json.loads(server.come("--show"))
    assert [(b["name"], b["bytes"], b["encrypted"]) for b in said["backups"]] == [
        ("nettrades-backup-2.tar.gz.gpg", 20, True),
        ("nettrades-backup-1.tar.gz", 10, False),
    ]
    assert (said["place"], said["next_at"], said["uploaded_at"]) == (None, None, None)
    assert said["free_bytes"] > 0 and said["restic"] is True
    # Showing it asks nobody.
    assert server.look()["report"]["backups"] == []


def test_the_address_is_shown_without_a_password_in_it(server):
    with open(server.env, "a") as f:
        f.write("BACKUP_REPOSITORY='rest:https://me:hidden@backup.example.org/x'\n")
    server.come()
    assert server.look()["report"]["place"] == "rest:https://backup.example.org/x"
    assert "hidden" not in str(rows(server.dsn, "SELECT * FROM nettrades_backup"))


def test_when_the_next_backup_is_made(server):
    server.script(
        server.tools / "systemctl", "echo NextElapseUSecRealtime=@1798423200\n"
    )
    assert json.loads(server.come("--show"))["next_at"] == "2026-12-28T02:00:00+00:00"
    # Without systemd, cron does it.
    server.script(server.tools / "systemctl", "exit 1\n")
    line = f"0 2 * * * {server.root}/scripts/backup.sh --auto --remote"
    server.script(server.tools / "crontab", f"echo '{line}'\n")
    assert json.loads(server.come("--show"))["next_at"].endswith(":00:00+00:00")


def test_a_place_is_tried_and_then_used(server, place):
    before = server.env.read_text()
    assert server.order("test", place)["ok"] is True
    assert server.env.read_text() == before  # a test changes nothing here
    shutil.rmtree(place)
    place.mkdir()
    result = server.order("use", place)
    assert (result["ok"], result["place"]) == (True, str(place))
    now = server.settings()
    assert now["BACKUP_REPOSITORY"] == str(place) and len(now["BACKUP_PASSWORD"]) == 43
    assert (now["BACKUP_ENCRYPT"], now["BACKUP_UPLOAD"]) == ("true", "true")
    assert server.env.read_text().startswith(before)  # the rest stays as it was
    assert stat.S_IMODE(server.env.stat().st_mode) == 0o600
    assert server.look()["report"]["place"] == str(place)
    # The small file is gone, and a second time needs no password.
    assert server.order("use", place)["ok"] is True
    assert server.settings()["BACKUP_PASSWORD"] == now["BACKUP_PASSWORD"]
    env = {**os.environ, "RESTIC_REPOSITORY": str(place)}
    env["RESTIC_PASSWORD"] = now["BACKUP_PASSWORD"]
    left = subprocess.run(
        [str(server.tools / "restic"), "snapshots", "--json", "--tag"]
        + ["nettrades-test"],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(left.stdout or "[]") in ([], None)


def test_a_place_that_has_backups_already(server, place):
    assert server.order("use", place, password=PASSWORD)["ok"] is True
    # As bash reads it: nothing in it was run.
    assert server.settings()["BACKUP_PASSWORD"] == PASSWORD
    assert server.order("forget")["ok"] is True
    assert server.settings()["BACKUP_REPOSITORY"] == ""
    assert server.look()["report"]["place"] is None
    before = server.env.read_text()
    server.env.write_text(before.replace(PASSWORD, ""))
    for entered, code in (
        ({}, "needs_password"),
        ({"password": "another-one"}, "wrong_password"),
    ):
        result = server.order("use", place, **entered)
        assert (result["ok"], result["code"]) == (False, code)
    assert server.settings()["BACKUP_REPOSITORY"] == ""


def test_the_recovery_kit_is_out_of_date_at_once(server, place):
    """It holds .env, and the page asks for a new one in the same moment."""

    def told():
        return server.changes.read_text().split() if server.changes.exists() else []

    assert told() == []
    assert server.order("use", place)["ok"]
    (when,) = told()
    assert float(when.removeprefix("changed=")) == pytest.approx(
        server.env.stat().st_mtime, abs=0.001
    )
    assert server.order("test", place)["ok"] and len(told()) == 1  # changes nothing
    # The database is away: the order is done all the same.
    server.script(server.tools / "docker", "exit 1\n")
    assert server.order("forget")["ok"] and len(told()) == 1


def test_no_password_is_kept_or_said(server, place):
    server.order("use", place, password=PASSWORD)
    server.order("test", place, password="another-one-that-is-wrong")
    kept = str(rows(server.dsn, "SELECT * FROM nettrades_backup"))
    kept += str(rows(server.dsn, "SELECT * FROM nettrades_audit"))
    kept += json.dumps(server.look())
    for path in (server.home / ".nettrades" / "backup-console").iterdir():
        kept += path.read_text()
        assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert PASSWORD not in kept and "another-one" not in kept


def test_folders_that_cannot_be(server, place):
    inside = server.root / "deploy"
    assert server.order("test", place / "not-there")["code"] == "no_folder"
    assert server.order("test", inside)["code"] == "inside"
    (place / "way").symlink_to(inside)
    assert server.order("test", place / "way")["code"] == "inside"


def test_the_sign_in_reaches_restic_and_nobody_else(server):
    """What restic says can repeat what it was given."""
    (server.tools / "restic").unlink()
    shutil.copy(CORE / "tests" / "restic_standin.py", server.tools / "restic")
    (server.tools / "restic").chmod(0o755)
    (server.tools / "says").write_text("a-secret for me: 401 Unauthorized")
    place = "rest:https://backup.example.org/nettrades"
    result = server.order("use", place, user="me", secret="a-secret")
    assert (result["code"], "a-secret" in result["detail"]) == ("refused", False)
    env = json.loads((server.tools / "asked").read_text().splitlines()[0])["env"]
    assert env["RESTIC_REPOSITORY"] == place and "INFRA_DATABASE_URL" not in env
    assert (env["RESTIC_REST_USERNAME"], env["RESTIC_REST_PASSWORD"]) == (
        "me",
        "a-secret",
    )
    assert "BACKUP_REPOSITORY" not in server.settings()
    place = "sftp:nettrades@backup.example.org:/srv/backups"
    server.order("test", place)
    args = json.loads((server.tools / "asked").read_text().splitlines()[-1])["args"]
    assert "BatchMode=yes" in args[args.index("-o") + 1]


def test_the_sign_in_of_the_place_in_use_needs_no_entering_again(server):
    (server.tools / "restic").unlink()
    server.script(
        server.tools / "restic",
        f'echo "$RESTIC_REST_USERNAME $RESTIC_REST_PASSWORD" >> "{server.home}/who"\n'
        '[ "$2" != backup ] || cat > "$HOME/text"\n'
        '[ "$2" != dump ] || cat "$HOME/text"\n'
        '[ "$2" != snapshots ] || echo "[]"\n',
    )
    place = "rest:https://backup.example.org/nettrades"
    assert server.order("use", place, user="me", secret="a-secret")["ok"] is True
    (server.home / "who").unlink()
    assert server.order("test", place)["ok"] is True
    assert set((server.home / "who").read_text().splitlines()) == {"me a-secret"}
    # Another place never gets it.
    (server.home / "who").unlink()
    server.order("test", place + "-2")
    assert set((server.home / "who").read_text().splitlines()) == {" "}


def test_a_place_that_keeps_restic_waiting(tmp_path, monkeypatch):
    """restic tries again and again; what it said until then counts."""
    for said, code in (("507 Insufficient Storage", "full"), ("", "away")):
        Server.script(tmp_path / "restic", f"echo '{said}' >&2; exec sleep 20\n")
        monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
        monkeypatch.setattr(script, "PLACE_SECONDS", 1)
        with pytest.raises(script.Failed) as failed:
            script.restic({"BACKUP_REPOSITORY": "/x", "BACKUP_PASSWORD": "x"}, "backup")
        assert failed.value.code == code


def test_an_order_works_only_for_its_place(server, place, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    given = {"place": str(place), "own": True, "entered": {"password": PASSWORD}}
    run(server.dsn, lambda p: backups.ask(p, "use", **given, changed_by="ada"))

    async def swap(pool):
        async with pool.connection() as conn:
            await conn.execute(
                "UPDATE nettrades_backup"
                " SET asked = jsonb_set(asked, '{place}', to_jsonb(%s::text))",
                (str(other),),
            )

    run(server.dsn, swap)
    server.come()
    assert server.look()["result"]["code"] == "unreadable"
    assert list(other.iterdir()) == []


def test_a_backup_now(server):
    server.backup(
        'echo "$@" > "$(dirname "$0")/how"\n'
        'touch "$HOME/.nettrades/backups/nettrades-backup-now.tar.gz"'
    )
    assert server.order("run")["ok"] is True
    assert (server.root / "scripts" / "how").read_text() == "--auto --remote\n"
    assert (
        server.look()["report"]["backups"][0]["name"] == "nettrades-backup-now.tar.gz"
    )
    server.backup('printf "\\033[31m[ERROR]\\033[0m not enough free space\\n"; exit 1')
    result = server.order("run")
    assert (result["code"], result["detail"]) == (
        "backup_failed",
        "[ERROR] not enough free space",
    )


def test_an_order_is_done_once_when_the_coordinator_goes_away(server):
    server.backup(f'echo x >> "$HOME/times"; touch "{server.away}"')
    run(server.dsn, lambda p: backups.ask(p, "run", changed_by="ada"))
    assert "it is away" in server.come(fails=True)
    assert "it is away" in server.come(fails=True)
    server.away.unlink()
    server.come()
    now = server.look()
    assert (now["asked"], now["result"]["ok"]) == (None, True)
    server.come()
    assert (server.home / "times").read_text() == "x\n"


def test_two_do_not_work_at_the_same_time(server):
    import fcntl

    run(server.dsn, lambda p: backups.ask(p, "run", changed_by="ada"))
    with open(server.home / ".nettrades" / "backup-console" / "lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        server.come()
    assert server.look()["asked"]["what"] == "run"


@pytest.mark.parametrize(
    "said, code",
    [
        ("Fatal: wrong password or no key found", "wrong_password"),
        ("dial tcp: lookup backup.example.org: no such host", "away"),
        ("dial tcp 192.0.2.1:443: connect: connection refused", "away"),
        ("x509: certificate signed by unknown authority", "certificate"),
        ("unable to open config file: Stat: Access Denied.", "refused"),
        ("unexpected HTTP response (401): 401 Unauthorized", "refused"),
        ("Host key verification failed.", "refused"),
        ("unexpected HTTP response (507): 507 Insufficient Storage", "full"),
        ("write /mnt/x: no space left on device", "full"),
        ("unable to create lock in backend: repository is already locked", "busy"),
        ("client.BucketExists: NoSuchBucket", "nothing_there"),
        ("something new", "other"),
    ],
)
def test_what_restic_says_is_understood(said, code):
    assert script.meaning(said) == code
    # And the page explains each of them (WHY in launcher/backups-admin.js).
    page = (REPO / "launcher" / "backups-admin.js").read_text()
    assert code == "other" or f"        {code}: " in page
