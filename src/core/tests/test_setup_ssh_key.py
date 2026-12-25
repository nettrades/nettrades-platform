"""Phase 0 asks for an SSH key at most once, and never waits for ever.

Phase 0 turns off root sign-in and password sign-in from the internet, so a
person who signs in from another computer needs their own public key here.
nettrades_ask_ssh_key asks for it; Enter goes on without one. Nothing in the
step creates a key pair, so the installation can be started again at any time.

The functions of scripts/lib/ssh-hardening.sh run here for real, in a home
folder made for the test; `sudo` just runs the command.
"""

from __future__ import annotations

import os
import socket
import stat
import subprocess
import threading

import pytest

from conftest import REPO

LIB = REPO / "scripts" / "lib" / "ssh-hardening.sh"
PHASE = (REPO / "scripts" / "phase-system.sh").read_text()


@pytest.fixture
def key(tmp_path):
    """A public key, as a person copies it from their own computer."""

    def make(name="laptop"):
        path = tmp_path / name
        subprocess.run(
            ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", name, "-f", path],
            check=True,
        )
        return path.with_suffix(".pub").read_text().strip()

    return make


@pytest.fixture
def shell(tmp_path):
    """Run functions of the library with a home folder of their own."""
    home = tmp_path / "home" / "tester"
    home.mkdir(parents=True)
    stubs = tmp_path / "bin"
    stubs.mkdir()
    (stubs / "sudo").write_text('#!/bin/bash\nexec "$@"\n')
    (stubs / "sudo").chmod(0o755)

    def run(call, typed=""):
        r = subprocess.run(
            ["bash", "-euc", f'source "{LIB}"\n{call}'],
            input=typed,
            capture_output=True,
            text=True,
            timeout=30,
            env={
                "PATH": f"{stubs}:{os.environ['PATH']}",
                "HOME_DIR": str(home),
                "NETTRADES_HOMES": str(home.parent),
                "ME": subprocess.check_output(["id", "-un"], text=True).strip(),
            },
        )
        return r.returncode, r.stdout + r.stderr

    run.keys = home / ".ssh" / "authorized_keys"
    return run


ASK = 'nettrades_ask_ssh_key "$ME" "$HOME_DIR"'


def test_a_pasted_key_lets_the_person_sign_in(shell, key):
    mine = key()
    code, out = shell(ASK, f"  {mine}  \n")
    assert code == 0, out
    assert shell.keys.read_text() == mine + "\n"
    # sshd ignores a file that others can write to.
    assert stat.S_IMODE(shell.keys.stat().st_mode) == 0o600
    assert stat.S_IMODE(shell.keys.parent.stat().st_mode) == 0o700
    assert shell("ssh_login_key_present")[0] == 0


@pytest.mark.parametrize("typed", ["\n", ""], ids=["Enter", "end of input"])
def test_enter_goes_on_without_a_key(shell, typed):
    code, out = shell(ASK, typed)
    assert code == 0, out
    assert not shell.keys.exists()
    assert shell("ssh_login_key_present")[0] == 1


def test_something_else_than_a_public_key_is_asked_for_again(shell, key, tmp_path):
    mine = key()
    private = (tmp_path / "laptop").read_text().splitlines()[0]
    code, out = shell(ASK, f"{private}\nssh-ed25519 AAAAhalf\n{mine}\n")
    assert code == 0
    assert out.count("not a public key") == 2
    assert shell.keys.read_text() == mine + "\n"
    # Three wrong lines are enough: the installation goes on.
    shell.keys.unlink()
    code, out = shell(ASK, "one\ntwo\nthree\nfour\n")
    assert code == 0 and not shell.keys.exists()


def test_other_keys_stay_and_no_key_is_added_twice(shell, key):
    first, second = key("first"), key("second")
    shell.keys.parent.mkdir()
    shell.keys.write_text(first)  # without a line end, as some editors save it
    for _ in range(2):
        assert shell(ASK, second + "\n")[0] == 0
    assert shell.keys.read_text().splitlines() == [first, second]


def test_an_ssh_server_is_recognised_by_its_first_words():
    """No sign-in is tried: `ssh localhost` asks whether to trust the
    computer, and waits for an answer that nobody expects to give."""

    def answer(text):
        server = socket.create_server(("127.0.0.1", 0))

        def serve():
            try:
                connection, _ = server.accept()
                with connection:
                    connection.sendall(text)
                    connection.recv(100)
            except OSError:
                pass

        threading.Thread(target=serve, daemon=True).start()
        port = server.getsockname()[1]
        r = subprocess.run(
            ["bash", "-euc", f'source "{LIB}"; ssh_answers 127.0.0.1 {port}'],
            capture_output=True,
            timeout=30,
        )
        server.close()
        return r.returncode, r.stdout + r.stderr

    assert answer(b"SSH-2.0-OpenSSH_9.6p1 Ubuntu-3\r\n") == (0, b"")
    assert answer(b"HTTP/1.1 400 Bad Request\r\n")[0] == 1
    # Nothing listens there.
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    r = subprocess.run(
        ["bash", "-euc", f'source "{LIB}"; ssh_answers 127.0.0.1 {port}'],
        capture_output=True,
    )
    assert (r.returncode, r.stdout + r.stderr) == (1, b"")


def _code(text):
    return "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))


def test_the_phase_uses_them_and_asks_only_where_it_makes_sense():
    code = _code(PHASE)
    assert "nettrades_ask_ssh_key" in code and "ssh_answers" in code
    # Nothing here creates a key pair or signs in to itself.
    assert "ssh-keygen" not in code
    assert not [l for l in code.splitlines() if "ssh -o" in l or "ssh localhost" in l]
    # Not in an unattended installation, not on WSL (the person sits at the
    # computer), not without a terminal, and not when somebody has a key.
    asked = code.index("nettrades_ask_ssh_key")
    before = code[code.index("Checking SSH keys") : asked]
    for condition in ("ssh_login_key_present", '"$AUTO"', "wsl", "-t 0"):
        assert condition in before, condition
