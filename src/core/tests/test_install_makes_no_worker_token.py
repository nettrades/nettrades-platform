"""A Coordinator install creates no GPU-worker enrolment token.

configure-hub-for-spokes.sh makes a one-time enrolment token for one GPU
worker and writes it to a file. That is a step the operator takes when
adding a worker; an install never takes it on their behalf, so no token
exists, or lies in a file, until someone asks for one.
"""

from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
INSTALL_SCRIPTS = ["nettrades-setup.sh", "phase-inference.sh", "phase-deploy.sh"]


def _commands(path):
    """The script's lines, without comments and echoed text."""
    for line in path.read_text().splitlines():
        s = line.strip()
        if s.startswith("#") or s.startswith(("echo", "log_", "printf")):
            continue
        yield s


def test_no_install_script_runs_configure_hub_for_spokes():
    for name in INSTALL_SCRIPTS:
        runs = [
            ln
            for ln in _commands(REPO / "scripts" / name)
            if "configure-hub-for-spokes.sh" in ln
        ]
        assert runs == [], f"{name} runs it: {runs}"


def test_the_install_says_how_to_add_a_gpu_worker():
    text = (REPO / "scripts" / "nettrades-setup.sh").read_text()
    assert "./scripts/configure-hub-for-spokes.sh" in text
    assert "install-spoke.sh" in text
