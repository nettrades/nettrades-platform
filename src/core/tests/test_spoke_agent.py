"""spoke-agent.py and install-spoke.sh: the NODE GPU worker.

Covers:
  - the address rpc-server listens on (never every interface);
  - private files (WireGuard key, config) written owner-only;
  - the system account rpc-server runs under when the agent is root (#161);
  - the installer building llama.cpp only from the pinned release (#161).

spoke-agent.py has a hyphen in its name, so it is loaded from its path
(fixture ``sa``) rather than imported. Nothing here needs root: os.geteuid,
pwd and grp are replaced with fakes.
"""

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


def test_explicit_override_wins(sa):
    assert (
        sa.choose_rpc_bind_host(True, "1.1.1.1", "10.44.0.7/32", override="127.0.0.1")
        == "127.0.0.1"
    )


# A wildcard RPC_HOST used to be accepted with a warning; it is now an error,
# both in choose_rpc_bind_host() and in RpcWorker.start() (RPC_HOST can reach
# the worker without passing through choose_rpc_bind_host).
@pytest.mark.parametrize("wildcard", ["0.0.0.0", "::"])
def test_wildcard_override_is_refused(sa, wildcard):
    with pytest.raises(ValueError, match="every interface"):
        sa.choose_rpc_bind_host(False, "192.168.1.5", None, override=wildcard)


@pytest.mark.parametrize("wildcard", ["0.0.0.0", "::"])
def test_worker_never_starts_on_a_wildcard(sa, monkeypatch, wildcard):
    started = []
    monkeypatch.setattr(sa, "_have", lambda _b: True)
    monkeypatch.setattr(sa.subprocess, "Popen", lambda *a, **k: started.append(a))
    assert sa.RpcWorker(None, 50052, host=wildcard).start() is False
    assert started == []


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


# ---- rpc-server account ----------------------------------------------------
# rpc_account_kwargs() decides which account rpc-server runs as. The tests
# fake "running as root" with os.geteuid and replace the account database
# (pwd, grp), so they run unprivileged on any Linux machine.


class _Pw:
    """Stand-in for a pwd.getpwnam() entry: only the IDs are used."""

    pw_uid, pw_gid = 990, 991


def _fake_groups(names):
    """grp.getgrnam replacement that knows only ``names`` (name -> gid)."""

    def getgrnam(name):
        if name not in names:
            raise KeyError(name)
        return type("G", (), {"gr_gid": names[name]})()

    return getgrnam


def test_as_root_rpc_server_runs_under_its_own_account(sa, monkeypatch):
    monkeypatch.setattr(sa.os, "geteuid", lambda: 0, raising=False)
    monkeypatch.setattr(sa.pwd, "getpwnam", lambda name: _Pw)
    monkeypatch.setattr(sa.grp, "getgrnam", _fake_groups({"video": 44, "render": 110}))
    assert sa.rpc_account_kwargs("nettrades-rpc") == {
        "user": 990,
        "group": 991,
        "extra_groups": [44, 110],
    }


def test_missing_gpu_groups_are_skipped(sa, monkeypatch):
    monkeypatch.setattr(sa.os, "geteuid", lambda: 0, raising=False)
    monkeypatch.setattr(sa.pwd, "getpwnam", lambda name: _Pw)
    monkeypatch.setattr(sa.grp, "getgrnam", _fake_groups({"video": 44}))
    assert sa.rpc_account_kwargs("nettrades-rpc")["extra_groups"] == [44]


def test_as_root_without_the_account_is_an_error(sa, monkeypatch):
    monkeypatch.setattr(sa.os, "geteuid", lambda: 0, raising=False)

    def missing(name):
        raise KeyError(name)

    monkeypatch.setattr(sa.pwd, "getpwnam", missing)
    with pytest.raises(RuntimeError, match="nettrades-rpc"):
        sa.rpc_account_kwargs("nettrades-rpc")


def test_not_root_changes_nothing(sa, monkeypatch):
    monkeypatch.setattr(sa.os, "geteuid", lambda: 1000, raising=False)
    assert sa.rpc_account_kwargs("nettrades-rpc") == {}


# RpcWorker.start() must hand the account to Popen and must start nothing at
# all when the account is missing, rather than fall back to root.
def test_worker_start_passes_the_account_to_popen(sa, monkeypatch, tmp_path):
    seen = {}

    class P:
        pid = 1
        stdout = iter(())

        def poll(self):
            return 0

    def popen(args, **kw):
        seen.update(kw)
        return P()

    monkeypatch.setattr(sa, "_have", lambda _b: True)
    monkeypatch.setattr(sa, "RPC_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(
        sa, "rpc_account_kwargs", lambda _u: {"user": 990, "group": 991}
    )
    monkeypatch.setattr(sa.os, "chown", lambda *a: None)
    monkeypatch.setattr(sa.subprocess, "Popen", popen)
    w = sa.RpcWorker(None, 50052, host="10.44.0.7")
    monkeypatch.setattr(w, "_watch", lambda: None)
    assert w.start() is True
    assert seen["user"] == 990 and seen["group"] == 991


