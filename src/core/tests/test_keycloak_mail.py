"""#624: Keycloak gets the mail server of the notifications.

Both halves with a real database: what the Coordinator asks for and says about
it (src/core/keycloak_mail.py), and the program on the server that does it
(scripts/keycloak-mail-console.py), with stand-ins for the vault and for Docker.
What Keycloak does with it: test_keycloak_forgot_password.py.
"""

from __future__ import annotations

import ast
import fcntl
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

import keycloak_mail
from conftest import REPO
from test_application_keys import execute, infra, rows, run

__all__ = ["infra"]  # the fixture

PASSWORD, GLASS = "the-password-of-the-mail-server", "the-password-of-the-administrator"
MAIL = {
    "host": "mail.example.org",
    "port": 587,
    "security": "starttls",
    "username": "nettrades",
    "sender": "nettrades@example.org",
    "sender_name": "NETTRADES",
}


def enter(dsn, **change):
    """As mail.py keeps it."""
    row = {**MAIL, "place": "own", "enabled": True, "changed_by": "ada"} | change
    execute(dsn, "DELETE FROM nettrades_mail_server")
    marks = ", ".join(["%s"] * len(row))
    execute(
        dsn,
        f"INSERT INTO nettrades_mail_server ({', '.join(row)}, changed_at)"
        f" VALUES ({marks}, clock_timestamp())",
        *row.values(),
    )


def come(dsn, result=None):
    report = keycloak_mail.read_report(json.dumps({"result": result}).encode())
    return run(dsn, lambda p: keycloak_mail.exchange(p, report))["order"]


def state(dsn):
    said = run(dsn, keycloak_mail.state)
    return said["state"], said["why"]


def done(order):
    return {"key": order["key"], "ok": True}


def earlier(dsn, column, time):
    execute(
        dsn,
        f"UPDATE nettrades_keycloak_mail SET {column} = {column} - %s::interval",
        time,
    )


def switch(dsn, value):
    execute(
        dsn,
        "INSERT INTO nettrades_setting (key, value, changed_by) VALUES (%s, %s, 'ada')"
        " ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
        keycloak_mail.KEY,
        json.dumps(value),
    )


# -----------------------------------------------------------------------------
# The Coordinator
# -----------------------------------------------------------------------------
def test_from_nothing_to_on_to_nothing(infra):
    assert state(infra) == ("off", "") and come(infra) is None
    enter(infra)
    assert state(infra) == ("waiting", "")
    order = come(infra)
    assert order["mail"] == MAIL
    # Until it is done, the order stays the same.
    assert come(infra) == order
    assert come(infra, done(order)) is None and state(infra) == ("on", "")
    execute(infra, "DELETE FROM nettrades_mail_server")
    assert state(infra)[0] == "waiting"
    order = come(infra)
    assert order == {"key": "off", "mail": None}
    assert come(infra, done(order)) is None and state(infra) == ("off", "")


@pytest.mark.parametrize("why", ["server off", "setting", "mode"])
def test_when_there_is_no_link(infra, why):
    execute(infra, "UPDATE nettrades_operational_mode SET mode = 'hybrid'")
    enter(infra, place="cloud")
    come(infra, done(come(infra)))
    assert state(infra)[0] == "on"
    if why == "server off":
        execute(infra, "UPDATE nettrades_mail_server SET enabled = false")
    elif why == "setting":
        switch(infra, 0)
    else:
        execute(infra, "UPDATE nettrades_operational_mode SET mode = 'sovereign'")
    assert come(infra)["mail"] is None


def test_a_server_of_their_own_works_in_every_mode(infra):
    execute(infra, "UPDATE nettrades_operational_mode SET mode = 'sovereign'")
    enter(infra, place="own")
    assert come(infra)["mail"] == MAIL


def test_another_password_and_a_restored_keycloak(infra):
    enter(infra)
    first = come(infra)
    assert come(infra, done(first)) is None
    enter(infra)  # only changed_at is another
    again = come(infra)
    assert again["mail"] == first["mail"] and again["key"] != first["key"]
    assert come(infra, done(again)) is None
    # Once a day in any case, and the page doesn't speak of it.
    earlier(infra, "applied_at", "25 hours")
    assert come(infra) == again and state(infra)[0] == "on"


