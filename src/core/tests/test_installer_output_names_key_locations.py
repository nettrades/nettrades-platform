"""Installer output says where a key is kept, and never shows the key.

deploy-v100-vllm.sh generates the vLLM API key when none is given: the key
goes to a private file (mode 600) and the output names the file.
phase-monitoring.sh names the setting that holds Grafana's password.
"""

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
PRINTS = re.compile(r"^\s*(echo|printf|log_\w+)\b")


def _printed_lines(name):
    text = (REPO / "scripts" / name).read_text()
    return [ln for ln in text.splitlines() if PRINTS.match(ln)]


def test_the_vllm_install_never_prints_its_api_key():
    leaks = [
        ln
        for ln in _printed_lines("deploy-v100-vllm.sh")
        if "DYNAMO_API_KEY" in ln and "$DYNAMO_API_KEY" in ln
    ]
    assert leaks == []


def test_a_generated_vllm_key_is_kept_in_a_private_file():
    text = (REPO / "scripts" / "deploy-v100-vllm.sh").read_text()
    assert 'KEY_FILE="${DYNAMO_API_KEY_FILE:-$HOME/.nettrades/dynamo-api-key}"' in text
    assert "umask 077" in text


def test_the_vllm_key_is_on_no_command_line():
    """Neither docker run nor curl gets the key as an argument: every local
    user can read a process's arguments."""
    text = (REPO / "scripts" / "deploy-v100-vllm.sh").read_text()
    assert '--api-key "$DYNAMO_API_KEY"' not in text
    assert '-H "Authorization: Bearer $DYNAMO_API_KEY"' not in text
    assert 'VLLM_API_KEY="$DYNAMO_API_KEY" docker run' in text


def test_the_monitoring_summary_names_grafanas_password_setting():
    lines = " ".join(_printed_lines("phase-monitoring.sh"))
    assert "admin/admin" not in lines
    assert "GRAFANA_PASSWORD" in lines