def test_worker_refuses_to_start_when_the_account_is_missing(sa, monkeypatch, caplog):
    started = []

    def no_account(_u):
        raise RuntimeError("rpc-server account 'nettrades-rpc' does not exist")

    monkeypatch.setattr(sa, "_have", lambda _b: True)
    monkeypatch.setattr(sa, "rpc_account_kwargs", no_account)
    monkeypatch.setattr(sa.subprocess, "Popen", lambda *a, **k: started.append(a))
    with caplog.at_level("ERROR"):
        assert sa.RpcWorker(None, 50052, host="10.44.0.7").start() is False
    assert started == []
    assert any("nettrades-rpc" in r.message for r in caplog.records)


# ---- installer -------------------------------------------------------------
# install-spoke.sh needs root, apt and a GPU, so it is not run here. These
# tests read the script text and check the pieces that matter are present;
# the shell itself is checked by shellcheck in CI.
INSTALLER = (REPO / "scripts" / "install-spoke.sh").read_text()


def _sh_var(name):
    """Value of a top-level NAME="value" assignment in install-spoke.sh."""

    import re

    m = re.search(rf'^{name}="([^"]+)"$', INSTALLER, re.MULTILINE)
    assert m, f"{name} not set in install-spoke.sh"
    return m.group(1)


# The installer builds from source; the Launcher's bundle uses the release
# binaries. Both must be the same llama.cpp release, so a NODE never runs two
# versions. Upgrading one without the other fails here.
def test_installer_llama_pin_matches_the_node_runtime_lock():
    import json

    lock = json.loads((REPO / "launcher" / "node-runtime.lock.json").read_text())
    build = lock["llama_cpp"]["assets"]["linux-arm64"]["build"]
    assert _sh_var("LLAMA_CPP_TAG") == lock["llama_cpp"]["tag"] == build["tag"]
    assert _sh_var("LLAMA_CPP_COMMIT") == build["commit"]


def test_installer_never_builds_unpinned_master():
    assert "git clone --depth 1 https://github.com/ggml-org/llama.cpp" not in INSTALLER
    assert '"$LLAMA_CPP_COMMIT"' in INSTALLER  # checked-out commit is compared
    assert "refs/tags/${LLAMA_CPP_TAG}" in INSTALLER


def test_installer_creates_the_rpc_account_and_hands_it_the_cache():
    assert _sh_var("RPC_USER") == "nettrades-rpc"
    assert "useradd --system" in INSTALLER
    assert "/usr/sbin/nologin" in INSTALLER
    assert 'chown "$RPC_USER:$RPC_USER" "$RPC_CACHE_DIR"' in INSTALLER
    assert "Environment=RPC_USER=${RPC_USER}" in INSTALLER


# ---------------------------------------------------------------------------
# GPU worker safety limits (issue #172, docs/developer/node-host-safety.md
# sections 7 and 9). rpc-server (llama.cpp b13047) has no memory option, so
# the reserve is taken off the GPU memory the worker offers in its heartbeat:
# the Coordinator splits layers by that figure.
# ---------------------------------------------------------------------------


def _gpu(sa, mb):
    return sa.GPUInfo(index=0, vendor="amd", model="x", memory_mb=mb)


def test_offered_vram_keeps_the_display_reserve(sa):
    gpus = [_gpu(sa, 16384), _gpu(sa, 16384)]
    assert sa.offered_vram_mb(gpus, display=True) == 2 * (16384 - 1536)
    assert sa.offered_vram_mb(gpus, display=False) == 2 * (16384 - 512)


def test_offered_vram_never_negative(sa):
    assert sa.offered_vram_mb([_gpu(sa, 1024)], display=True) == 0


@pytest.mark.parametrize(
    "states,wsl,want",
    [
        (["disconnected", "connected"], False, True),
        (["disconnected", "unknown"], False, False),
        ([], False, True),  # unknown counts as a display
        (["disconnected"], True, True),  # WSL: the GPU drives Windows
    ],
)
def test_display_driven(sa, states, wsl, want):
    assert sa.display_driven(states, wsl) is want


def test_installer_unit_has_memory_and_priority_limits():
    text = (REPO / "scripts" / "install-spoke.sh").read_text()
    unit = text[text.index("[Service]") : text.index("[Install]")]
    for line in (
        "OOMScoreAdjust=500",
        "MemoryMax=${MEMORY_MAX}",
        "Nice=10",
        "CPUWeight=50",
    ):
        assert line in unit, line
