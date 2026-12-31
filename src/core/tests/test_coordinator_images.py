"""The images of a Coordinator release (#11, ADR-041).

scripts/testing/try-coordinator-release.sh makes a release with real Docker.
Here a stand-in for Docker shows what is asked of it, and what is refused.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys

import pytest
import yaml

from conftest import REPO

RELEASE = REPO / "scripts" / "release"
WORKFLOWS = REPO / ".github" / "workflows"
DIGEST = "sha256:" + "b" * 64
VERSION = json.loads((RELEASE / "release.json").read_text())["version"]


@pytest.fixture
def tool(monkeypatch):
    monkeypatch.syspath_prepend(str(RELEASE))
    spec = importlib.util.spec_from_file_location(
        "coordinator_images", RELEASE / "coordinator_images.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def docker(tmp_path, monkeypatch):
    """A `docker` that writes down what it is asked and answers with DIGEST."""
    folder = tmp_path / "bin"
    folder.mkdir()
    program = folder / "docker"
    program.write_text(f"""#!{sys.executable}
import json, sys
asked = sys.argv[1:]
with open({str(tmp_path / "asked")!r}, "a") as file:
    file.write(json.dumps(asked) + "\\n")
if "--metadata-file" in asked:
    with open(asked[asked.index("--metadata-file") + 1], "w") as file:
        json.dump({{"containerimage.digest": {DIGEST!r}}}, file)
if "inspect" in asked:
    print({DIGEST!r})