def test_what_fails_is_said_and_tried_again(infra):
    enter(infra)
    order = come(infra)
    assert come(infra, {"key": order["key"], "ok": False, "code": "vault"}) is None
    assert state(infra) == ("failed", keycloak_mail.WHY["vault"])
    earlier(infra, "tried_at", "11 minutes")
    assert come(infra) == order
    assert come(infra, done(order)) is None and state(infra) == ("on", "")


def test_a_change_meanwhile_does_not_wait_for_the_next_try(infra):
    enter(infra)
    order = come(infra)
    enter(infra, host="other.example.org")
    now = come(infra, {"key": order["key"], "ok": False, "code": "changing"})
    assert now["mail"]["host"] == "other.example.org"
    assert state(infra)[0] == "waiting"


def test_the_page_says_when_nobody_comes(infra):
    enter(infra)
    come(infra)
    earlier(infra, "seen_at", "6 minutes")
    assert state(infra) == ("away", "")


@pytest.mark.parametrize(
    "said",
    [
        {"key": 1, "ok": True},
        {"key": "a", "ok": False, "code": "<b>"},
        {"key": "a"},
        ["a"],
        "a",
    ],
)
def test_a_report_that_makes_no_sense_is_refused(said):
    with pytest.raises(ValueError):
        keycloak_mail.read_report(json.dumps({"result": said}).encode())


# -----------------------------------------------------------------------------
# The program on the server
# -----------------------------------------------------------------------------
# Keeps what it was called with, what it was given, and the two names of the
# environment that matter.
STAND_IN = """import json, os, sys
from pathlib import Path
folder = Path({folder!r})
args = sys.argv[1:]
given = "" if sys.stdin.isatty() else sys.stdin.read()
with open(folder / "ran", "a") as ran:
    env = {{k: v for k, v in os.environ.items() if k.startswith("KC_ADMIN")}}
    print(json.dumps([args, given, env]), file=ran)
name = "-".join(args[1:3]) if args[0] == "init-openbao.sh" else args[1]
answer = folder / name
trusted = folder.joinpath("nettrades", *{trusted!r})
if name == "up" and trusted.exists() and (folder / "picky").exists():
    sys.exit("it doesn't start with this certificate")
if not answer.exists():
    sys.exit("something with {password} in it")
print(answer.read_text(), end="")
"""


class Server:
    def __init__(self, folder: Path, dsn: str, monkeypatch):
        self.dsn, self.folder, self.results, self.away = dsn, folder, [], False
        scripts = folder / "nettrades" / "scripts"
        scripts.mkdir(parents=True)
        path = REPO / "scripts" / "keycloak-mail-console.py"
        spec = importlib.util.spec_from_file_location("keycloak_mail_script", path)
        m = self.program = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        m.ROOT = folder / "nettrades"
        m.STATE = folder / "state"
        self.really_ask, m.ask = m.ask, self.ask
        self.trusted = m.ROOT.joinpath(*m.TRUSTED)
        self.trusted.parent.mkdir(parents=True)
        stand_in = folder / "stand-in.py"
        text = STAND_IN.format(folder=str(folder), password=PASSWORD, trusted=m.TRUSTED)
        stand_in.write_text(text)
        for name in ("compose.sh", "init-openbao.sh"):
            (scripts / name).write_text(
                f'exec "{sys.executable}" "{stand_in}" {name} "$@"\n'
            )
        self.keep()
        (folder / "admin-get-KEYCLOAK_BREAK_GLASS_PASSWORD").write_text(GLASS)
        (folder / "run").write_text("[keycloak] sends mails\n")
        for name in ("restart", "up"):
            (folder / name).write_text("")

    def keep(self, **change):
        """What the vault has of the mail server, as mail.py writes it."""
        access = {
            "endpoint": "smtp://mail.example.org:587",
            "user": "nettrades",
            "api_key": PASSWORD,
            "ca": "",
        } | change
        file = self.folder / "connection-get-nettrades-mail"
        file.write_text(json.dumps(access))

    def ask(self, result=None):
        self.results.append(result)
        if result and self.away:
            raise RuntimeError("it is away")
        return come(self.dsn, result)

    @property
    def ran(self):
        file = self.folder / "ran"
        lines = file.read_text().splitlines() if file.exists() else []
        return [json.loads(line) for line in lines]

    @property
    def given(self):
        """What Keycloak was given, each time."""
        return [json.loads(r[1]) for r in self.ran if r[0][:2] == ["compose.sh", "run"]]

    @property
    def starts(self):
        """How often Keycloak was started again."""
        return [r[0][:2] for r in self.ran].count(["compose.sh", "restart"])


