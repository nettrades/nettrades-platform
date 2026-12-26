"""scripts/lib/compose-gpu.sh, and that the Launcher leaves Compose to it."""

import os
import re
import shutil
import stat
import subprocess
import textwrap

import pytest

from conftest import REPO

HELPER = REPO / "scripts" / "lib" / "compose-gpu.sh"


def _stub(tmp, name, body):
    p = tmp / name
    p.write_text("#!/bin/sh\n" + body)
    p.chmod(p.stat().st_mode | stat.S_IEXEC)


@pytest.fixture()
def env(tmp_path):
    """A project root with a SPACE in its path, plus stub docker/nvidia-smi."""
    root = tmp_path / "My Project"
    (root / "deploy" / "docker").mkdir(parents=True)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    log = tmp_path / "docker-argv.log"
    _stub(
        bindir,
        "docker",
        textwrap.dedent(f"""
        if [ "$1" = "info" ]; then echo "${{STUB_RUNTIMES:-{{\\"runc\\":{{}}}}}}"; exit 0; fi
        printf '%s\\n' "$@" > "{log}"
    """),
    )
    e = {
        "PATH": f"{bindir}:/usr/bin:/bin",
        "PROJECT_ROOT": str(root),
        "HOME": str(tmp_path),
    }
    return e, bindir, log, root


def _source(env, extra="", prefix="set -euo pipefail;"):
    script = f'{prefix} source "{HELPER}"; {extra}'
    return subprocess.run(
        ["bash", "-c", script], env=env, capture_output=True, text=True
    )


def _vars(r):
    return dict(line.split("=", 1) for line in r.stdout.splitlines() if "=" in line)


SHOW = (
    'echo "GPU=$NETTRADES_GPU"; echo "NGL=$LLAMA_N_GPU_LAYERS"; echo "CF=$COMPOSE_FILE"'
)


def test_cpu_when_no_nvidia_smi(env):
    e, *_ = env
    r = _source(e, SHOW)
    assert r.returncode == 0, r.stderr
    v = _vars(r)
    assert v["GPU"] == "0" and v["NGL"] == "0" and "gpu.yaml" not in v["CF"]


def test_cpu_when_driver_present_but_docker_has_no_nvidia_runtime(env):
    """The overlay's device reservation would make `compose up` fail here."""
    e, bindir, *_ = env
    _stub(bindir, "nvidia-smi", "exit 0\n")
    v = _vars(_source(e, SHOW))
    assert v["GPU"] == "0" and "gpu.yaml" not in v["CF"]


def test_gpu_overlay_when_driver_and_runtime_present(env):
    e, bindir, *_ = env
    _stub(bindir, "nvidia-smi", "exit 0\n")
    e = {**e, "STUB_RUNTIMES": '{"runc":{},"nvidia":{}}'}
    v = _vars(_source(e, SHOW))
    assert v["GPU"] == "1" and v["NGL"] == "99"
    assert v["CF"].endswith(
        "docker-compose.yaml:" + str(env[3]) + "/deploy/docker/docker-compose.gpu.yaml"
    )


def test_nvidia_smi_failing_means_cpu(env):
    e, bindir, *_ = env
    _stub(bindir, "nvidia-smi", "exit 9\n")
    e = {**e, "STUB_RUNTIMES": '{"nvidia":{}}'}
    assert _vars(_source(e, SHOW))["GPU"] == "0"


def test_works_under_set_u_without_DOCKER_CMD_or_log_info(env):
    """Regression: init-databases/check-health/destroy-rebuild died with
    'DOCKER_CMD: unbound variable' and 'log_info: command not found'."""
    e, *_ = env
    r = _source(e, "true", prefix="set -euo pipefail; unset DOCKER_CMD;")
    assert r.returncode == 0, r.stderr


def test_nettrades_compose_preserves_paths_with_spaces(env):
    e, bindir, log, root = env
    r = _source(e, "nettrades_compose up -d --no-deps llama-cpp")
    assert r.returncode == 0, r.stderr
    argv = log.read_text().splitlines()
    assert argv[0] == "compose"
    assert argv[1:3] == [
        "-f",
        str(root / "deploy/docker/docker-compose.yaml"),
    ]  # one intact argument
    assert argv[-4:] == ["up", "-d", "--no-deps", "llama-cpp"]


def test_respects_docker_cmd_with_sudo_style_prefix(env):
    e, bindir, log, root = env
    _stub(bindir, "sudo", f'exec "$@"\n')
    e = {**e, "DOCKER_CMD": "sudo docker"}
    r = _source(e, "nettrades_compose ps")
    assert r.returncode == 0, r.stderr
    assert log.read_text().splitlines()[0] == "compose"


# ---- scripts ----------------------------------------------------------------
SCRIPTS = sorted((REPO / "scripts").glob("*.sh"))


