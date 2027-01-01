"""The first installation on a new computer runs to its end.

Phase 0 installs Docker and adds the person to the docker group. A group
joined now counts only from the next sign-in, so in the terminal that runs
the installation `docker` still answers "permission denied". Every later
phase calls docker: nettrades-setup.sh therefore starts them with the new
group (`run_phase`), and nobody has to sign in again or restart WSL first.

The commands that ask or change the computer are replaced by ones that
record their calls, as in test_setup_checks_options_first.py.
"""

from __future__ import annotations

import os
import shutil
import subprocess

import pytest

from conftest import REPO

SCRIPTS = REPO / "scripts"

# `sg GROUP -c COMMAND`: starts the command with the group, as the real one
# does. A file stands for "this process has the docker group".
SG = """#!/bin/bash
echo "sg $1" >> "$CALLS"
[[ "$1" == docker ]] && export HAS_DOCKER_GROUP=1
[[ "$2" == -c ]] && exec /bin/sh -c "$3"
"""
# docker answers only with the group (or as root, through sudo).
DOCKER = """#!/bin/bash
if [[ -z "${HAS_DOCKER_GROUP:-}" ]]; then
    echo "permission denied while trying to connect to the docker API" >&2
    exit 1
fi
[[ "$1" == info ]] || echo "docker $*" >> "$CALLS"
"""
# `id -nG` is this process, `id -nG USER` is the group file.
ID = """#!/bin/bash
case "$*" in
    -u) echo 1000 ;;
    -un) echo tester ;;
    -gn) echo tester ;;
    -nG) echo "tester sudo${HAS_DOCKER_GROUP:+ docker}" ;;
    "-nG tester") echo "tester sudo${IN_GROUP_FILE:+ docker}" ;;
    *) exec /usr/bin/id "$@" ;;
esac
"""
SUDO = """#!/bin/bash
echo "sudo $*" >> "$CALLS"
while [[ "$1" == -* ]]; do shift; done
[[ "$1" == docker ]] && { shift; HAS_DOCKER_GROUP=1 exec docker "$@"; }
exit 0
"""
RECORD = '#!/bin/bash\necho "%s HAS_DOCKER_GROUP=${HAS_DOCKER_GROUP:-} FORCE=$FORCE $*" >> "$CALLS"\n%s'


@pytest.fixture
def computer(tmp_path):
    # A folder with a space in its name: the group change must keep it whole.
    root = tmp_path / "my platform"
    shutil.copytree(
        SCRIPTS, root / "scripts", ignore=shutil.ignore_patterns("__pycache__")
    )
    (root / "deploy" / "docker").mkdir(parents=True)
    (root / "deploy" / "docker" / ".env.example").write_text("DOMAIN=example.org\n")
    calls = tmp_path / "calls"
    calls.write_text("")
    for p in root.glob("scripts/phase-*.sh"):
        # The deployment phase calls docker directly, as the real one does.
        docker = "docker network ls\n" if p.name == "phase-deploy.sh" else ""
        p.write_text(RECORD % (p.name, docker))
    stubs = tmp_path / "bin"
    stubs.mkdir()
    for name, text in {
        "sg": SG,
        "docker": DOCKER,
        "id": ID,
        "sudo": SUDO,
        "groups": "#!/bin/bash\nid -nG\n",
        "ip": "#!/bin/bash\n",
    }.items():
        (stubs / name).write_text(text)
        (stubs / name).chmod(0o755)

    def run(*args, stdin="", **extra):
        calls.write_text("")
        env = {k: v for k, v in os.environ.items() if k not in ("DOCKER_CMD", "FORCE")}
        env |= {"PATH": f"{stubs}:{env['PATH']}", "CALLS": str(calls)} | extra
        proc = subprocess.run(
            ["bash", str(root / "scripts" / "nettrades-setup.sh"), *args],
            cwd=root,
            env=env,
            input=stdin,
            capture_output=True,
            text=True,
            timeout=60,
        )
        return proc.returncode, proc.stdout + proc.stderr, calls.read_text()

    run.root, run.stubs, run.calls = root, stubs, calls
    return run


def test_the_phases_have_the_docker_group_the_person_just_got(computer):
    code, out, calls = computer("--phases=0,2,5", "--auto", IN_GROUP_FILE="1")
    assert code == 0, out + calls
    for phase in ("phase-deploy.sh", "phase-monitoring.sh"):
        line = next(c for c in calls.splitlines() if c.startswith(phase))
        assert "HAS_DOCKER_GROUP=1" in line, calls
        assert "FORCE=false" in line  # the settings go with it
    assert "docker network ls" in calls
    assert "permission denied" not in out


