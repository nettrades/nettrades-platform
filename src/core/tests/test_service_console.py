"""#778: the server's side of the page with the services, scripts/service-console.py.

It runs in a folder of its own with a real database. Programs named docker and
compose.sh stand in for Docker, on a file that holds how each service is. Tested
here: what it reports; that an order is looked up again and only ever becomes
one of three commands; that an installation or a backup goes first; and that an
order is done once, also when the Coordinator is away at its end. And the checks
of the installation (#891): when they run, and what is brought of them.
"""

from __future__ import annotations

import datetime as dt
import fcntl
import importlib.util
import json
import sys
from pathlib import Path

import pytest

import service_desk
from conftest import REPO
from test_application_keys import execute, infra, run

__all__ = ["infra"]  # the fixture

DOCKER = """#!{python}
import json, sys
from pathlib import Path
file = Path({state!r})
has = json.loads(file.read_text())
name, args = Path(sys.argv[0]).name, sys.argv[1:]
has["ran"].append([name, *args])
services = has["services"]
out = ""
if name == "docker":
    assert args[0] == "inspect"
    out = json.dumps([services[i]["said"] for i in args[1:]])
elif args == ["config", "--services"]:
    out = "\\n".join(has["on"])
elif args == ["ps", "--all", "--quiet"]:
    out = "\\n".join(services)
elif has["refuses"]:
    file.write_text(json.dumps(has))
    sys.exit("something of Docker's own, with /a/path")
else:
    labels = [(s["said"]["Config"]["Labels"], s["said"]) for s in services.values()]
    of = {{
        l["com.docker.compose.service"]: said
        for l, said in labels
        if l["com.docker.compose.oneoff"] == "False"
    }}
    state = of[args[-1]]["State"]
    runs = args[0] != "stop"
    state.update(Status="running" if runs else "exited", Running=runs)
    if "Health" in state:
        state["Health"]["Status"] = has["health_after"]
file.write_text(json.dumps(has))
print(out)
"""


def container(
    service, status="running", health="healthy", policy="unless-stopped", **more
):
    state = {
        "Status": status,
        "Running": status == "running",
        "ExitCode": more.get("code", 0),
        "StartedAt": "2026-12-30T10:00:00Z",
        "FinishedAt": "2026-12-30T11:00:00Z",
    }
    if health:
        state["Health"] = {"Status": health}
    labels = {
        "com.docker.compose.service": service,
        "com.docker.compose.oneoff": more.get("oneoff", "False"),
    }
    image = f"example/{service}:1.0@sha256:{'a' * 64}"
    said = {
        "Config": {"Labels": labels, "Image": image},
        "State": state,
        "RestartCount": more.get("restarts", 0),
        "HostConfig": {"RestartPolicy": {"Name": policy}},
    }
    return {"said": said}


