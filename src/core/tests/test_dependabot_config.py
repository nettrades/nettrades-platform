"""`.github/dependabot.yml` covers every dependency manifest we ship (#345).

Dependabot reads one entry per ecosystem and directory. An entry whose
directory has moved, or has no manifest of that ecosystem, is skipped by
Dependabot without an error, so the updates silently stop. These tests
check each entry points at a real manifest, that every shipped manifest
has an entry, and that major versions come one per pull request (AGENTS.md
makes a major bump a separate decision).
"""

import re
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[3]
CONFIG = REPO / ".github" / "dependabot.yml"

# What Dependabot looks for in a directory, per ecosystem. For docker it reads
# every file with "dockerfile" in its name, such as Dockerfile.langgraph.
MANIFESTS = {
    "pip": r"requirements(-dev)?\.txt|pyproject\.toml",
    "npm": r"package\.json",
    "gomod": r"go\.mod",
    "docker": r"(?i).*dockerfile.*",
    "docker-compose": r"docker-compose.*\.ya?ml",
}

# The manifests of the code we build and ship. Each must have an entry.
SHIPPED = [
    ("pip", "/src/core"),
    ("pip", "/requirements"),
    ("pip", "/nettrades-connectors"),
    ("npm", "/launcher"),
    ("gomod", "/nettrades-node"),
    ("gomod", "/nettrades-updater"),
    ("gomod", "/deploy/kubernetes/distributed-gpu/controller/wg-peer-manager"),
    ("docker", "/deploy/docker"),
    ("docker", "/deploy/docker/nettrades-ui"),
    ("docker", "/nettrades-connectors"),
    ("docker-compose", "/deploy/docker"),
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
        wanted = MANIFESTS[eco]
        assert any(
            f.is_file() and re.fullmatch(wanted, f.name) for f in folder.iterdir()
        ), f"{eco} {d}: no file like {wanted}"


def test_the_coordinators_own_images_are_covered(config):
    """The folders of the Dockerfiles that Compose builds for the default
    installation, except the Odoo proxy, which leaves the platform (ADR-043)."""
    compose = REPO / "deploy" / "docker" / "docker-compose.yaml"
    folders = {
        "/" + str(Path(b["dockerfile"]).parent)
        for s in yaml.safe_load(compose.read_text(encoding="utf-8"))[
            "services"
        ].values()
        if isinstance(b := s.get("build"), dict) and "dockerfile" in b
    }
    have = {
        u["directory"] for u in config["updates"] if u["package-ecosystem"] == "docker"
    }
    assert folders and folders <= have, folders - have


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


def test_the_odoo_image_is_the_version_its_add_ons_are_written_for(config):
    """The Odoo add-ons, ours and the ones the installer fetches, are written
    for one major version. Another one stops a fresh installation, so an
    update of the image alone is not offered."""
    image = (REPO / "deploy" / "docker" / "Dockerfile.odoo").read_text(encoding="utf-8")
    addons = (REPO / "scripts" / "prepare-odoo-addons.sh").read_text(encoding="utf-8")
    [version] = re.findall(r"^FROM odoo:([\d.]+)$", image, re.MULTILINE)
    branches = set(re.findall(r"git clone .*--branch ([\d.]+) \S*odoo/odoo", addons))
    assert branches == {version}

    assert _ignored(config, "/deploy/docker")["odoo"] == ["version-update:semver-major"]


def _ignored(config, directory: str) -> dict:
    [entry] = [
        u
        for u in config["updates"]
        if (u["package-ecosystem"], u["directory"]) == ("docker", directory)
    ]
    return {i["dependency-name"]: i["update-types"] for i in entry.get("ignore", [])}


# A new Python (3.12 to 3.13) is a "minor" update to Dependabot, but it can
# break code and packages, and it has to happen everywhere at once.
NEW_PYTHON = ["version-update:semver-major", "version-update:semver-minor"]


def test_a_new_python_is_never_offered_for_one_image_alone(config):
    """Only patch versions (security fixes) of the Python image are offered.
    Nothing else is held back than what is listed here."""
    assert _ignored(config, "/deploy/docker") == {
        "odoo": ["version-update:semver-major"],
        "python": NEW_PYTHON,
    }
    assert _ignored(config, "/deploy/docker/nettrades-ui") == {"python": NEW_PYTHON}


def test_every_image_and_every_workflow_uses_the_same_python():
    """What CI tests is what the containers run."""
    found = {}
    files = [
        f
        for folder in ("deploy/docker", "src/core")
        for f in (REPO / folder).rglob("*")
        if f.is_file() and "dockerfile" in f.name.lower()
    ]
    for f in files + list((REPO / ".github" / "workflows").glob("*.y*ml")):
        for version in re.findall(
            r"^FROM python:(\d+\.\d+)|python-version: *[\"']?(\d+\.\d+)",
            f.read_text(encoding="utf-8"),
            re.MULTILINE,
        ):
            name = str(f.relative_to(REPO))
            found.setdefault("".join(version), set()).add(name)
    assert len(found) == 1, found
    [names] = found.values()
    assert {
        "deploy/docker/Dockerfile.langgraph",
        ".github/workflows/tests.yml",
    } <= names
