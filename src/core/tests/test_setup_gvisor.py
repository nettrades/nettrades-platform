"""gVisor comes from its own signed repository or release archive.

Runs install_gvisor (scripts/nettrades-setup.sh) with commands of its own:
sudo only writes down what it was asked, and curl hands out prepared files.
The signature check of the repository itself is tested in
test_signed_apt_repositories.py.
"""

from __future__ import annotations

import hashlib
import subprocess

import pytest

from conftest import REPO

SETUP = (REPO / "scripts" / "nettrades-setup.sh").read_text(encoding="utf-8")
LIB = (REPO / "scripts" / "lib" / "apt-repo.sh").read_text(encoding="utf-8")
AGENT = REPO / "deploy/kubernetes/distributed-gpu/install-agent.sh"
STEP = SETUP[
    SETUP.index("install_gvisor() {") : SETUP.index("# configure_docker_runsc -")
]
GVISOR = "\n".join(line for line in LIB.splitlines() if "GVISOR_KEY=" in line)
GVISOR += "\n" + LIB[LIB.index("nettrades_add_gvisor_repository() {") :]
CONFIGURE = SETUP[SETUP.index("configure_docker_runsc() {") :]
CONFIGURE = CONFIGURE[: CONFIGURE.index("\n}\n") + 3]

CURL = """#!/bin/bash
echo "curl $*" >> "$CALLS"
while [[ $# -gt 0 ]]; do [[ "$1" == -o ]] && out="$2"; url="$1"; shift; done
case "$url" in *.sha512) echo "$SHA512  gvisor.tar.bz2" > "$out" ;; *) printf archive > "$out" ;; esac
"""
SUDO = """#!/bin/bash
echo "sudo $*" >> "$CALLS"
[[ -n "${SUDO_FAILS:-}" && "$*" == *"$SUDO_FAILS"* ]] && exit 1
exit 0
"""
PROGRAMS = "bash cat rm mktemp sha512sum".split()


@pytest.fixture
def install(tmp_path):
    """Run the step on a computer with or without apt-get."""
    calls = tmp_path / "calls"

    def run(apt=True, key_ok=True, arch="x86_64", sha512=None, fails=""):
        bin_ = tmp_path / "bin"
        bin_.mkdir()
        stubs = {
            "curl": CURL,
            "sudo": SUDO,
            "uname": f"#!/bin/bash\necho {arch}\n",
            "grep": "#!/bin/bash\nexit 1\n",  # no WSL, and no runsc in Docker yet
        }
        if apt:
            stubs["apt-get"] = "#!/bin/bash\n"
        for name, text in stubs.items():
            (bin_ / name).write_text(text)
            (bin_ / name).chmod(0o755)
        for name in PROGRAMS:
            path = subprocess.check_output(["which", name], text=True).strip()
            (bin_ / name).symlink_to(path)
        calls.write_text("")
        r = subprocess.run(
            [
                "/bin/bash",
                "-c",
                "set -euo pipefail\n"
                'for l in info success warning error; do eval "log_$l() { echo \\"\\$*\\"; }"; done\n'
                "OS=linux; DOCKER_CMD=(false)\n"
                'nettrades_add_apt_repository() { echo "repository $*" >> "$CALLS"; '
                f"return {0 if key_ok else 1}; }}\n"
                f'configure_docker_runsc() {{ echo "CONFIGURED $1"; }}\n{GVISOR}\n{STEP}\n'
                "install_gvisor || exit 7",
            ],
            env={
                "PATH": str(bin_),
                "CALLS": str(calls),
                "SHA512": sha512 or hashlib.sha512(b"archive").hexdigest(),
                "SUDO_FAILS": fails,
                "TMPDIR": str(tmp_path),
            },
            capture_output=True,
            text=True,
            timeout=30,
        )
        return r.returncode, r.stdout + r.stderr, calls.read_text()

    return run


def test_from_gvisors_own_repository(install):
    code, out, calls = install()
    assert code == 0, out
    assert (
        "repository gvisor https://gvisor.dev/archive.key 6F1DF85E3A71C24918E727D56FC6D554E32BD943 "
        "https://storage.googleapis.com/gvisor/releases release main" in calls
    )
    # "/release": from that repository, whatever else has the same name.
    assert "sudo apt-get install -y runsc/release\n" in calls
    assert "CONFIGURED" in out


def test_without_the_repository_nothing_is_installed(install):
    code, out, calls = install(key_ok=False)
    assert code == 7
    assert "sudo" not in calls and "CONFIGURED" not in out


@pytest.mark.parametrize("step", ["apt-get update", "apt-get install"])
def test_a_failed_package_step_is_not_a_success(install, step):
    code, out, _ = install(fails=step)
    assert code == 7
    assert "could not be installed" in out and "CONFIGURED" not in out


@pytest.mark.parametrize("arch", ["x86_64", "aarch64"])
def test_without_apt_the_checked_release_archive(install, arch):
    code, out, calls = install(apt=False, arch=arch)
    assert code == 0, out
    assert f"/release/latest/{arch}/gvisor.tar.bz2" in calls
    assert "sudo tar -xjf" in calls and "-C /usr/local/bin" in calls
    assert "CONFIGURED /usr/local/bin/runsc" in out


def test_an_archive_with_another_checksum_is_not_unpacked(install):
    code, out, calls = install(apt=False, sha512="0" * 128)
    assert code == 7
    assert "checksum" in out
    assert "sudo" not in calls and "CONFIGURED" not in out


def test_no_release_for_this_processor(install):
    code, out, calls = install(apt=False, arch="riscv64")
    assert code == 7
    assert "riscv64" in out and "curl" not in calls


def test_dockers_settings_are_changed_by_gvisor_itself(tmp_path):
    """It keeps what is in daemon.json; a failure stops before the restart."""
    calls = tmp_path / "calls"
    (tmp_path / "sudo").write_text(SUDO)
    (tmp_path / "sudo").chmod(0o755)
    r = subprocess.run(
        [
            "bash",
            "-c",
            'for l in info success warning error; do eval "log_$l() { echo \\"\\$*\\"; }"; done\n'
            f"DOCKER_CMD=(false); AUTO=true\n{CONFIGURE}\n"
            "configure_docker_runsc /usr/bin/runsc",
        ],
        env={
            "PATH": f"{tmp_path}:/usr/bin:/bin",
            "CALLS": str(calls),
            "SUDO_FAILS": "runsc install",
        },
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert r.returncode == 1, r.stdout
    assert calls.read_text() == "sudo /usr/bin/runsc install\n"


def test_no_key_is_trusted_for_every_repository():
    assert "apt-key" not in SETUP


def test_the_gpu_agent_checks_the_archive_too():
    text = AGENT.read_text(encoding="utf-8")
    assert text.index("sha512sum -c gvisor") < text.index("sudo tar -xjf")