class Server:
    def __init__(self, folder: Path, dsn: str, monkeypatch):
        self.dsn, self.away, self.heard = dsn, 0, []
        self.root, self.home = folder / "nettrades", folder / "home"
        programs = folder / "bin"
        for made in (self.root / "scripts", self.home, programs):
            made.mkdir(parents=True)
        self.file = folder / "docker.json"
        text = DOCKER.format(python=sys.executable, state=str(self.file))
        (programs / "docker").write_text(text)
        (programs / "docker").chmod(0o755)
        # The program starts it with bash, as the real one.
        (programs / "compose.sh").write_text(text)
        (programs / "compose.sh").chmod(0o755)
        (self.root / "scripts" / "compose.sh").write_text(
            f'exec "{programs}/compose.sh" "$@"\n'
        )
        (self.root / "scripts" / "nettrades-setup.sh").write_text("")
        self.checks()
        monkeypatch.setenv("PATH", f"{programs}:/usr/bin:/bin")
        monkeypatch.setattr(sys, "argv", ["service-console.py"])
        self.set(
            on=["traefik", "grafana", "asr", "infra-migrate", "clamav"],
            services={
                "c1": container("traefik"),
                "c2": container("grafana", health=None),
                "c3": container("asr", status="exited", code=137, restarts=3),
                "c4": container("infra-migrate", "exited", None, policy="no"),
                "c5": container("grafana", status="exited", oneoff="True"),
                # Of a module that was turned off.
                "c6": container("prometheus"),
            },
            ran=[],
            refuses=False,
            health_after="healthy",
        )
        path = REPO / "scripts" / "service-console.py"
        spec = importlib.util.spec_from_file_location("service_console_script", path)
        m = self.program = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        m.ROOT = self.root
        m.STATE = self.home / ".nettrades" / "service-console"
        m.BACKUPS = self.home / ".nettrades" / "backups"
        m.LOOK_SECONDS, m.WELL_SECONDS = 0.01, 0.05
        m.ask = self.ask

    def checks(self, *lines, returns=0, also=""):
        """What verify-deployment.sh finds from now on. It counts its runs."""
        lines = lines or ("pass\tPostgres is there\t",)
        runs = self.home / "checks-run"
        (self.root / "scripts" / "verify-deployment.sh").write_text(
            f'echo run >> "{runs}"\n'
            + "".join(f"printf '%s\\n' '{x}' >> \"$RESULTS_TO\"\n" for x in lines)
            + f"{also}\necho 'words for a person'\nexit {returns}\n"
        )

    @property
    def checked(self):
        """How often the checks ran."""
        runs = self.home / "checks-run"
        return len(runs.read_text().splitlines()) if runs.exists() else 0

    def set(self, **changed):
        has = json.loads(self.file.read_text()) if self.file.exists() else {}
        self.file.write_text(json.dumps(has | changed))

    def ask(self, said):
        self.heard.append(said)
        if self.away and len(self.heard) == self.away:
            raise RuntimeError("it is away")
        raw = service_desk.read_report(json.dumps(said).encode())
        return run(self.dsn, lambda p: service_desk.exchange(p, raw))

    def come(self, returns=0):
        assert self.program.main() == returns
        return self.look()

    def order(self, what, service):
        run(
            self.dsn,
            lambda p: service_desk.ask(p, what, service=service, changed_by="ada"),
        )

    def look(self):
        return run(self.dsn, service_desk.overview)

    @property
    def changes(self):
        """What it had Compose do, without the questions."""
        ran = json.loads(self.file.read_text())["ran"]
        return [r for r in ran if r[1] in ("up", "restart", "stop")]


@pytest.fixture
def server(tmp_path, infra, monkeypatch):
    made = Server(tmp_path, infra, monkeypatch)
    made.come()
    return made


def test_what_it_reports(server):
    said = {s["service"]: s for s in server.look()["services"]}
    assert list(said) == ["asr", "clamav", "grafana", "infra-migrate", "traefik"]
    assert said["grafana"] == {
        "service": "grafana",
        "state": "running",
        "health": "",
        "code": 0,
        "since": "2026-12-30T10:00:00Z",
        "restarts": 0,
        "image": "example/grafana:1.0",
        "once": False,
        "may": ["restart", "stop"],
    }
    asr = said["asr"]
    assert (asr["state"], asr["code"], asr["restarts"]) == ("exited", 137, 3)
    assert asr["since"] == "2026-12-30T11:00:00Z" and asr["may"] == ["start"]
    assert said["traefik"]["may"] == ["restart"]  # without it nobody sees the page
    assert said["infra-migrate"]["may"] == []
    assert (said["clamav"]["state"], said["clamav"]["may"]) == ("missing", ["start"])
    assert server.changes == []


