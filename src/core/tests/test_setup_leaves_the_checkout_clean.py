"""The installation changes no file that git follows, not even its mode.

`git pull` and `git checkout` refuse to replace a file with a local change,
so an installed Coordinator could not be updated.
"""

from __future__ import annotations

import re
import subprocess

from conftest import REPO

SCRIPTS = REPO / "scripts"


def test_library_files_are_not_made_executable():
    wrong = re.compile(r"^[^#\n]*chmod[^\n]*\+x[^\n]*scripts/lib/", re.M)
    assert [p.name for p in SCRIPTS.glob("*.sh") if wrong.search(p.read_text())] == []


def test_the_scripts_are_executable_in_git():
    # nettrades-setup.sh runs chmod +x on them: that must change nothing.
    out = subprocess.run(
        ["git", "ls-files", "-s", "--", "scripts/*.sh"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    top = [line.split("\t") for line in out.splitlines()]
    assert [n for m, n in top if n.count("/") == 1 and not m.startswith("100755")] == []
