"""spoke-agent.py: rpc-server bind address and private-file handling."""

import importlib.util
import os
import stat
import sys

import pytest

from conftest import REPO


@pytest.fixture(scope="module")
def sa():
    spec = importlib.util.spec_from_file_location(
        "spoke_agent_under_test", REPO / "scripts" / "spoke-agent.py"
    )
    mod = importlib.util.module_from_spec(spec)
    sys.modules["spoke_agent_under_test"] = mod
    spec.loader.exec_module(mod)
    return mod


# ---- bind address ----------------------------------------------------------
def test_default_rpc_host_is_not_a_wildcard(sa):
    assert sa.RPC_HOST == ""
    w = sa.RpcWorker(None, 50052)
    assert w.host == "127.0.0.1"
    assert "0.0.0.0" not in w._build_args()
    assert w._build_args()[1:3] == ["-H", "127.0.0.1"]


def test_wireguard_mode_binds_the_tunnel_address(sa):
    assert sa.choose_rpc_bind_host(True, "192.168.1.5", "10.44.0.7/32") == "10.44.0.7"


def test_lan_mode_binds_the_lan_address_not_all_interfaces(sa):
    assert sa.choose_rpc_bind_host(False, "192.168.1.5", None) == "192.168.1.5"


@pytest.mark.parametrize(
    "use_wg,lan,wg",
    [
        (True, "192.168.1.5", None),
        (True, "192.168.1.5", ""),
        (True, "x", "not-an-ip/32"),
        (False, "", None),
        (False, "host.local", None),
        (False, "10.0.0.1\nX=1", None),
    ],
)
def test_missing_or_malformed_address_is_an_error_not_a_wildcard(sa, use_wg, lan, wg):
    with pytest.raises(ValueError):
        sa.choose_rpc_bind_host(use_wg, lan, wg)


def test_explicit_override_wins_and_wildcard_is_logged(sa, caplog):
    assert (
        sa.choose_rpc_bind_host(True, "1.1.1.1", "10.44.0.7/32", override="127.0.0.1")
        == "127.0.0.1"
    )
    with caplog.at_level("WARNING"):
        assert (
            sa.choose_rpc_bind_host(False, "192.168.1.5", None, override="0.0.0.0")
            == "0.0.0.0"
        )
    assert any("every interface" in r.message for r in caplog.records)


def test_supervisor_set_host_applies_to_every_worker(sa):
    sup = sa.MultiGpuRpcSupervisor([], base_port=50052)
    sup.set_host("10.44.0.7")
    assert all(w.host == "10.44.0.7" for w in sup.workers)
    assert all(a[2] == "10.44.0.7" for a in (w._build_args() for w in sup.workers))


# ---- private files ---------------------------------------------------------
@pytest.fixture()
def permissive_umask():
    old = os.umask(0)  # worst case: files would default to 0666
    yield
    os.umask(old)


def test_write_private_file_is_owner_only_even_with_umask_000(
    sa, tmp_path, permissive_umask
):
    p = tmp_path / "sub" / "secret.conf"
    sa.write_private_file(str(p), "PrivateKey = abc\n")
    assert p.read_text() == "PrivateKey = abc\n"
    assert stat.S_IMODE(os.stat(p).st_mode) == 0o600
    sa.write_private_file(str(p), "v2")  # overwrite keeps 0600
    assert stat.S_IMODE(os.stat(p).st_mode) == 0o600 and p.read_text() == "v2"
    assert [f.name for f in p.parent.iterdir()] == ["secret.conf"]  # no temp leftovers


def test_write_wg_config_never_world_readable(
    sa, tmp_path, monkeypatch, permissive_umask
):
    target = tmp_path / "wg" / "nettrades.conf"
    monkeypatch.setattr(sa, "WG_CONFIG_PATH", str(target))
    sa.write_wg_config(
        {
            "address": "10.44.0.7/32",
            "server_public_key": "PUB",
            "server_endpoint": "hub.example",
            "server_port": 51820,
            "allowed_ips": "10.44.0.0/24",
        },
        "PRIVATEKEY",
    )
    assert "PrivateKey = PRIVATEKEY" in target.read_text()
    assert stat.S_IMODE(os.stat(target).st_mode) == 0o600


def test_failed_write_leaves_no_temp_file(sa, tmp_path):
    class Boom:
        def __str__(self):
            raise RuntimeError("x")

    with pytest.raises(Exception):
        sa.write_private_file(str(tmp_path / "f"), Boom())  # type: ignore[arg-type]
    assert list(tmp_path.iterdir()) == []


def test_config_persistence_and_wg_use_the_private_writer():
    """Config and WG writes go through write_private_file (0600, umask-independent).

    The assertion uses a regex because write_private_file(CONFIG_FILE may be
    formatted across lines. The property being verified — that plain
    open(CONFIG_FILE, "w") is not used — is unchanged.
    """
    import re

    src = (REPO / "scripts" / "spoke-agent.py").read_text()
    assert 'with open(CONFIG_FILE, "w")' not in src
    assert 'with open(WG_CONFIG_PATH, "w")' not in src
    assert re.search(
        r"write_private_file\(\s*CONFIG_FILE", src
    ), "config write must go through write_private_file (see the function def)"
    assert re.search(
        r"write_private_file\(\s*WG_CONFIG_PATH", src
    ), "WG config write must go through write_private_file"


def test_no_dead_shutdown_method_and_no_undefined_self():
    src = (REPO / "scripts" / "spoke-agent.py").read_text()
    assert "def _shutdown(*_a)" not in src
