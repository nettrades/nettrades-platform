"""scripts/build-node-bundle.sh builds with the Go that go.mod names.

An older Go fetches that one itself, unless GOTOOLCHAIN says "local". Some
people have that in their shell, and the build has to work for them too. A
pretend ``go`` writes down how it was called and stops the build there.
"""

import shutil
import subprocess

from conftest import REPO

SCRIPT = REPO / "scripts" / "build-node-bundle.sh"
TOOLS = (
    "bash",
    "cat",
    "cut",
    "dirname",
    "env",
    "git",
    "mkdir",
    "node",
    "python3",
    "rm",
)


def build(tmp_path, *, go):
    """Runs a copy of the script, so that nothing of this checkout is touched."""
    here = tmp_path / "copy"
    for name in ("scripts/build-node-bundle.sh", "launcher/node-runtime.lock.json"):
        (here / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO / name, here / name)
    (here / "nettrades-node").mkdir()
    tools = tmp_path / "bin"
    tools.mkdir()
    for tool in TOOLS:
        (tools / tool).symlink_to(shutil.which(tool))
    if go:
        (tools / "go").write_text(
            f'#!/bin/bash\necho "$GOTOOLCHAIN $GOOS/$GOARCH $1" >> {tmp_path}/said\nexit 1\n'
        )
        (tools / "go").chmod(0o755)
    result = subprocess.run(
        ["bash", here / "scripts" / "build-node-bundle.sh", "linux-x64", "v1.0.0"],
        env={"PATH": str(tools), "HOME": str(tmp_path), "GOTOOLCHAIN": "local"},
        capture_output=True, text=True, timeout=60, check=False,
    )  # fmt: skip
    said = tmp_path / "said"
    return result, said.read_text() if said.exists() else ""


def test_the_go_of_go_mod_is_used_whatever_the_shell_says(tmp_path):
    result, said = build(tmp_path, go=True)
    assert said == "auto linux/amd64 build\n", result.stderr
    assert result.returncode != 0  # a build that failed is no bundle


def test_without_go_it_says_what_to_do_and_changes_nothing(tmp_path):
    result, _ = build(tmp_path, go=False)
    assert result.returncode == 1
    assert "Go is needed to build the NODE. Install it" in result.stderr
    assert not (tmp_path / "copy" / "launcher" / "resources").exists()
