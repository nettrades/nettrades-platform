"""WSL2 is recognised everywhere the same way.

Its kernel calls itself "microsoft-standard-WSL2", in lower case. A search
for "Microsoft" finds only WSL 1.
"""

from __future__ import annotations

import re
import subprocess

from conftest import REPO

SCRIPTS = sorted((REPO / "scripts").rglob("*.sh"))
SETUP = (REPO / "scripts" / "nettrades-setup.sh").read_text(encoding="utf-8")


def test_no_script_looks_for_the_capital_letter():
    wrong = re.compile(r"grep\s+-q\s+[\"']?(Microsoft|WSL)\b")
    assert [p.name for p in SCRIPTS if wrong.search(p.read_text("utf-8"))] == []


def test_gvisor_is_not_installed_on_wsl(tmp_path):
    step = SETUP[
        SETUP.index("install_gvisor() {") : SETUP.index("# configure_docker_runsc -")
    ]
    (tmp_path / "sudo").write_text('#!/bin/bash\necho "CHANGED $*"\n')
    (tmp_path / "curl").write_text('#!/bin/bash\necho "CHANGED curl"\n')
    for f in tmp_path.iterdir():
        f.chmod(0o755)
    r = subprocess.run(
        [
            "bash",
            "-c",
            'log_info() { echo "$*"; }; OS=linux; DOCKER_CMD=(false)\n'
            f"detect_wsl() {{ echo true; }}\n{step}\ninstall_gvisor",
        ],
        env={"PATH": f"{tmp_path}:/usr/bin:/bin"},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert r.returncode == 0, r.stderr
    assert "skipping gVisor" in r.stdout
    assert "CHANGED" not in r.stdout
