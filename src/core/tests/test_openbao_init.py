"""scripts/init-openbao.sh against a REAL OpenBao server (no Docker; BAO_LOCAL=1).

Skipped when no `bao` binary is available (set BAO_BIN, or put it on PATH).
CI downloads one; see .github/workflows/tests.yml.
"""

import json
import os
import re
import shutil
import signal
import socket
import stat
import subprocess
import threading
import time
from pathlib import Path

import pytest

from conftest import REPO

BAO = os.environ.get("BAO_BIN") or shutil.which("bao")
pytestmark = pytest.mark.skipif(not BAO, reason="no bao binary (set BAO_BIN)")
SCRIPT = REPO / "scripts" / "init-openbao.sh"


# The servers that these tests started.
_servers: list[subprocess.Popen] = []


def _end_servers():
    """End the servers that are still running, and only those: another bao
    server on this computer belongs to somebody else, for example to a part of
    the tests that runs at the same time."""
    while _servers:
        server = _servers.pop()
        if server.poll() is None:
            os.killpg(server.pid, signal.SIGKILL)
            server.wait(10)


@pytest.fixture(scope="session", autouse=True)
def _kill_orphan_bao_servers():
    """Kill any bao server that outlived its test.

    Under CI load some bao servers ignore SIGTERM, which leaves a child
    process holding pytest's stdout pipe. Without this teardown, the
    shell waits on the pipe long after pytest has exited.
    """
    yield
    _end_servers()


