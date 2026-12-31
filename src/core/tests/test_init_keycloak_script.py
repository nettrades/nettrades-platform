"""scripts/init-keycloak.sh: what it hands to the web interface, and the first
administrator (#555).

The script runs with a stand-in for `docker` and for init-openbao.sh, which
keeps the administrator secrets in files. test_keycloak_integration.py runs the
two Python modules that it calls against a real Keycloak.
"""

import os
import shutil
import stat
import subprocess
import textwrap

import pytest

from conftest import REPO

# Whose: (its folder, its file, the secret).
SECRETS = {
    "ui": ("ui", "keycloak_client_secret", "the-client-secret"),
    "people": ("people", "keycloak_client_secret", "another-secret"),
    "providers": ("people", "providers_client_secret", "a-third-secret"),
}

# Answers as the containers would; keeps the arguments and the first password.
DOCKER = textwrap.dedent("""
    #!/bin/bash
    echo "$*" >> "$STAND_IN/calls"
    case "$*" in
        *"client-secret nettrades-ui"*) echo the-client-secret ;;
        *"client-secret nettrades-people"*) echo another-secret ;;
        *"client-secret nettrades-providers"*) echo a-third-secret ;;
        *identity.first_administrator*)
            [[ -z "${FAIL:-}" ]] || exit 1
            printf '%s\\n' "$KC_FIRST_PASSWORD" >> "$STAND_IN/first-passwords" ;;
    esac
""").strip()
OPENBAO = textwrap.dedent("""
    #!/bin/bash
    mkdir -p "$STAND_IN/bao"
    case "$1" in
        admin-get) cat "$STAND_IN/bao/$2" ;;
        admin-put) cat > "$STAND_IN/bao/$2" ;;
        admin-delete) rm -f "$STAND_IN/bao/$2" ;;
    esac
""").strip()


@pytest.fixture
def install(tmp_path):
    scripts, docker = tmp_path / "scripts", tmp_path / "deploy" / "docker"
    scripts.mkdir()
    docker.mkdir(parents=True)
    for name in ("init-keycloak.sh", "nettrades"):
        shutil.copy(REPO / "scripts" / name, scripts)
    (scripts / "init-openbao.sh").write_text(OPENBAO)
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "docker").write_text(DOCKER)
    for p in (scripts / "init-openbao.sh", tmp_path / "bin" / "docker"):
        p.chmod(0o755)

    def run(script, *args, env_file="DOMAIN='ai.example.org'\n", **env):
        (docker / ".env").write_text(env_file)
        return subprocess.run(
            ["bash", str(scripts / script), *args],
            env={
                "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}",
                "HOME": str(tmp_path),
                "STAND_IN": str(tmp_path),
                **env,
            },
            capture_output=True,
            text=True,
            timeout=60,
        )

    run.root = tmp_path
    return run


def _calls(root):
    return (root / "calls").read_text().splitlines()


@pytest.mark.parametrize("whose", ["ui", "people", "providers"])
def test_each_service_gets_its_secret_in_a_file_of_its_own(install, whose):
    folder, name, secret = SECRETS[whose]
    r = install("init-keycloak.sh")
    assert r.returncode == 0, r.stderr
    assert secret not in r.stdout + r.stderr
    kept = install.root / "bao" / f"KEYCLOAK_{whose.upper()}_CLIENT_SECRET"
    assert kept.read_text() == secret
    folder = install.root / "deploy/docker/secrets" / folder
    file = folder / name
    assert file.read_text() == secret
    assert stat.S_IMODE(file.stat().st_mode) == 0o600
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    before = file.stat().st_mtime_ns
    assert install("init-keycloak.sh").returncode == 0
    assert file.stat().st_mtime_ns == before


@pytest.mark.parametrize(
    "given, email",
    [
        ("grace@example.org", "grace@example.org"),
        # What an installation without a public name writes, and the template.
        ("admin@localhost", "admin@nettrades.internal"),
        ("changeit", "admin@nettrades.internal"),
        ("", "admin@nettrades.internal"),
    ],
)
def test_there_is_always_a_first_administrator(install, given, email):
    env_file = f"DOMAIN='192.0.2.5'\nADMIN_EMAIL='{given}'\n"
    r = install("init-keycloak.sh", env_file=env_file)
    assert r.returncode == 0, r.stderr
    (made,) = [c for c in _calls(install.root) if "first_administrator" in c]
    assert made.endswith(f"--email {email}")
    password = (install.root / "first-passwords").read_text().strip()
    assert len(password) == 24
    # Only in OpenBao: not on a command line, and not said.
    assert (install.root / "bao" / "FIRST_ADMIN_PASSWORD").read_text() == password
    assert password not in r.stdout + r.stderr + "".join(_calls(install.root))

    # The command that shows it.
    r = install("nettrades", "first-sign-in", env_file=env_file)
    assert r.returncode == 0, r.stderr
    for shown in ("https://192.0.2.5/admin", email, password):
        assert shown in r.stdout


def test_running_again_keeps_the_first_password(install):
    # The first time it did not get as far as the account.
    r = install("init-keycloak.sh", FAIL="1")
    assert r.returncode == 1 and "run this again" in r.stderr
    assert install("init-keycloak.sh").returncode == 0
    assert install("init-keycloak.sh").returncode == 0
    passwords = (install.root / "first-passwords").read_text().split()
    assert len(passwords) == 2 and len(set(passwords)) == 1


def test_without_one_the_command_says_so(install):
    r = install("nettrades", "first-sign-in")
    assert r.returncode == 1 and "init-keycloak.sh" in r.stderr
    assert r.stdout == ""


@pytest.mark.parametrize(
    "env_file, host",
    [
        ("DOMAIN=ai.example.org\n", "id.ai.example.org"),
        ("DOMAIN=192.0.2.5\nNETTRADES_ID_HOST='192.0.2.5'\n", "192.0.2.5"),
    ],
)
def test_it_says_where_people_sign_in(install, env_file, host):
    r = install("init-keycloak.sh", env_file=env_file)
    assert f"https://{host}/realms/nettrades" in r.stdout
