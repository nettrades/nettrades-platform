"""scripts/configure-hub-for-spokes.sh accepts --ttl from 60 to 86400 seconds
only, and refuses anything else before it reads the Coordinator's settings.
"""

import subprocess

import pytest

from conftest import REPO

SCRIPT = REPO / "scripts" / "configure-hub-for-spokes.sh"


def _run(tmp_path, ttl):
    return subprocess.run(
        ["bash", str(SCRIPT), f"--ttl={ttl}", f"--out={tmp_path / 'token.txt'}"],
        capture_output=True,
        text=True,
        timeout=30,
    )


@pytest.mark.parametrize("ttl", ["10", "59", "86401", "100000", "abc", "", "6O"])
def test_a_ttl_outside_the_range_is_refused(tmp_path, ttl):
    r = _run(tmp_path, ttl)
    assert r.returncode != 0
    assert "--ttl must be 60 to 86400 seconds." in r.stdout + r.stderr
    assert not (tmp_path / "token.txt").exists()


@pytest.mark.parametrize("ttl", ["60", "600", "86400"])
def test_a_ttl_in_the_range_passes_the_check(tmp_path, ttl):
    r = _run(tmp_path, ttl)
    assert "--ttl must be" not in r.stdout + r.stderr
