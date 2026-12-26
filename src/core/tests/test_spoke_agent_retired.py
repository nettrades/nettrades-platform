"""#322 item 3 (ADR-047): the Python GPU worker agent is retired.

scripts/spoke-agent.py ran rpc-server on a GPU worker and reported to the
Coordinator. The Go NODE daemon now does both (`nettrades-node run --role
worker`, installed by scripts/install-spoke.sh), so the Python agent, its
tests and everything that describes it as current are removed.

These tests check that the agent is gone and that no code, and no reference
page that lists what the code uses, still names it. Three kinds of file are
left as they are: the architecture record (DECISIONS.md), which records the
decision that retired it; docs/archive/, which records the past; and the
Odoo add-ons (odoo-modules/), which leave the platform under ADR-043 and
whose comments describe the old registration path they served.
"""

from __future__ import annotations

from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
THIS_FILE = Path(__file__).resolve()

# Folders that hold code: what runs, what installs and what is installed.
CODE_DIRS = (
    "scripts",
    "src",
    "launcher",
    "nettrades-node",
    "nettrades-updater",
    "deploy",
)
CODE_SUFFIXES = {
    ".py",
    ".sh",
    ".js",
    ".html",
    ".go",
    ".service",
    ".yaml",
    ".yml",
    ".json",
    ".ps1",
}
# Folders inside CODE_DIRS that are not this repository's code.
SKIP_PARTS = {"node_modules", "__pycache__", ".venv", "dist", "vendor-bin"}


def _code_files():
    for top in CODE_DIRS:
        for p in (REPO / top).rglob("*"):
            if not p.is_file() or p.suffix not in CODE_SUFFIXES:
                continue
            if SKIP_PARTS.intersection(p.relative_to(REPO).parts):
                continue
            if p.resolve() == THIS_FILE:
                continue
            yield p


def test_the_python_agent_is_gone():
    assert not (REPO / "scripts" / "spoke-agent.py").exists()


def test_its_tests_are_gone():
    # The installer tests that lived there moved to test_gpu_worker_installer.py.
    assert not (REPO / "src" / "core" / "tests" / "test_spoke_agent.py").exists()


def test_no_code_names_the_python_agent():
    found = []
    for p in _code_files():
        text = p.read_text(errors="replace")
        if p.name == "test_gpu_worker_installer.py":
            # It checks that the installer and the Launcher never name it,
            # so it holds the name as the string it looks for.
            text = text.replace('"spoke-agent"', "")
        if "spoke-agent" in text or "spoke_agent" in text:
            found.append(str(p.relative_to(REPO)))
    assert found == []


@pytest.mark.parametrize(
    "page", ["COMPONENT-MAP.md", "docs/developer/node-architecture.md"]
)
def test_reference_pages_do_not_list_it_as_current(page):
    assert "spoke-agent" not in (REPO / page).read_text()


def test_host_ip_is_not_listed_as_a_setting():
    # Only the Python agent read HOST_IP. Nothing reads it now, so the
    # settings reference must not tell anyone to set it.
    text = (REPO / "docs" / "developer" / "environment-variables.md").read_text()
    assert "`HOST_IP`" not in text


def test_no_setting_of_the_shared_secret_heartbeat_is_left():
    """Its settings went with it (#322): nothing reads or sets them."""
    names = ("NODE_LEGACY_HEARTBEAT", "LANGGRAPH_HEARTBEAT_SECRET")
    found = []
    for p in _code_files():
        if p.name == "test_spoke_agent_retired.py":
            continue
        text = p.read_text(errors="replace")
        found += [f"{p.relative_to(REPO)}: {n}" for n in names if n in text]
    for extra in ("deploy/docker/.env.example",):
        text = (REPO / extra).read_text()
        found += [f"{extra}: {n}" for n in names if n in text]
    assert found == []