@pytest.fixture
def server(tmp_path, infra, monkeypatch):
    return Server(tmp_path, infra, monkeypatch)


def test_it_hands_over_the_settings_once(server, capfd):
    assert server.program.main() == 0
    assert server.ran == []  # without an order nobody reads the vault
    enter(server.dsn)
    assert server.program.main() == 0 and server.program.main() == 0
    assert server.given == [{**MAIL, "password": PASSWORD}]
    assert state(server.dsn) == ("on", "")
    run_ = server.ran[-1]
    assert run_[0][-5:] == [
        *("-m", "identity.keycloak_admin", "--base-url", "http://keycloak:8080"),
        "mail",
    ]
    assert run_[2] == {
        "KC_ADMIN_USER": "nettrades-break-glass",
        "KC_ADMIN_PASSWORD": GLASS,
    }
    # No secret on a command line, in a message or in the database.
    said = capfd.readouterr()
    kept = str(rows(server.dsn, "SELECT * FROM nettrades_keycloak_mail"))
    seen = json.dumps([r[0] for r in server.ran]) + said.out + said.err + kept
    assert PASSWORD not in seen and GLASS not in seen


def test_switching_it_off_needs_no_password_of_the_mail_server(server):
    enter(server.dsn)
    server.program.main()
    execute(server.dsn, "DELETE FROM nettrades_mail_server")
    (server.folder / "connection-get-nettrades-mail").unlink()
    assert server.program.main() == 0
    assert server.given[1:] == [{}] and state(server.dsn) == ("off", "")


@pytest.mark.parametrize(
    "has",
    [
        {"endpoint": "smtp://other.example.org:587"},
        {"endpoint": "smtps://mail.example.org:587"},
        {"user": "somebody"},
    ],
)
def test_a_password_goes_to_no_other_server_than_its_own(server, has):
    enter(server.dsn)
    server.keep(**has)
    assert server.program.main() == 0
    assert server.given == []
    assert state(server.dsn) == ("failed", keycloak_mail.WHY["changing"])


# The organisation's own authority (#901)
CA, OTHER_CA = ("-----BEGIN CERTIFICATE-----" + x for x in "ab")


def test_keycloak_starts_again_once_for_a_certificate_of_their_own(server):
    enter(server.dsn)
    server.program.main()
    assert server.starts == 0 and not server.trusted.exists()

    enter(server.dsn)
    server.keep(ca=CA)
    server.program.main()
    assert server.trusted.read_text() == CA
    assert server.trusted.stat().st_mode & 0o777 == 0o644
    assert server.starts == 1 and state(server.dsn) == ("on", "")
    assert [p.name for p in server.trusted.parent.iterdir()] == ["mail-server.pem"]
    # First the certificate, then the settings, and it waits until it is ready.
    did = [r[0][1] for r in server.ran if r[0][0] == "compose.sh"][-3:]
    assert did == ["restart", "up", "run"] and "--wait" in server.ran[-2][0]

    # Another password, and the settings once a day: nobody waits for that.
    enter(server.dsn)
    server.program.main()
    earlier(server.dsn, "applied_at", "25 hours")
    server.program.main()
    assert server.starts == 1 and len(server.given) == 4

    enter(server.dsn)
    server.keep(ca=OTHER_CA)
    server.program.main()
    assert server.starts == 2 and server.trusted.read_text() == OTHER_CA

    # Without the mail server, the authority isn't trusted any more.
    execute(server.dsn, "DELETE FROM nettrades_mail_server")
    server.program.main()
    assert server.starts == 3 and not server.trusted.exists()
    assert server.given[-1] == {} and state(server.dsn) == ("off", "")


