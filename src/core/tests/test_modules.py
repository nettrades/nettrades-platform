"""The optional parts of a Coordinator (#589).

deploy/docker/catalogue.json says what there is, Compose profiles carry it,
and scripts/modules.py turns parts on and off. The first tests hold the three
together: a service that no module owns, or a module without a service, would
be offered and not work. The others run modules.py against a Docker that
writes down what it was asked.
"""

import json
import os
import re
import shutil
import subprocess
import sys

import pytest
import yaml

import embeddings
import placement
import platform_modules
from conftest import REPO

DOCKER = REPO / "deploy" / "docker"
CATALOGUE = json.loads((DOCKER / "catalogue.json").read_text(encoding="utf-8"))
MODULES = {m["id"]: m for m in CATALOGUE["modules"]}
SERVICES = yaml.safe_load((DOCKER / "docker-compose.yaml").read_text())["services"]
AT_FIRST = [name for name, m in MODULES.items() if m["default"]]
# A test engine that an administrator starts by hand (docker-compose.yaml).
NO_MODULE = {"dynamo"}


# ── The catalogue, the services and the installer say the same ──────────────
def test_every_optional_service_belongs_to_the_module_of_its_profile():
    by_profile = {}
    for name, service in SERVICES.items():
        for profile in service.get("profiles", []):
            if profile not in NO_MODULE:
                by_profile.setdefault(profile, set()).add(name)
    assert by_profile == {n: set(m["services"]) for n, m in MODULES.items()}


def test_no_service_needs_a_module_that_can_be_off():
    """Compose refuses to start a service whose dependency is left out."""
    for name, service in SERVICES.items():
        for other in service.get("depends_on", []):
            optional = set(SERVICES[other].get("profiles", []))
            assert optional <= set(service.get("profiles", [])), (name, other)


def test_the_first_choice_is_the_same_everywhere():
    names = ",".join(AT_FIRST)
    example = (DOCKER / ".env.example").read_text(encoding="utf-8")
    assert f"\nCOMPOSE_PROFILES={names}\n" in example
    for reader in ("langgraph-server", "nettrades-ui"):
        line = f"NETTRADES_MODULES=${{COMPOSE_PROFILES-{names}}}"
        assert line in SERVICES[reader]["environment"]


def test_every_setup_is_one_that_the_installer_knows():
    setup = (REPO / "scripts" / "nettrades-setup.sh").read_text(encoding="utf-8")
    offered = setup.split("check_options() {", 1)[1].split("esac", 1)[0]
    for entry in CATALOGUE["setups"]:
        assert set(entry.get("modules", [])) <= set(MODULES), entry["id"]
        if "profile" in entry:
            word = re.escape(entry["profile"])
            assert re.search(rf"(^|[ |]){word}( \||\))", offered, re.M), entry["id"]


def test_a_planned_part_says_where_it_stands_and_cannot_be_installed():
    for entry in CATALOGUE["planned"]:
        assert "issue" in entry or "decision" in entry
        assert not {"profile", "services", "modules"} & set(entry)


def test_every_page_that_is_named_exists():
    for entry in CATALOGUE["setups"] + CATALOGUE["modules"]:
        assert (REPO / entry["docs"]).is_file(), entry["id"]


# ── modules.py ──────────────────────────────────────────────────────────────
FAKE = """#!/bin/bash
[[ "$1" == compose ]] || {{ [[ "$1" == info ]] && echo /; exit 0; }}
while [[ "$2" == -f || "$2" == --project-directory ]]; do set -- "$1" "${{@:4}}"; done
shift
echo "$* [$(grep ^COMPOSE_PROFILES= {env} | cut -d= -f2)]" >> {log}
case "$*" in
  *" ps "*) cat {ps} ;;
  *" up "*|up*) [[ ! -f {broken} ]] ;;
esac
"""


