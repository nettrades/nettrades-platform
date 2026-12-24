"""A fresh Coordinator install writes .env before it deploys.

On a clean machine nettrades-setup.sh's phase 1 sets up the development
environment and marks phase 1 complete, but .env is written by
phase-env.sh. phase-deploy.sh ran phase-env.sh only when the phase 1 marker
was missing, so a fresh install stopped with ".env not found". It now calls
nettrades_ensure_env (scripts/lib/env-file.sh), which runs phase-env.sh
whenever .env is missing, whatever the markers say, and fails when .env is
still missing afterwards. The staging workflow's fresh install found this.
"""

import subprocess

from conftest import REPO

LIB = REPO / "scripts" / "lib" / "env-file.sh"


def _run(tmp_path, *, writes_env=True, env_exists=False, phase_env_rc=0):
    root = tmp_path / "proj"
    (root / "scripts").mkdir(parents=True)
    (root / "deploy" / "docker").mkdir(parents=True)
    (root / ".phase-1-complete").write_text("")
    if env_exists:
        (root / "deploy" / "docker" / ".env").write_text("KEPT=1\n")
    calls = tmp_path / "calls"
    body = f'echo called >> "{calls}"\n'
    if writes_env:
        body += 'echo "NEW=1" > "$PROJECT_ROOT/deploy/docker/.env"\n'
    body += f"exit {phase_env_rc}\n"
    (root / "scripts" / "phase-env.sh").write_text("#!/bin/bash\n" + body)
    r = subprocess.run(
        [
            "bash",
            "-c",
            f'source "{LIB}"; PROJECT_ROOT="{root}" nettrades_ensure_env "{root}"',
        ],
        capture_output=True,
        text=True,
        env={"PATH": "/usr/bin:/bin", "PROJECT_ROOT": str(root), "AUTO": "true"},
        timeout=30,
    )
    n = len(calls.read_text().splitlines()) if calls.exists() else 0
    return r, n, root


def test_missing_env_runs_phase_env_even_when_phase_1_is_marked_done(tmp_path):
    r, n, root = _run(tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    assert n == 1
    assert (root / "deploy" / "docker" / ".env").read_text() == "NEW=1\n"


def test_an_existing_env_is_left_alone(tmp_path):
    r, n, root = _run(tmp_path, env_exists=True)
    assert r.returncode == 0 and n == 0
    assert (root / "deploy" / "docker" / ".env").read_text() == "KEPT=1\n"


def test_fails_when_phase_env_fails_or_writes_nothing(tmp_path):
    r, n, _ = _run(tmp_path / "a", phase_env_rc=3)
    assert r.returncode != 0 and n == 1
    r, n, _ = _run(tmp_path / "b", writes_env=False)
    assert r.returncode != 0 and n == 1
    assert ".env" in (r.stdout + r.stderr)


def test_phase_deploy_uses_it_before_reading_env():
    text = (REPO / "scripts" / "phase-deploy.sh").read_text()
    use = text.index("nettrades_ensure_env")
    assert 'source "$SCRIPT_DIR/lib/env-file.sh"' in text
    assert use < text.index('log_error ".env not found. Please run Phase 1 first."')
    # The old condition that skipped it once phase 1 was marked done is gone.
    assert 'log_info "Phase 1 not completed. Running Phase 1 first..."' not in text


def test_phase_env_skips_only_when_env_exists():
    """phase-env.sh used to exit at the phase 1 marker alone, so the call
    above wrote nothing on a fresh install (found by the second staging
    run)."""
    text = (REPO / "scripts" / "phase-env.sh").read_text()
    lines = [l.strip() for l in text.splitlines()]
    assert "if phase_completed 1; then" not in lines
    assert (
        'if phase_completed 1 && [[ -f "$PROJECT_ROOT/deploy/docker/.env" ]]; then'
        in lines
    )


def _model_block():
    text = (REPO / "scripts" / "phase-env.sh").read_text()
    start = text.index('if [[ -n "${NETTRADES_MODEL:-}" ]]; then')
    end = text.index("\nfi\n", start) + 4
    return text[start:end]


def _run_model_block(tmp_path, model):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "MODEL_NAME=fanar-9b\nMODEL_FILE=Fanar-1-9B-Instruct.Q4_K_M.gguf\nOTHER=1\n"
    )
    script = "\n".join(
        [
            f'source "{REPO}/scripts/lib/common.sh"',
            'log_info() { echo "$*"; }',
            'log_error() { echo "$*" >&2; }',
            f'SCRIPT_DIR="{REPO}/scripts"',
            f'ENV_FILE="{env_file}"',
            _model_block(),
        ]
    )
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path)}
    if model is not None:
        env["NETTRADES_MODEL"] = model
    r = subprocess.run(
        ["bash", "-c", script], capture_output=True, text=True, env=env, timeout=30
    )
    return r, env_file.read_text()


def test_nettrades_model_sets_the_model_and_its_file(tmp_path):
    r, text = _run_model_block(tmp_path, "qwen3-0.6b")
    assert r.returncode == 0, r.stdout + r.stderr
    # safe_sed_replace quotes values; Compose reads them without the quotes.
    assert "MODEL_NAME='qwen3-0.6b'\n" in text
    assert "MODEL_FILE='Qwen3-0.6B-Q4_K_M.gguf'\n" in text
    assert "OTHER=1\n" in text


def test_without_nettrades_model_the_template_model_stands(tmp_path):
    r, text = _run_model_block(tmp_path, None)
    assert r.returncode == 0
    assert "MODEL_NAME=fanar-9b\n" in text


def test_an_unknown_model_stops_the_install(tmp_path):
    r, text = _run_model_block(tmp_path, "no-such-model")
    assert r.returncode == 1
    assert "no-such-model" in r.stderr
    assert "MODEL_NAME=fanar-9b\n" in text
