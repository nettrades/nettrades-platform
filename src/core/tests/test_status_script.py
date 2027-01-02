"""Operator commands (#12): status.sh, doctor.sh and the nettrades CLI.

status.sh prints one line per subsystem (containers, the Coordinator API,
PostgreSQL, OpenBao, disk, last backup) and exits 1 when any fails. These
tests run it with fake docker, curl and df on PATH. doctor.sh runs
verify-deployment.sh with DOCTOR=1, which prints a remediation line under
each failed check; the list of checks stays the one in verify-deployment.sh.
"""

import os
import re
import subprocess
import time
from pathlib import Path

import pytest

from conftest import REPO

SCRIPTS = REPO / "scripts"


def _fakes(tmp_path, *, healthy=True, backup_age_s=3600, disk_used_pct=40):
    """Write fake docker, curl and df; return (env, project root)."""
    root = tmp_path / "proj"
    (root / "scripts" / "lib").mkdir(parents=True)
    (root / "deploy" / "docker" / "node-exporter-textfile").mkdir(parents=True)
    for name in (
        "status.sh",
        "doctor.sh",
        "verify-deployment.sh",
        "modules.py",
        "nettrades",
    ):
        (root / "scripts" / name).write_bytes((SCRIPTS / name).read_bytes())
        (root / "scripts" / name).chmod(0o755)
    for lib in (SCRIPTS / "lib").iterdir():
        if lib.is_file():
            (root / "scripts" / "lib" / lib.name).write_bytes(lib.read_bytes())
    (root / "deploy" / "docker" / "docker-compose.yaml").write_text("services: {}\n")
    catalogue = REPO / "deploy" / "docker" / "catalogue.json"
    (root / "deploy/docker/catalogue.json").write_bytes(catalogue.read_bytes())
    # Two of the modules are on.
    (root / "deploy/docker/.env").write_text("COMPOSE_PROFILES=models,documents\n")
    if backup_age_s is not None:
        (
            root / "deploy/docker/node-exporter-textfile/nettrades_backup.prom"
        ).write_text(
            "# HELP nettrades_backup_last_success_timestamp x\n"
            f"nettrades_backup_last_success_timestamp {int(time.time()) - backup_age_s}\n"
        )
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    state = "running" if healthy else "exited"
    sealed = "false" if healthy else "true"
    pg = "0" if healthy else "2"
    (bin_dir / "docker").write_text(f"""#!/bin/bash
args="$*"
case "$args" in
  "info --format {{{{.DockerRootDir}}}}") echo /var/lib/docker; exit 0;;
  *"ps --format json"*)
    for s in postgres langgraph-server nettrades-ui valkey llama-cpp openbao connector-gateway document-reader embedder; do
      echo "{{\\"Service\\":\\"$s\\",\\"State\\":\\"{state}\\"}}"
    done; exit 0;;
  *"exec -T postgres pg_isready -h 127.0.0.1 -q"*) [ {pg} = 0 ] && echo "accepting connections"; exit {pg};;
  *"exec -T openbao bao status"*) printf 'Initialized    true\\nSealed         {sealed}\\n'; exit 0;;
esac
exit 1
""")
    (bin_dir / "curl").write_text(f"#!/bin/bash\n{'exit 0' if healthy else 'exit 7'}\n")
    (bin_dir / "df").write_text(
        "#!/bin/bash\n" 'echo "Use%"\n' f'echo " {disk_used_pct}%"\n'
    )
    for f in bin_dir.iterdir():
        f.chmod(0o755)
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "NO_COLOR": "1"}
    return env, root


def _status(tmp_path, **kw):
    env, root = _fakes(tmp_path, **kw)
    r = subprocess.run(
        ["bash", str(root / "scripts" / "status.sh")],
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
    )
    lines = {}
    for line in r.stdout.splitlines():
        m = re.match(r"^(PASS|FAIL|WARN)\s+(\S+)\s+(.*)$", line)
        if m:
            lines[m.group(2)] = (m.group(1), m.group(3))
    return r, lines


SUBSYSTEMS = ["containers", "api", "postgres", "openbao", "disk", "backup"]


