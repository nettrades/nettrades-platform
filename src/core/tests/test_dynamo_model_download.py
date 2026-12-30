"""Phase 2 downloads the full weights of a model only for an engine that was
asked for (#319, #618): INFERENCE_ENGINE=vllm or dynamo, or --with-dynamo.
Otherwise llama.cpp answers, with its own much smaller file, on a graphics card
too (ADR-024). The download message names the sites actually tried, and each
method of download-model.sh prints the address it uses.
"""

import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
LIB = REPO / "scripts" / "lib" / "compose-gpu.sh"
DEPLOY = REPO / "scripts" / "phase-deploy.sh"
DOWNLOAD = REPO / "scripts" / "download-model.sh"


def _wanted(tmp_path, engine="auto", with_dynamo="false"):
    """nettrades_dynamo_model_wanted on a computer with an NVIDIA card."""
    f = tmp_path / "nvidia-smi"
    f.write_text("#!/bin/sh\nexit 0\n")
    f.chmod(0o755)
    proc = subprocess.run(
        [
            "/bin/bash",
            "-c",
            'source "$1"; nettrades_dynamo_model_wanted "$2" "$3"',
            "x",
            str(LIB),
            engine,
            with_dynamo,
        ],
        env={"PATH": f"{tmp_path}:/usr/bin:/bin", "HOME": str(tmp_path)},
        capture_output=True,
        text=True,
    )
    assert proc.returncode in (0, 1), proc.stderr
    return proc.returncode == 0


def _engine(asked):
    lib = REPO / "scripts" / "lib" / "gpu_detect.sh"
    return subprocess.run(
        [
            "/bin/bash",
            "-c",
            'source "$1"; select_inference_backend "$2"',
            "x",
            lib,
            asked,
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


@pytest.mark.parametrize("engine", ["", "auto", "llamacpp", "llama.cpp", "none"])
def test_llama_cpp_answers_and_nothing_more_is_downloaded(tmp_path, engine):
    """Also with an NVIDIA card: the overlay docker-compose.gpu.yaml uses it."""
    assert not _wanted(tmp_path, engine)
    assert _engine(engine) == "llamacpp"


@pytest.mark.parametrize("engine", ["vllm", "dynamo"])
def test_an_engine_that_was_asked_for(tmp_path, engine):
    assert _wanted(tmp_path, engine)
    assert _engine(engine) == engine


def test_the_option_downloads_the_full_weights(tmp_path):
    assert _wanted(tmp_path, "auto", "true")


def test_phase_deploy_asks_before_both_dynamo_steps():
    s = DEPLOY.read_text()
    # Both the download and the "model in place" check depend on it.
    assert (
        s.count(
            'nettrades_dynamo_model_wanted "${INFERENCE_ENGINE:-auto}" "${WITH_DYNAMO:-false}"'
        )
        == 2
    )
    assert "from ModelScope mirror" not in s
    assert "--with-dynamo)" in s
    setup = (REPO / "scripts" / "nettrades-setup.sh").read_text()
    assert "--with-dynamo)" in setup and "WITH_DYNAMO" in setup


def test_each_download_method_names_its_source():
    s = DOWNLOAD.read_text()
    hf = s[s.index("# METHOD 1: Git clone from ModelScope") :]
    hf = hf[: hf.index("# METHOD 4") if "# METHOD 4" in hf else len(hf)]
    assert 'echo "Source: $HF_MODELSCOPE_URL"' in hf
    assert 'echo "Source: https://www.modelscope.cn/models/$HF_REPO"' in hf
    assert 'echo "Source: https://huggingface.co/$HF_REPO"' in hf
