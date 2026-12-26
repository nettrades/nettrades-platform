"""A command the documentation tells people to run as ./scripts/NAME can be run that way."""

import re
import subprocess

from conftest import REPO


def test_documented_commands_are_executable():
    pages = [REPO / "README.md", *sorted((REPO / "docs").rglob("*.md"))]
    text = "\n".join(page.read_text() for page in pages)
    documented = {
        "scripts/" + name
        for name in re.findall(r"\./scripts/([A-Za-z0-9_.-]*[A-Za-z0-9])", text)
    }
    listing = subprocess.run(
        ["git", "ls-files", "-s", "scripts"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    modes = {
        line.split("\t")[1]: line.split()[0] for line in listing.splitlines() if line
    }
    checked = documented & modes.keys()
    assert "scripts/nettrades" in checked
    assert not sorted(name for name in checked if modes[name] != "100755")
