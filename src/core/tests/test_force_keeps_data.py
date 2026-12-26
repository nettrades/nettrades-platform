"""Repeating an installation keeps its data. Only --reset-data deletes it.

Runs the steps of phase-deploy.sh that touch an existing installation, with a
docker of its own that records what it was asked. What --reset-data asks the
person is in test_setup_questions.py.
"""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import sys
from types import SimpleNamespace

import pytest
import yaml

from conftest import REPO

SOURCE = (REPO / "scripts" / "phase-deploy.sh").read_text(encoding="utf-8")
LIB = REPO / "scripts" / "lib" / "installation-data.sh"

DOCKER = """#!/bin/bash
echo "$*" >> "$CALLS"
case "$*" in
    *"ALTER ROLE"*) exit 9 ;;
    *"psql -qtAX"*)
        # What the queries print. "down": PostgreSQL gives no answer.
        cat >> "$STDIN"
        [[ "$ODOO_DATABASE" != down ]] || exit 2
        echo "$ODOO_DATABASE" ;;
    *pg_database*) echo 1 ;;
    *"psql -qX"*) cat >> "$STDIN" ;;
esac
"""


def _between(start, end):
    first = SOURCE.index(start)
    return SOURCE[first : SOURCE.index(end, first)]


@pytest.fixture
def phase(tmp_path):
    """Runs code of the phase; returns what docker was asked."""
    tools = tmp_path / "bin"
    tools.mkdir()
    (tools / "docker").write_text(DOCKER)
    (tools / "docker").chmod(0o755)
    (tmp_path / "init-db.sql").write_text("SELECT 1;\n")
    calls, stdin = tmp_path / "calls", tmp_path / "stdin"

    def run(code, database="new", ok=True, **settings):
        calls.write_text("")
        stdin.write_text("")
        for number in range(6):
            (tmp_path / f".phase-{number}-complete").touch()
        env = {"FORCE": "false", "RESET_DATA": "false", "POSTGRES_PASSWORD": "a'b c"}
        r = subprocess.run(
            [
                "bash",
                "-c",
                "set -euo pipefail\n"
                'for l in info success warning error; do eval "log_$l() { echo \\"\\$*\\"; }"; done\n'
                "nettrades_remove_retired_containers() { :; }\n"
                f'source "{LIB}"\n{code}',
            ],
            env={
                "PATH": f"{tools}:/usr/bin:/bin",
                "CALLS": str(calls),
                "STDIN": str(stdin),
                "ODOO_DATABASE": database,
                "PROJECT_ROOT": str(tmp_path),
                "DEPLOY_DIR": str(tmp_path),
                "INIT_SQL": str(tmp_path / "init-db.sql"),
                **env,
                **settings,
            },
            cwd=tmp_path,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert (r.returncode == 0) == ok, r.stdout + r.stderr
        run.out = r.stdout
        return calls.read_text()

    run.stdin = stdin.read_text
    run.markers = lambda: sorted(p.name[7] for p in tmp_path.glob(".phase-*-complete"))
    return run


# -----------------------------------------------------------------------------
# Stopping the services
# -----------------------------------------------------------------------------
STOP = _between(
    "    # --force repeats this phase:", "    # --- Start PostgreSQL and initialise ---"
)


def test_force_stops_the_services_and_keeps_the_volumes(phase):
    assert phase(STOP, FORCE="true") == "compose down\n"
    # Interrupted now, the phase goes on at the next run.
    assert phase.markers() == ["0", "1", "3", "4", "5"]


def test_reset_data_deletes_the_volumes_of_every_profile(phase):
    calls = phase(STOP, FORCE="true", RESET_DATA="true")
    assert calls == "compose --profile * down --volumes\n"
    # The modules and the monitoring are set up again too.
    assert phase.markers() == ["0", "1", "3"]


def test_a_plain_run_stops_nothing(phase):
    assert phase(STOP) == ""
    assert len(phase.markers()) == 6


def test_reset_data_repeats_the_whole_phase():
    """Also when phase-deploy.sh is started on its own."""
    assert re.search(
        r'^\[\[ "\$RESET_DATA" != true \]\] \|\| FORCE=true$', SOURCE, re.M
    )


# -----------------------------------------------------------------------------
# The databases
# -----------------------------------------------------------------------------
DATABASE = _between(
    "    # Odoo's database is set up once", "    enable_pgcrypto || true"
)


@pytest.mark.parametrize("force", ["true", "false"])
def test_an_existing_database_is_left_alone(phase, force):
    calls = phase(DATABASE, database="ready", FORCE=force)
    assert "createdb" not in calls
    assert "-i base" not in calls


def test_an_unfinished_installation_goes_on(phase):
    calls = phase(DATABASE, database="new", FORCE="true")
    assert "createdb" not in calls  # it is there, only its modules are not
    assert "-i base" in calls


def test_without_an_answer_nothing_is_done(phase):
    """No answer isn't the answer "new"."""
    calls = phase(DATABASE, database="down", ok=False, FORCE="true")
    assert "createdb" not in calls
    assert "-i base" not in calls
    assert "not touched" in phase.out


def test_the_phase_never_drops_a_database():
    assert not re.search(r"^[^#\n]*\b(dropdb|DROP DATABASE)\b", SOURCE, re.M)


def test_the_database_takes_the_password_in_env(phase):
    """.env was written again and the volume is an old one: both fit again."""
    calls = phase("nettrades_set_database_password")
    assert calls.startswith("compose exec -T postgres psql")
    assert "a'b c" not in calls  # no argument, which every user could read
    # psql takes it from the container's environment and quotes it.
    assert phase.stdin() == (
        "\\getenv password POSTGRES_PASSWORD\nALTER ROLE odoo PASSWORD :'password';\n"
    )


def test_the_password_is_set_before_a_service_needs_it():
    order = [
        SOURCE.index(step)
        for step in (
            "    nettrades_compose up -d postgres\n",
            "    wait_for_postgres || {",
            "    nettrades_set_database_password || {",
            "    # Odoo's database is set up once",
        )
    ]
    assert order == sorted(order)


def test_the_database_password_is_not_logged():
    assert not re.search(r"log_\w+ .*\$\{?POSTGRES_PASSWORD\b", SOURCE)


# -----------------------------------------------------------------------------
# Orders come from the command line, never from .env
# -----------------------------------------------------------------------------
def test_env_holds_settings_and_no_orders(phase, tmp_path):
    env = tmp_path / ".env"
    env.write_text(
        "DOMAIN=ai.example.org\r\nRESET_DATA=true\r\nRESET_DATA_CONFIRMED=true\r\n"
        "REGENERATE_SECRETS=true\r\nFORCE=false\r\n"
    )
    phase(
        f'nettrades_load_env "{env}"; echo "$DOMAIN $RESET_DATA $RESET_DATA_CONFIRMED'
        ' $REGENERATE_SECRETS $FORCE"; bash -c \'echo "exported $DOMAIN"\'',
        FORCE="true",
    )
    assert (
        phase.out == "ai.example.org false false false true\nexported ai.example.org\n"
    )
    assert not re.search(r"^\s*(source|\.) .*ENV_FILE", SOURCE, re.M)


PARSE = _between('[[ "${RESET_DATA_CONFIRMED', "WITH_CUVS=")


@pytest.mark.parametrize(
    ("arguments", "settings", "deletes"),
    [
        ("", {"RESET_DATA": "true"}, "false"),
        ("--reset-data", {}, "true"),
        ("", {"RESET_DATA": "true", "RESET_DATA_CONFIRMED": "true"}, "true"),
    ],
)
def test_a_variable_alone_deletes_nothing(phase, arguments, settings, deletes):
    phase(f"set -- {arguments}\n{PARSE}\necho $RESET_DATA", **settings)
    assert phase.out == f"{deletes}\n"


# -----------------------------------------------------------------------------
# An administrator's own model server
# -----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("address", "own"),
    [
        ("", False),
        ("http://llama-cpp:8080/v1", False),
        ("http://dynamo:8000/v1", False),
        ("http://192.0.2.7:8001/v1", False),  # Phase 6, on this computer
        ("http://192.0.2.99:8001/v1", True),
        ("https://models.example.org/v1", True),
    ],
)
def test_an_own_model_server_stays(phase, tmp_path, address, own):
    (tmp_path / "bin" / "hostname").write_text("#!/bin/sh\necho 192.0.2.7 172.17.0.1\n")
    (tmp_path / "bin" / "hostname").chmod(0o755)
    env = tmp_path / ".env"
    before = f"LLM_BASE_URL='{address}'\nOPENAI_API_KEY='own-key'\n"
    env.write_text(before)
    choose = _between(
        '    if OWN_MODEL_SERVER="$(nett', '    safe_sed_replace "$ENV_FILE" "DYNAMO'
    )
    common = REPO / "scripts" / "lib" / "common.sh"
    phase(
        f'source "{common}"\nset -e\n{choose}\necho "$LLM_BASE_URL $OPENAI_API_KEY"',
        ENV_FILE=str(env),
        DYNAMO_HEALTHY="false",
    )
    used = phase.out.splitlines()[-1]
    if own:
        assert used == f"{address} own-key"
        assert env.read_text() == before
    else:
        assert used == "http://llama-cpp:8080/v1 dummy"
        assert "http://llama-cpp:8080/v1" in env.read_text()


