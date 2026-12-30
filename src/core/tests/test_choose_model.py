"""The model that a new Coordinator starts with (#618).

scripts/choose-model.py has the rule of the Launcher (launcher/first-run.js) and
reads the same catalogue. The two are compared on many computers, so that what
the Launcher recommends today is what the installer takes.
"""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
SCRIPT = REPO / "scripts" / "choose-model.py"
PHASE_1 = REPO / "scripts" / "phase-env.sh"
COMPOSE = REPO / "deploy" / "docker" / "docker-compose.yaml"
CATALOGUE = json.loads((REPO / "launcher" / "model-catalog.json").read_text())
GB = 1000**3

# The graphics cards in MiB, the memory in MiB and the free room in bytes.
COMPUTERS = [
    (cards, ram, disk)
    for cards in ([], [4096], [8192], [12288], [16303], [24576], [16384] * 4)
    for ram in (2048, 4096, 7900, 15900, 32000, 64000, 128000, 512000)
    for disk in (1 * GB, 4 * GB, 20 * GB, 900 * GB)
]

LAUNCHER = """
const { recommend } = require(process.argv[1] + '/first-run');
const catalog = require(process.argv[1] + '/model-catalog.json');
const MIB = 1024 * 1024;
const names = JSON.parse(process.argv[2]).map(([cards, ram, disk]) => recommend({
    catalog,
    gpuResult: { gpus: cards.map((vram_total_mib) => ({ vendor: 'nvidia', vram_total_mib })) },
    totalRamBytes: ram * MIB, freeDiskBytes: disk,
}).entry.docker);
console.log(JSON.stringify(names));
"""


def _run(*args):
    done = subprocess.run(
        [sys.executable, str(SCRIPT), *map(str, args)],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout.split()


def _module():
    import importlib.util

    spec = importlib.util.spec_from_file_location("choose_model", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_installer_and_the_launcher_choose_the_same():
    node = shutil.which("node")
    assert node, "the Launcher's rule needs Node.js"
    done = subprocess.run(
        [node, "-e", LAUNCHER, str(REPO / "launcher"), json.dumps(COMPUTERS)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    module = _module()
    models = module.candidates()
    ours = [module.choose(models, *computer)[0]["docker"] for computer in COMPUTERS]
    differ = [
        (computer, theirs, mine)
        for computer, theirs, mine in zip(COMPUTERS, json.loads(done.stdout), ours)
        if theirs != mine
    ]
    assert not differ
    # The computers of this test differ enough to tell the models apart.
    assert len(set(ours)) >= 6


def test_what_the_other_services_need_is_taken_off():
    alone = _run("--ram", 16000, "--disk", 900 * GB)
    server = _run("--ram", 16000, "--disk", 900 * GB, "--reserve-ram", 6144)
    assert int(server[2]) < int(alone[2])


def test_the_size_of_a_model():
    for model in CATALOGUE:
        assert _run("--size", model["docker"]) == [str(model["approx_size_bytes"])]
    assert _run("--size", "a-model-of-somebody") == []


def test_compose_and_the_template_name_the_same_model():
    """Without a choice in .env, everything means the same model."""
    text = (
        COMPOSE.read_text() + COMPOSE.with_name("docker-compose.gpu.yaml").read_text()
    )
    names = set(re.findall(r"\$\{MODEL_NAME:-([^}]+)\}", text))
    files = set(re.findall(r"\$\{MODEL_FILE:-([^}]+)\}", text))
    sizes = set(re.findall(r"\$\{MODEL_SIZE_BYTES:-([^}]+)\}", text))
    (entry,) = [m for m in CATALOGUE if m["docker"] in names]
    assert names == {entry["docker"]}
    assert files == {entry["filename"]}
    assert sizes == {str(entry["approx_size_bytes"])}
    template = COMPOSE.with_name(".env.example").read_text()
    assert "\nMODEL_NAME=\n" in template and "\nMODEL_FILE=\n" in template
    assert f"\nMODEL_SIZE_BYTES={entry['approx_size_bytes']}\n" in template


def _phase_1(tmp_path, old=None, **env):
    """The part of Phase 1 that writes the model, for the .env it made."""
    text = PHASE_1.read_text()
    start = text.index("for name in MODEL_NAME MODEL_FILE MODEL_SIZE_BYTES ")
    end = text.index("\nfi\n", text.index("model_bytes=", start)) + 4
    new = tmp_path / ".env.new"
    new.write_text(
        "MODEL_NAME=\nMODEL_FILE=\nMODEL_SIZE_BYTES=1\nOTHER=1\n"
        "ASR_MODEL_FILE=\nASR_PROJECTOR_FILE=\n"
    )
    if old is not None:
        (tmp_path / ".env").write_text(old)
    script = "\n".join(
        [
            "set -euo pipefail",
            f'source "{REPO}/scripts/lib/common.sh"',
            'log_info() { echo "$*"; }',
            'log_error() { echo "$*" >&2; }',
            f'SCRIPT_DIR="{REPO}/scripts"',
            f'ENV_FILE="{tmp_path}/.env"',
            f'NEW_ENV="{new}"',
            text[start:end],
        ]
    )
    done = subprocess.run(
        ["bash", "-c", script],
        capture_output=True,
        text=True,
        timeout=60,
        env={"PATH": os.environ["PATH"], "HOME": str(tmp_path), **env},
    )
    assert done.returncode == 0, done.stdout + done.stderr
    lines = (line.partition("=") for line in new.read_text().splitlines())
    return {name: value.strip("'") for name, _, value in lines}


def test_a_new_installation_gets_a_model_of_the_catalogue(tmp_path):
    env = _phase_1(tmp_path)
    (entry,) = [m for m in CATALOGUE if m["docker"] == env["MODEL_NAME"]]
    assert env["MODEL_FILE"] == entry["filename"]
    assert env["MODEL_SIZE_BYTES"] == str(entry["approx_size_bytes"])
    assert env["OTHER"] == "1"


def test_new_secrets_keep_the_model(tmp_path):
    """--regenerate-secrets makes a new .env, and the chosen model stays."""
    old = "MODEL_NAME='my-model'\nMODEL_FILE=my.gguf\nMODEL_SIZE_BYTES=7\n"
    old += "ASR_MODEL_FILE=a/b.gguf\nASR_PROJECTOR_FILE=a/c.gguf\n"  # speech (#779)
    env = _phase_1(tmp_path, old)
    assert (env["ASR_MODEL_FILE"], env["ASR_PROJECTOR_FILE"]) == (
        "a/b.gguf",
        "a/c.gguf",
    )
    assert [env[n] for n in ("MODEL_NAME", "MODEL_FILE", "MODEL_SIZE_BYTES")] == [
        "my-model",
        "my.gguf",
        "7",
    ]


def test_vllm_starts_with_a_model_that_it_knows(tmp_path):
    env = _phase_1(tmp_path, INFERENCE_ENGINE="vllm")
    assert env["MODEL_NAME"] == "deepseek-7b"