""")
    program.chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")
    return lambda: [json.loads(x) for x in (tmp_path / "asked").open()]


def said(tmp_path, **changes):
    file = tmp_path / "release.json"
    about = json.loads((RELEASE / "release.json").read_text())
    file.write_text(json.dumps({**about, **changes}))
    return file


def test_every_built_service_gets_an_image(tool):
    compose = yaml.safe_load((REPO / "deploy/docker/docker-compose.yaml").read_text())
    built = {n for n, about in compose["services"].items() if "build" in about}
    found = tool.images()
    assert {s for image in found for s in image["services"]} == built
    assert all((REPO / image["file"]).is_file() for image in found)
    # The weekly look at the parts of the images knows the same ones.
    parts = yaml.safe_load((WORKFLOWS / "image-parts.yml").read_text())
    looked_at = parts["jobs"]["image"]["strategy"]["matrix"]["include"]
    assert {(i["context"], i["file"]) for i in found} == {
        (i["context"], i["file"]) for i in looked_at
    }


def test_services_with_the_same_build_share_an_image(tool):
    services = {i["name"]: i["services"] for i in tool.images()}
    assert services["langgraph-server"] == ["langgraph-server", "infra-migrate"]


def test_an_option_that_a_release_would_leave_out_is_refused(tool, tmp_path):
    compose = tmp_path / "compose.yaml"
    compose.write_text(
        "services: {a: {build: {context: ., dockerfile: D, args: {X: 1}}}}"
    )
    with pytest.raises(SystemExit, match="a: build has .'args'"):
        tool.images(compose)


def test_the_version_is_the_same_in_both_places(tool):
    # One tag releases the Launcher and the Coordinator. Whoever raises the
    # version has to look at release.json, or this test fails.
    version = json.loads((REPO / "launcher/package.json").read_text())["version"]
    assert tool.facts(version)["version"] == version


@pytest.mark.parametrize(
    "changes, says",
    [
        ({"version": "9.9.9"}, f"is about 9.9.9, not {VERSION}"),
        ({"security": "false"}, "security must be a bool"),
        ({"disk_gigabytes": True}, "disk_gigabytes must be a int"),
        ({"changes": "nothing"}, "changes must be a list"),
        ({"minimum": "1.0.0"}, "must have exactly"),
    ],
)
def test_a_wrong_release_json_stops_the_release(tool, tmp_path, changes, says):
    with pytest.raises(SystemExit, match=says):
        tool.facts(VERSION, said(tmp_path, **changes))


def test_an_image_is_published_by_digest_with_its_parts_listed(tool, docker, tmp_path):
    tool.build("connector-gateway", "arm64", "example.test/x", tmp_path / "out")
    (asked,) = docker()
    assert asked[asked.index("--platform") + 1] == "linux/arm64"
    assert {"--sbom=true", "--provenance=mode=max"} <= set(asked)
    # No name yet: a name appears when the image is there for every processor.
    assert "push-by-digest=true" in asked[asked.index("--output") + 1]
    assert "--tag" not in asked
    assert asked[-1] == "nettrades-connectors"
    part = json.loads((tmp_path / "out/connector-gateway-arm64.json").read_text())
    assert part["image"] == f"example.test/x/connector-gateway@{DIGEST}"


def test_no_name_before_every_processor_has_the_image(tool, docker, tmp_path):
    name = tool.images()[0]["name"]
    tool.build(name, "amd64", "example.test/x", tmp_path)
    with pytest.raises(SystemExit, match=f"{name} was not built for arm64"):
        tool.join("example.test/x", "1.0.0", tmp_path)
    assert not any("imagetools" in asked for asked in docker())


def test_both_processors_get_one_name(tool, docker, tmp_path):
    for image in tool.images():
        for arch in tool.ARCHES:
            tool.build(image["name"], arch, "example.test/x", tmp_path)
    done = tool.join("example.test/x", "1.2.3", tmp_path)
    assert done == json.loads((tmp_path / "images.json").read_text())
    assert done["infra-migrate"] == done["langgraph-server"]
    assert done["asr"] == f"example.test/x/asr:1.2.3@{DIGEST}"
    created = [a for a in docker() if "create" in a]
    assert len(created) == len(tool.images())
    assert all(sum(DIGEST in word for word in asked) == 2 for asked in created)


@pytest.fixture
def ready(tool, tmp_path, monkeypatch):
    """Everything that `describe` needs, with a key in the updater."""
    names = [s for image in tool.images() for s in image["services"]]
    images = {name: f"example.test/x/{name}:{VERSION}@{DIGEST}" for name in names}
    (tmp_path / "images.json").write_text(json.dumps(images))
    for arch in tool.ARCHES:
        (tmp_path / arch).write_bytes(b"updater")
    key = tmp_path / "key.go"
    key.write_text("var signingPublicKey = `-----BEGIN PUBLIC KEY-----`\n")
    monkeypatch.setattr(tool, "KEY", key)
    return images


def test_the_release_is_described_from_release_json(tool, ready, tmp_path):
    tool.describe(VERSION, tmp_path, tmp_path, None, 25)
    out = tmp_path / "release"
    manifest = json.loads((out / "coordinator-release.json").read_text())
    about = json.loads((RELEASE / "release.json").read_text())
    assert manifest["disk_bytes"] == about["disk_gigabytes"] * 10**9
    assert manifest["min_from_version"] == about["min_from_version"]
    assert set(ready.values()) <= set(manifest["images"])
    offer = json.loads((out / "coordinator-stable.json").read_text())
    assert offer == {"releases": [{"version": VERSION, "percent": 25}]}


def test_no_release_that_no_updater_would_take(tool, ready, tmp_path):
    tool.KEY.write_text('var signingPublicKey = ""\n')
    with pytest.raises(SystemExit, match="the updater has no public key"):
        tool.describe(VERSION, tmp_path, tmp_path, None, 10)
    assert not (tmp_path / "release").exists()
    # Said before anything is built, not after an hour of building.
    with pytest.raises(SystemExit, match="the updater has no public key"):
        tool.main(["check", "--version", VERSION])


# --- the workflow -----------------------------------------------------------


@pytest.fixture(scope="module")
def workflow():
    return yaml.safe_load((WORKFLOWS / "coordinator-release.yml").read_text())


def test_a_trial_can_publish_nothing(workflow):
    jobs = workflow["jobs"]
    assert workflow["permissions"] == {"contents": "read"}
    assert jobs["try"]["if"] == "${{ !inputs.tag }}"
    assert "permissions" not in jobs["try"]
    assert jobs["plan"]["if"] == "${{ inputs.tag }}"
    # Whatever may write comes after the plan, which a trial doesn't have.
    after = {"plan"}
    for name, job in jobs.items():
        needs = job.get("needs", [])
        needs = {needs} if isinstance(needs, str) else set(needs)
        if needs & after:
            after.add(name)
        assert "write" not in job.get("permissions", {}).values() or name in after


def test_images_wait_for_a_reviewer(workflow):
    assert workflow["jobs"]["build"]["environment"] == "release"
    assert "build" in workflow["jobs"]["describe"]["needs"]


def test_every_image_is_built_for_both_processors(workflow, tool):
    matrix = workflow["jobs"]["build"]["strategy"]["matrix"]
    assert tuple(matrix["arch"]) == tool.ARCHES


# --- the signature ----------------------------------------------------------


@pytest.fixture
def draft(tmp_path):
    """sign-update-metadata.sh with a stand-in for GitHub's program, whose
    draft is a folder."""
    assets = tmp_path / "assets"
    (tmp_path / "bin").mkdir()
    assets.mkdir()
    (assets / "latest-linux.yml").write_text("version: 1.0.0\nsha512: AAAA\n")
    (assets / "coordinator-release.json").write_text('{"version": "1.0.0"}\n')
    gh = tmp_path / "bin" / "gh"
    gh.write_text(f"""#!/bin/bash