@pytest.fixture
def here(tmp_path, monkeypatch):
    """An installation with a Docker that only takes notes."""
    root = tmp_path / "platform"
    docker = root / "deploy" / "docker"
    docker.mkdir(parents=True)
    (root / "scripts" / "lib").mkdir(parents=True)
    for name in ("modules.py", "compose.sh", "lib/compose-gpu.sh"):
        shutil.copy(REPO / "scripts" / name, root / "scripts" / name)
    for name in ("catalogue.json", "docker-compose.yaml", "speech-models.json"):
        shutil.copy(DOCKER / name, docker / name)
    download = root / "scripts" / "download-model.sh"
    download.write_text(
        f'echo "$*" >> {tmp_path}/downloads\n[ ! -f {tmp_path}/offline ]\n'
    )
    env = docker / ".env"
    env.write_text(
        f"SECRET=stays\nCOMPOSE_PROFILES={','.join(AT_FIRST)}\nMODEL_NAME='small'\n"
        "NETTRADES_FILE_SCANNER=\nLAST='line'"
    )
    env.chmod(0o600)
    programs = tmp_path / "bin"
    programs.mkdir()
    fake = programs / "docker"
    fake.write_text(
        FAKE.format(
            log=tmp_path / "log",
            env=env,
            ps=tmp_path / "ps",
            broken=tmp_path / "broken",
        )
    )
    fake.chmod(0o755)
    (tmp_path / "ps").write_text("")
    (tmp_path / "log").write_text("")
    monkeypatch.setenv("PATH", f"{programs}:{os.environ['PATH']}")
    monkeypatch.delenv("COMPOSE_PROFILES", raising=False)

    class Here:
        file = env
        temp = tmp_path

        def run(self, *arguments):
            command = [sys.executable, str(root / "scripts" / "modules.py")]
            return subprocess.run(
                [*command, *arguments], capture_output=True, text=True, timeout=60
            )

        def asked(self):
            """What Docker was asked to change, without the questions."""
            lines = (tmp_path / "log").read_text().splitlines()
            return [line for line in lines if " ps " not in f" {line} "]

        def line(self, key):
            return re.findall(rf"^{key}=(.*)$", env.read_text(), re.M)

    return Here()


def running(here, *services):
    rows = [{"Service": s, "State": "running", "Health": ""} for s in services]
    (here.temp / "ps").write_text("\n".join(json.dumps(r) for r in rows))


def test_the_list_says_what_is_on_and_whether_it_runs(here):
    running(here, "llama-cpp", "asr")
    done = here.run("--json")
    rows = {r["id"]: r for r in json.loads(done.stdout)}
    assert rows["models"]["state"] == "running"
    assert rows["speech"]["state"] == "stopped"  # only one of its two services
    assert rows["scanner"]["state"] == "off" and not rows["scanner"]["on"]
    text = here.run().stdout
    assert "Uploaded files aren't scanned." in text


def test_removing_stops_the_services_after_the_others_know(here):
    done = here.run("remove", "speech")
    assert done.returncode == 0, done.stderr
    assert "The data is kept" in done.stdout
    left = "models,documents,monitoring,cluster"
    assert here.line("COMPOSE_PROFILES") == [left]
    first, second = here.asked()
    # It waits until they answer again.
    assert first.startswith("up --detach --wait --wait-timeout=")
    assert "--no-deps langgraph-server nettrades-ui" in first
    assert second == f"--profile * rm --stop --force asr llama-asr [{left}]"
    assert "volumes" not in second and "-v" not in second


def test_a_module_is_used_only_after_it_works(here):
    done = here.run("add", "scanner", "--anyway")
    assert done.returncode == 0, done.stderr
    before, after = here.asked()
    # The first command still sees the old choice: nobody uses it yet.
    assert "--wait" in before and " clamav [" in before
    assert "scanner]" not in before
    assert "scanner]" in after and "langgraph-server" in after
    assert here.line("NETTRADES_FILE_SCANNER") == ["clamav:3310"]

    here.run("remove", "scanner")
    assert here.line("NETTRADES_FILE_SCANNER") == [""]


def test_a_module_that_does_not_start_is_off_again(here):
    text = here.file.read_text()
    (here.temp / "broken").touch()
    done = here.run("add", "scanner", "--anyway")
    assert done.returncode == 1 and "off again" in done.stderr
    assert here.file.read_text() == text
    assert here.asked()[-1].startswith("--profile * rm --stop --force clamav")


def test_cancelling_leaves_the_module_off(here):
    """Ctrl+C while the services start: docker and this script both get it."""
    (here.temp / "bin" / "docker").rename(here.temp / "bin" / "docker-notes")
    fake = here.temp / "bin" / "docker"
    fake.write_text(f"""#!/bin/bash
case " $* " in *" up "*)
    [ -f {here.temp}/once ] || {{ touch {here.temp}/once; kill -INT $PPID; sleep 5; }} ;;
esac
exec docker-notes "$@"
""")
    fake.chmod(0o755)
    # compose.sh stands between the two in a real call; here it is left out.
    (here.file.parents[2] / "scripts" / "compose.sh").write_text(
        'cd "$(dirname "$0")/../deploy/docker" && exec docker compose "$@"\n'
    )
    done = here.run("add", "scanner")
    assert done.returncode == 1 and "Stopped. It is off again." in done.stderr
    assert "Traceback" not in done.stderr
    assert here.line("COMPOSE_PROFILES") == [",".join(AT_FIRST)]
    assert " rm --stop --force clamav" in here.asked()[-1]


