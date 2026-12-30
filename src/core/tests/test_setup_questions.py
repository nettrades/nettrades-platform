"""What an installation asks, and when.

nettrades-setup.sh asks what it can't know: what to install (only without a
profile), the web address, and the password for sudo. All of it comes before
the first change to the computer, so nobody has to stay at the terminal.
Everything else is generated, detected or an option.

The scripts run here in a terminal of their own and are answered as a person
would answer them. The phases and the commands that change a computer are
replaced by ones that only record their calls.
"""

from __future__ import annotations

import os
import pty
import re
import select
import shutil
import stat
import subprocess
import time

import pytest

from conftest import REPO

SCRIPTS = REPO / "scripts"
IP = "192.0.2.10"
# Every question ends like this, without a line end after it.
QUESTION = re.compile(rb"([^\r\n]*(?:\]|\?|:|>) )$")


def person(command, cwd, env, answers, before_answer=lambda: None, timeout=60):
    """Run a command in a terminal and answer its questions in order.

    Returns (exit code, output, questions). before_answer() is called at each
    question; its result is kept with the question."""
    master, slave = pty.openpty()
    proc = subprocess.Popen(
        command,
        cwd=cwd,
        env=env,
        stdin=slave,
        stdout=slave,
        stderr=slave,
        start_new_session=True,
        close_fds=True,
    )
    os.close(slave)
    out, new, asked, left = b"", b"", [], list(answers)
    end = time.monotonic() + timeout
    try:
        while time.monotonic() < end:
            ready, _, _ = select.select([master], [], [], 0.15)
            if ready:
                try:
                    data = os.read(master, 65536)
                except OSError:  # the terminal is closed: the command ended
                    break
                if not data:
                    break
                out, new = out + data, new + data
                continue
            # Nothing new for a moment: is it waiting for an answer?
            m = QUESTION.search(new)
            if m and proc.poll() is None:
                asked.append((m.group(1).decode().strip(), before_answer()))
                if not left:
                    raise AssertionError(f"unexpected question: {asked[-1][0]}")
                os.write(master, left.pop(0).encode() + b"\n")
                new = b""
            elif proc.poll() is not None:
                break
        code = proc.wait(timeout=10)
    finally:
        if proc.poll() is None:
            proc.kill()
        os.close(master)
    assert not left, f"never asked for: {left}"
    return code, out.decode(errors="replace").replace("\r\n", "\n"), asked


@pytest.fixture
def computer(tmp_path):
    """A copy of the scripts on a computer where nothing really changes."""
    root = tmp_path / "platform"
    shutil.copytree(
        SCRIPTS, root / "scripts", ignore=shutil.ignore_patterns("__pycache__")
    )
    docker = root / "deploy" / "docker"
    docker.mkdir(parents=True)
    for file in ("deploy/docker/.env.example", "deploy/docker/catalogue.json"):
        shutil.copy(REPO / file, docker)
    (root / "launcher").mkdir()
    shutil.copy(REPO / "launcher/model-catalog.json", root / "launcher")
    # The Python environment of Phase 1 isn't what is tested here.
    (root / ".phase-1-complete").touch()
    calls = tmp_path / "calls"
    calls.write_text("")
    for p in [*root.glob("scripts/phase-*.sh"), root / "scripts/install-node.sh"]:
        if p.name != "phase-env.sh":
            p.write_text(
                f'#!/bin/bash\necho "{p.name} DOMAIN=$DOMAIN ADMIN_EMAIL=$ADMIN_EMAIL'
                f" ENVIRONMENT=$ENVIRONMENT HUB_HOST=${{HUB_HOST:-}}"
                f" TOKEN_FILE=${{TOKEN_FILE:-}}"
                f' FORCE=$FORCE RESET_DATA=$RESET_DATA" >> "{calls}"\n'
            )
    stubs = tmp_path / "bin"
    stubs.mkdir()
    for name, code in {"docker": 0, "sudo": 0, "pkill": 0, "curl": 1}.items():
        (stubs / name).write_text(
            f'#!/bin/sh\necho "{name} $*" >> "{calls}"\nexit {code}\n'
        )
    (stubs / "ip").write_text(
        f'#!/bin/sh\necho "1.1.1.1 via 192.0.2.1 dev eth0 src {IP} uid 1000"\n'
    )
    for f in stubs.iterdir():
        f.chmod(0o755)

    class Computer:
        env_file = docker / ".env"
        compose_dir = docker

        def __init__(self):
            self.root = root
            self.env = {
                k: v
                for k, v in os.environ.items()
                if k
                not in (
                    "DOMAIN",
                    "ADMIN_EMAIL",
                    "ENVIRONMENT",
                    "HUB_HOST",
                    "TOKEN_FILE",
                    "AUTO",
                    "PLATFORM",
                    "DOCKER_CMD",
                )
            }
            self.env["PATH"] = f"{stubs}:{self.env['PATH']}"
            self.env["HOME"] = str(tmp_path)

        def calls(self):
            return calls.read_text().splitlines()

        def changes(self):
            """What was called that could change the computer."""
            harmless = ("docker info", "docker ps", "sudo -n true")
            return [c for c in self.calls() if not c.startswith(harmless)]

        def phases(self):
            return [c for c in self.calls() if c.startswith("phase-")]

        def setup(self, *args, answers=(), platform="linux"):
            command = ["bash", str(root / "scripts" / "nettrades-setup.sh"), *args]
            if platform:
                command += ["--platform", platform]
            return person(command, root, self.env, answers, self.changes)

        def values(self):
            values = {}
            for line in self.env_file.read_text().splitlines():
                if "=" in line and not line.startswith("#"):
                    key, value = line.split("=", 1)
                    values[key] = value.strip("'\"")
            return values

    return Computer()


