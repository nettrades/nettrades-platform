"""The installer and the Launcher offer only what they can start (#575).

An option without an effect, or a service file that isn't there, looks to an
administrator like a part of the platform that is broken.
"""

import re

import pytest
import yaml

from conftest import REPO

DOCKER = REPO / "deploy" / "docker"
SETUP = REPO / "scripts" / "nettrades-setup.sh"
# Written into an installed release by scripts/release/coordinator_release.py.
MADE_BY_THE_RELEASE = {"docker-compose.release.yaml"}


def shipped():
    for folder in ("scripts", "launcher", "deploy", "nettrades-updater"):
        for path in (REPO / folder).rglob("*"):
            if {"node_modules", "tests", "test", "dynamo-data"} & set(path.parts):
                continue
            if path.suffix in {".sh", ".js", ".go", ".yaml", ".py", ""}:
                if path.is_file() and path.stat().st_size < 1_000_000:
                    yield path


def test_every_compose_file_that_is_named_is_there():
    there = {p.name for p in DOCKER.glob("docker-compose*.yaml")} | MADE_BY_THE_RELEASE
    named = {}
    for path in shipped():
        text = path.read_text(encoding="utf-8", errors="ignore")
        for name in re.findall(r"\bdocker-compose(?:\.\w+)?\.yaml\b", text):
            named.setdefault(name, set()).add(str(path.relative_to(REPO)))
    assert "docker-compose.yaml" in named
    assert {n: p for n, p in named.items() if n not in there} == {}


@pytest.mark.parametrize(
    "file", sorted(p.name for p in DOCKER.glob("docker-compose*.yaml"))
)
def test_every_compose_file_has_services(file):
    services = yaml.safe_load((DOCKER / file).read_text(encoding="utf-8"))["services"]
    assert services and all(isinstance(s, dict) for s in services.values())


def options():
    help_text = SETUP.read_text(encoding="utf-8").split("OPTIONS (CLI):", 1)[1]
    help_text = help_text.split("EXAMPLES:", 1)[0]
    return sorted(set(re.findall(r"^ {4}--([a-z-]+)", help_text, re.M)))


@pytest.mark.parametrize("option", options())
def test_every_option_of_the_help_is_read(option):
    code = SETUP.read_text(encoding="utf-8").split("# Parse arguments", 1)[1]
    assert re.search(rf"^\s+--{option}[)=|]", code, re.M), option


def test_every_choice_is_used_by_a_phase():
    """A --with-… option sets a variable that one of the phases asks for."""
    names = [o for o in options() if o.startswith("with-")]
    assert names
    phases = "".join(p.read_text() for p in (REPO / "scripts").glob("phase-*.sh"))
    for name in names:
        variable = name.replace("-", "_").upper()
        assert re.search(rf"\$\{{?{variable}\b", phases), name


def test_it_waits_only_for_an_engine_that_runs():
    """Phase 2 starts no engine on port 8001, so it first looks for one."""
    code = (REPO / "scripts" / "phase-deploy.sh").read_text(encoding="utf-8")
    looks = code.index("ps -q --filter publish=8001")
    assert looks < code.index("http://localhost:8001/v1/models")