A={assets}
case "$1 $2 $*" in
    *isDraft*) echo true ;;
    *index*) [[ -f $A/coordinator-release.json ]] && echo true || echo false ;;
    "release download"*) cp $A/${{7}} "${{9}}" ;;
    "release upload"*) cp "$4" $A/ ;;
esac
""")
    gh.chmod(0o755)
    # A copy of the scripts, with a key of its own in the updater.
    copy = tmp_path / "copy"
    updater = copy / "nettrades-updater/internal/updater"
    updater.mkdir(parents=True)
    (copy / "scripts").mkdir()
    for name in ("sign-update-metadata.sh", "sign-coordinator-release.sh"):
        (copy / "scripts" / name).write_bytes((REPO / "scripts" / name).read_bytes())
        (copy / "scripts" / name).chmod(0o755)
    key = tmp_path / "key"
    subprocess.run(
        ["openssl", "genpkey", "-algorithm", "ed25519", "-out", key], check=True
    )
    public = subprocess.run(
        ["openssl", "pkey", "-in", key, "-pubout"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    (updater / "key.go").write_text(f"var signingPublicKey = `{public}`\n")

    def sign():
        return subprocess.run(
            [copy / "scripts/sign-update-metadata.sh", "v1.0.0", key],
            env={**os.environ, "PATH": f"{gh.parent}:{os.environ['PATH']}"},
            capture_output=True,
            text=True,
        )

    sign.assets, sign.key_file = assets, updater / "key.go"
    return sign


def test_one_command_signs_the_whole_draft(draft):
    ran = draft()
    assert ran.returncode == 0, ran.stderr
    assert (draft.assets / "latest-linux.yml.sig").is_file()
    assert (draft.assets / "coordinator-release.json.sig").is_file()


def test_a_key_that_installations_do_not_know_signs_no_coordinator(draft):
    draft.key_file.write_text("var signingPublicKey = `another`\n")
    ran = draft()
    assert ran.returncode == 1
    assert "no Coordinator would install this release" in ran.stderr
    assert not (draft.assets / "coordinator-release.json.sig").exists()


def test_a_draft_without_a_coordinator_is_signed_too(draft):
    (draft.assets / "coordinator-release.json").unlink()
    ran = draft()
    assert ran.returncode == 0, ran.stderr
    assert "no files for the Coordinator" in ran.stdout