def test_gpu_detection_exists_only_in_the_shared_helper():
    """The 20-line detection block was once pasted into five scripts (three of which
    then crashed). Scripts must source lib/compose-gpu.sh instead of re-implementing it.
    """
    offenders = [
        p.name for p in SCRIPTS if "GPU detected (nvidia-smi OK)" in p.read_text()
    ]
    assert offenders == []


@pytest.mark.parametrize(
    "script",
    ["check-health", "phase-deploy", "phase-inference", "ensure-session-secret"],
)
def test_scripts_that_start_services_use_the_gpu_aware_compose(script):
    assert "lib/compose-gpu.sh" in (REPO / "scripts" / f"{script}.sh").read_text()


def test_scripts_using_docker_cmd_under_set_u_define_or_source_it():
    """check-health/destroy-rebuild/init-databases died with 'DOCKER_CMD: unbound
    variable' because they used it under `set -u` without defining or sourcing it."""
    import re

    bad = []
    for p in SCRIPTS:
        text = p.read_text()
        strict_u = re.search(r"^set -[a-z]*u", text, re.M)
        uses = re.search(r"\$\{?(DOCKER_CMD|COMPOSE_CMD)\b(?!:-)", text)
        defines = (
            re.search(r"^\s*(export\s+)?(DOCKER_CMD|COMPOSE_CMD)=", text, re.M)
            or re.search(r"\$\{(DOCKER_CMD|COMPOSE_CMD):[-=]", text)
            or "lib/common.sh" in text
            or "COMMON_SH" in text
            or "lib/compose-gpu.sh" in text
        )
        if strict_u and uses and not defines:
            bad.append(p.name)
    assert (
        bad == []
    ), f"use DOCKER_CMD/COMPOSE_CMD under set -u without defining it: {bad}"


@pytest.mark.parametrize("script", [p.name for p in SCRIPTS])
def test_every_script_parses(script):
    assert (
        subprocess.run(["bash", "-n", str(REPO / "scripts" / script)]).returncode == 0
    )


def test_no_script_defines_log_info_after_using_the_gpu_block():
    """init-databases.sh used log_info (line 56) before defining it (line 60)."""
    if shutil.which("shellcheck") is None:
        pytest.skip("shellcheck not installed")
    r = subprocess.run(
        [
            "shellcheck",
            "-S",
            "error",
            "-f",
            "gcc",
            "-e",
            "SC1090,SC1091",
            str(REPO / "scripts" / "init-databases.sh"),
        ],
        capture_output=True,
        text=True,
    )
    assert "SC2218" not in r.stdout, r.stdout


# ---- Launcher ---------------------------------------------------------------
def test_the_launcher_leaves_compose_to_the_platform():
    """scripts/compose.sh chooses the Compose files, with the one for the graphics
    card. The Launcher starts that script and never Docker itself, so the two can't
    choose differently."""
    launcher = REPO / "launcher"
    sources = [launcher / "main.js", *sorted((launcher / "main").glob("*.js"))]
    assert len(sources) > 15
    for path in [*sources, *sorted(launcher.glob("*.js"))]:
        code = path.read_text(encoding="utf-8")
        assert not re.search(
            r"""(spawn|exec|execFile)(Sync)?\(\s*['"]docker""", code
        ), path
        assert not re.search(r"""['"]compose['"]\s*,\s*['"]-f['"]""", code), path
    services = (launcher / "main" / "containers.js").read_text(encoding="utf-8")
    assert "inside(['bash', 'scripts/compose.sh', ...words])" in services


def test_phase_deploy_starts_the_stack_with_the_gpu_aware_wrapper():
    """phase-deploy overwrites $COMPOSE_FILE (a global assignment) after the helper is
    sourced, so a bare `docker compose up` only ever saw the base file and the GPU
    overlay was never applied by the installer."""
    import re

    text = (REPO / "scripts" / "phase-deploy.sh").read_text()
    assert re.search(r"^ *nettrades_compose up -d$", text, re.M)
    # The images are downloaded and built with the wrapper as well.
    assert re.search(r"^ *if ! nettrades_fetch_images; then$", text, re.M)
    lib = (REPO / "scripts" / "lib" / "compose-gpu.sh").read_text()
    fetch = lib[lib.index("nettrades_fetch_images() {") :].split("\n}\n")[0]
    assert fetch.count("nettrades_compose") == 2 and "docker compose" not in fetch
    bare = re.findall(r"^\s*docker compose (?:--profile \S+ )?up\b.*$", text, re.M)
    assert bare == [], bare


def test_exported_compose_file_is_clobbered_by_phase_deploy_so_the_wrapper_is_required():
    text = (REPO / "scripts" / "phase-deploy.sh").read_text()
    assert 'COMPOSE_FILE="$DEPLOY_DIR/docker-compose.yaml"' in text  # documents why
