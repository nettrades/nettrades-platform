"""Phase 2 downloads the Dynamo (vLLM) model only where it can run (#319).

Without an NVIDIA GPU the download (several GB) is skipped, with a message
that says so and how to force it; INFERENCE_ENGINE=dynamo or --with-dynamo
force it. The download message names the sites actually tried, and each
method of download-model.sh prints the address it uses.
"""

import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
LIB = REPO / "scripts" / "lib" / "compose-gpu.sh"
DEPLOY = REPO / "scripts" / "phase-deploy.sh"
DOWNLOAD = REPO / "scripts" / "download-model.sh"


def _wanted(tmp_path, nvidia: bool, engine="auto", with_dynamo="false"):
    """Run nettrades_dynamo_model_wanted with or without a working
    nvidia-smi on PATH; return (wanted, output)."""
    bin_ = tmp_path / ("gpu" if nvidia else "nogpu")
    bin_.mkdir(exist_ok=True)
    if nvidia:
        f = bin_ / "nvidia-smi"
        f.write_text("#!/bin/sh\nexit 0\n")
        f.chmod(0o755)
    # Only the stub folder and the basic tools: no real nvidia-smi.
    path = "%s:/usr/bin:/bin" % bin_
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
        env={"PATH": path, "HOME": str(tmp_path)},
        capture_output=True,
        text=True,
    )
    return proc.returncode == 0, proc.stdout + proc.stderr


def test_no_nvidia_gpu_no_download(tmp_path):
    if Path("/usr/bin/nvidia-smi").exists() or Path("/bin/nvidia-smi").exists():
        pytest.skip("this machine has nvidia-smi in /usr/bin")
    wanted, out = _wanted(tmp_path, nvidia=False)
    assert not wanted
    assert "No NVIDIA GPU" in out and "--with-dynamo" in out


def test_nvidia_gpu_downloads(tmp_path):
    assert _wanted(tmp_path, nvidia=True)[0]


@pytest.mark.parametrize("engine, with_dynamo", [("dynamo", "false"), ("auto", "true")])
def test_forced_without_a_gpu(tmp_path, engine, with_dynamo):
    if Path("/usr/bin/nvidia-smi").exists():
        pytest.skip("this machine has nvidia-smi in /usr/bin")
    assert _wanted(tmp_path, nvidia=False, engine=engine, with_dynamo=with_dynamo)[0]


@pytest.mark.parametrize("engine", ["llamacpp", "llama.cpp", "none"])
def test_another_engine_never_downloads(tmp_path, engine):
    assert not _wanted(tmp_path, nvidia=True, engine=engine)[0]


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