def test_phase_6_installs_no_engine_beside_an_own_model_server(tmp_path):
    shutil.copytree(REPO / "scripts", tmp_path / "scripts")
    env = tmp_path / "deploy" / "docker" / ".env"
    env.parent.mkdir(parents=True)
    env.write_text("LLM_BASE_URL='https://models.example.org/v1'\n")
    started = tmp_path / "started"
    for script in ("deploy-v100-vllm.sh", "lib/compose-gpu.sh"):
        (tmp_path / "scripts" / script).write_text(f"touch '{started}'\n")
    r = subprocess.run(
        ["bash", str(tmp_path / "scripts" / "phase-inference.sh")],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert env.read_text() == "LLM_BASE_URL='https://models.example.org/v1'\n"
    assert not started.exists()


# -----------------------------------------------------------------------------
# An organisation's own Odoo modules
# -----------------------------------------------------------------------------
def test_own_odoo_modules_stay(tmp_path):
    def module(folder, text):
        folder.mkdir(parents=True)
        (folder / "__manifest__.py").write_text(text)

    module(tmp_path / "odoo-modules" / "nettrades_core", "{'name': 'new'}")
    module(tmp_path / "third-party" / "queue_job", "{'name': 'new'}")
    module(tmp_path / "third-party" / "odoo", "{}")
    target = tmp_path / "deploy" / "docker" / "odoo-modules"
    module(target / "nettrades_core", "{'name': 'old'}")
    (target / "nettrades_core" / "removed.py").write_text("")
    module(target / "queue_job", "{'name': 'old'}")
    module(target / "our_own", "{'name': 'ours'}")
    (tmp_path / "scripts").mkdir()
    r = subprocess.run(
        ["bash", str(REPO / "scripts" / "prepare-odoo-addons.sh"), "--force"],
        env={**os.environ, "PROJECT_ROOT": str(tmp_path)},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    found = {p.parent.name: p.read_text() for p in target.glob("*/__manifest__.py")}
    assert found == {
        "nettrades_core": "{'name': 'new'}",
        "queue_job": "{'name': 'new'}",
        "our_own": "{'name': 'ours'}",
    }
    assert not (target / "nettrades_core" / "removed.py").exists()
    assert "our_own stays" in r.stdout


# -----------------------------------------------------------------------------
# Odoo's modules: the missing ones are installed, the installed ones updated
# -----------------------------------------------------------------------------
@pytest.fixture
def modules(tmp_path):
    shutil.copytree(REPO / "scripts", tmp_path / "scripts")
    env = tmp_path / "deploy" / "docker" / ".env"
    env.parent.mkdir(parents=True)
    env.write_text("POSTGRES_PASSWORD=x\n")
    tools = tmp_path / "bin"
    tools.mkdir()
    (tools / "curl").write_text("#!/bin/sh\nexit 0\n")
    (tools / "sleep").write_text("#!/bin/sh\nexit 0\n")
    (tools / "docker").write_text("""#!/bin/bash
case "$*" in
    "ps "*) echo odoo ;;
    *"psql -qtAX"*names=*) [[ "$STATES" != down ]] || exit 2; printf '%b' "$STATES" ;;
    *"psql -qtAX"*) echo ready ;;
    *"--stop-after-init"*) grep -oE -- "-[iu] [a-z_]+" <<< "$*" >> "$CALLS" ;;
esac
""")
    for tool in tools.iterdir():
        tool.chmod(0o755)
    calls = tmp_path / "calls"

    def run(*options, states, ok=True):
        calls.write_text("")
        r = subprocess.run(
            [
                "bash",
                str(tmp_path / "scripts" / "install-modules.sh"),
                "--auto",
                "--modules=nettrades_core,nettrades_queue",
                *options,
            ],
            env={
                "PATH": f"{tools}:/usr/bin:/bin",
                "HOME": str(tmp_path),
                "CALLS": str(calls),
                "STATES": states,
            },
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert (r.returncode == 0) == ok, r.stdout + r.stderr
        return calls.read_text().splitlines()

    return run


ONE_INSTALLED = "nettrades_core|installed\\nnettrades_queue|uninstalled\\n"


@pytest.mark.parametrize("option", ["--force", "--upgrade"])
def test_new_code_reaches_the_installed_modules(modules, option):
    assert modules(option, states=ONE_INSTALLED) == [
        "-u nettrades_core",
        "-i nettrades_queue",
    ]


def test_a_plain_run_installs_only_what_is_missing(modules):
    assert modules(states=ONE_INSTALLED) == ["-i nettrades_queue"]
    # A module that this version brings isn't in Odoo's list yet.
    assert modules(states="nettrades_core|installed\\n") == ["-i nettrades_queue"]


def test_an_interrupted_update_is_finished(modules):
    states = "nettrades_core|to upgrade\\nnettrades_queue|installed\\n"
    assert modules(states=states) == ["-u nettrades_core"]


def test_without_an_answer_no_module_is_touched(modules):
    assert modules("--force", states="down", ok=False) == []


# -----------------------------------------------------------------------------
# The administrators' passwords, muted alerts, the certificate, ~/.wine
# -----------------------------------------------------------------------------
def test_a_password_chosen_in_grafana_stays(tmp_path):
    script = re.search(
        r"nettrades_set_grafana_password\(\).*?<<'SH'\n(.*?)\nSH\n",
        LIB.read_text(encoding="utf-8"),
        re.S,
    )[1].replace("/var/lib/grafana", str(tmp_path))
    given = tmp_path / "given"
    (tmp_path / "grafana").write_text(f'#!/bin/sh\ncat > "{given}"\necho "$*"\n')
    (tmp_path / "grafana").chmod(0o755)

    def run(password):
        r = subprocess.run(
            ["sh", "-s"],
            input=script,
            env={
                "PATH": f"{tmp_path}:/usr/bin:/bin",
                "GF_SECURITY_ADMIN_PASSWORD": password,
            },
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert r.returncode == 0, r.stderr
        return r.stdout

    assert run("first") == "set\n"
    assert given.read_text() == "first"
    given.unlink()
    assert run("first") == "kept\n"
    assert not given.exists()
    # .env has another password now
    assert run("second") == "set\n"
    assert given.read_text() == "second"


def test_a_password_chosen_in_odoo_stays():
    code = (REPO / "scripts" / "configure-odoo-admin.sh").read_text(encoding="utf-8")
    part = code[code.index("_params = env[") : code.index("# 2. Add admin to")]
    params, admin = {}, SimpleNamespace(id=2, password=None)

    class Params:
        get_param = staticmethod(params.get)
        set_param = staticmethod(params.__setitem__)

        def sudo(self):
            return self

    hashes = SimpleNamespace(
        hash=lambda p: f"hash of {p}", verify=lambda p, h: h == f"hash of {p}"
    )

    class Env(dict):
        cr = SimpleNamespace(commit=lambda: None)

    env = Env(
        {
            "ir.config_parameter": Params(),
            "res.users": SimpleNamespace(_crypt_context=lambda: hashes),
        }
    )

    def run(password):
        exec(part, {"env": env, "admin": admin, "admin_password": password, "sys": sys})
        return admin.password

    assert run("first") == "first"
    admin.password = "chosen in Odoo"
    assert run("first") == "chosen in Odoo"
    assert run("second") == "second"  # .env has another password now


def test_the_certificate_is_read_from_traefiks_file(phase, tmp_path):
    key, pem = tmp_path / "k", tmp_path / "c"
    subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt"]
        + ["ec_paramgen_curve:prime256v1", "-nodes", "-subj", "/CN=x"]
        + ["-days", "9", "-keyout", key, "-out", pem],
        check=True,
        capture_output=True,
    )
    entry = {
        "domain": {"main": "ai.example.org"},
        "certificate": base64.b64encode(pem.read_bytes()).decode(),
        "key": "x",
        "Store": "default",
    }
    acme = tmp_path / "acme.json"
    acme.write_text(json.dumps({"letsencrypt": {"Certificates": [entry]}}))
    (tmp_path / "bin" / "docker").write_text(f'#!/bin/sh\ncat "{acme}"\n')
    ask = "nettrades_certificate_end {} || echo none"
    phase(ask.format("ai.example.org"))
    assert phase.out.endswith("GMT\n")
    phase(ask.format("other.example.org"))
    assert phase.out == "none\n"
    for text in ("", '{"letsencrypt": {"Certificates": null}}'):
        acme.write_text(text)
        phase(ask.format("ai.example.org"))
        assert phase.out == "none\n"


def test_nothing_that_belongs_to_people_is_removed():
    assert not re.search(r"^[^#\n]*\brm\b[^\n]*(acme|\.wine)", SOURCE, re.M)
    compose = yaml.safe_load(
        (REPO / "deploy/docker/docker-compose.yaml").read_text(encoding="utf-8")
    )
    assert "alertmanager_data" in compose["volumes"]
    assert (
        "alertmanager_data:/alertmanager"
        in compose["services"]["alertmanager"]["volumes"]
    )
