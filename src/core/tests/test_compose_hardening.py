"""Guard the compose-level hardening so it cannot silently regress."""

import re
from pathlib import Path

import pytest
import yaml

from conftest import REPO

COMPOSE = REPO / "deploy" / "docker" / "docker-compose.yaml"


@pytest.fixture(scope="module")
def services():
    return yaml.safe_load(COMPOSE.read_text())["services"]


def _vols(svc):
    return [str(v) for v in (svc.get("volumes") or [])]


@pytest.mark.parametrize("name", ["langgraph-server", "nettrades-ui"])
def test_web_facing_services_do_not_mount_docker_socket_or_env(services, name):
    vols = _vols(services[name])
    assert not any("docker.sock" in v for v in vols)
    sources = [v.split(":")[0] for v in vols]
    assert not any(src == ".env" or src.endswith("/.env") for src in sources), sources


def test_every_published_port_names_a_host_address(services):
    """A bare '8000:8000' binds 0.0.0.0 (and Docker bypasses UFW)."""
    allowed_public = {"traefik"}  # 80/443 only
    bad = []
    for name, svc in services.items():
        for p in svc.get("ports") or []:
            p = str(p)
            if name in allowed_public:
                continue
            host_part = p.split(":")[0]
            if host_part.isdigit():  # no host IP => wildcard bind
                bad.append(f"{name}: {p}")
    assert bad == [], f"ports published on all interfaces: {bad}"


def test_rpc_ports_are_not_world_reachable(services):
    for name, svc in services.items():
        for p in svc.get("ports") or []:
            if str(p).endswith(("50052", "50053")):
                assert not str(p).startswith(("0.0.0.0", "50052", "50053")), (name, p)


def test_the_cluster_engine_can_only_read_its_order_and_the_models(services):
    """Its messages come from other computers, so it holds nothing else. It is
    on at first (the module cluster): without an order it does nothing."""
    engine = services["llama-rpc-master"]
    assert engine["profiles"] == ["cluster"]
    assert "ports" not in engine and engine["networks"] == ["internal"]
    assert engine["read_only"] is True and engine["cap_drop"] == ["ALL"]
    assert engine["security_opt"] == ["no-new-privileges:true"]
    assert _vols(engine) == [
        "./dynamo-data/models:/models:ro",
        "./rpc.env:/etc/nettrades/rpc.env:ro",
    ]
    assert not {"environment", "env_file", "privileged", "deploy"} & set(engine)
    image = (REPO / engine["build"]["dockerfile"]).read_text()
    assert re.findall(r"^USER (.+)$", image, re.M) == ["engine"]


def test_a_computer_that_loses_its_power_is_noticed_in_seconds(services):
    """It closes no connection, and the engine waits for as long as Linux
    does: about 15 seconds with this setting, 15 minutes without."""
    assert services["llama-rpc-master"]["sysctls"] == ["net.ipv4.tcp_retries2=5"]


def test_the_coordinator_has_no_way_to_docker(services):
    """It starts and stops the cluster's engine with an order in a file."""
    image = (REPO / "deploy" / "docker" / "Dockerfile.langgraph").read_text()
    installs = "\n".join(
        l for l in image.splitlines() if not l.lstrip().startswith("#")
    )
    assert "docker.io" not in installs and "docker-ce" not in installs
    assert "docker-compose" not in installs
    vols = _vols(services["langgraph-server"])
    assert not any("docker.sock" in v or "docker-compose" in v for v in vols)


def _routes():
    text = (REPO / "deploy/docker/traefik/routes.yml").read_text(encoding="utf-8")
    return yaml.safe_load(text)["http"]["routers"]


def test_metrics_is_not_routed_through_traefik():
    assert "!PathPrefix(`/api/metrics`)" in _routes()["langgraph-api"]["rule"]


def test_langgraph_only_exposes_metrics_without_a_key(services):
    env = [
        e
        for e in services["langgraph-server"]["environment"]
        if e.startswith("AUTH_PUBLIC_PATHS")
    ]
    assert env == ["AUTH_PUBLIC_PATHS=/metrics"]


def test_the_entrance_knows_its_routes_from_a_file(services):
    """No service gives itself an address with a label, and no container can
    speak to Docker."""
    traefik = services["traefik"]
    assert traefik["networks"] == ["web"]
    assert "--providers.file.directory=/etc/traefik/routes" in traefik["command"]
    assert not [option for option in traefik["command"] if "providers.docker" in option]
    for name, service in services.items():
        assert not service.get("labels"), name
        assert not any("docker.sock" in volume for volume in _vols(service)), name


