"""Which maker's graphics card the installer finds (scripts/lib/common.sh)."""

import os
import subprocess
from pathlib import Path

import pytest

COMMON = Path(__file__).resolve().parents[3] / "scripts" / "lib" / "common.sh"
# As the real one: some thousand lines, and the maker stands near the top.
LONG = "echo 'Vendor: Intel(R) Corporation'; seq 200000"


def _vendor(tmp_path, tools, times=1):
    for name, does in tools.items():
        tool = tmp_path / name
        tool.write_text(f"#!/bin/bash\n{does}\n")
        tool.chmod(0o755)
    for name in ("nvidia-smi", "rocminfo", "clinfo"):
        if name not in tools:  # this computer may have a real one
            tool = tmp_path / name
            tool.write_text("#!/bin/bash\nexit 1\n")
            tool.chmod(0o755)
    code = (
        f"set -o pipefail; source '{COMMON}' >/dev/null;"
        f" for i in $(seq {times}); do detect_gpu_vendor; done"
    )
    r = subprocess.run(
        ["bash", "-c", code],
        capture_output=True,
        text=True,
        timeout=60,
        env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}"},
    )
    return set(r.stdout.split()), r.stderr


@pytest.mark.parametrize(
    "tools, vendor",
    [
        ({"nvidia-smi": "exit 0"}, "nvidia"),
        ({"rocminfo": "exit 0"}, "amd"),
        ({"clinfo": "echo 'Vendor: Somebody'"}, "other"),
        ({}, "none"),
    ],
)
def test_the_maker_of_the_card(tmp_path, tools, vendor):
    assert _vendor(tmp_path, tools)[0] == {vendor}


def test_an_intel_card_is_found_each_time(tmp_path):
    found, said = _vendor(tmp_path, {"clinfo": LONG}, times=25)
    assert found == {"intel"}, said
