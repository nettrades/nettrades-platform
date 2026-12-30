"""A service gets the settings that the installer writes.

Docker Compose reads .env when it makes a container. "docker compose restart"
starts the old container again, with the settings from before.
"""

import os
import re
import shutil
import subprocess

from conftest import REPO

SCRIPTS = sorted((REPO / "scripts").glob("**/*.sh"))
# Its settings are in files that it reads at each start, not in .env
READS_FILES = {"traefik"}


def _commands(path):
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.lstrip().startswith("#"):
            yield line


def test_phase_2_makes_a_new_container_for_the_engine_it_chose():
    text = "\n".join(_commands(REPO / "scripts" / "phase-deploy.sh"))
    after = text[text.index('"LLM_BASE_URL" "$LLM_BASE_URL"') :]
    exported = after.index("export LLM_BASE_URL OPENAI_API_KEY DYNAMO_API_KEY")
    assert exported < after.index("nettrades_compose up -d --no-deps langgraph-server")


# The value that Compose would give to the container: one of the environment
# comes before the one in .env.
DOCKER = """#!/bin/bash
case "$*" in
    info*) echo "{}" ;;
    *" up "*langgraph-server*)
        address="${LLM_BASE_URL:-$(sed -n 's/^LLM_BASE_URL=//p' "$ENV_FILE")}"
        echo "$address" >> "$GIVEN" ;;
esac
"""


def test_phase_6_gives_the_coordinator_the_engine_it_chose(tmp_path):
    shutil.copytree(REPO / "scripts", tmp_path / "scripts")
    env = tmp_path / "deploy" / "docker" / ".env"
    env.parent.mkdir(parents=True)
    shutil.copy(REPO / "deploy" / "docker" / "catalogue.json", env.parent)
    old = "http://dynamo:8000/v1"
    env.write_text(f"LLM_BASE_URL={old}\nCOMPOSE_PROFILES=models\n")
    bin_, given = tmp_path / "bin", tmp_path / "given"
    bin_.mkdir()
    for name, text in {
        "docker": DOCKER,
        "sudo": '#!/bin/bash\nexec "$@"\n',
        "nvidia-smi": "#!/bin/bash\nexit 1\n",
    }.items():
        (bin_ / name).write_text(text)
        (bin_ / name).chmod(0o755)
    r = subprocess.run(
        ["bash", str(tmp_path / "scripts" / "phase-inference.sh")],
        env={
            **os.environ,
            "PATH": f"{bin_}:{os.environ['PATH']}",
            "LLM_BASE_URL": old,  # nettrades-setup.sh has read .env before
            "ENV_FILE": str(env),
            "GIVEN": str(given),
        },
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    new = "http://llama-cpp:8080/v1"
    assert given.read_text().split() == [new]
    assert f"LLM_BASE_URL={new}" in env.read_text()


def test_no_script_restarts_a_service_to_give_it_new_settings():
    found = [
        f"{path.name}: {line.strip()}"
        for path in SCRIPTS
        for line in _commands(path)
        if (m := re.search(r"compose restart ([\w-]+)", line))
        and m.group(1) not in READS_FILES | {"dynamo"}
    ]
    assert found == []


def test_a_new_installation_begins_with_the_engine_that_every_computer_has():
    text = (REPO / "deploy/docker/.env.example").read_text(encoding="utf-8")
    assert re.search(r"^LLM_BASE_URL=http://llama-cpp:8080/v1$", text, re.MULTILINE)