def _questions(asked):
    return [question for question, _ in asked]


# -----------------------------------------------------------------------------
# Without a profile: what to install
# -----------------------------------------------------------------------------
def test_enter_three_times_installs_a_coordinator(computer):
    code, out, asked = computer.setup(answers=["", "", ""])
    assert code == 0, out
    assert _questions(asked) == [
        "Your choice [1]:",
        f"Address [{IP}]:",
        "Start? [Y/n]:",
    ]
    # Nothing had changed at any of the questions.
    assert [changes for _, changes in asked] == [[], [], []]
    phases = computer.phases()
    assert [p.split()[0] for p in phases] == [
        "phase-system.sh",
        "phase-deploy.sh",
        "phase-monitoring.sh",
        "phase-inference.sh",
    ]
    # An installation for people protects their data from the start.
    assert "ENVIRONMENT=production" in phases[1]
    assert f"DOMAIN={IP} ADMIN_EMAIL=admin@localhost" in phases[1]


@pytest.mark.parametrize(
    "args", [["modules"], ["--phases=2,4"], ["all", "--skip-installed"]]
)
def test_what_belonged_to_odoo_is_refused_before_any_change(computer, args):
    """It isn't skipped in silence: a script that still asks for it is told."""
    code, out, asked = computer.setup(*args)
    assert code == 1, out
    assert (asked, computer.changes()) == ([], [])


def test_an_upgrade_brings_the_new_code_and_deletes_nothing(installed):
    """The markers say that these phases ran before. An upgrade repeats the
    ones that install something of ours, and leaves the computer's own set-up
    (Phases 0 and 1) alone."""
    code, out, _ = installed.setup("coordinator", "--upgrade")
    assert code == 0, out
    phases = installed.phases()
    assert [p.split()[0] for p in phases if "FORCE=true" in p] == [
        "phase-deploy.sh",
        "phase-monitoring.sh",
        "phase-inference.sh",
    ]
    assert all("RESET_DATA=false" in p for p in phases)


@pytest.fixture
def installed(computer):
    computer.env_file.write_text("DOMAIN='192.0.2.10'\nENVIRONMENT='development'\n")
    for number in (0, 1, 2, 5, 6):
        (computer.root / f".phase-{number}-complete").touch()

    def backup(code):
        (computer.root / "scripts/backup.sh").write_text(
            f"#!/bin/bash\ndocker backup-made\nexit {code}\n"
        )

    computer.backup = backup
    backup(0)
    return computer


def _order(computer):
    return [
        c.split()[0].replace("docker", "backup")
        for c in computer.calls()
        if c.startswith(("phase-", "docker backup-made"))
    ]


