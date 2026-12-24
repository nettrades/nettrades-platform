"""`.github/dependabot.yml` covers every dependency manifest we ship (#345).

Dependabot reads one entry per ecosystem and directory. An entry whose
directory has moved, or has no manifest of that ecosystem, is skipped by
Dependabot without an error, so the updates silently stop. These tests
check each entry points at a real manifest, that every shipped manifest
has an entry, and that major versions come one per pull request (AGENTS.md
makes a major bump a separate decision).
"""

from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[3]
CONFIG = REPO / ".github" / "dependabot.yml"

# What Dependabot looks for in a directory, per ecosystem.
MANIFESTS = {
    "pip": ("requirements.txt", "requirements-dev.txt", "pyproject.toml"),
    "npm": ("package.json",),
    "gomod": ("go.mod",),
    "docker": ("Dockerfile",),
}

# The manifests of the code we build and ship. Each must have an entry.
SHIPPED = [
    ("pip", "/src/core"),
    ("pip", "/requirements"),
    ("npm", "/launcher"),
    ("gomod", "/nettrades-netsvc"),
    ("gomod", "/deploy/kubernetes/distributed-gpu/controller/wg-peer-manager"),
    ("docker", "/src/core"),
    ("github-actions", "/"),
]


@pytest.fixture(scope="module")
def config():
    return yaml.safe_load(CONFIG.read_text(encoding="utf-8"))


def test_the_file_is_version_2(config):
    assert config["version"] == 2
    assert config["updates"], "no update entries"


def test_every_entry_points_at_a_manifest(config):
    for u in config["updates"]:
        eco, d = u["package-ecosystem"], u["directory"]
        folder = REPO / d.lstrip("/")
        assert folder.is_dir(), f"{eco} {d}: no such folder"
        if eco == "github-actions":
            assert (REPO / ".github" / "workflows").is_dir()
            continue
        names = MANIFESTS[eco]
        assert any((folder / n).is_file() for n in names), f"{eco} {d}: none of {names}"


def test_every_shipped_manifest_has_an_entry(config):
    have = {(u["package-ecosystem"], u["directory"]) for u in config["updates"]}
    missing = [s for s in SHIPPED if s not in have]
    assert not missing, missing


def test_updates_are_weekly_grouped_and_limited(config):
    for u in config["updates"]:
        name = f'{u["package-ecosystem"]} {u["directory"]}'
        assert u["schedule"]["interval"] == "weekly", name
        assert 1 <= u.get("open-pull-requests-limit", 5) <= 5, name
        groups = u.get("groups") or {}
        assert groups, f"{name}: minor and patch updates are not grouped"
        for g in groups.values():
            # Major versions are never grouped: each is its own pull request.
            assert set(g["update-types"]) <= {"minor", "patch"}, name