@pytest.mark.parametrize(
    "what, service, runs",
    [
        ("restart", "traefik", ["restart", "traefik"]),
        ("stop", "grafana", ["stop", "grafana"]),
        (
            "start",
            "asr",
            [
                *("up", "--detach", "--no-deps", "--no-build", "--no-recreate"),
                *("--pull", "never", "asr"),
            ],
        ),
    ],
)
def test_an_order_is_done_once(server, what, service, runs):
    server.order(what, service)
    seen = server.come()
    assert seen["asked"] is None and seen["result"]["ok"], seen["result"]
    assert server.changes == [["compose.sh", *runs]]
    now = next(s for s in seen["services"] if s["service"] == service)
    assert now["state"] == ("exited" if what == "stop" else "running")
    server.come()
    assert len(server.changes) == 1


@pytest.mark.parametrize(
    "order, code",
    [
        ({"what": "restart", "service": "elsewhere"}, "unknown"),
        ({"what": "restart", "service": "prometheus"}, "unknown"),
        ({"what": "restart", "service": "--all"}, "unknown"),
        ({"what": "stop", "service": "traefik"}, "not_now"),
        ({"what": "start", "service": "grafana"}, "not_now"),
        ({"what": "restart", "service": "infra-migrate"}, "not_now"),
        ({"what": "exec", "service": "grafana"}, "not_now"),
        ({}, "unknown"),
    ],
)
def test_it_looks_again_before_it_does_anything(server, order, code):
    said = server.program.do({"id": "1", **order})
    assert (said["ok"], said["code"]) == (False, code)
    assert server.changes == []


