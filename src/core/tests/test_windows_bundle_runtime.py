"""scripts/build-node-bundle.sh finds the Visual C++ runtime for the Windows build.

The Windows installer ships three DLLs that come with Visual Studio. The build
runs in WSL or in Git Bash, where neither Visual Studio nor vswhere, the tool
that finds it, is on the PATH. These tests give the script a pretend Windows
drive, and ``wslpath`` or ``cygpath`` to reach it with.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from conftest import REPO

SCRIPT = REPO / "scripts" / "build-node-bundle.sh"
DLLS = ("msvcp140.dll", "vcruntime140.dll", "vcruntime140_1.dll")
TOOLS = "bash cat cut dirname env find git head python3 sed sort tail tr".split()


class Windows:
    """A pretend Windows, whose drive C: is a folder."""

    def __init__(self, tmp: Path):
        self.c = tmp / "drive c"
        self.bin = tmp / "bin"
        self.c.mkdir()
        self.bin.mkdir()
        for tool in TOOLS:
            (self.bin / tool).symlink_to(shutil.which(tool))

    def program(self, path: Path, text: str):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"#!/bin/bash\n{text}\n")
        path.chmod(0o755)

    def shell(self, translator: str):
        """The shell the build runs in: wslpath in WSL, cygpath in Git Bash."""
        self.program(
            self.bin / translator,
            '[[ "$1" == -u ]] || exit 2; p="${2//\\\\//}"; '
            f'[[ "$p" == C:/* ]] && echo "{self.c}/${{p#C:/}}"',
        )
        return self

    def runtime(
        self, studio: str, version: str, kind="x64/Microsoft.VC145.CRT", dlls=DLLS
    ):
        folder = self.c / studio / "VC" / "Redist" / "MSVC" / version / kind
        folder.mkdir(parents=True)
        for name in dlls:
            (folder / name).write_text(version)
        return folder

    def vswhere(self, text: str):
        installer = "Program Files (x86)/Microsoft Visual Studio/Installer"
        self.program(self.c / installer / "vswhere.exe", text)
        return self

    def find(self, **env):
        r = subprocess.run(
            [str(self.bin / "bash"), str(SCRIPT), "vc-runtime"],
            env={"PATH": str(self.bin), "HOME": os.environ["HOME"], **env},
            capture_output=True,
            text=True,
            timeout=30,
        )
        return r.returncode, r.stdout.strip(), r.stderr


@pytest.fixture
def windows(tmp_path):
    return Windows(tmp_path)


@pytest.mark.parametrize("translator", ["wslpath", "cygpath"])
@pytest.mark.parametrize(
    "studio",
    [
        "Program Files/Microsoft Visual Studio/18/Community",
        "Program Files (x86)/Microsoft Visual Studio/2022/BuildTools",
    ],
)
def test_finds_visual_studio_where_it_usually_is(windows, translator, studio):
    folder = windows.shell(translator).runtime(studio, "14.51.36231")
    assert windows.find() == (0, str(folder), "")


def test_finds_visual_studio_that_was_installed_elsewhere(windows):
    windows.shell("wslpath").vswhere(r"printf 'C:\\Dev Tools\\VS\r\n'")
    folder = windows.runtime("Dev Tools/VS", "14.44.35112", "x64/Microsoft.VC143.CRT")
    assert windows.find() == (0, str(folder), "")


def test_works_when_no_windows_program_can_be_started(windows):
    # WSL can be set up so that it can't start them.
    windows.shell("wslpath").vswhere("echo 'cannot execute binary file' >&2; exit 126")
    folder = windows.runtime("Program Files/Microsoft Visual Studio/18/Pro", "14.51.1")
    assert windows.find() == (0, str(folder), "")


def test_takes_the_newest_one_that_is_complete(windows):
    windows.shell("wslpath")
    vs = "Program Files/Microsoft Visual Studio"
    windows.runtime(f"{vs}/2022/Community", "14.9.30000", "x64/Microsoft.VC143.CRT")
    newest = windows.runtime(f"{vs}/18/Community", "14.51.36231")
    windows.runtime(f"{vs}/19/Community", "14.60.1", dlls=DLLS[:2])
    # Not for PCs, not allowed to be shipped, and not for this processor.
    windows.runtime(f"{vs}/18/Community", "14.61.1", "onecore/x64/Microsoft.VC145.CRT")
    windows.runtime(
        f"{vs}/18/Community", "14.61.2", "debug_nonredist/x64/Microsoft.VC145.DebugCRT"
    )
    windows.runtime(f"{vs}/18/Community", "14.61.3", "arm64/Microsoft.VC145.CRT")
    assert windows.find() == (0, str(newest), "")


def test_a_folder_that_was_given_is_used_or_refused(windows, tmp_path):
    windows.shell("wslpath").runtime(
        "Program Files/Microsoft Visual Studio/18/Pro", "14.51.1"
    )
    mine = tmp_path / "my runtime"
    mine.mkdir()
    (mine / DLLS[0]).touch()
    code, out, err = windows.find(VCRT_DIR=str(mine))
    assert (code, out) == (1, "")
    assert str(mine) in err and "vcruntime140.dll" in err
    for name in DLLS:
        (mine / name).touch()
    assert windows.find(VCRT_DIR=str(mine)) == (0, str(mine), "")


@pytest.mark.parametrize("translator", ["wslpath", None])
def test_says_what_to_install_when_there_is_none(windows, translator):
    if translator:
        windows.shell(translator)
    code, out, err = windows.find()
    assert (code, out) == (1, "")
    assert "Desktop development with C++" in err and "VCRT_DIR" in err


def test_the_build_looks_for_it_before_the_slow_steps():
    text = SCRIPT.read_text(encoding="utf-8")
    build = text[text.index("build_one() {") :]
    # The last "go build" is the one for targets with a downloaded engine.
    assert 0 < build.index("vc_runtime") < build.rindex("go build")
