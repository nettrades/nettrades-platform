"""Every image the Coordinator runs, or is built on, has a version and a digest.

`latest`, `8-alpine` or `server` name something else next week: two
installations on two days would not be the same platform, and an update
could not go back to what ran before. With the digest, the registry can only
deliver exactly what was tested (docs/developer/container-images.md).
"""

import re
import subprocess

import pytest
import yaml

from conftest import REPO

DOCKER = REPO / "deploy" / "docker"
FILES = sorted(p.name for p in DOCKER.glob("docker-compose*.yaml"))

# name:version@digest. The version has a full stop or a build number, so
# "latest", "alpine" and "pg16" don't pass.
PINNED = re.compile(
    r"(?P<name>[a-z0-9./-]+):(?P<version>[\w.-]*(?:\d+\.\d+|b\d{4,})[\w.-]*)"
    r"@(?P<digest>sha256:[0-9a-f]{64})"
)


def images():
    """(file, service, image) with the default of ${NAME:-default}."""
    for file in FILES:
        services = yaml.safe_load((DOCKER / file).read_text())["services"]
        for name, service in services.items():
            if image := service.get("image"):
                yield file, name, re.sub(r"^\$\{\w+:-(.*)\}$", r"\1", image)


@pytest.mark.parametrize("file,service,image", list(images()))
def test_the_image_has_a_version_and_a_digest(file, service, image):
    assert PINNED.fullmatch(image), f"{file}: {service} uses {image}"


@pytest.mark.parametrize(
    "image",
    ["nginx:alpine", "prom/prometheus:latest", "nginx:1.31.11", "a/b:pg16@sha256:"],
)
def test_a_moving_name_does_not_pass(image):
    assert not PINNED.fullmatch(image)


def test_one_image_has_one_version_everywhere():
    found = {}
    for _, _, image in images():
        match = PINNED.fullmatch(image)
        found.setdefault(match["name"], set()).add(image)
    engine = found.pop("ghcr.io/ggml-org/llama.cpp")
    assert all(len(versions) == 1 for versions in found.values()), found
    # The engine for a CPU and the one for a graphics card: the same build.
    assert len(engine) == 2
    assert len({re.search(r"-(b\d+)@", image)[1] for image in engine}) == 1


def test_only_the_compose_files_say_which_engine_runs():
    """A second place with a name would run something else than the file says."""
    for path in ["scripts/lib/compose-gpu.sh"]:
        assert "llama.cpp:server" not in (REPO / path).read_text(), path


DOCKERFILES = subprocess.run(
    ["git", "ls-files", "--", "deploy/docker/**Dockerfile*", "*/Dockerfile"],
    cwd=REPO,
    capture_output=True,
    text=True,
    check=True,
).stdout.split()
# Built by hand, not by an installation.
BY_HAND = ("deploy/kubernetes/", "scripts/windows/", "third-party/", "odoo-modules/")


def bases():
    """(file, image) of each FROM that names an image."""
    for file in sorted(set(DOCKERFILES)):
        if file.startswith(BY_HAND):
            continue
        stages = {"scratch"}
        for line in (REPO / file).read_text(encoding="utf-8").splitlines():
            if match := re.match(r"FROM (?:--\S+ )?(\S+)(?: AS (\S+))?$", line):
                if match[1] not in stages and "$" not in match[1]:
                    yield file, match[1]
                stages.add(match[2])


@pytest.mark.parametrize("file,image", list(bases()))
def test_a_base_image_has_a_version_and_a_digest(file, image):
    assert PINNED.fullmatch(image), f"{file} is built on {image}"


def test_every_image_has_the_same_python():
    """Its patch version may differ for a day: Dependabot updates each folder."""
    pythons = {
        re.match(r"python:(\d+\.\d+)\.", image)[1]
        for _, image in bases()
        if image.startswith("python:")
    }
    assert len(pythons) == 1, pythons


def test_a_backup_downloads_no_image():
    """It uses one that the Coordinator has: valkey's, from the Compose file."""
    for script in ["backup.sh", "restore.sh"]:
        text = (REPO / "scripts" / script).read_text(encoding="utf-8")
        assert not re.search(r"docker_cmd run|docker run", text), script
    helper = (REPO / "scripts/lib/backup-common.sh").read_text(encoding="utf-8")
    assert "config --images valkey" in helper
