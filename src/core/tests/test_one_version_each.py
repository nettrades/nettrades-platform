"""#627: what the tests use is what people run, in the same version.

A version stands in several files: a tool in the workflow, in the pre-commit
hook and in the requirements; a service in docker-compose.yaml and in the tests.
These tests compare them, so nobody changes one and forgets the others. The
workflows take the images of the services from docker-compose.yaml.
"""

from __future__ import annotations

import re

import pytest
import yaml

import test_keycloak_integration
from conftest import REPO

WORKFLOWS = {p.name: p.read_text() for p in (REPO / ".github/workflows").glob("*.yml")}
COMPOSE = (REPO / "deploy" / "docker" / "docker-compose.yaml").read_text()


def _images():
    """{name of the image without its version: every image that Compose names}"""
    found = {}
    for service in yaml.safe_load(COMPOSE)["services"].values():
        image = service.get("image", "")
        found.setdefault(image.partition("@")[0].rpartition(":")[0], set()).add(image)
    return found


@pytest.mark.parametrize("tool", ["black", "isort"])
def test_a_formatter_has_one_version(tool):
    needs = (REPO / "requirements" / "requirements-dev.txt").read_text()
    said = {"requirements-dev.txt": re.findall(rf"(?m)^{tool}==(\S+)", needs)}
    for name, text in WORKFLOWS.items():
        if re.search(rf"pip install [^\n]*\b{tool}\b", text):
            said[name] = re.findall(rf"\b{tool}==([\w.]+)", text)
    hooks = yaml.safe_load((REPO / ".pre-commit-config.yaml").read_text())["repos"]
    said["pre-commit"] = [h["rev"] for h in hooks if h["repo"].endswith(f"/{tool}")]
    assert len(said) >= 3, said
    assert all(len(set(versions)) == 1 for versions in said.values()), said
    assert len({v for versions in said.values() for v in versions}) == 1, said


def test_python_is_the_one_of_the_images():
    files = [*(REPO / "deploy/docker").rglob("Dockerfile*")]
    files += [
        REPO / "nettrades-connectors/Dockerfile",
        REPO / "nettrades-reader/Dockerfile",
    ]
    images = {
        v
        for f in files
        for v in re.findall(r"(?m)^FROM python:(\d+\.\d+)", f.read_text())
    }
    tested = {
        v
        for text in WORKFLOWS.values()
        for v in re.findall(r"""python-version: ["']?(\d+\.\d+)""", text)
    }
    assert images == tested and len(images) == 1, (images, tested)


def test_a_service_has_one_version():
    """One that two containers use, such as OpenBao, has the same in both. Our
    own images are left out: they get their version from the release."""
    found = {n: v for n, v in _images().items() if n and "$" not in n}
    assert {n: v for n, v in found.items() if len(v) > 1} == {}


def test_the_tests_use_the_services_of_the_platform():
    assert test_keycloak_integration.KEYCLOAK_IMAGE in COMPOSE
    # A workflow names no version of a service: it reads it from Compose.
    for name, text in WORKFLOWS.items():
        for service in ("openbao", "pgvector", "keycloak", "valkey"):
            named = re.findall(rf"(?i){service}[\w./-]*[:v]\d+\.\d+[\w.-]*", text)
            assert named == [], f"{name} names {named}"
