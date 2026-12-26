"""detect.py, ROS2Tools and a no-undefined-names gate."""

import importlib.util
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import REPO


# ---- scripts/lib/detect.py -------------------------------------------------
def test_detect_software_survives_llama_server_on_path(tmp_path, monkeypatch):
    """Was NameError: _run, i.e. detection crashed on exactly the machines that
    already had llama.cpp installed."""
    fake = tmp_path / "llama-server"
    fake.write_text("#!/bin/sh\necho 'llama-server version 42'\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    lib = REPO / "scripts" / "lib"
    monkeypatch.syspath_prepend(str(lib))
    spec = importlib.util.spec_from_file_location(
        "detect_under_test", lib / "detect.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    info = mod._detect_software()
    assert info["llama_cpp_version"].startswith("llama-server version")


def test_run_helper_never_raises(tmp_path, monkeypatch):
    lib = REPO / "scripts" / "lib"
    monkeypatch.syspath_prepend(str(lib))
    spec = importlib.util.spec_from_file_location(
        "detect_under_test2", lib / "detect.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    # upstream's helper returns "" (falsy) on failure; never raises
    assert not mod._run(["/nonexistent/binary"])
    assert not mod._run(["sleep", "5"], timeout=1)


# ---- ROS2Tools -------------------------------------------------------------
def test_ros2_tools_uses_injected_sink():
    from tools.ros2_tools import ROS2Tools

    got = []
    ROS2Tools(got.append).collect_robot_data("/cmd_vel", {"success": 1.0, "lat": 3})
    ep = got[0]
    assert ep["source"] == "ros2" and ep["is_qualified"] is True
    assert ep["context_data"]["topic"] == "/cmd_vel"
    assert "T" in ep["context_data"]["timestamp"]


# ---- repo-wide gate: no undefined names (each is a latent NameError) -------
def test_no_undefined_names_in_first_party_code():
    ruff = subprocess.run(
        [sys.executable, "-m", "ruff", "--version"], capture_output=True
    )
    if ruff.returncode != 0:
        pytest.skip("ruff not installed")
    r = subprocess.run(
        [
            sys.executable,
            "-m",
            "ruff",
            "check",
            "--select",
            "F821,E9",
            "src",
            "odoo-modules",
            "scripts",
            "--output-format",
            "concise",
        ],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert r.returncode == 0, r.stdout
