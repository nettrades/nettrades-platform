"""#905: "nettrades new-password": the only owner gets in again, without a mail
server and without anybody else.

Keycloak is a stand-in here; test_keycloak_integration.py goes the same way
with a real one. The command itself runs with a stand-in for Docker.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

import new_password
import test_application_keys as keys
import test_people_admin as admin
from test_application_keys import ISSUER, rows
from test_people_admin import person, recorded

coordinator, org = keys.coordinator, admin.org
ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def server(org, monkeypatch, capsys):
    """Runs the command as the container does: (exit code, output, errors)."""
    monkeypatch.setenv("NETTRADES_OIDC_ISSUER", ISSUER)

    def command(*args, answer=None):
        def typed(question):
            if answer is None:
                raise EOFError
            return answer

        monkeypatch.setattr("builtins.input", typed)
        code = new_password.main(list(args))
        said = capsys.readouterr()
        return code, said.out, said.err

    return command


def password_in(text):
    return re.search(r"^Password:  (\S+)$", text, re.M)[1]


def test_the_only_owner(org, server, caplog):
    _, ada = person(org, "ada", "owner")
    person(org, "bob", "admin")
    org.keycloak.users["ada"]["codes"] = True
    code, out, err = server(answer="y")
    assert (code, err) == (0, "")
    password = password_in(out)
    assert org.keycloak.users["ada"]["password"] == password
    assert org.keycloak.users["ada"]["sessions"] == 0
    assert org.keycloak.users["ada"]["codes"], "the second factor stays"
    assert "password" not in org.keycloak.users["bob"]
    assert recorded(org, ada)[-1] == "first_password"
    by = rows(
        org.dsn,
        "SELECT changed_by, detail FROM nettrades_tenancy_change"
        " WHERE action = 'first_password'",
    )
    assert by == [("server", {})]
    # The others hear of it. The password is nowhere but on the screen.
    (told,) = rows(
        org.dsn,
        "SELECT kind, title, body, roles FROM nettrades_notification WHERE kind = 'security'",
    )
    assert told[1].endswith(" has a new password") and told[3] == ["admin"]
    assert password not in str(told) and password not in caplog.text


@pytest.mark.parametrize("answer", ["", "n", "no", None])
def test_it_asks_first(org, server, answer):
    _, ada = person(org, "ada", "owner")
    code, out, err = server(answer=answer)
    assert code == 1 and "Nothing was changed." in err
    assert "Password:" not in out and "first_password" not in recorded(org, ada)
    assert "password" not in org.keycloak.users["ada"]


def test_somebody_by_their_address(org, server):
    person(org, "ada", "owner")
    person(org, "ada2", "member")
    code, out, _ = server("ADA2@example.org", "--yes")
    assert code == 0
    assert org.keycloak.users["ada2"]["password"] == password_in(out)
    assert "password" not in org.keycloak.users["ada"]


def test_a_lost_phone(org, server):
    person(org, "ada", "owner")
    org.keycloak.users["ada"]["codes"] = True
    code, _, _ = server("--yes", "--second-factor")
    assert code == 0 and "codes" not in org.keycloak.users["ada"]
    assert rows(
        org.dsn,
        "SELECT detail FROM nettrades_tenancy_change WHERE action = 'first_password'",
    ) == [({"second_factor": "removed"},)]


def test_who_it_cannot_be(org, server):
    assert "first-sign-in" in server("--yes")[2]  # nobody has signed in yet
    headers, _ = person(org, "ada", "owner")
    assert "Nobody here has the address" in server("eve@example.org", "--yes")[2]
    # A part of an address is not enough.
    assert "Nobody here has the address" in server("ada", "--yes")[2]
    _, mia = person(org, "mia", "member")
    assert org.post(f"/identity/people/{mia}/disable", headers=headers).is_success
    assert "This account is closed" in server("mia@example.org", "--yes")[2]
    person(org, "joe", "member")
    org.keycloak.users["joe"]["provider"] = "entra"
    code, _, err = server("joe@example.org", "--yes")
    assert code == 1 and "own provider" in err
    person(org, "zoe", "owner")
    code, _, err = server("--yes")
    assert code == 1 and "ada@example.org\n  zoe@example.org" in err
    assert not any("password" in u for u in org.keycloak.users.values())


def test_the_sign_in_service_is_away(org, server):
    person(org, "ada", "owner")
    org.keycloak.away = True
    for more in ([], ["--second-factor"]):
        code, out, err = server("--yes", *more)
        assert code == 1 and "doesn't answer" in err and "Password:" not in out
    org.keycloak.away = False
    assert server("--yes")[0] == 0


def test_the_database_is_away(org, server, monkeypatch):
    monkeypatch.setenv("INFRA_DATABASE_URL", "postgresql://x:secret@127.0.0.1:9/x")
    monkeypatch.setattr(new_password, "WAIT_SECONDS", 1)
    code, _, err = server("--yes")
    assert code == 1 and "Run the command again" in err and "secret" not in err


def test_the_command(tmp_path):
    """It starts the program in the Coordinator's container, and hands on what
    was typed as it is."""
    (tmp_path / "scripts").mkdir()
    shutil.copy(ROOT / "scripts" / "nettrades", tmp_path / "scripts")
    (tmp_path / "scripts/compose.sh").write_text('printf "%s\\n" "$@"\n')
    r = subprocess.run(
        ["bash", str(tmp_path / "scripts/nettrades"), "new-password", "a b@c", "--yes"],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        env={"PATH": os.environ["PATH"]},
        timeout=30,
    )
    assert r.stdout.splitlines() == [
        *("exec", "-T", "langgraph-server"),
        *("python", "new_password.py", "a b@c", "--yes"),
    ], r.stderr
