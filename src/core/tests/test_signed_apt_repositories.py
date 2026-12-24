"""Software from outside the distribution comes from signed apt repositories.

scripts/lib/apt-repo.sh adds a repository only after its signing key was
downloaded and has the fingerprint written in the script; apt then checks
every package against that key. Docker is installed this way. No downloaded
script is run as root.

curl is replaced by one that copies a prepared file, sudo by one that runs
the command as it is, and the apt folder by a temporary one. The signing keys
are real ones made here with gpg.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess

import pytest

from conftest import REPO

LIB = REPO / "scripts" / "lib" / "apt-repo.sh"
gpg = shutil.which("gpg")
pytestmark = pytest.mark.skipif(not gpg, reason="gpg is not installed")


def _make_key(home, name):
    """(fingerprint, armoured public key) of a new signing key."""
    home.mkdir(mode=0o700)
    env = {**os.environ, "GNUPGHOME": str(home)}
    run = lambda *a: subprocess.run(  # noqa: E731
        [gpg, "--batch", *a], env=env, check=True, capture_output=True, text=True
    ).stdout
    run("--passphrase", "", "--quick-gen-key", name, "ed25519", "sign", "never")
    colons = run("--with-colons", "--list-keys")
    fingerprint = re.search(r"^fpr:+([0-9A-F]{40}):", colons, re.M)[1]
    key = run("--armor", "--export")
    subprocess.run(["gpgconf", "--kill", "all"], env=env, capture_output=True)
    return fingerprint, key


@pytest.fixture(scope="module")
def keys(tmp_path_factory):
    # A short path: gpg-agent's socket path has a length limit.
    root = tmp_path_factory.mktemp("k")
    return _make_key(root / "a", "Right"), _make_key(root / "b", "Other")


@pytest.fixture
def add(tmp_path, keys):
    apt = tmp_path / "apt"
    (apt / "sources.list.d").mkdir(parents=True)
    stubs = tmp_path / "bin"
    stubs.mkdir()
    (stubs / "sudo").write_text('#!/bin/sh\nexec "$@"\n')
    (stubs / "curl").write_text(
        "#!/bin/bash\n"
        'while [[ $# -gt 0 ]]; do [[ "$1" == -o ]] && out="$2"; shift; done\n'
        '[[ -n "$SERVED" ]] || exit 22\n'
        'cat "$SERVED" > "$out"\n'
    )
    for f in stubs.iterdir():
        f.chmod(0o755)

    def run(served, fingerprint=None, code=None):
        path = ""
        if served is not None:
            (tmp_path / "served").write_text(served)
            path = str(tmp_path / "served")
        code = code or (
            "nettrades_add_apt_repository example https://example.org/key"
            f" '{fingerprint}' 'https://example.org/linux stable main'"
        )
        proc = subprocess.run(
            [
                "bash",
                "-c",
                "set -euo pipefail; source scripts/lib/logging.sh;"
                f" source '{LIB}'; {code}",
            ],
            cwd=REPO,
            env={
                "PATH": f"{stubs}:{os.environ['PATH']}",
                "HOME": str(tmp_path),
                "NETTRADES_APT_DIR": str(apt),
                "SERVED": path,
            },
            capture_output=True,
            text=True,
            timeout=30,
        )
        return proc.returncode, proc.stdout + proc.stderr

    run.keyring = apt / "keyrings" / "example.asc"
    run.list = apt / "sources.list.d" / "example.list"
    return run


def test_the_right_key_adds_the_repository(add, keys):
    (fingerprint, key), _ = keys
    code, out = add(key, fingerprint)
    assert code == 0, out
    assert add.keyring.read_text() == key
    assert add.keyring.stat().st_mode & 0o777 == 0o644
    arch = subprocess.run(
        ["dpkg", "--print-architecture"], capture_output=True, text=True
    ).stdout.strip()
    assert add.list.read_text() == (
        f"deb [arch={arch} signed-by={add.keyring}]"
        " https://example.org/linux stable main\n"
    )


@pytest.mark.parametrize(
    "case", ["other key", "two keys", "empty", "page", "no answer"]
)
def test_anything_else_is_refused_and_changes_nothing(add, keys, case):
    (fingerprint, key), (_, other) = keys
    served = {
        "other key": other,
        # The right key with another one next to it: apt would trust both.
        "two keys": key + other,
        "empty": "",
        "page": "<html>Sign in to the network</html>",
        "no answer": None,
    }[case]
    code, out = add(served, fingerprint)
    assert code != 0
    assert "https://example.org/key" in out
    assert not add.keyring.exists() and not add.list.exists()


def test_a_refused_key_leaves_the_working_repository_alone(add, keys):
    (fingerprint, key), (_, other) = keys
    assert add(key, fingerprint)[0] == 0
    before = add.keyring.read_text(), add.list.read_text()
    assert add(other, fingerprint)[0] != 0
    assert (add.keyring.read_text(), add.list.read_text()) == before


def test_a_repository_the_administrator_set_up_is_used_as_it_is(add, keys):
    (fingerprint, key), _ = keys
    own = add.list.parent / "own.sources"
    own.write_text("Types: deb\nURIs: https://example.org/linux\nSuites: stable\n")
    code, out = add(key, fingerprint)
    assert code == 0 and str(own) in out
    assert not add.list.exists() and not add.keyring.exists()


# -----------------------------------------------------------------------------
# Docker
# -----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "release, expected",
    [
        ("ID=ubuntu\nVERSION_CODENAME=noble\nUBUNTU_CODENAME=noble\n", "ubuntu noble"),
        ("ID=ubuntu\nVERSION_CODENAME=jammy\nUBUNTU_CODENAME=jammy\n", "ubuntu jammy"),
        ("ID=debian\nVERSION_CODENAME=bookworm\n", "debian bookworm"),
        # A distribution built on Ubuntu names the release it is built on.
        (
            'ID=linuxmint\nID_LIKE="ubuntu debian"\nVERSION_CODENAME=wilma\n'
            "UBUNTU_CODENAME=noble\n",
            "ubuntu noble",
        ),
        ("ID=fedora\nVERSION_CODENAME=\n", None),
        ("ID=debian\n", None),
    ],
    ids=["noble", "jammy", "debian", "mint", "fedora", "debian without a name"],
)
def test_the_docker_repository_for_this_release(add, tmp_path, release, expected):
    (tmp_path / "os-release").write_text(release)
    code, out = add(None, code=f"nettrades_docker_release '{tmp_path / 'os-release'}'")
    assert (code == 0) == (expected is not None), out
    if expected:
        assert out.strip() == expected


def test_docker_is_installed_from_its_signed_repository():
    lib = LIB.read_text()
    # The key's fingerprint as Docker publishes it in its install guide.
    assert "9DC858229FC7DD38854AE2D88D81803C0EBFCD88" in lib
    system = (REPO / "scripts" / "phase-system.sh").read_text()
    assert "if ! nettrades_add_docker_repository; then" in system
    assert "install_docker_packages docker-ce docker-ce-cli containerd.io" in system
    assert "install_docker_packages docker-compose-plugin" in system


def test_no_script_or_guide_runs_dockers_download_script():
    # Docker's convenience script, piped to a shell or saved and run.
    script = re.compile(r"\bget\.docker\.com\b")
    files = [
        p
        for root in ("scripts", "deploy", "docs", "launcher")
        for pattern in ("*.sh", "*.md", "*.js")
        for p in (REPO / root).rglob(pattern)
        if "node_modules" not in p.parts
    ]
    found = [
        p.relative_to(REPO).as_posix()
        for p in [*files, REPO / "README.md"]
        if script.search(p.read_text(encoding="utf-8", errors="replace"))
    ]
    assert found == []
