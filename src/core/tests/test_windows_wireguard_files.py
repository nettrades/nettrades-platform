"""WireGuard for Windows comes from fixed sources (#628).

``scripts/windows/fetch-wireguard-dlls.sh`` is run with a stand-in for Docker:
it makes the files once, again when a version changes, and keeps nothing of a
build that went wrong. The real build and the files on a real Windows are
tried by hand; see the pull request.
"""

import re
import shutil
import subprocess

import pytest

from conftest import REPO

WINDOWS = REPO / "scripts" / "windows"
DOCKERFILE = (WINDOWS / "builder" / "Dockerfile").read_text(encoding="utf-8")


@pytest.fixture
def copy(tmp_path):
    shutil.copytree(WINDOWS, tmp_path / "repo" / "scripts" / "windows")
    (tmp_path / "bin").mkdir()
    return tmp_path


def fetch(copy, *args, makes="MZ"):
    docker = copy / "bin" / "docker"
    docker.write_text(
        '#!/bin/bash\necho run >> "$(dirname "$0")/runs"\n'
        'for a in "$@"; do [[ "$a" == type=local,dest=* ]] && out="${a#*dest=}"; done\n'
        f'for f in tunnel.dll wireguard.dll; do printf "{makes}$RANDOM" > "$out/$f"; done\n'
    )
    docker.chmod(0o755)
    return subprocess.run(
        ["bash", copy / "repo/scripts/windows/fetch-wireguard-dlls.sh", *args],
        env={"PATH": f"{copy / 'bin'}:/usr/bin:/bin"},
        capture_output=True,
        text=True,
    )


def runs(copy):
    file = copy / "bin" / "runs"
    return len(file.read_text().split()) if file.exists() else 0


def test_the_files_are_made_once_for_each_version(copy):
    out = copy / "repo/nettrades-node/amd64"
    assert fetch(copy, "amd64").returncode == 0
    assert (out / "tunnel.dll").exists() and (out / "wireguard.dll").exists()
    assert "there already" in fetch(copy).stdout and runs(copy) == 1
    with (copy / "repo/scripts/windows/builder/go.mod").open("a") as f:
        f.write("// another version\n")
    assert fetch(copy).returncode == 0 and runs(copy) == 2
    (out / "wireguard.dll").unlink()
    assert fetch(copy).returncode == 0 and runs(copy) == 3


def test_old_files_that_cant_be_written_to_are_replaced(copy):
    """As those of another account: only the folder is one's own."""
    assert fetch(copy).returncode == 0
    out = copy / "repo/nettrades-node/amd64"
    for name in ("tunnel.dll", "wireguard.dll", "SOURCE"):
        (out / name).write_text("old")
        (out / name).chmod(0o444)
    r = fetch(copy)
    assert r.returncode == 0, r.stderr
    assert (out / "wireguard.dll").read_text().startswith("MZ")
    assert "there already" in fetch(copy).stdout


def test_a_folder_that_cant_be_written_to_says_what_to_do(copy):
    assert fetch(copy).returncode == 0
    out = copy / "repo/nettrades-node/amd64"
    (out / "SOURCE").write_text("old")
    out.chmod(0o555)
    try:
        r = fetch(copy)
    finally:
        out.chmod(0o755)
    assert r.returncode == 1 and f"sudo rm -r '{out}'" in r.stderr
    assert (out / "tunnel.dll").exists()


def test_what_is_no_program_is_not_kept(copy):
    r = fetch(copy, makes="<html>")
    assert r.returncode == 1 and "tunnel.dll was not made" in r.stderr
    assert not (copy / "repo/nettrades-node/amd64").exists()


def test_another_architecture_is_refused(copy):
    r = fetch(copy, "arm64")
    assert r.returncode == 1 and "amd64 only" in r.stderr and runs(copy) == 0


def test_everything_that_is_downloaded_has_a_checksum():
    for image in re.findall(r"^FROM (\S+)", DOCKERFILE, re.M):
        assert image == "scratch" or re.search(r":\d\S*@sha256:[0-9a-f]{64}$", image)
    downloads = re.findall(r"^ADD (.*\\\n.*|.*)$", DOCKERFILE, re.M)
    assert len(downloads) == 1
    assert re.match(r"--checksum=sha256:[0-9a-f]{64} ", downloads[0])
    assert not re.search(r"\b(curl|wget|git clone)\b", DOCKERFILE)
    # Go compares the source with go.sum, and changes neither file.
    assert "-mod=readonly" in DOCKERFILE and "go mod tidy" not in DOCKERFILE
    module, version = re.search(
        r"(golang\.zx2c4\.com/wireguard/windows) (v\S+)",
        (WINDOWS / "builder/go.mod").read_text(),
    ).groups()
    assert f"{module} {version} h1:" in (WINDOWS / "builder/go.sum").read_text()