def test_an_upgrade_makes_a_backup_first(installed):
    code, out, _ = installed.setup("coordinator", "--upgrade")
    assert code == 0, out
    order = _order(installed)
    assert order.count("backup") == 1
    assert order.index("backup") < order.index("phase-deploy.sh")


def test_without_the_backup_nothing_is_upgraded(installed):
    installed.backup(1)
    code, out, _ = installed.setup("coordinator", "--upgrade")
    assert code == 1
    assert _order(installed) == ["backup"]
    assert "nothing was upgraded" in out and "--no-backup" in out


def test_an_upgrade_can_leave_out_the_backup(installed):
    code, out, _ = installed.setup("coordinator", "--upgrade", "--no-backup")
    assert code == 0, out
    assert "backup" not in _order(installed)
    assert "phase-deploy.sh" in _order(installed)


def test_a_first_installation_has_nothing_to_back_up(computer):
    code, out, _ = computer.setup("coordinator", "--upgrade", "--domain=192.0.2.10")
    assert code == 0, out
    assert "Backup before" not in out


def test_no_at_the_last_question_changes_nothing(computer):
    code, out, _ = computer.setup(answers=["1", "", "n"])
    assert code == 0, out
    assert "Nothing was changed" in out
    assert computer.changes() == []
    assert not (computer.root / ".line-endings-fixed").exists()


def test_a_wrong_number_is_asked_again(computer):
    _, out, asked = computer.setup(answers=["7", "1", "", "n"])
    assert "Please type 1, 2 or 3." in out
    assert _questions(asked)[:2] == ["Your choice [1]:", "Your choice [1]:"]


def test_a_gpu_worker_needs_its_coordinator(computer):
    code, out, asked = computer.setup(answers=["2", "192.0.2.5", "~/token.txt", ""])
    assert code == 0, out
    assert _questions(asked) == [
        "Your choice [1]:",
        "IP address of the Coordinator:",
        "Path of the token file here:",
        "Start? [Y/n]:",
    ]
    (phase,) = computer.phases()
    assert phase.startswith("phase-deploy.sh")
    assert "HUB_HOST=192.0.2.5" in phase
    assert f"TOKEN_FILE={computer.env['HOME']}/token.txt" in phase


def test_a_gpu_worker_without_an_address_stops_before_any_change(computer):
    code, out, _ = computer.setup(answers=["2", "", ""])
    assert code == 1
    assert "requires --hub-host and --token-file" in out
    assert computer.changes() == []


def test_development_mode_can_be_chosen(computer):
    code, out, _ = computer.setup("--development", answers=["", "", ""])
    assert code == 0, out
    assert "ENVIRONMENT=development" in computer.phases()[1]


# -----------------------------------------------------------------------------
# With a profile: only the web address
# -----------------------------------------------------------------------------
def test_a_profile_leaves_one_question(computer):
    code, out, asked = computer.setup("all", answers=[""])
    assert code == 0, out
    assert asked == [(f"Address [{IP}]:", [])]


def test_an_address_from_the_browser_is_understood(computer):
    code, out, asked = computer.setup(
        "coordinator", answers=[" https://AI.Example.org/ ", ""]
    )
    assert code == 0, out
    assert _questions(asked) == [
        f"Address [{IP}]:",
        "E-mail address [admin@ai.example.org]:",
    ]
    assert (
        "DOMAIN=ai.example.org ADMIN_EMAIL=admin@ai.example.org" in computer.phases()[1]
    )


def test_a_wrong_answer_is_explained_and_asked_again(computer):
    code, out, _ = computer.setup(
        "coordinator",
        answers=["my server!", "ai.example.org", "nobody", "me@example.org"],
    )
    assert code == 0, out
    assert "is not a domain name or an IP address" in out
    assert "'nobody' is not an e-mail address" in out
    assert "DOMAIN=ai.example.org ADMIN_EMAIL=me@example.org" in computer.phases()[1]