def test_status_all_pass(tmp_path):
    r, lines = _status(tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    assert list(lines) == SUBSYSTEMS, r.stdout
    assert all(v[0] == "PASS" for v in lines.values()), lines
    assert "9/9" in lines["containers"][1]


def test_status_fails_with_reasons(tmp_path):
    r, lines = _status(tmp_path, healthy=False, backup_age_s=3 * 86400)
    assert r.returncode == 1
    for name in ("containers", "api", "postgres", "openbao", "backup"):
        assert lines[name][0] == "FAIL", (name, lines)
        assert lines[name][1], name
    assert "sealed" in lines["openbao"][1]
    assert "postgres" in lines["containers"][1]


def test_status_without_a_backup_fails(tmp_path):
    r, lines = _status(tmp_path, backup_age_s=None)
    assert r.returncode == 1
    assert lines["backup"][0] == "FAIL"
    assert "no backup" in lines["backup"][1]


def test_disk_warns_below_10_and_fails_below_5_percent_free(tmp_path):
    r, lines = _status(tmp_path / "a", disk_used_pct=93)
    assert lines["disk"][0] == "WARN" and r.returncode == 0, lines
    r, lines = _status(tmp_path / "b", disk_used_pct=97)
    assert lines["disk"][0] == "FAIL" and r.returncode == 1, lines


def test_status_never_prints_secrets():
    text = (SCRIPTS / "status.sh").read_text()
    for word in ("openbao_token", "TOKEN_FILE", ".env", "PASSWORD", "API_KEY"):
        assert word not in text, word


def _verify(tmp_path, doctor, results=None):
    env, root = _fakes(tmp_path, healthy=False)
    if results:
        env["RESULTS_TO"] = str(results)
    if doctor:
        env["DOCTOR"] = "1"
    r = subprocess.run(
        ["bash", str(root / "scripts" / "verify-deployment.sh")],
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
    )
    r.stdout = re.sub(r"\x1b\[[0-9;]*m", "", r.stdout)
    return r


def _count(out, mark):
    return len(re.findall(rf"^\s+{mark} ", out, re.M))


def test_doctor_prints_a_fix_under_failures_and_keeps_every_check(tmp_path):
    plain = _verify(tmp_path / "plain", doctor=False)
    doc = _verify(tmp_path / "doc", doctor=True)
    for mark in ("✓", "✗", "⚠"):
        assert _count(plain.stdout, mark) == _count(doc.stdout, mark), mark
    assert "Fix:" not in plain.stdout
    lines = doc.stdout.splitlines()
    fixes = [i for i, line in enumerate(lines) if "Fix:" in line]
    assert len(fixes) == _count(doc.stdout, "✗"), doc.stdout
    assert len(fixes) >= 10, doc.stdout
    for i in fixes:
        assert "✗" in lines[i - 1], (lines[i - 1], lines[i])
        assert lines[i].split("Fix:", 1)[1].strip(), lines[i]
    assert plain.returncode == doc.returncode == 1


def test_a_program_gets_every_result_and_nothing_else_changes(tmp_path):
    """RESULTS_TO, which service-console.py reads for the page Diagnosis (#891)."""
    file = tmp_path / "results"
    plain = _verify(tmp_path / "plain", doctor=False)
    also = _verify(tmp_path / "also", doctor=False, results=file)
    here = str(tmp_path / "plain"), str(tmp_path / "also")
    assert plain.stdout == also.stdout.replace(here[1], here[0])
    assert plain.returncode == also.returncode == 1
    lines = [line.split("\t") for line in file.read_text().splitlines()]
    assert {len(line) for line in lines} == {3}
    for mark, outcome in (("✓", "pass"), ("✗", "fail"), ("⚠", "warn")):
        said = re.findall(rf"^\s+{mark} (.*)$", plain.stdout, re.M)
        assert [x[1] for x in lines if x[0] == outcome] == said, outcome
    unsure = re.findall(r"^\s+\? not known: (.*)$", plain.stdout, re.M)
    assert [x[1] for x in lines if x[0] == "unknown"] == unsure
    # Each failure has its fix, without DOCTOR=1 too.
    assert all(bool(x[2]) == (x[0] == "fail") for x in lines)


def test_doctor_sh_runs_verify_deployment_with_doctor_on():
    text = (SCRIPTS / "doctor.sh").read_text()
    assert "DOCTOR=1" in text and "verify-deployment.sh" in text
    assert "run_check" not in text, "the checks live in verify-deployment.sh only"


def test_the_cli_has_status_doctor_backup_and_version(tmp_path):
    env, root = _fakes(tmp_path)
    (root / "VERSION").write_text("1.2.3\n")

    def run(*args):
        return subprocess.run(
            ["bash", str(root / "scripts" / "nettrades"), *args],
            capture_output=True,
            text=True,
            env=env,
            cwd=tmp_path,
            timeout=60,
        )

    v = run("version")
    assert v.returncode == 0 and v.stdout.strip() == "1.2.3", v.stdout + v.stderr
    s = run("status")
    assert (
        s.returncode == 0 and "PASS" in s.stdout and "containers" in s.stdout
    ), s.stderr
    text = (SCRIPTS / "nettrades").read_text()
    assert re.search(r"doctor\)\n(.*\n){0,2}.*doctor\.sh", text)
    assert re.search(r"backup\)\n(.*\n){0,2}.*backup\.sh", text)
    u = run("nonsense")
    assert u.returncode != 0


# -----------------------------------------------------------------------------
# A terminal that can't use Docker (#899)
# -----------------------------------------------------------------------------
DENIED = "permission denied while trying to connect to the Docker daemon socket"
DOWN = "Cannot connect to the Docker daemon at unix:///var/run/docker.sock."


def _without_docker(tmp_path, script, says, *, member=False, sg=""):
    """Docker refuses. sg: what the command that changes the group does."""
    env, root = _fakes(tmp_path)
    fakes = tmp_path / "bin"
    real = (fakes / "docker").read_text().split("\n", 1)[1]
    (fakes / "docker").write_text(
        '#!/bin/bash\nif [[ -z "${GROUP_IS_ON:-}" ]]; then\n'
        f'echo "$*" >> "{tmp_path}/asked"; echo "{says}" >&2; exit 1\nfi\n{real}'
    )
    groups = "ada docker" if member else "ada"
    (fakes / "id").write_text(
        f'#!/bin/bash\n[[ "$1" == -nG ]] && echo "{groups}" || echo ada\n'
    )
    (fakes / "sg").write_text(f'#!/bin/bash\necho x >> "{tmp_path}/sg"\n{sg}\n')
    for f in fakes.iterdir():
        f.chmod(0o755)
    r = subprocess.run(
        ["bash", str(root / "scripts" / script), "--verbose"],
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
    )
    r.asked = (tmp_path / "asked").read_text().splitlines()
    return r


@pytest.mark.parametrize("script", ["status.sh", "doctor.sh"])
@pytest.mark.parametrize(
    "says, member, fix",
    [
        (DENIED, False, "usermod -aG docker ada"),
        (DENIED, True, "open a new terminal"),
        (DOWN, False, "systemctl start docker"),
    ],
)
def test_without_docker_there_is_one_message(tmp_path, script, says, member, fix):
    # This sg starts the script again, and the group changes nothing.
    r = _without_docker(tmp_path, script, says, member=member, sg='bash -c "$3"')
    assert r.returncode == 1
    what, todo = r.stdout.splitlines()
    assert what.strip().startswith("✗") and "Nothing was checked" in what
    assert todo.strip().startswith("Fix:") and fix in todo
    # No check ran, and it doesn't start again and again.
    assert set(r.asked) == {"info --format {{.DockerRootDir}}"}
    assert len(r.asked) == (2 if member else 1)


def test_a_terminal_from_before_the_installation_just_works(tmp_path):
    r = _without_docker(
        tmp_path,
        "status.sh",
        DENIED,
        member=True,
        sg='[[ "$1 $2" == "docker -c" ]] && GROUP_IS_ON=1 bash -c "$3"',
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.count("PASS") == len(SUBSYSTEMS)
    assert (tmp_path / "sg").read_text() == "x\n"


def test_a_check_that_could_not_look_has_not_passed(tmp_path):
    """The stand-in answers neither `compose config` nor `ps` nor the look into
    a container."""
    env, root = _fakes(tmp_path)
    fake = tmp_path / "bin" / "docker"
    one = '*"compose ps langgraph-server"*) echo \'{"State":"running"}\'; exit 0;;'
    fake.write_text(
        fake.read_text().replace('case "$args" in', f'case "$args" in\n{one}')
    )
    r = subprocess.run(
        ["bash", str(root / "scripts" / "verify-deployment.sh")],
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
    )
    out = re.sub(r"\x1b\[[0-9;]*m", "", r.stdout)
    assert r.returncode == 1 and "NOT KNOWN: 3" in out
    for what in ("a setting for Odoo", "a retired service", "the unseal key"):
        assert re.search(rf"\? not known: .*{what}", out), what
        assert not re.search(rf"✓ .*{what}", out), what
