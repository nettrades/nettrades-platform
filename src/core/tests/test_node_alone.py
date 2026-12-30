"""#673: a NODE that works alone, on a Linux computer without a screen.

scripts/install-node.sh without options installs it for the person who runs
it (scripts/lib/node-alone.sh). A real installation needs a systemd session,
so these tests run what comes before it, with stand-ins for the system's
programs, and scripts/lib/go.sh with a stand-in for the download.
"""

import json
import os
import re
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
SCRIPT = REPO / "scripts" / "install-node.sh"
GO_LIB = REPO / "scripts" / "lib" / "go.sh"
ALONE = REPO / "scripts" / "lib" / "node-alone.sh"


@pytest.fixture
def computer(tmp_path):
    """A home folder, and stand-ins that write down how they were called."""
    programs, home = tmp_path / "bin", tmp_path / "home"
    programs.mkdir()
    home.mkdir()
    calls = tmp_path / "calls"

    def program(name, body="exit 0"):
        f = programs / name
        f.write_text(f'#!/bin/bash\necho "{name} $*" >> {calls}\n{body}\n')
        f.chmod(0o755)

    def run(*command, **more):
        env = {
            "PATH": f"{programs}:/usr/bin:/bin",
            "HOME": str(home),
            **more,
        }
        r = subprocess.run(
            command,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
            stdin=subprocess.DEVNULL,
        )
        return r, calls.read_text() if calls.exists() else ""

    # Nothing here may change this computer, whatever a test forgets.
    for name in ("sudo", "apt-get", "loginctl", "curl"):
        program(name, "exit 1")
    program("systemctl", "exit 1")
    return program, run, home


def functions(call):
    """bash -c text: the functions of node-alone.sh, and one call."""
    messages = "".join(
        f'{n}() {{ echo "$*"; }}\n'
        for n in ("log_info", "log_success", "log_warning", "log_error", "log_step")
    )
    return f'{messages}die() {{ echo "$*"; exit 1; }}\nSCRIPT_DIR={REPO}/scripts\nsource {ALONE}\n{call}'


def test_without_a_session_of_the_person_nothing_is_installed(computer):
    _, run, home = computer
    r, calls = run("bash", str(SCRIPT))
    assert r.returncode == 1
    assert "Log in as" in r.stdout
    assert "sudo" not in calls and "curl" not in calls
    assert list(home.iterdir()) == []


@pytest.mark.parametrize("option", ["--node-name=a", "--rpc-port=50100", "--build"])
def test_an_option_of_a_gpu_worker_needs_a_coordinator(computer, option):
    _, run, _ = computer
    r, calls = run("bash", str(SCRIPT), option)
    assert r.returncode == 1
    assert "--coordinator is required" in r.stdout
    assert calls == ""


def test_an_empty_coordinator_is_not_a_node_that_works_alone(computer):
    _, run, _ = computer
    r, _ = run("bash", str(SCRIPT), "--coordinator=")
    assert r.returncode == 1
    assert "--coordinator is required" in r.stdout


def test_uninstall_takes_no_other_option(computer):
    _, run, _ = computer
    r, calls = run("bash", str(SCRIPT), "--uninstall", "--coordinator=a")
    assert r.returncode == 1
    assert "without other options" in r.stdout
    assert calls == ""


def test_uninstall_keeps_the_models(computer):
    program, run, home = computer
    program("systemctl")
    folder = home / ".local/share/nettrades-node"
    (folder / "bin").mkdir(parents=True)
    (folder / "models").mkdir()
    (folder / "models/a.gguf").write_text("a model")
    node = folder / "bin/nettrades-node"
    node.write_text(f'#!/bin/bash\necho "$*" > {home}/asked\n')
    node.chmod(0o755)
    r, _ = run("bash", str(SCRIPT), "--uninstall")
    assert r.returncode == 0, r.stdout + r.stderr
    assert (home / "asked").read_text() == "uninstall\n"
    assert (folder / "models/a.gguf").read_text() == "a model"
    assert str(folder) in r.stdout


def test_uninstall_says_when_there_is_nothing(computer):
    program, run, _ = computer
    program("systemctl")
    r, _ = run("bash", str(SCRIPT), "--uninstall")
    assert r.returncode == 1
    assert "There is no NODE" in r.stdout


