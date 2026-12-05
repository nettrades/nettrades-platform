"""Guard the compose-level hardening so it cannot silently regress."""
import yaml
import pytest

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


def test_metrics_is_not_routed_through_traefik(services):
    labels = services["langgraph-server"]["labels"]
    rule = [l for l in labels if "routers.langgraph-api.rule" in l][0]
    assert "!PathPrefix(`/api/metrics`)" in rule


def test_langgraph_only_exposes_metrics_without_a_key(services):
    env = [e for e in services["langgraph-server"]["environment"] if e.startswith("AUTH_PUBLIC_PATHS")]
    assert env == ["AUTH_PUBLIC_PATHS=/metrics"]


def test_odoo_router_does_not_declare_middlewares_twice(services):
    labels = [l for l in (services["odoo"].get("labels") or []) if l.split("=")[0].endswith(".middlewares")]
    keys = [l.split("=")[0] for l in labels]
    assert len(keys) == len(set(keys)), f"duplicate middlewares labels (last one silently wins): {labels}"


def test_ui_requires_login_for_chat_by_default(services):
    env = {e.split("=", 1)[0]: e.split("=", 1)[1] for e in services["nettrades-ui"]["environment"] if "=" in e}
    assert env["ALLOW_ANONYMOUS_UI"] == "${ALLOW_ANONYMOUS_UI:-false}"
    assert "MAX_UPLOAD_BYTES" in env and "COOKIE_SECURE" in env