def test_people_can_sign_in_when_keycloak_does_not_start_with_it(server, monkeypatch):
    enter(server.dsn)
    server.program.main()
    (server.folder / "picky").touch()
    enter(server.dsn)
    server.keep(ca=CA)
    server.program.main()
    # Once with it, once without it. No mail goes to a server it can't check.
    assert server.starts == 2 and not server.trusted.exists()
    assert server.given[1:] == [{}]
    assert state(server.dsn) == ("failed", keycloak_mail.WHY["certificate"])

    # Every ten minutes would be too often for a sign-in page that is away.
    earlier(server.dsn, "tried_at", "11 minutes")
    server.program.main()
    assert server.starts == 2 and state(server.dsn)[0] == "failed"

    # When it is entered again, and on the next day.
    enter(server.dsn)
    server.program.main()
    assert server.starts == 4
    (server.folder / "picky").unlink()
    (server.program.STATE / "refused").write_text("an attempt of yesterday")
    earlier(server.dsn, "tried_at", "11 minutes")
    server.program.main()
    assert server.starts == 5 and state(server.dsn) == ("on", "")


def test_after_a_power_cut_it_starts_once_more(server):
    enter(server.dsn)
    server.keep(ca=CA)
    server.trusted.write_text(CA)  # and nobody knows whether Keycloak read it
    server.program.main()
    server.program.main()
    assert server.starts == 1 and state(server.dsn) == ("on", "")


def test_without_the_vault_nothing_is_started_again(server):
    enter(server.dsn)
    server.keep(ca=CA)
    (server.folder / "admin-get-KEYCLOAK_BREAK_GLASS_PASSWORD").unlink()
    server.program.main()
    assert server.starts == 0 and not server.trusted.exists()
    assert state(server.dsn) == ("failed", keycloak_mail.WHY["vault"])


@pytest.mark.parametrize(
    "missing, code",
    [
        ("connection-get-nettrades-mail", "vault"),
        ("admin-get-KEYCLOAK_BREAK_GLASS_PASSWORD", "vault"),
        ("run", "keycloak"),
    ],
)
def test_what_fails_has_a_reason_without_a_secret(server, missing, code, capfd):
    enter(server.dsn)
    (server.folder / missing).unlink()
    assert server.program.main() == 0
    assert state(server.dsn) == ("failed", keycloak_mail.WHY[code])
    said = capfd.readouterr()
    assert code in said.err and PASSWORD not in said.err + said.out


def test_the_coordinator_is_away_at_the_end(server):
    """Nothing is lost: it does the same again, which changes nothing."""
    enter(server.dsn)
    server.away = True
    assert server.program.main() == 1
    server.away = False
    assert server.program.main() == 0
    assert len(server.given) == 2 and state(server.dsn)[0] == "on"


def test_one_at_a_time(server):
    server.program.STATE.mkdir()
    with open(server.program.STATE / "lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        assert server.program.main() == 0
    assert server.results == []


def test_how_it_asks_the_coordinator(server):
    (server.folder / "exec").write_text('{"order": null}')
    assert server.really_ask({"key": "off", "ok": True}) is None
    ((args, given, _),) = server.ran
    assert args[-2:] == ["server_console.py", "keycloak-mail"]
    assert json.loads(given) == {"result": {"key": "off", "ok": True}}


def test_it_runs_with_the_python_of_an_old_server():
    path = REPO / "scripts" / "keycloak-mail-console.py"
    ast.parse(path.read_text(encoding="utf-8"), feature_version=(3, 9))
    assert subprocess.run(["test", "-x", str(path)]).returncode == 0