def test_sudo_is_asked_only_for_a_package_that_is_missing(computer):
    program, run, _ = computer
    program("dpkg-query", "echo 'install ok installed'")
    r, calls = run("bash", "-c", functions("alone_packages"))
    assert r.returncode == 0, r.stdout
    assert "sudo" not in calls

    program("dpkg-query", '[[ "$*" != *libvulkan1* ]] && echo "install ok installed"')
    program("sudo")
    r, calls = run("bash", "-c", functions("alone_packages"))
    assert r.returncode == 0, r.stdout
    installs = [c for c in calls.splitlines() if "apt-get install" in c]
    assert len(installs) == 1
    assert installs[0].endswith("install -y -qq libvulkan1")


def test_a_computer_whose_port_is_taken_is_left_alone(computer):
    """Another NODE is on the port: the service would only fail again and again."""
    program, run, home = computer
    program("systemctl", '[[ "$*" != *is-active* ]]')
    program("uname", "echo x86_64")
    import socket

    with socket.create_server(("127.0.0.1", 0)) as other:
        address = "{}:{}".format(*other.getsockname())
        r, calls = run("bash", "-c", functions(f"NODE_ADDR={address}; alone_install"))
    assert r.returncode == 1
    assert "runs on this computer already" in r.stdout
    assert "sudo" not in calls
    assert list(home.iterdir()) == []


# ---- Go -------------------------------------------------------------------


def version(text):
    return tuple(int(n) for n in text.split("."))


def test_the_pinned_go_builds_the_node():
    pinned = re.search(r'^GO_VERSION="([\d.]+)"$', GO_LIB.read_text(), re.M).group(1)
    needed = re.search(
        r"^go ([\d.]+)$", (REPO / "nettrades-node/go.mod").read_text(), re.M
    ).group(1)
    assert version(pinned) >= version(needed)


@pytest.mark.parametrize("found, used", [("go1.21.0", True), ("go1.19.8", False)])
def test_a_go_that_is_too_old_is_not_used(computer, tmp_path, found, used):
    program, run, _ = computer
    program("go", f"echo {found}")
    r, calls = run("bash", "-c", f"source {GO_LIB}; go_program {tmp_path}/cache")
    if used:
        assert r.returncode == 0
        assert r.stdout.strip().endswith("/bin/go")
        assert "curl" not in calls
    else:
        assert r.returncode != 0
        assert "could not be downloaded" in r.stderr
        assert "--proto =https" in calls


def test_a_download_that_is_not_the_pinned_go_is_never_unpacked(computer, tmp_path):
    program, run, _ = computer
    program("go", "exit 1")
    program(
        "curl", 'while [[ "$1" != -o ]]; do shift; done; echo something else > "$2"'
    )
    r, _ = run("bash", "-c", f"source {GO_LIB}; go_program {tmp_path}/cache")
    if os.access("/usr/local/go/bin/go", os.X_OK):
        assert r.stdout.strip() == "/usr/local/go/bin/go"
        return
    assert r.returncode != 0
    assert "not the pinned one" in r.stderr
    assert not list((tmp_path / "cache").glob("*/bin/go"))


# ---- the list of models ---------------------------------------------------


def test_the_program_gets_the_launchers_list_of_models():
    bundle = (REPO / "scripts/build-node-bundle.sh").read_text()
    assert bundle.count('cp "$ROOT/launcher/model-catalog.json" "$out/"') == 2
    for m in json.loads((REPO / "launcher/model-catalog.json").read_text()):
        assert re.fullmatch(r"[0-9a-f]{64}", m["sha256"]), m["name"]
        assert set(m["commits"]) == {"huggingface", "modelscope"}


def test_every_bundle_gets_python_for_the_models_code():
    bundle = (REPO / "scripts/build-node-bundle.sh").read_text()
    assert bundle.count('    python_into "$out"\n') == 2
    lock = json.loads((REPO / "launcher/node-runtime.lock.json").read_text())["python"]
    assert re.fullmatch(r"[0-9a-f]{64}", lock["sha256"])
    own = (REPO / "nettrades-node/internal/python/python.go").read_text()
    assert f'"{lock["sha256"]}"' in own
