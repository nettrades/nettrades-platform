"""Tests for the tier-name check in scripts/verify-docs.sh (ADR-031).

Each test builds a tiny MkDocs tree in a temporary directory and runs the
real script on it with --no-build, so only the per-page checks run.  The
check must flag the old tier names ("Sub Hub" in any spelling, "spoke") in
prose, and must leave alone code, file and service names, rename notes and
tables whose header has a "Formerly" column.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
SCRIPT = REPO / "scripts" / "verify-docs.sh"


def _run(tmp_path: Path, page: str):
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "index.md").write_text(page, encoding="utf-8")
    (tmp_path / "mkdocs.yml").write_text(
        "site_name: t\ndocs_dir: docs\nnav:\n  - Home: index.md\n", encoding="utf-8"
    )
    env = dict(os.environ, REPO_DIR=str(tmp_path), PY=sys.executable)
    return subprocess.run(
        ["bash", str(SCRIPT), "--no-build", "--no-orphans", "--strict"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


@pytest.mark.parametrize(
    "line, old",
    [
        ("The sub-hub routes the request.", "sub-hub"),
        ("Each Sub Hub has its own tenant.", "Sub Hub"),
        ("Two subhubs discover each other.", "subhubs"),
        ("The spoke registers with the IP you give.", "spoke"),
        ("### Verify (on the Spoke)", "Spoke"),
    ],
)
def test_old_tier_name_in_prose_fails(tmp_path, line, old):
    proc = _run(tmp_path, "# Page\n\n%s\n" % line)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "old tier name %r" % old in proc.stdout
    assert "docs/index.md:3" in proc.stdout


@pytest.mark.parametrize(
    "line",
    [
        "Run `nettrades-setup.sh sub-hub --force`.",
        "The installer is scripts/install-spoke.sh and the unit is nettrades-spoke.",
        "A unit named spoke-rpc.service is a name.",
        "Its config is /etc/nettrades/spoke/config.yaml.",
        "WireGuard supports a hub-and-spoke topology.",
        'The NODE was formerly called "spoke" (ADR-031).',
        "The Coordinator does what the tier formerly called Sub-Hub did.",
    ],
)
def test_names_code_and_rename_notes_pass(tmp_path, line):
    proc = _run(tmp_path, "# Page\n\n%s\n" % line)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "old tier name" not in proc.stdout


def test_fenced_code_passes(tmp_path):
    page = "# Page\n\n```bash\nsudo systemctl stop spoke\n# the sub-hub\n```\n"
    proc = _run(tmp_path, page)
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_formerly_table_passes_but_next_table_is_checked(tmp_path):
    page = (
        "# Page\n\n"
        "| Tier | Formerly |\n|---|---|\n| NODE | spoke |\n| Coordinator | Sub Hub |\n"
        "\nText between.\n\n"
        "| Role | Runs |\n|---|---|\n| Spoke | rpc-server |\n"
    )
    proc = _run(tmp_path, page)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    hits = [ln for ln in proc.stdout.splitlines() if "old tier name" in ln]
    assert len(hits) == 1, proc.stdout
    assert "docs/index.md:12" in hits[0]