def test_adding_twice_repairs_and_changes_nothing(here):
    text = here.file.read_text()
    assert here.run("add", "speech").returncode == 0
    assert here.run("add", "speech").returncode == 0
    assert here.file.read_text() == text


def test_the_model_of_a_module_is_downloaded_first(here):
    here.run("remove", "models")
    (here.temp / "log").write_text("")
    (here.temp / "offline").touch()
    done = here.run("add", "models", "--anyway")
    assert done.returncode == 1 and "couldn't be downloaded" in done.stderr
    assert here.asked() == []
    (here.temp / "offline").unlink()
    assert here.run("add", "models", "--anyway").returncode == 0
    assert "--model small --format gguf" in (here.temp / "downloads").read_text()


SPEECH = json.loads((DOCKER / "speech-models.json").read_text(encoding="utf-8"))


def test_the_speech_model_of_env_is_downloaded(here):
    """At first the one of docker-compose.yaml; nothing for files of one's own."""
    fetched = here.temp / "downloads"
    assert here.run("fetch", "speech").returncode == 0
    assert f"--model {SPEECH[0]['id']} --format gguf" in fetched.read_text()
    last = SPEECH[-1]
    text = here.file.read_text() + (
        f"\nASR_MODEL_FILE={last['id']}/{last['model']['filename']}"
        f"\nASR_PROJECTOR_FILE={last['id']}/{last['projector']['filename']}\n"
    )
    here.file.write_text(text)
    assert here.run("fetch", "speech").returncode == 0
    assert f"--model {last['id']} " in fetched.read_text().splitlines()[-1]
    fetched.unlink()
    here.file.write_text(text + "ASR_MODEL_FILE=mine/own.gguf\n")
    assert here.run("fetch", "speech").returncode == 0 and not fetched.exists()
    (here.temp / "offline").touch()
    here.file.write_text(text)
    assert "couldn't be downloaded" in here.run("fetch", "speech").stderr


def test_the_speech_models_are_pinned_and_the_first_one_is_there_at_first():
    compose = (DOCKER / "docker-compose.yaml").read_text(encoding="utf-8")
    first = SPEECH[0]
    for key, kind in (("ASR_MODEL_FILE", "model"), ("ASR_PROJECTOR_FILE", "projector")):
        assert f"${{{key}:-{first['id']}/{first[kind]['filename']}}}" in compose
    assert len({m["id"] for m in SPEECH}) == len(SPEECH) >= 2
    chats = json.loads((REPO / "launcher/model-catalog.json").read_text())
    assert not {m["id"] for m in SPEECH} & {m["id"] for m in chats}
    for m in SPEECH:
        assert re.fullmatch(r"[a-z0-9.-]+", m["id"]) and m["licence"] and m["languages"]
        assert "huggingface" in m["commits"]
        for commit in m["commits"].values():
            assert re.fullmatch(r"[0-9a-f]{40}", commit)
        for kind in ("model", "projector"):
            assert re.fullmatch(r"[\w.-]+\.gguf", m[kind]["filename"])
            assert re.fullmatch(r"[0-9a-f]{64}", m[kind]["sha256"]) and m[kind]["bytes"]


def test_env_keeps_everything_else(here):
    here.run("remove", "cluster")
    text = here.file.read_text()
    assert text.startswith("SECRET=stays\n") and "LAST='line'" in text
    assert here.file.stat().st_mode & 0o777 == 0o600
    assert not list(here.file.parent.glob(".env.*"))


def test_a_scanner_of_the_administrator_stays(here):
    text = here.file.read_text()
    own = "NETTRADES_FILE_SCANNER=scan.example:3310\n"
    here.file.write_text(text.replace("NETTRADES_FILE_SCANNER=\n", own))
    here.run("add", "scanner", "--anyway")
    here.run("remove", "scanner")
    assert here.line("NETTRADES_FILE_SCANNER") == ["scan.example:3310"]


def test_a_profile_that_is_no_module_stays(here):
    here.file.write_text("COMPOSE_PROFILES=models,dynamo\n")
    here.run("remove", "models")
    assert here.line("COMPOSE_PROFILES") == ["dynamo"]


