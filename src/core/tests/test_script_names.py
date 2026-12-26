"""The scripts for a NODE and its join token have the names of ADR-031 (#673).

install-node.sh and create-join-token.sh are the names everywhere. The two old
names stay for one release as scripts that say the new name and start it with
the same options.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
NEW_NAMES = {
    "install-spoke.sh": "install-node.sh",
    "configure-hub-for-spokes.sh": "create-join-token.sh",
}
# Files that say what the old names were, and records of the past.
MAY_NAME_THEM = {
    "DECISIONS.md": "the decision itself",
    "docs/archive/": "records of the past",
    "docs/developer/reviews/": "records of the past",
    "docs/developer/ROLES.md": "the table of old names",
    "scripts/install-spoke.sh": "the old name",
    "scripts/configure-hub-for-spokes.sh": "the old name",
    "odoo-modules/": "goes with #269",
    "scripts/verify-docs.sh": "a file name that its check lets through",
    "scripts/agent-framework/": "rules for both names",
    "src/core/tests/test_verify_docs_tier_names.py": "a file name as an example",
    "src/core/tests/test_script_names.py": "this test",
}


def test_only_the_new_names_are_used():
    files = subprocess.run(
        ["git", "grep", "-lE", "install-spoke|configure-hub-for-spokes|manage-spoke"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    assert "docs/developer/ROLES.md" in files, "the search did not work"
    assert [f for f in files if not f.startswith(tuple(MAY_NAME_THEM))] == []


@pytest.mark.parametrize(("old", "new"), NEW_NAMES.items())
def test_the_old_name_starts_the_new_script(tmp_path, old, new):
    (tmp_path / old).write_text((REPO / "scripts" / old).read_text())
    (tmp_path / new).write_text('printf "%s\\n" "$@"; cat; exit 7\n')
    run = subprocess.run(
        ["bash", str(tmp_path / old), "--name=two words", "--token-file=-"],
        input="from the input",
        capture_output=True,
        text=True,
        check=False,
        cwd="/",
    )
    assert run.stdout == "--name=two words\n--token-file=-\nfrom the input"
    assert run.returncode == 7
    assert f"scripts/{new}" in run.stderr


@pytest.mark.parametrize("name", [*NEW_NAMES, *NEW_NAMES.values()])
def test_the_scripts_can_be_started(name):
    mode = subprocess.run(
        ["git", "ls-files", "-s", f"scripts/{name}"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert re.match(r"100755 ", mode), mode