def test_files_keep_the_persons_own_group(computer):
    """`sg docker` alone makes docker the main group, and every file the
    installation writes would belong to it. A second `sg` puts the person's
    own group back; docker stays as an extra one."""
    _, _, calls = computer("--phases=2", "--auto", IN_GROUP_FILE="1")
    assert [c for c in calls.splitlines() if c.startswith("sg ")] == [
        "sg docker",
        "sg tester",
    ]


@pytest.mark.parametrize("case", ["has the group", "not in the group", "root"])
def test_nothing_changes_when_the_group_is_not_the_reason(computer, case):
    extra = {
        "has the group": {"HAS_DOCKER_GROUP": "1", "IN_GROUP_FILE": "1"},
        # No new rights for someone Docker isn't meant for: sg would ask for
        # a group password.
        "not in the group": {},
        "root": {"IN_GROUP_FILE": "1", "HAS_DOCKER_GROUP": "1"},
    }[case]
    code, _, calls = computer("--phases=5", "--auto", **extra)
    assert code == 0
    assert "phase-monitoring.sh" in calls
    assert "sg " not in calls


def test_missing_tools_are_installed_without_a_question(computer):
    """The installation goes on to install Docker, Node.js and more. Asking
    "Continue anyway?" about one small tool, with "no" as the default, only
    stops it."""
    # A PATH in which jq doesn't exist.
    tools = computer.root.parent / "tools"
    tools.mkdir()
    for folder in ("/usr/bin", "/bin"):
        for name in os.listdir(folder):
            if name != "jq" and not (tools / name).exists():
                (tools / name).symlink_to(f"{folder}/{name}")
    code, out, calls = computer(
        "--phases=5",
        HAS_DOCKER_GROUP="1",
        PATH=f"{computer.stubs}:{tools}",
    )
    assert "sudo apt-get install -y jq" in calls, out
    assert "Continue anyway" not in out
    assert code == 0, out


@pytest.mark.parametrize(
    "phases, script", [("0", "phase-system.sh"), ("2", "phase-deploy.sh")]
)
def test_a_phase_that_ends_without_a_word_is_not_taken_for_success(
    computer, phases, script
):
    """A program that is cut off ends with 141 and prints nothing. To a person
    the last line before it, a green one, looks like the end."""
    (computer.root / "scripts" / script).write_text("#!/bin/bash\nexit 141\n")
    code, out, calls = computer(f"--phases={phases},5", "--auto", HAS_DOCKER_GROUP="1")
    assert code == 141
    assert f"NOT finished: {script} stopped (exit code 141)" in out
    assert "run the same command again" in out
    assert "phase-monitoring.sh" not in calls  # nothing after it was started


# -----------------------------------------------------------------------------
# Phase 0: can a container use the graphics card?
# -----------------------------------------------------------------------------
def _gpu_check(computer, docker):
    (computer.stubs / "docker").write_text(docker)
    proc = subprocess.run(
        ["bash", "-c", "source scripts/lib/common.sh; nettrades_gpu_in_docker"],
        cwd=computer.root,
        env={k: v for k, v in os.environ.items() if k != "DOCKER_CMD"}
        | {
            "PATH": f"{computer.stubs}:{os.environ['PATH']}",
            "CALLS": str(computer.calls),
        },
        capture_output=True,
        text=True,
        timeout=30,
    )
    return proc.returncode, proc.stdout


def test_the_gpu_check_works_before_the_next_sign_in(computer):
    """Phase 0 has just added the person to the docker group: plain `docker`
    is refused, and that says nothing about the graphics card."""
    code, out = _gpu_check(computer, DOCKER)
    assert (code, out) == (0, "")
    assert "docker run --rm --gpus all" in computer.calls.read_text()


def test_the_gpu_check_shows_dockers_own_answer(computer):
    code, out = _gpu_check(
        computer,
        "#!/bin/bash\n[[ $1 == info ]] && exit 0\n"
        'for i in 1 2 3 4 5 6; do echo "line $i"; done\n'
        "echo 'could not select device driver \"\" with capabilities: [[gpu]]' >&2; exit 125\n",
    )
    assert code == 1
    assert "could not select device driver" in out
    assert "line 1" not in out  # the end of it, not a page


def test_phase_0_uses_the_check_and_leaves_a_working_docker_alone():
    text = (SCRIPTS / "phase-system.sh").read_text()
    assert "nettrades_gpu_in_docker" in text
    assert "docker run --rm --gpus" not in text
    # Restarting Docker stops every container: only when the runtime is new.
    known = text.index("Docker already knows the NVIDIA runtime")
    assert (
        known
        < text.index("nvidia-ctk runtime configure")
        < text.index("sudo systemctl restart docker ||")
    )