def test_an_installation_from_before_keeps_what_it_runs(here):
    here.file.write_text("SECRET=stays\n")
    assert here.run("profiles").stdout.strip() == ",".join(AT_FIRST)
    # Every command of the scripts sees them, also before .env has the line.
    lib = here.file.parents[2] / "scripts" / "lib" / "compose-gpu.sh"
    shell = f'source {lib} >/dev/null; echo "$COMPOSE_PROFILES"'
    done = subprocess.run(["bash", "-c", shell], capture_output=True, text=True)
    assert done.stdout.strip() == ",".join(AT_FIRST)


def test_all_of_them_can_be_off(here):
    assert here.run("choose", "").returncode == 0
    assert here.line("COMPOSE_PROFILES") == [""]
    assert here.run("profiles").stdout.strip() == ""
    assert here.run("services").stdout.strip() == ""
    assert here.run("is-on", "models").returncode == 1


@pytest.mark.parametrize(
    ("name", "says"),
    [("kubernetes", "is planned"), ("nothing", "There are: models"), ("--x", "usage")],
)
def test_what_does_not_exist_is_refused(here, name, says):
    text = here.file.read_text()
    done = here.run("add", name)
    assert done.returncode and says in done.stderr
    assert here.file.read_text() == text and here.asked() == []


def test_a_computer_that_is_too_small_says_so(here):
    path = here.file.parent / "catalogue.json"
    data = json.loads(path.read_text())
    data["modules"][-1]["needs"] = {"memory_gb": 100000}
    path.write_text(json.dumps(data))
    done = here.run("add", "scanner")
    assert done.returncode == 1 and "100000 GB of memory" in done.stderr
    assert here.asked() == []


def test_two_changes_at_the_same_time_are_refused(here):
    import fcntl

    with open(here.file.parent / ".modules.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        done = here.run("remove", "speech")
    assert done.returncode == 1 and "under way" in done.stderr
    assert here.asked() == []


def test_without_an_installation_nothing_is_touched(here):
    here.file.unlink()
    assert "no Coordinator here" in here.run("add", "speech").stderr
    assert "no Coordinator here" in here.run().stdout
    assert here.asked() == []


# ── What the platform makes of it ───────────────────────────────────────────
def test_the_overview_says_whether_the_coordinator_runs(here):
    here.file.write_text(here.file.read_text() + "\nDOMAIN=ai.example.org\n")
    always = ("traefik", "postgres", "langgraph-server", "nettrades-ui", "keycloak")

    def overview():
        return json.loads(here.run("overview").stdout)

    assert overview()["state"] == "none"
    running(here, *always, "llama-cpp")
    seen = overview()
    assert (seen["state"], seen["address"]) == ("running", "ai.example.org")
    assert {m["id"]: m["state"] for m in seen["modules"]}["models"] == "running"
    running(here, *always[:-1])
    assert overview()["state"] == "stopped"
    # What the Launcher shows holds nothing from .env but the address.
    assert "SECRET" not in here.run("overview").stdout


def test_the_overview_without_an_installation(here):
    here.file.unlink()
    seen = json.loads(here.run("overview").stdout)
    assert (seen["state"], seen["address"]) == ("none", "")


def test_a_module_is_on_unless_the_choice_leaves_it_out():
    assert platform_modules.on("speech", {})
    assert platform_modules.on("speech", {"NETTRADES_MODULES": "models,speech"})
    assert not platform_modules.on("speech", {"NETTRADES_MODULES": "models"})
    assert not platform_modules.on("speech", {"NETTRADES_MODULES": ""})


def test_without_models_here_the_router_says_what_to_do(monkeypatch):
    for name in ("LLM_BASE_URL", "OPENAI_BASE_URL", "NETTRADES_LOCAL_MODELS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("MODEL_NAME", "small")
    monkeypatch.setenv("NETTRADES_MODULES", "documents")
    assert placement.local_models() == frozenset()
    assert "add an AI server" in placement.nodes_refusal("sovereign")

    # An administrator's own model server needs no module.
    monkeypatch.setenv("LLM_BASE_URL", "http://10.0.0.5:8000/v1")
    assert not placement.without_local_engine()

    monkeypatch.delenv("LLM_BASE_URL")
    monkeypatch.setenv("NETTRADES_MODULES", "models")
    assert not placement.without_local_engine()


def test_without_the_module_no_engine_is_asked_for_the_meaning():
    env = {"NETTRADES_EMBEDDER_URL": "http://embedder:8080"}
    try:
        embeddings.configure_from(env)
        assert embeddings._client is not None
        embeddings.configure_from({**env, "NETTRADES_MODULES": "models"})
        assert embeddings._client is None
    finally:
        embeddings._client = None
