"""How init-openbao.sh gives OpenBao its keys and tokens.

Through standard input and the environment. The script runs here with a stand-in `docker` that records its own arguments.
"""

import os
import re
import subprocess

from conftest import REPO

SOURCE = (REPO / "scripts" / "init-openbao.sh").read_text()
HELPERS = SOURCE[SOURCE.index("bao() {") : SOURCE.index("# json '<python")]

DOCKER = """#!/bin/bash
echo "$*" >> "$RECORD"
echo "env:${BAO_TOKEN:-} stdin:$([ -t 0 ] || cat)" >> "$SEEN"
"""


def _run(tmp_path, commands):
    fake = tmp_path / "docker"
    fake.write_text(DOCKER)
    fake.chmod(0o755)
    record, seen = tmp_path / "arguments", tmp_path / "seen"
    subprocess.run(
        [
            "bash",
            "-c",
            f"set -euo pipefail\nCOMPOSE_FILE=c.yaml\n{HELPERS}\n{commands}",
        ],
        env={
            "PATH": f"{tmp_path}:{os.environ['PATH']}",
            "RECORD": str(record),
            "SEEN": str(seen),
        },
        stdin=subprocess.DEVNULL,
        check=True,
    )
    return record.read_text(), seen.read_text()


def test_a_token_goes_on_in_the_environment(tmp_path):
    arguments, seen = _run(tmp_path, "bao env BAO_TOKEN=s.root bao token lookup")
    assert "s.root" not in arguments
    assert "-e BAO_TOKEN openbao bao token lookup" in arguments
    assert "env:s.root" in seen


def test_the_unseal_key_goes_through_stdin(tmp_path):
    arguments, seen = _run(tmp_path, "unseal_vault the-key")
    assert "the-key" not in arguments
    assert "stdin:the-key" in seen


def test_a_token_to_revoke_goes_through_stdin(tmp_path):
    arguments, seen = _run(tmp_path, "revoke_token s.root s.old")
    assert "s.root" not in arguments and "s.old" not in arguments
    assert "env:s.root stdin:s.old" in seen


def test_no_call_names_a_key_as_an_argument():
    calls = re.findall(r"^[^#\n]*\bbao bao .*$|^[^#\n]*gen_root .*$", SOURCE, re.M)
    assert calls
    for call in calls:
        assert "operator unseal" not in call
        # what printf writes into the pipe is not a program's argument
        # (printf is part of the shell)
        after_pipe = call.split("| ")[-1]
        assert not re.search(r"\$\{?(key|enc|UNSEAL_KEY)\b", after_pipe), call