def test_only_the_servers_of_these_tests_are_ended():
    def server():  # looks like one: "bao server ..." in the list of processes
        return subprocess.Popen(
            ["bash", "-c", "exec -a 'bao server -config=x' sleep 60"],
            start_new_session=True,
        )

    ours, somebody_elses = server(), server()
    try:
        _servers.append(ours)
        _end_servers()
        assert ours.poll() == -signal.SIGKILL
        assert somebody_elses.poll() is None
    finally:
        for p in (ours, somebody_elses):
            if p.poll() is None:
                p.kill()
            p.wait(10)


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Vault:
    """A real OpenBao server with an empty folder of its own. The
    performance_multiplier only sets how long a server waits for others before
    it elects itself: 2 seconds instead of 10, for every test here."""

    def __init__(self, root: Path):
        self.root = root
        self.port, self.cport = _free_port(), _free_port()
        self.addr = f"http://127.0.0.1:{self.port}"
        self.data = root / "data"
        self.data.mkdir(parents=True, exist_ok=True)
        self.secrets = root / "secrets"
        self.envfile = root / ".env"
        self.envfile.write_text("EXISTING=1\n")
        (root / "cfg.hcl").write_text(f"""
ui = false
disable_mlock = true
storage "raft" {{ path = "{self.data}"  node_id = "t1"  performance_multiplier = 1 }}
listener "tcp" {{ address = "127.0.0.1:{self.port}"  cluster_address = "127.0.0.1:{self.cport}"  tls_disable = 1 }}
api_addr = "{self.addr}"
cluster_addr = "http://127.0.0.1:{self.cport}"
""")
        self.proc = None

    @property
    def env(self):
        return {
            "PATH": f"{Path(BAO).parent}:/usr/bin:/bin",
            "HOME": str(self.root),
            "BAO_LOCAL": "1",
            "BAO_ADDR": self.addr,
            "NETTRADES_SECRETS_DIR": str(self.secrets),
            "NETTRADES_ENV_FILE": str(self.envfile),
        }

    def start(self):
        self.proc = subprocess.Popen(
            [BAO, "server", f"-config={self.root / 'cfg.hcl'}"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        _servers.append(self.proc)
        for _ in range(80):
            if self.bao("status").returncode in (0, 2):
                return
            time.sleep(0.25)
        raise RuntimeError("bao server did not start")

    def stop(self):
        if self.proc and self.proc.poll() is None:
            os.killpg(self.proc.pid, signal.SIGTERM)
            self.proc.wait(10)

    def bao(self, *args, token=None, stdin=None):
        env = dict(self.env)
        if token:
            env["BAO_TOKEN"] = token
        return subprocess.run(
            [BAO, *args], env=env, input=stdin, capture_output=True, text=True
        )

    def script(self, *args, stdin=None):
        return subprocess.run(
            ["bash", str(SCRIPT), *args],
            env=self.env,
            input=stdin,
            capture_output=True,
            text=True,
            timeout=120,
        )

    # helpers
    def token(self):
        return (self.secrets / "app" / "openbao_token").read_text()

    def unseal_key(self):
        return (self.secrets / "unseal" / "openbao_unseal").read_text()

    def lookup(self, token):
        r = self.bao("token", "lookup", "-format=json", token=token)
        return json.loads(r.stdout)["data"] if r.returncode == 0 else None

    def recovery_token(self):
        return (self.secrets / "unseal" / "openbao_recover_token").read_text()

    def temp_root(self):
        # OpenBao 2.7.3+ requires auth on generate-root (2.5.0 allowed unauth).
        recover = self.recovery_token()
        init = json.loads(
            self.bao(
                "operator", "generate-root", "-init", "-format=json", token=recover
            ).stdout
        )
        enc = json.loads(
            self.bao(
                "operator",
                "generate-root",
                f"-nonce={init['nonce']}",
                "-format=json",
                self.unseal_key(),
                token=recover,
            ).stdout
        )["encoded_token"]
        return self.bao(
            "operator",
            "generate-root",
            f"-decode={enc}",
            f"-otp={init['otp']}",
            token=recover,
        ).stdout.strip()


@pytest.fixture()
def vault(tmp_path):
    v = Vault(tmp_path)
    v.start()
    yield v
    v.stop()


@pytest.fixture()
def ready(vault):
    r = vault.script("ensure")
    assert r.returncode == 0, r.stdout + r.stderr
    return vault


def mode(p):
    return stat.S_IMODE(os.stat(p).st_mode)


# ---- first run ---------------------------------------------------------------
def test_first_run_creates_the_split_layout_with_tight_permissions(ready):
    s = ready.secrets
    assert (s / "unseal" / "openbao_unseal").is_file() and (
        s / "app" / "openbao_token"
    ).is_file()
    assert (
        mode(s / "unseal" / "openbao_unseal") == 0o600
        and mode(s / "app" / "openbao_token") == 0o600
    )
    assert mode(s) == mode(s / "unseal") == mode(s / "app") == 0o700
    # the application directory must never contain the unseal key
    assert [p.name for p in (s / "app").iterdir()] == ["openbao_token"]
    assert not (s / "openbao_unseal").exists() and not (s / "openbao_token").exists()
    assert (
        "HOST_UID=" in ready.envfile.read_text()
        and "EXISTING=1" in ready.envfile.read_text()
    )
    assert ready.bao("status").returncode == 0  # unsealed


def test_service_token_is_periodic_and_renewable(ready):
    info = ready.lookup(ready.token())
    assert info["period"] == 720 * 3600
    assert info["renewable"] is True
    assert (
        info["policies"] == ["default", "nettrades-read"]
        or "nettrades-read" in info["policies"]
    )


def test_service_token_is_read_only(ready):
    root = ready.temp_root()
    assert (
        ready.bao(
            "kv",
            "put",
            "-mount=secret",
            "nettrades/global",
            "OPENAI_API_KEY=sk-1",
            token=root,
        ).returncode
        == 0
    )
    tok = ready.token()
    got = ready.bao(
        "kv",
        "get",
        "-mount=secret",
        "-field=OPENAI_API_KEY",
        "nettrades/global",
        token=tok,
    )
    assert got.stdout.strip() == "sk-1"
    denied = ready.bao(
        "kv", "patch", "-mount=secret", "nettrades/global", "X=1", token=tok
    )
    assert denied.returncode != 0 and "permission denied" in denied.stderr
    other = ready.bao("kv", "get", "-mount=secret", "other/path", token=tok)
    assert "permission denied" in other.stderr


def test_no_root_token_is_left_behind(ready):
    st = json.loads(
        ready.bao(
            "operator",
            "generate-root",
            "-status",
            "-format=json",
            token=ready.recovery_token(),
        ).stdout
    )
    assert st["started"] is False


def test_second_run_is_a_noop(ready):
    before = (ready.token(), ready.unseal_key())
    r = ready.script("ensure")
    assert r.returncode == 0 and "ready" in r.stdout and "first run" not in r.stdout
    assert (ready.token(), ready.unseal_key()) == before


# ---- restart / unseal --------------------------------------------------------
def test_resealed_vault_is_unsealed_again(ready):
    ready.stop()
    ready.start()
    assert ready.bao("status").returncode == 2  # sealed after restart
    r = ready.script("ensure")
    assert r.returncode == 0, r.stdout + r.stderr
    assert ready.bao("status").returncode == 0


def test_sealed_without_the_key_is_a_clear_error(ready):
    ready.stop()
    ready.start()
    (ready.secrets / "unseal" / "openbao_unseal").unlink()
    r = ready.script("ensure")
    assert r.returncode != 0 and "openbao_unseal is missing" in r.stderr


# ---- upgrade from the flat layout / non-periodic token ----------------------------
def test_legacy_flat_layout_is_migrated(ready):
    s = ready.secrets
    shutil.move(s / "unseal" / "openbao_unseal", s / "openbao_unseal")
    shutil.move(s / "app" / "openbao_token", s / "openbao_token")
    r = ready.script("ensure")
    assert r.returncode == 0, r.stdout + r.stderr
    assert (s / "unseal" / "openbao_unseal").is_file() and (
        s / "app" / "openbao_token"
    ).is_file()
    assert not (s / "openbao_unseal").exists() and not (s / "openbao_token").exists()
    assert mode(s / "unseal" / "openbao_unseal") == 0o600


def test_non_periodic_token_is_replaced_and_old_one_revoked(ready):
    """The previous script's token: -ttl=87600h, capped by the server to ~32 days."""
    root = ready.temp_root()
    old = json.loads(
        ready.bao(
            "token",
            "create",
            "-orphan",
            "-policy=nettrades-read",
            "-ttl=87600h",
            "-format=json",
            token=root,
        ).stdout
    )["auth"]["client_token"]
    ready.bao("token", "revoke", "-self", token=root)
    (ready.secrets / "app" / "openbao_token").write_text(old)
    assert "period" not in ready.lookup(old) or not ready.lookup(old).get("period")
    r = ready.script("ensure")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "not periodic" in r.stderr
    new = ready.token()
    assert new != old and ready.lookup(new)["period"] == 720 * 3600
    assert ready.lookup(old) is None  # revoked


def test_expired_or_invalid_token_is_replaced(ready):
    (ready.secrets / "app" / "openbao_token").write_text("s.not-a-real-token")
    r = ready.script("ensure")
    assert r.returncode == 0, r.stdout + r.stderr
    assert ready.lookup(ready.token())["period"] == 720 * 3600


# ---- renew / rotate ------------------------------------------------------------
def test_renew_succeeds_and_rotate_issues_a_new_token(ready):
    assert ready.script("renew").returncode == 0
    old = ready.token()
    r = ready.script("rotate-token")
    assert r.returncode == 0, r.stdout + r.stderr
    assert ready.token() != old and ready.lookup(old) is None
    assert ready.lookup(ready.token())["period"] == 720 * 3600
    assert (
        json.loads(
            ready.bao(
                "operator",
                "generate-root",
                "-status",
                "-format=json",
                token=ready.recovery_token(),
            ).stdout
        )["started"]
        is False
    )


def test_renew_with_dead_token_explains_how_to_recover(ready):
    (ready.secrets / "app" / "openbao_token").write_text("s.dead")
    r = ready.script("renew")
    assert r.returncode != 0 and "rotate-token" in r.stderr


# ---- put -----------------------------------------------------------------------
def _read(ready, name, tenant="global"):
    r = ready.bao(
        "kv",
        "get",
        "-mount=secret",
        f"-field={name}",
        f"nettrades/{tenant}",
        token=ready.token(),
    )
    return r.stdout.strip() if r.returncode == 0 else None


def test_put_stores_secrets_merges_and_leaves_no_root(ready):
    assert ready.script("put", "OPENAI_API_KEY", stdin="sk-first").returncode == 0
    assert ready.script("put", "ANTHROPIC_API_KEY", stdin="sk-second").returncode == 0
    assert _read(ready, "OPENAI_API_KEY") == "sk-first"  # not wiped by the second put
    assert _read(ready, "ANTHROPIC_API_KEY") == "sk-second"
    assert (
        ready.script("put", "OPENAI_API_KEY", "acme", stdin="sk-acme").returncode == 0
    )
    assert (
        _read(ready, "OPENAI_API_KEY", "acme") == "sk-acme"
        and _read(ready, "OPENAI_API_KEY") == "sk-first"
    )
    assert ready.script("put", "OPENAI_API_KEY", stdin="sk-rotated").returncode == 0
    assert (
        _read(ready, "OPENAI_API_KEY") == "sk-rotated"
        and _read(ready, "ANTHROPIC_API_KEY") == "sk-second"
    )
    assert (
        json.loads(
            ready.bao(
                "operator",
                "generate-root",
                "-status",
                "-format=json",
                token=ready.recovery_token(),
            ).stdout
        )["started"]
        is False
    )


def test_put_value_with_special_characters_is_stored_verbatim(ready):
    nasty = "p@ss w0rd'\"$(id);`x`\\n#=&"
    assert ready.script("put", "WEIRD", stdin=nasty).returncode == 0
    assert _read(ready, "WEIRD") == nasty


@pytest.mark.parametrize(
    "name,tenant",
    [
        ("1bad", "global"),
        ("a b", "global"),
        ("x;y", "global"),
        ("OK", "../global"),
        ("OK", "A"),
        ("OK", "a/b"),
        ("", "global"),
    ],
)
def test_put_rejects_bad_names_and_tenants(ready, name, tenant):
    r = ready.script("put", name, tenant, stdin="v")
    assert r.returncode != 0 and "invalid" in r.stderr


def test_put_rejects_empty_value(ready):
    r = ready.script("put", "EMPTY", stdin="")
    assert r.returncode != 0 and "no value" in r.stderr
    assert _read(ready, "EMPTY") is None


def test_put_does_not_put_the_value_on_the_command_line():
    src = SCRIPT.read_text()
    assert '"$name=-"' in src and '"$name=$value"' not in src


# ---- misc ----------------------------------------------------------------------
def test_unknown_mode_prints_usage(vault):
    r = vault.script("frobnicate")
    assert r.returncode != 0 and "usage" in r.stderr


def test_prepare_creates_directories_without_touching_the_vault(vault):
    r = vault.script("prepare")
    assert r.returncode == 0
    assert mode(vault.secrets / "unseal") == mode(vault.secrets / "app") == 0o700
    assert vault.bao("status").returncode == 2  # still uninitialised


# ---- the sidecar loop from docker-compose.yaml, run for real -------------------------
def _sidecar_script(vault, sleep="1"):
    import yaml

    svc = yaml.safe_load((REPO / "deploy/docker/docker-compose.yaml").read_text())[
        "services"
    ]["openbao-unseal"]
    body = svc["command"][0].replace("$$", "$")
    return (
        body.replace("/openbao/unseal", str(vault.secrets / "unseal"))
        .replace("/openbao/token", str(vault.secrets / "app"))
        .replace("/openbao/provider", str(vault.secrets / "provider"))
        .replace("/openbao/connectors", str(vault.secrets / "connectors"))
        .replace("sleep 30", f"sleep {sleep}")
    )


def _run_sidecar(vault, until, timeout=60, path=None):
    """Runs the sidecar until it has printed `until`, and returns what it said.

    It waits for the line, not for a number of seconds: how long a vault needs
    to open depends on how busy the computer is. After `timeout` seconds it
    returns what there is, and the caller's assertion shows what is missing.
    `path` is a folder with another `bao` in it, to be found first.
    """
    env = {**vault.env, "BAO_ADDR": vault.addr}
    if path:
        env["PATH"] = f"{path}:{env['PATH']}"
    p = subprocess.Popen(
        ["sh", "-c", _sidecar_script(vault)],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        start_new_session=True,
    )
    give_up = threading.Timer(timeout, os.killpg, (p.pid, signal.SIGKILL))
    give_up.start()
    said = ""
    for line in p.stdout:
        said += line
        if until in line:
            break
    give_up.cancel()
    if p.poll() is None:
        os.killpg(p.pid, signal.SIGKILL)
    p.wait(10)
    return said + p.stdout.read()


def test_sidecar_unseals_after_a_restart_and_renews_the_tokens(ready):
    ready.stop()
    ready.start()
    assert ready.bao("status").returncode == 2  # sealed
    out = _run_sidecar(ready, until="gateway token renewed")
    assert "unsealing" in out
    assert ready.bao("status").returncode == 0  # unsealed by the sidecar loop
    for name in ("service", "recovery", "provider", "gateway"):
        assert f"{name} token renewed" in out, out
    assert ready.lookup(ready.token())["period"] == 720 * 3600


def test_sidecar_reports_a_failed_renewal_instead_of_hiding_it(ready):
    (ready.secrets / "app" / "openbao_token").write_text("s.dead")
    out = _run_sidecar(ready, until="gateway token renewed")
    assert "service token renewal failed" in out and "rotate-token" in out
    # The other tokens are renewed all the same.
    for name in ("recovery", "provider", "gateway"):
        assert f"{name} token renewed" in out, out


def test_sidecar_tries_again_when_the_vault_has_only_just_been_unsealed(tmp_path):
    """For a moment after an unseal the vault has no leader and refuses every
    write, a renewal too. The token is fine, so the sidecar tries again at its
    next pass and doesn't tell anyone to replace it. A stand-in for `bao` gives
    the answer that a real server gives in that moment, for the first renewal
    of each token."""
    vault = Vault(tmp_path / "vault")
    for folder, name in (
        ("unseal", "openbao_unseal"),
        ("unseal", "openbao_recover_token"),
        ("app", "openbao_token"),
        ("provider", "openbao_provider_token"),
        ("connectors", "openbao_token"),
    ):
        (vault.secrets / folder).mkdir(parents=True, exist_ok=True)
        (vault.secrets / folder / name).write_text(f"{folder}-{name}-value")
    stand_in = tmp_path / "bin"
    stand_in.mkdir()
    (stand_in / "bao").write_text(f"""#!/bin/sh
case "$1 $2" in
  "status "*) printf 'Initialized  true\\nSealed  false\\n' ;;
  "token renew")
    seen="{tmp_path}/seen-$BAO_TOKEN"
    [ -e "$seen" ] && exit 0
    : > "$seen"
    echo "Error renewing token: Error making API request." >&2
    echo "URL: PUT http://127.0.0.1:8200/v1/auth/token/renew-self" >&2
    echo "Code: 500. Errors:" >&2
    echo "* local node not active but active cluster node not found" >&2
    exit 2 ;;
  *) echo "unexpected: bao $*" >&2; exit 1 ;;
esac
""")
    (stand_in / "bao").chmod(0o755)
    out = _run_sidecar(vault, until="gateway token renewed", timeout=15, path=stand_in)
    for name in ("service", "recovery", "provider", "gateway"):
        assert f"{name} token renewed" in out, out
    assert "rotate" not in out and "unexpected" not in out, out
    # The tokens themselves never reach the log.
    assert "-value" not in out, out


def test_sidecar_never_needs_anything_from_the_application_directory_but_the_token():
    """The key and the tokens it renews are the only files that it names."""
    import yaml

    text = (REPO / "deploy/docker/docker-compose.yaml").read_text()
    script = yaml.safe_load(text)["services"]["openbao-unseal"]["command"][0]
    assert "/openbao/secrets" not in text
    assert set(re.findall(r"/openbao/[\w./-]+", script)) == {
        "/openbao/unseal/openbao_unseal",
        "/openbao/unseal/openbao_recover_token",
        "/openbao/token/openbao_token",
        "/openbao/provider/openbao_provider_token",
        "/openbao/connectors/openbao_token",
    }


# ---- provider credential token (#180) -----------------------------------------
# The Coordinator stores the credentials of registered inference providers
# under secret/nettrades-providers/<name>. It writes them with a separate
# periodic token, in secrets/provider/, that can touch only that path. The
# services' token stays read-only and can't read them.
def provider_token(v):
    return (v.secrets / "provider" / "openbao_provider_token").read_text()


def test_first_run_creates_the_provider_token(ready):
    s = ready.secrets
    assert mode(s / "provider") == 0o700
    assert mode(s / "provider" / "openbao_provider_token") == 0o600
    assert [p.name for p in (s / "provider").iterdir()] == ["openbao_provider_token"]
    info = ready.lookup(provider_token(ready))
    assert info["period"] == 720 * 3600 and info["renewable"] is True
    assert "nettrades-providers" in info["policies"]
    assert "nettrades-read" not in info["policies"]


def test_provider_token_can_only_manage_provider_credentials(ready):
    tok = provider_token(ready)
    put = ready.bao(
        "kv",
        "put",
        "-mount=secret",
        "nettrades-providers/dc1",
        "api_key=k-1",
        token=tok,
    )
    assert put.returncode == 0, put.stderr
    got = ready.bao(
        "kv",
        "get",
        "-mount=secret",
        "-field=api_key",
        "nettrades-providers/dc1",
        token=tok,
    )
    assert got.stdout.strip() == "k-1"
    gone = ready.bao(
        "kv",
        "metadata",
        "delete",
        "-mount=secret",
        "nettrades-providers/dc1",
        token=tok,
    )
    assert gone.returncode == 0, gone.stderr
    # Nothing else: not the services' secrets, not other paths.
    for path in ("nettrades/global", "other/path"):
        r = ready.bao("kv", "get", "-mount=secret", path, token=tok)
        assert "permission denied" in r.stderr, path
    # And the services' read-only token can't read provider credentials.
    ready.bao(
        "kv",
        "put",
        "-mount=secret",
        "nettrades-providers/dc2",
        "api_key=k-2",
        token=tok,
    )
    r = ready.bao(
        "kv", "get", "-mount=secret", "nettrades-providers/dc2", token=ready.token()
    )
    assert "permission denied" in r.stderr


def test_existing_install_without_a_provider_token_gets_one(ready):
    p = ready.secrets / "provider" / "openbao_provider_token"
    p.unlink()
    r = ready.script("ensure")
    assert r.returncode == 0, r.stdout + r.stderr
    assert p.is_file() and mode(p) == 0o600
    assert "nettrades-providers" in ready.lookup(p.read_text())["policies"]
    # The services' token is unchanged.
    assert ready.lookup(ready.token()) is not None


def test_rotate_provider_token_revokes_the_old_one(ready):
    old = provider_token(ready)
    r = ready.script("rotate-provider-token")
    assert r.returncode == 0, r.stdout + r.stderr
    new = provider_token(ready)
    assert new != old
    assert ready.lookup(old) is None
    assert ready.lookup(new) is not None
    assert old not in r.stdout + r.stderr and new not in r.stdout + r.stderr


# ---- the credentials of business systems (#267) -------------------------------
def gateway_token(v):
    return (v.secrets / "connectors" / "openbao_token").read_text()


def test_the_coordinator_writes_and_only_the_gateway_reads(ready, monkeypatch):
    """Through the code of both, against a real OpenBao."""
    import asyncio

    import connections

    monkeypatch.syspath_prepend(str(REPO / "nettrades-connectors"))
    from gateway.access import Connections

    address = ready.env["BAO_ADDR"]
    writer = ready.secrets / "provider" / "openbao_provider_token"
    reader = ready.secrets / "connectors" / "openbao_token"
    kept = {"kind": "odoo", "endpoint": "https://erp.example.org", "api_key": "k-1"}

    async def use():
        store = connections.Store(address, writer)
        await store.put("erp", "access", kept, new=True)
        await store.put("erp", "rules", {"enabled": True, "capabilities": []})
        with pytest.raises(connections.Exists):
            await store.put("erp", "access", kept, new=True)
        found = Connections(address, reader)
        assert (await found._read("erp", "access"))[0] == kept
        await found.close()
        await store.forget("erp")

    asyncio.run(use())


def test_the_rights_of_the_two_tokens(ready):
    path = "nettrades-connections/erp/access"
    writer, reader = provider_token(ready), gateway_token(ready)

    def kv(token, *args):
        r = ready.bao("kv", *args, token=token)
        assert r.returncode == 0 or "permission denied" in r.stderr, r.stderr
        return r.returncode == 0

    assert kv(writer, "put", "-mount=secret", path, "api_key=k-1")
    assert not kv(writer, "get", "-mount=secret", path)
    assert kv(reader, "get", "-mount=secret", path)
    assert not kv(ready.token(), "get", "-mount=secret", path)
    assert not kv(reader, "put", "-mount=secret", path, "api_key=k-2")
    assert not kv(reader, "metadata", "delete", "-mount=secret", path)
    for other in ("nettrades/global", "nettrades-providers/dc1", "other/path"):
        assert not kv(reader, "get", "-mount=secret", other), other


def test_the_files_of_the_gateway(ready):
    s = ready.secrets
    key = s / "gateway-key" / "key"
    assert mode(s / "connectors") == mode(s / "gateway-key") == 0o700
    assert mode(key) == mode(s / "connectors" / "openbao_token") == 0o600
    assert re.fullmatch("[0-9a-f]{64}", key.read_text())
    before = key.read_text(), gateway_token(ready)
    assert ready.script("ensure").returncode == 0
    assert (key.read_text(), gateway_token(ready)) == before


def test_an_existing_install_gets_the_gateways_token(ready):
    (ready.secrets / "connectors" / "openbao_token").unlink()
    r = ready.script("ensure")
    assert r.returncode == 0, r.stdout + r.stderr
    assert ready.lookup(gateway_token(ready))["policies"].count("nettrades-connectors")
    old = gateway_token(ready)
    r = ready.script("rotate-gateway-token")
    assert r.returncode == 0, r.stdout + r.stderr
    assert ready.lookup(old) is None and ready.lookup(gateway_token(ready))
    assert old not in r.stdout + r.stderr
    assert gateway_token(ready) not in r.stdout + r.stderr


# -----------------------------------------------------------------------------
# #261: administrator secrets (Keycloak's break-glass administrator), under
# secret/nettrades-admin/, readable by no service token
# -----------------------------------------------------------------------------
def test_admin_secrets_round_trip_and_leave_no_root(ready):
    assert (
        ready.script(
            "admin-put", "KEYCLOAK_BREAK_GLASS_PASSWORD", stdin="glass-1"
        ).returncode
        == 0
    )
    r = ready.script("admin-get", "KEYCLOAK_BREAK_GLASS_PASSWORD")
    assert r.returncode == 0 and r.stdout == "glass-1"
    assert "glass-1" not in r.stderr
    assert (
        ready.script(
            "admin-put", "KEYCLOAK_BREAK_GLASS_USER", stdin="nettrades-break-glass"
        ).returncode
        == 0
    )
    # Merged, not replaced.
    assert (
        ready.script("admin-get", "KEYCLOAK_BREAK_GLASS_PASSWORD").stdout == "glass-1"
    )
    assert ready.script("admin-delete", "KEYCLOAK_BREAK_GLASS_PASSWORD").returncode == 0
    r = ready.script("admin-get", "KEYCLOAK_BREAK_GLASS_PASSWORD")
    assert r.returncode != 0 and r.stdout == ""
    assert (
        ready.script("admin-get", "KEYCLOAK_BREAK_GLASS_USER").stdout
        == "nettrades-break-glass"
    )
    status = ready.bao(
        "operator",
        "generate-root",
        "-status",
        "-format=json",
        token=ready.recovery_token(),
    )
    assert json.loads(status.stdout)["started"] is False


def test_the_access_of_a_connected_system(ready):
    """scripts/keycloak-mail-console.py reads the mail server with it (#624)."""
    access = {"endpoint": "smtp://mail.example.org:587", "api_key": 'it\'s "one"'}
    made = ready.bao(
        *("kv", "put", "-mount=secret", "nettrades-connections/nettrades-mail/access"),
        "-",
        token=ready.temp_root(),
        stdin=json.dumps(access),
    )
    assert made.returncode == 0, made.stderr
    r = ready.script("connection-get", "nettrades-mail")
    assert r.returncode == 0 and json.loads(r.stdout) == access
    assert "one" not in r.stderr
    for name in ("nobody", "../nettrades-admin/keycloak", "a/b", ""):
        r = ready.script("connection-get", name)
        assert r.returncode != 0 and r.stdout == ""


def test_no_service_token_can_read_admin_secrets(ready):
    assert (
        ready.script(
            "admin-put", "KEYCLOAK_BREAK_GLASS_PASSWORD", stdin="glass-2"
        ).returncode
        == 0
    )
    provider = (ready.secrets / "provider" / "openbao_provider_token").read_text()
    for tok in (ready.token(), provider):
        r = ready.bao(
            "kv", "get", "-mount=secret", "nettrades-admin/keycloak", token=tok
        )
        assert r.returncode != 0 and "glass-2" not in r.stdout


def test_admin_secret_names_are_checked(ready):
    for bad in ("1bad", "a b", "x;y", ""):
        r = ready.script("admin-put", bad, stdin="v")
        assert r.returncode != 0 and "invalid" in r.stderr


# ---- the key of the file store (#274) ----------------------------------------
FILES_KEY = "transit/{}/nettrades-files"


def test_the_coordinator_can_use_the_key_of_the_files_and_no_more(ready):
    """Through the code of the file store, and with the CLI for the rest."""
    import asyncio

    import file_store

    address = ready.env["BAO_ADDR"]
    token_file = ready.secrets / "provider" / "openbao_provider_token"

    async def use():
        keys = file_store.Transit(address, token_file)
        wrapped = await keys.new_key("tnt_a")
        key = await keys.open("tnt_a", wrapped)
        again = file_store.Transit(address, token_file)
        assert await again.open("tnt_a", wrapped) == key and len(key) == 32
        with pytest.raises(file_store.Unavailable):
            await again.open("tnt_b", wrapped)

    asyncio.run(use())

    tok = provider_token(ready)
    for args in (
        ("read", FILES_KEY.format("keys")),
        ("read", "transit/export/encryption-key/nettrades-files"),
        ("delete", FILES_KEY.format("keys")),
        ("write", "-f", "transit/keys/another"),
        ("write", "transit/keys/nettrades-files/config", "deletion_allowed=true"),
    ):
        r = ready.bao(*args, token=tok)
        assert "permission denied" in r.stderr, args
    # The services' token can't open a data key.
    r = ready.bao(
        "write",
        FILES_KEY.format("decrypt"),
        "ciphertext=vault:v1:AAAA",
        token=ready.token(),
    )
    assert "permission denied" in r.stderr


def test_the_coordinator_signs_the_record_and_can_not_take_it_back(ready):
    """Through the code of the record, and with the CLI for the rest (#621)."""
    import asyncio

    import audit_chain

    token_file = ready.secrets / "provider" / "openbao_provider_token"
    vault = audit_chain.Vault(ready.env["BAO_ADDR"], token_file)
    names = ("2026-12-01T09Z", "2026-12-01T10Z")

    async def use():
        assert await vault.names() == []
        for name in reversed(names):
            one = {"number": 1, "sum": "ab", "at": name}
            one["signature"] = await vault.sign(audit_chain.signed_text(one))
            assert await vault.keep(name, one) is True
        assert await vault.keep(name, one | {"sum": "cd"}) is False
        assert await vault.names() == list(names)
        assert await vault.read(name) == one
        assert await vault.read("2026-12-01T11Z") is None
        keys = await vault.public_keys()
        text = audit_chain.signed_text(one)
        assert audit_chain.signed_by(text, one["signature"], keys)
        assert not audit_chain.signed_by(text + b" ", one["signature"], keys)

    asyncio.run(use())

    tok, kept = provider_token(ready), f"nettrades-audit/{names[0]}"
    for args in (
        ("kv", "put", "-mount=secret", kept, "sum=cd"),
        ("kv", "patch", "-mount=secret", "-method=rw", kept, "sum=cd"),
        ("kv", "delete", "-mount=secret", kept),
        ("kv", "destroy", "-mount=secret", "-versions=1", kept),
        ("kv", "metadata", "delete", "-mount=secret", kept),
        ("read", "transit/export/signing-key/nettrades-audit"),
        ("delete", "transit/keys/nettrades-audit"),
        ("write", "-f", "transit/keys/nettrades-audit/rotate"),
    ):
        r = ready.bao(*args, token=tok)
        assert "permission denied" in r.stderr, (args, r.stderr)
    # The services' token can't sign, and can't read a checkpoint.
    for args in (
        ("write", "transit/sign/nettrades-audit", "input=YQ=="),
        ("kv", "get", "-mount=secret", kept),
    ):
        r = ready.bao(*args, token=ready.token())
        assert "permission denied" in r.stderr, args


OLD_POLICIES = {
    # From before the file store (#274), and from before the connections (#267).
    "no_files": 'path "secret/data/nettrades-providers/*" { capabilities = ["read"] }',
    "no_connections": """path "transit/datakey/plaintext/nettrades-files" {
        capabilities = ["update"] }
        path "transit/decrypt/nettrades-files" { capabilities = ["update"] }""",
    # From before the signed record of changes (#621).
    "no_audit": """path "transit/datakey/plaintext/nettrades-files" {
        capabilities = ["update"] }
        path "transit/decrypt/nettrades-files" { capabilities = ["update"] }
        path "secret/data/nettrades-connections/*" {
        capabilities = ["create", "update"] }""",
    # From before the saved assistants (#288).
    "no_packages": """path "transit/datakey/plaintext/nettrades-files" {
        capabilities = ["update"] }
        path "transit/decrypt/nettrades-files" { capabilities = ["update"] }
        path "secret/data/nettrades-connections/*" {
        capabilities = ["create", "update"] }
        path "transit/sign/nettrades-audit" { capabilities = ["update"] }""",
}


@pytest.mark.parametrize("before", OLD_POLICIES)
def test_an_existing_install_gets_the_rights_once_and_keeps_the_key(
    ready, tmp_path, before
):
    """The next `ensure` gives the Coordinator the rights that are new. Another
    `ensure` changes neither the key of the files nor the token."""
    import asyncio

    import file_store

    token_file = ready.secrets / "provider" / "openbao_provider_token"
    keys = file_store.Transit(ready.env["BAO_ADDR"], token_file)
    wrapped = asyncio.run(keys.new_key("tnt_a"))

    # As it was: a policy without the key. The script's own functions write it.
    (tmp_path / "lib").symlink_to(SCRIPT.parent / "lib")
    functions = SCRIPT.read_text().split('\ncase "${1:-ensure}" in')[0]
    policy = OLD_POLICIES[before]
    old = tmp_path / "old.sh"
    old.write_text(
        f"{functions}\nacquire_root\nprintf '%s' '{policy}' | bao env"
        ' BAO_TOKEN="$ROOT_TOKEN" bao policy write nettrades-providers -\n'
        "release_root\n"
    )
    r = subprocess.run(["bash", old], env=ready.env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    if before == "no_files":
        with pytest.raises(file_store.Unavailable):
            asyncio.run(keys.new_key("tnt_a"))
    connection = ("kv", "put", "-mount=secret", "nettrades-connections/a/rules", "a=1")
    sign = ("write", "transit/sign/nettrades-audit", "input=YQ==")
    r = ready.bao(*connection, token=provider_token(ready))
    if before not in ("no_audit", "no_packages"):
        assert "Code: 403" in r.stderr, r.stderr
    r = ready.bao(*sign, token=provider_token(ready))
    if before != "no_packages":
        assert "Code: 403" in r.stderr, r.stderr
    package = ("write", "transit/sign/nettrades-packages", "input=YQ==")
    r = ready.bao(*package, token=provider_token(ready))
    assert "Code: 403" in r.stderr, r.stderr

    r = ready.script("ensure")
    assert "rights in OpenBao up to date" in r.stdout + r.stderr
    token = provider_token(ready)
    assert ready.bao(*connection, token=token).returncode == 0
    assert ready.bao(*sign, token=token).returncode == 0
    assert ready.bao(*package, token=token).returncode == 0
    r = ready.script("ensure")
    assert "rights in OpenBao" not in r.stdout + r.stderr
    assert provider_token(ready) == token
    assert len(asyncio.run(keys.open("tnt_a", wrapped))) == 32


# ---- snapshots (#614) ----------------------------------------------------------
def snapshot(vault):
    r = subprocess.run(
        ["bash", str(SCRIPT), "snapshot"],
        env=vault.env,
        capture_output=True,
        timeout=60,
    )
    assert r.returncode == 0, r.stderr
    return r.stdout


def restore(vault, data):
    return subprocess.run(
        ["bash", str(SCRIPT), "restore-snapshot"],
        env=vault.env,
        input=data,
        capture_output=True,
        timeout=120,
    )


@pytest.fixture()
def empty(tmp_path):
    v = Vault(tmp_path / "new")
    v.start()
    yield v
    v.stop()


def test_a_snapshot_taken_in_use_opens_on_another_computer(ready, empty):
    assert ready.script("put", "BEFORE", stdin="one").returncode == 0
    stop = threading.Event()

    root = ready.temp_root()

    def write():
        while not stop.is_set():
            ready.bao("kv", "put", "-mount=secret", "nettrades/busy", "X=1", token=root)

    busy = threading.Thread(target=write)
    busy.start()
    try:
        data = snapshot(ready)
    finally:
        stop.set()
        busy.join(30)
    # No token that could read all of it stays behind, and none of it is readable.
    assert b"BEFORE" not in data and ready.unseal_key().encode() not in data
    assert ready.script("put", "AFTER", stdin="two").returncode == 0

    shutil.copytree(ready.secrets, empty.secrets)
    r = restore(empty, data)
    assert r.returncode == 0, r.stdout + r.stderr
    get = ["kv", "get", "-mount=secret", "-format=json", "nettrades/global"]
    values = json.loads(empty.bao(*get, token=ready.token()).stdout)["data"]["data"]
    assert values == {"BEFORE": "one"}
    # It goes on as a normal installation, also after a restart.
    empty.stop()
    empty.start()
    assert empty.script("ensure").returncode == 0
    assert empty.script("put", "LATER", stdin="three").returncode == 0


def test_a_snapshot_never_replaces_an_openbao_that_has_data(ready):
    data = snapshot(ready)
    assert ready.script("put", "KEEP", stdin="me").returncode == 0
    r = restore(ready, data)
    assert r.returncode != 0 and b"empty OpenBao" in r.stderr
    assert ready.script("ensure").returncode == 0


def test_without_the_unseal_key_the_restored_snapshot_stays_sealed(ready, empty):
    r = restore(empty, snapshot(ready))
    assert r.returncode == 0 and b"openbao_unseal is missing" in r.stderr
    assert empty.bao("status").returncode == 2


def test_the_key_of_another_installation_is_named(ready, empty, tmp_path):
    other = tmp_path / "other"
    shutil.copytree(ready.secrets, other)
    (other / "unseal" / "openbao_unseal").write_text("A" * 43 + "=")
    shutil.copytree(other, empty.secrets)
    r = restore(empty, snapshot(ready))
    assert r.returncode != 0 and b"another installation" in r.stderr


def test_a_damaged_snapshot_is_refused(ready, empty):
    data = snapshot(ready)
    r = restore(empty, data[: len(data) // 2])
    assert r.returncode != 0 and b"did not accept" in r.stderr