def test_wsl_uses_localhost(computer):
    """WSL has a new IP address after each restart."""
    code, out, asked = computer.setup("coordinator", answers=[""], platform="wsl")
    assert code == 0, out
    assert _questions(asked) == ["Address [localhost]:"]
    deploy = next(p for p in computer.phases() if p.startswith("phase-deploy.sh"))
    assert "DOMAIN=localhost" in deploy


@pytest.mark.parametrize(
    "args",
    [["all", "--auto"], ["all", "--domain=ai.example.org"], ["dev"], ["monitoring"]],
    ids=" ".join,
)
def test_nothing_is_asked(computer, args):
    code, out, asked = computer.setup(*args)
    assert code == 0, out
    assert asked == []


def test_nothing_is_asked_without_a_terminal(computer):
    proc = subprocess.run(
        ["bash", str(computer.root / "scripts/nettrades-setup.sh"), "coordinator"],
        cwd=computer.root,
        env=computer.env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert computer.phases()


def test_a_wrong_domain_option_changes_nothing(computer):
    code, out, _ = computer.setup("all", "--domain=my_server!")
    assert code == 1
    assert "--domain: 'my_server!' is not a domain name or an IP address" in out
    assert computer.changes() == []


def test_the_domain_option_changes_an_existing_installation(computer):
    computer.env_file.write_text("DOMAIN='192.0.2.10'\nADMIN_EMAIL='admin@localhost'\n")
    code, out, asked = computer.setup("all", "--domain=ai.example.org")
    assert code == 0, out
    assert asked == []
    assert computer.values() == {
        "DOMAIN": "ai.example.org",
        "ADMIN_EMAIL": "admin@ai.example.org",
        "NETTRADES_ID_HOST": "id.ai.example.org",
    }
    # Running again without the option keeps it, and doesn't ask.
    assert computer.setup("all")[2] == []
    assert computer.values()["DOMAIN"] == "ai.example.org"


@pytest.mark.parametrize(
    "domain, before, after",
    [
        ("ai.example.org", "", "id.ai.example.org"),
        # An IP address, localhost and a device's own name have none below them.
        ("192.0.2.10", "", "192.0.2.10"),
        ("localhost", "", "localhost"),
        ("nas.local", "id.nas.local", "id.nas.local"),
        ("nas.local", "192.0.2.10", "nas.local"),
        # Somebody chose another one for this name.
        ("ai.example.org", "login.ai.example.org", "login.ai.example.org"),
        # The address has changed.
        ("ai.example.org", "192.0.2.10", "id.ai.example.org"),
        ("192.0.2.10", "id.ai.example.org", "192.0.2.10"),
    ],
)
def test_where_people_sign_in_follows_the_address(tmp_path, domain, before, after):
    env_file = tmp_path / ".env"
    env_file.write_text(f"DOMAIN=old\nOTHER=1\nNETTRADES_ID_HOST={before}\n")
    r = subprocess.run(
        [
            "bash",
            "-c",
            'set -euo pipefail; source "$1/lib/common.sh"; source "$1/lib/web-address.sh"'
            '; DOMAIN="$2" ADMIN_EMAIL=a@b.example; nettrades_save_web_address "$3"',
            "x",
            str(SCRIPTS),
            domain,
            str(env_file),
        ],
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr
    values = dict(x.split("=", 1) for x in env_file.read_text().split() if "=" in x)
    values = {k: v.strip("'\"") for k, v in values.items()}
    assert values == {
        "DOMAIN": domain,
        "OTHER": "1",
        "ADMIN_EMAIL": "a@b.example",
        "NETTRADES_ID_HOST": after,
    }


# -----------------------------------------------------------------------------
# --reset-data: deleting the data
# -----------------------------------------------------------------------------
# Without Phase 1, which would install the Python packages.
RESET = ("--phases=0,2,5", "--reset-data")


def test_deleting_the_data_is_asked_once(computer):
    code, out, asked = computer.setup(*RESET, answers=["DELETE", ""])
    assert code == 0, out
    assert _questions(asked) == ["Type DELETE to delete it all:", f"Address [{IP}]:"]
    assert "Only a backup can bring them back" in out
    # Every phase runs again, because its data is gone.
    assert all(p.endswith("FORCE=true RESET_DATA=true") for p in computer.phases())


@pytest.mark.parametrize("answer", ["", "n", "y", "delete"])
def test_any_other_answer_keeps_the_data(computer, answer):
    code, out, _ = computer.setup(*RESET, "--force", answers=[answer])
    assert code == 1
    assert "The data stays." in out
    assert computer.changes() == []


def test_without_a_terminal_the_data_stays(computer):
    proc = subprocess.run(
        ["bash", str(computer.root / "scripts/nettrades-setup.sh"), *RESET, "--force"],
        cwd=computer.root,
        env=computer.env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert computer.changes() == []


def test_a_script_deletes_only_what_is_not_in_production(computer):
    computer.env_file.write_text("DOMAIN='192.0.2.10'\nENVIRONMENT='production'\n")
    code, out, _ = computer.setup(*RESET, "--auto")
    assert code == 1
    assert "needs a person" in out
    assert computer.changes() == []

    computer.env_file.write_text("DOMAIN='192.0.2.10'\nENVIRONMENT='development'\n")
    code, out, asked = computer.setup(*RESET, "--auto")
    assert code == 0, out
    assert asked == []
    assert "RESET_DATA=true" in computer.phases()[1]


@pytest.mark.parametrize(
    "args",
    [["node", "--hub-host=192.0.2.5", "--token-file=t"], ["--phases=5"], ["dev"]],
    ids=" ".join,
)
def test_only_the_phase_with_the_data_can_delete_it(computer, args):
    code, out, asked = computer.setup(*args, "--reset-data")
    assert code == 1
    assert "use it with coordinator, all or deploy" in out
    assert (asked, computer.changes()) == ([], [])


def test_a_variable_or_env_never_deletes_the_data(computer):
    """Only --reset-data on the command line of this run does."""
    computer.env_file.write_text("DOMAIN='192.0.2.10'\nRESET_DATA=true\n")
    computer.env["RESET_DATA"] = "true"
    code, out, asked = computer.setup("--phases=0,2,5")
    assert code == 0, out
    assert asked == []
    assert all(p.endswith("RESET_DATA=false") for p in computer.phases())


def _delete_everything(computer, *args, backup=0, answers=()):
    (computer.root / "scripts/backup.sh").write_text(f"#!/bin/sh\nexit {backup}\n")
    (computer.root / "scripts/backup.sh").chmod(0o755)
    code, out, _ = person(
        ["bash", str(computer.root / "scripts/nettrades"), "destroy", *args],
        cwd=computer.root,
        env=computer.env,
        answers=list(answers),
    )
    return code, any("--volumes" in c for c in computer.changes())


def test_destroy_needs_its_own_word_and_a_backup(computer):
    # --force isn't an answer to the question.
    assert _delete_everything(computer, "--force", answers=["no"]) == (0, False)
    assert _delete_everything(computer, "--yes", backup=1) == (1, False)
    assert _delete_everything(computer, "--yes") == (0, True)


# -----------------------------------------------------------------------------
# --force: repeating the installation
# -----------------------------------------------------------------------------
def test_force_in_production_asks_once_for_all_phases(computer):
    computer.env_file.write_text("DOMAIN='192.0.2.10'\nENVIRONMENT='production'\n")
    force = ("--phases=0,2,5", "--force")
    code, out, asked = computer.setup(*force, answers=["y"])
    assert code == 0, out
    assert _questions(asked) == ["Go on? [y/N]:"]
    assert "The data stays." in out
    assert len(computer.phases()) == 3


def test_force_in_production_stops_without_a_yes(computer):
    computer.env_file.write_text("DOMAIN='192.0.2.10'\nENVIRONMENT='production'\n")
    code, out, _ = computer.setup("--phases=0,2,5", "--force", answers=[""])
    assert code == 1
    assert "Nothing was changed." in out
    assert computer.changes() == []


# -----------------------------------------------------------------------------
# Phase 1 (phase-env.sh) writes .env
# -----------------------------------------------------------------------------
def _phase_env(computer, answers=(), **env):
    return person(
        ["bash", str(computer.root / "scripts" / "phase-env.sh")],
        computer.root,
        {**computer.env, "PLATFORM": "linux", **env},
        answers,
        timeout=300,
    )


def test_phase_1_generates_every_password(computer):
    (computer.root / ".phase-1-complete").unlink()
    code, out, asked = _phase_env(computer, answers=[""])
    values = computer.values()
    assert code == 0, out[-1500:]
    assert _questions(asked) == [f"Address [{IP}]:"]
    assert values["DOMAIN"] == IP
    for name in ("POSTGRES_PASSWORD", "PROMETHEUS_PASSWORD", "GRAFANA_PASSWORD"):
        assert re.fullmatch(r"[A-Za-z0-9]{20,24}", values[name]), name
    # No two are the same, and none has the template's value.
    passwords = [v for k, v in values.items() if k.endswith("_PASSWORD") and v]
    assert len(set(passwords)) == len(passwords) and "changeit" not in passwords
    assert stat.S_IMODE(computer.env_file.stat().st_mode) == 0o600


def test_new_secrets_keep_the_address_and_the_old_file(computer):
    computer.env_file.write_text(
        "DOMAIN='ai.example.org'\nADMIN_EMAIL='me@example.org'\nPOSTGRES_PASSWORD='old'\n"
    )
    code, out, asked = _phase_env(
        computer, answers=["YES"], FORCE="true", REGENERATE_SECRETS="true"
    )
    assert code == 0, out[-1500:]
    assert len(asked) == 1
    values = computer.values()
    assert (values["DOMAIN"], values["ADMIN_EMAIL"]) == (
        "ai.example.org",
        "me@example.org",
    )
    assert values["POSTGRES_PASSWORD"] != "old"
    (backup,) = computer.compose_dir.glob(".env.backup.*")
    assert "POSTGRES_PASSWORD='old'" in backup.read_text()
    assert stat.S_IMODE(backup.stat().st_mode) == 0o600


# -----------------------------------------------------------------------------
# The libraries
# -----------------------------------------------------------------------------
def _lib(computer, code, **env):
    proc = subprocess.run(
        [
            "bash",
            "-c",
            "set -euo pipefail; for l in colors logging common web-address; do"
            f' source "scripts/lib/$l.sh"; done; {code}',
        ],
        cwd=computer.root,
        env={**computer.env, **env},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return proc.stdout


@pytest.mark.parametrize(
    "name, public",
    [
        ("ai.example.org", True),
        ("AI.Example.ORG", True),
        ("192.0.2.10", False),
        ("localhost", False),
        ("server1", False),
        ("server1.local", False),
        ("nettrades.internal", False),
        ("box.home.arpa", False),
    ],
)
def test_only_public_names_get_a_public_certificate(computer, name, public):
    out = _lib(
        computer, f"if nettrades_public_name '{name}'; then echo yes; else echo no; fi"
    )
    assert out.strip() == ("yes" if public else "no")


def test_the_address_comes_from_this_computer(computer):
    """No service on the internet is asked for it."""
    out = _lib(
        computer,
        'nettrades_web_address deploy/docker/.env; echo "$DOMAIN $ADMIN_EMAIL"',
        PLATFORM="linux",
    )
    assert out.strip() == f"{IP} admin@localhost"
    assert not [c for c in computer.calls() if c.startswith("curl")]
    assert "ifconfig.me" not in (SCRIPTS / "phase-deploy.sh").read_text()


def test_only_containers_of_retired_services_are_removed(computer, tmp_path):
    """Those of optional parts (docker-compose.*.yaml) stay."""
    (computer.compose_dir / "docker-compose.yaml").write_text(
        "services:\n  postgres:\n    image: x\n"
    )
    (computer.compose_dir / "docker-compose.extra.yaml").write_text(
        "services:\n  forge:\n    image: x\n"
    )
    docker = tmp_path / "bin" / "docker"
    docker.write_text(
        f'#!/bin/sh\necho "docker $*" >> "{tmp_path}/calls"\n'
        '[ "$1" = ps ] && printf "a1\\tpostgres\\nb2\\told-gateway\\nc3\\tforge\\n"\nexit 0\n'
    )
    _lib(computer, 'nettrades_remove_retired_containers "$PWD/deploy/docker"')
    listed, removed = computer.calls()
    assert f"working_dir={computer.compose_dir}" in listed
    assert removed == "docker rm -f b2"
