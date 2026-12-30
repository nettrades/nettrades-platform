"""The parts of the images are looked at (#766, .github/workflows/image-parts.yml)."""

import json
import subprocess
import sys

import pytest
import yaml

from conftest import REPO

PROGRAM = REPO / "scripts" / "testing" / "image_problems.py"
WORKFLOW = REPO / ".github" / "workflows" / "image-parts.yml"


def found(number, package="libexample", version="1.0", repaired="1.1"):
    return {
        "VulnerabilityID": f"EXAMPLE-{number}",
        "PkgName": package,
        "InstalledVersion": version,
        "FixedVersion": repaired,
    }


@pytest.fixture
def look(tmp_path):
    def run(now, before=None, *options):
        command = [sys.executable, str(PROGRAM)]
        for name, content in (("now", now), ("before", before)):
            if content is None:
                continue
            file = tmp_path / f"{name}.json"
            if not isinstance(content, str):
                content = json.dumps(
                    {"Results": [{"Target": "x", "Vulnerabilities": content}]}
                )
            file.write_text(content)
            command += ["--before", str(file)] if name == "before" else [str(file)]
        ran = subprocess.run([*command, *options], capture_output=True, text=True)
        return ran.returncode, ran.stdout

    return run


def test_what_a_change_brings_in_counts(look):
    code, out = look([found(1), found(2, "libnew", "3.0", "3.2")], [found(1)])
    assert code == 1
    assert "libnew 3.0: take 3.2" in out and "libexample" not in out


def test_what_was_there_before_does_not_stop_a_change(look):
    assert look([found(1)], [found(1), found(2)])[0] == 0


def test_a_new_version_with_the_same_problem_is_not_new(look):
    assert look([found(1, version="1.0.1")], [found(1)])[0] == 0


def test_without_a_before_everything_counts(look):
    assert look([found(1)])[0] == 1
    assert look([])[0] == 0


def test_a_problem_without_a_repaired_version_does_not_count(look):
    assert look([found(1, repaired="")])[0] == 0


def test_the_public_log_gets_a_number_and_no_names(look):
    code, out = look([found(1), found(2, "libother")], None, "--count")
    assert code == 1 and out.startswith("2 known")
    assert "EXAMPLE" not in out and "libexample" not in out


@pytest.mark.parametrize("result", ["", "not json", "[]", "{}", '{"Results": []}'])
def test_a_scan_that_did_not_happen_is_not_green(look, result):
    assert look(result)[0] == 2
    assert look([], result)[0] == 2


def test_every_image_that_compose_builds_is_looked_at():
    compose = REPO / "deploy" / "docker" / "docker-compose.yaml"
    built = set()
    for service in yaml.safe_load(compose.read_text())["services"].values():
        if build := service.get("build"):
            build = {"context": build} if isinstance(build, str) else build
            context = (compose.parent / build["context"]).resolve()
            file = context / build.get("dockerfile", "Dockerfile")
            built.add((context.relative_to(REPO), file.relative_to(REPO)))
    matrix = yaml.safe_load(WORKFLOW.read_text())["jobs"]["image"]["strategy"]
    looked_at = {
        (
            (REPO / row["context"]).relative_to(REPO),
            (REPO / row["file"]).relative_to(REPO),
        )
        for row in matrix["matrix"]["include"]
    }
    assert built and looked_at == built