def test_only_these_have_an_address_outside():
    """Administration and engines have a port on the server itself."""
    leads_to = {route["service"] for route in _routes().values()}
    assert leads_to == {"langgraph-api", "keycloak", "nettrades-ui"}


def test_ui_requires_login_for_chat_by_default(services):
    env = {
        e.split("=", 1)[0]: e.split("=", 1)[1]
        for e in services["nettrades-ui"]["environment"]
        if "=" in e
    }
    assert env["ALLOW_ANONYMOUS_UI"] == "${ALLOW_ANONYMOUS_UI:-false}"
    assert "MAX_UPLOAD_BYTES" in env and "COOKIE_SECURE" in env


# ---- OpenBao: the unseal key must never reach application containers --------------
def _mounts(svc):
    return [str(v) for v in (svc.get("volumes") or [])]


def test_only_the_sidecar_mounts_the_unseal_key(services):
    """`bao operator generate-root` needs only the unseal key, so any container that can
    read it can mint a new root token (reproduced on OpenBao 2.5.0)."""
    readers = [
        n for n, s in services.items() if any("secrets/unseal" in m for m in _mounts(s))
    ]
    assert readers == ["openbao-unseal"]
    for name, svc in services.items():
        for m in _mounts(svc):
            src = m.split(":")[0]
            assert src.rstrip("/") not in (
                "./secrets",
                "secrets",
            ), f"{name} mounts the whole secrets dir: {m}"


def test_application_services_mount_only_the_read_only_token_directory(services):
    users = {
        n: [m for m in _mounts(s) if "/run/secrets" in m] for n, s in services.items()
    }
    users = {n: m for n, m in users.items() if m}
    assert "langgraph-server" in users
    for name, mounts in users.items():
        assert mounts == ["./secrets/app:/run/secrets:ro"], (name, mounts)


def test_only_the_gateway_can_read_the_credentials_of_connections(services):
    """And the key that opens the gateway is in it and in its one caller (#267)."""

    def users(folder):
        return {n for n, s in services.items() for m in _mounts(s) if folder in m}

    assert users("./secrets/connectors") == {"connector-gateway", "openbao-unseal"}
    assert users("./secrets/gateway-key") == {"connector-gateway", "langgraph-server"}
    gateway = services["connector-gateway"]
    assert all(m.endswith(":ro") for m in _mounts(gateway))
    assert gateway["read_only"] and gateway["cap_drop"] == ["ALL"]
    assert not gateway.get("ports") and not gateway.get("labels")
    assert "depends_on" not in gateway
    assert "connector-gateway" not in services["langgraph-server"].get("depends_on", {})


def test_sidecar_mounts_are_read_only_and_uid_is_configurable(services):
    sc = services["openbao-unseal"]
    assert all(m.endswith(":ro") for m in _mounts(sc)), _mounts(sc)
    assert sc["user"] == "${HOST_UID:-1000}:${HOST_GID:-1000}"


def test_sidecar_renews_the_periodic_token(services):
    script = services["openbao-unseal"]["command"][0]
    assert "bao token renew" in script and "86400" in script


def _pg_isready_calls():
    """Every line that runs pg_isready in the compose files, scripts and
    tests, as (path:line, text). This file is left out: it names the
    command in its own checks."""
    roots = [REPO / "deploy", REPO / "scripts", REPO / "src" / "core" / "tests"]
    calls = []
    for root in roots:
        for path in sorted(root.rglob("*")):
            if not path.is_file() or path.suffix not in {".yaml", ".yml", ".sh", ".py"}:
                continue
            if path.resolve() == Path(__file__).resolve():
                continue
            for n, line in enumerate(path.read_text(errors="replace").splitlines(), 1):
                if re.search(r"\bpg_isready\b", line) and not line.lstrip().startswith(
                    "#"
                ):
                    calls.append((f"{path.relative_to(REPO)}:{n}", line.strip()))
    return calls


def test_pg_isready_checks_over_tcp():
    """On first start the Postgres image runs a temporary server that
    listens only on the local socket, then restarts. A socket check can
    pass during that temporary server, and the next command then fails.
    Over TCP only the real server answers (#219)."""
    calls = _pg_isready_calls()
    assert calls, "expected pg_isready calls to check"
    bad = [
        f"{where}: {text}"
        for where, text in calls
        if "-h 127.0.0.1" not in text and "--host=127.0.0.1" not in text
    ]
    assert bad == [], "pg_isready must check over TCP (-h 127.0.0.1):\n" + "\n".join(
        bad
    )