@pytest.mark.parametrize("who", ["installing", "backup"])
def test_an_installation_and_a_backup_go_first(server, who):
    file = {
        "installing": server.root / "scripts" / "nettrades-setup.sh",
        "backup": server.program.BACKUPS / ".lock",
    }[who]
    file.parent.mkdir(parents=True, exist_ok=True)
    server.order("restart", "grafana")
    with open(file, "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        assert server.come()["result"]["code"] == who
    assert server.changes == []
    server.order("restart", "grafana")
    assert server.come()["result"]["ok"]


def test_the_locks_are_those_that_the_installer_and_the_backup_take():
    scripts = REPO / "scripts"
    setup = (scripts / "nettrades-setup.sh").read_text(encoding="utf-8")
    assert '9< "$SCRIPT_DIR/nettrades-setup.sh"' in setup and "flock" in setup
    backup = (scripts / "backup.sh").read_text(encoding="utf-8")
    assert '> "$BACKUP_DIR/.lock"' in backup and "flock" in backup


def test_when_docker_refuses_only_the_servers_log_has_its_words(server, capsys):
    server.set(refuses=True)
    server.order("restart", "grafana")
    result = server.come()["result"]
    assert (result["ok"], result["code"]) == (False, "docker")
    assert "/a/path" not in json.dumps(server.heard)
    assert "/a/path" in capsys.readouterr().err


def test_it_says_when_a_service_starts_but_does_not_answer(server):
    server.set(health_after="unhealthy")
    server.order("restart", "traefik")
    assert server.come()["result"]["code"] == "not_well"


def test_the_coordinator_is_away_at_the_end_of_the_order(server):
    """As when it is the one that starts again."""
    server.order("restart", "grafana")
    server.away = len(server.heard) + 2
    assert server.come(returns=1)["asked"]["service"] == "grafana"
    seen = server.come()
    assert seen["asked"] is None and seen["result"]["ok"]
    assert len(server.changes) == 1


def test_the_page_stays_as_it_is_while_one_works(server):
    before = len(server.heard)
    with open(server.program.STATE / "lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        assert server.program.main() == 0
    assert len(server.heard) == before


def test_the_checks_run_when_it_is_time_or_when_asked(server):
    assert server.checked == 1  # at the first visit
    server.come()
    assert server.checked == 1
    said, waits = run(server.dsn, service_desk.checks)
    assert (said["passed"], said["complete"], waits) == (1, True, False)

    async def ask(pool):
        for _ in range(3):
            await service_desk.ask_for_checks(pool)
        return await service_desk.checks(pool)

    assert run(server.dsn, ask)[1] is True
    failed = "fail\tOpenBao is sealed\trun scripts/x.sh"
    server.checks("pass\ta\t", "warn\tb\t", "unknown\tc\t", failed, returns=1)
    server.come()
    server.come()
    assert server.checked == 2  # once for three who asked
    said, waits = run(server.dsn, service_desk.checks)
    assert (said["passed"], said["complete"], waits) == (1, True, False)
    assert said["found"] == [
        {"outcome": "fail", "text": "OpenBao is sealed", "todo": "run scripts/x.sh"},
        {"outcome": "unknown", "text": "c", "todo": ""},
        {"outcome": "warn", "text": "b", "todo": ""},
    ]
    # Six hours later, with a clock that was wrong, and with a broken file.
    due = server.program._due
    now = dt.datetime.now(dt.timezone.utc)
    assert not due({"at": (now - dt.timedelta(hours=5)).isoformat()})
    for age in (7, -1):
        assert due({"at": (now - dt.timedelta(hours=age)).isoformat()})
    for broken in (None, {}, [], {"at": None}, {"at": "x"}, {"at": "2026-01-01"}):
        assert due(broken), broken


def test_checks_that_do_not_end_are_not_all(server, monkeypatch, capsys):
    monkeypatch.setattr(server.program, "CHECK_SECONDS", 1)
    server.checks("pass\ta\t", also="sleep 30")
    made = server.program.check()
    assert (made["complete"], made["passed"]) == (False, 1)
    # One that can't even begin has found nothing, and isn't "all is well".
    (server.root / "scripts" / "verify-deployment.sh").write_text("exit 1\n")
    assert server.program.check()["complete"] is False
    (server.root / "scripts" / "verify-deployment.sh").unlink()
    assert server.program.check()["complete"] is False
    many = [f"warn\t{i}\t" for i in range(150)] + ["fail\t" + "x" * 999 + "\t"]
    server.checks(*many, returns=1)
    found = server.program.check()["found"]
    assert len(found) == server.program.CHECKS_SHOWN
    assert found[0]["outcome"] == "fail" and len(found[0]["text"]) == 300


def test_an_order_goes_first_and_an_installation_puts_the_checks_off(server):
    run(server.dsn, service_desk.ask_for_checks)
    server.order("restart", "grafana")
    with open(server.root / "scripts" / "nettrades-setup.sh") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        server.come()
        assert server.checked == 1
    server.come()
    assert server.checked == 2


def test_nobody_waits_for_a_server_that_does_not_come(server):
    execute(
        server.dsn,
        "UPDATE nettrades_service_desk SET reported_at = now() - interval '1 h'",
    )
    run(server.dsn, service_desk.ask_for_checks)
    assert run(server.dsn, service_desk.checks)[1] is False


def test_show_only_shows(server, monkeypatch, capsys):
    before = len(server.heard)
    monkeypatch.setattr(sys, "argv", ["service-console.py", "--show"])
    assert server.program.main() == 0
    assert json.loads(capsys.readouterr().out)["services"][0]["service"] == "asr"
    assert len(server.heard) == before and server.changes == []


def test_only_the_coordinators_container_is_asked(server, monkeypatch):
    """The way to it, which the other tests replace."""
    path = REPO / "scripts" / "service-console.py"
    spec = importlib.util.spec_from_file_location("service_console_way", path)
    program = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(program)
    asked = []
    monkeypatch.setattr(
        program, "_run", lambda command, *rest: asked.append((command, rest)) or "{}"
    )
    assert program.ask({"services": []}) == {}
    command, (_, given) = asked[0]
    assert command[1].endswith("/scripts/compose.sh")
    assert command[2:] == [
        *("exec", "-T", "langgraph-server"),
        *("python", "server_console.py", "services"),
    ]
    assert json.loads(given) == {"services": []}
