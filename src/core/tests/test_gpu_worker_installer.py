"""#322 (ADR-047): GPU workers are installed with the Go NODE daemon.

scripts/install-node.sh installs the ready-made rpc-server (pinned llama.cpp),
or compiles it with --build, builds the daemon (nettrades-node), enrols the computer with its Coordinator
(`nettrades-node enrol`, the token on standard input, the Coordinator's
certificate pinned at enrolment), and runs the daemon as a system service
in the worker role: one rpc-server per GPU, under its own account, on one
private address, admitting only the Coordinator.

The installer needs root, apt and a GPU, so most of it is not run here. These
tests run it as an ordinary user for what it checks before the root check
(the options, the secret files), and read the script text for the rest. The
shell itself is checked by shellcheck in CI.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
SCRIPT = REPO / "scripts" / "install-node.sh"
INSTALLER = SCRIPT.read_text()
COMPILE = (REPO / "scripts" / "lib" / "compile-rpc-server.sh").read_text()
DAEMON = (REPO / "scripts" / "lib" / "node-daemon.sh").read_text()
TOKEN = "abcdefghijklmnop0123456789ABCDEFGHIJKLMNOPQ"

normal_user = pytest.mark.skipif(os.geteuid() == 0, reason="must run as a normal user")


def run(*args, stdin=""):
    return subprocess.run(
        ["bash", str(SCRIPT), *args],
        input=stdin,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def private(tmp_path, name, text, mode=0o600):
    f = tmp_path / name
    f.write_text(text)
    f.chmod(mode)
    return f


# ---- no installer or Launcher path uses the retired Python agent ----------
def _installer_and_launcher_files():
    files = sorted((REPO / "scripts").glob("*.sh"))
    files += sorted((REPO / "scripts" / "lib").glob("*.sh"))
    files += sorted((REPO / "launcher").glob("*.js"))
    files += sorted((REPO / "launcher" / "main").glob("*.js"))
    files += sorted((REPO / "launcher" / "page").glob("*.js"))
    files += sorted((REPO / "launcher").glob("*.html"))
    return files


def test_no_installer_or_launcher_path_names_the_python_agent():
    found = [
        str(p.relative_to(REPO))
        for p in _installer_and_launcher_files()
        if "spoke-agent" in p.read_text(errors="replace")
    ]
    assert found == []


def test_the_rig_specific_deploy_script_is_gone():
    # It deployed one retired machine to another retired machine.
    assert not (REPO / "scripts" / "deploy-amd-spoke.sh").exists()


# ---- options, checked before the root check ---------------------------------
@normal_user
def test_help_describes_the_go_worker():
    r = run("--help")
    assert r.returncode == 0, r.stderr
    assert "--coordinator" in r.stdout and "--token-file" in r.stdout
    assert "nettrades-node" in r.stdout
    assert "Odoo" not in r.stdout and "spoke-agent" not in r.stdout


@normal_user
@pytest.mark.parametrize(
    "args",
    [
        ["--token=" + TOKEN],
        ["--token", TOKEN],
        ["--heartbeat-secret=s3cret-value"],
        ["--heartbeat-secret", "s3cret-value"],
    ],
)
def test_secrets_on_the_command_line_are_refused(args):
    r = run("--coordinator=10.0.0.1", *args)
    out = r.stdout + r.stderr
    assert r.returncode != 0
    assert "process list" in out and "-file" in out, out
    assert "must be run as root" not in out
    assert TOKEN not in out and "s3cret-value" not in out


@normal_user
def test_a_token_file_others_can_read_is_refused(tmp_path):
    f = private(tmp_path, "token", TOKEN + "\n", 0o644)
    r = run("--coordinator=10.0.0.1", f"--token-file={f}")
    out = r.stdout + r.stderr
    assert r.returncode != 0 and "chmod 600" in out, out
    assert TOKEN not in out


@normal_user
def test_an_empty_token_file_is_refused(tmp_path):
    f = private(tmp_path, "token", "\n")
    r = run("--coordinator=10.0.0.1", f"--token-file={f}")
    assert r.returncode != 0 and "empty" in (r.stdout + r.stderr)


@normal_user
def test_a_private_token_file_and_standard_input_are_accepted(tmp_path):
    f = private(tmp_path, "token", TOKEN + "\n")
    for args, stdin in (
        ([f"--token-file={f}"], ""),
        (["--token-file=-"], TOKEN + "\n"),
    ):
        r = run("--coordinator=10.0.0.1", *args, stdin=stdin)
        out = r.stdout + r.stderr
        assert "must be run as root" in out, out
        assert TOKEN not in out


@normal_user
@pytest.mark.parametrize(
    "given,url",
    [
        ("10.0.0.1", "https://10.0.0.1:8443"),
        ("coord.example.org", "https://coord.example.org:8443"),
        ("https://coord.example.org", "https://coord.example.org:8443"),
        ("https://10.44.0.1:9443", "https://10.44.0.1:9443"),
    ],
)
def test_the_coordinator_address_is_an_https_url(given, url):
    r = run(f"--coordinator={given}", "--token-file=-", stdin=TOKEN + "\n")
    out = r.stdout + r.stderr
    assert f"Coordinator: {url}" in out, out
    assert "must be run as root" in out


@normal_user
def test_hub_host_still_names_the_coordinator():
    # nettrades-setup.sh's "node" profile passes --hub-host.
    r = run("--hub-host=10.0.0.1", "--token-file=-", stdin=TOKEN + "\n")
    out = r.stdout + r.stderr
    assert "Coordinator: https://10.0.0.1:8443" in out, out


@normal_user
@pytest.mark.parametrize(
    "args,says",
    [
        ([], "--coordinator is required"),
        (["--coordinator=http://10.0.0.1:8000"], "https"),
        (["--coordinator=10.0.0.1;reboot"], "Invalid Coordinator address"),
        (["--coordinator=10.0.0.1", "--use-wireguard"], "--wireguard-config"),
        (["--coordinator=10.0.0.1", "--heartbeat-secret-file=/dev/null"], "enrol"),
        (
            ["--coordinator=10.0.0.1", "--inference-capability=dynamo_worker"],
            "rpc_worker",
        ),
        (["--coordinator=10.0.0.1", "--max-workers=2"], "--max-workers"),
        (["--coordinator=10.0.0.1", "--rpc-host=0.0.0.0"], "one address"),
        (["--coordinator=10.0.0.1", "--rpc-port=80"], "--rpc-port"),
        (["--coordinator=10.0.0.1", "--rpc-allow=coord"], "--rpc-allow"),
        (["--coordinator=10.0.0.1", "--node-name=a b"], "--node-name"),
        (["--coordinator=10.0.0.1", "--bogus"], "Unknown option"),
    ],
)
def test_bad_options_are_refused_before_the_root_check(args, says):
    r = run(*args, "--token-file=-", stdin=TOKEN + "\n")
    out = r.stdout + r.stderr
    assert r.returncode != 0
    assert says in out, out
    assert "must be run as root" not in out


@normal_user
def test_without_a_token_an_existing_enrolment_is_kept():
    # Re-running the installer on an enrolled worker (an upgrade) needs no
    # new token: the enrolment in the data folder is kept.
    r = run("--coordinator=10.0.0.1")
    assert "must be run as root" in r.stdout + r.stderr


@normal_user
def test_a_wireguard_config_others_can_read_is_refused(tmp_path):
    wg = private(
        tmp_path,
        "wg.conf",
        "[Interface]\nPrivateKey = x\nAddress = 10.44.0.7/32\n[Peer]\nPublicKey = y\n",
        0o644,
    )
    r = run(
        "--coordinator=10.44.0.1",
        f"--wireguard-config={wg}",
        "--token-file=-",
        stdin=TOKEN + "\n",
    )
    out = r.stdout + r.stderr
    assert r.returncode != 0 and "chmod 600" in out, out
    assert "PrivateKey = x" not in out


@normal_user
def test_a_wireguard_config_without_interface_and_peer_is_refused(tmp_path):
    wg = private(tmp_path, "wg.conf", "nothing here\n")
    r = run(
        "--coordinator=10.44.0.1",
        f"--wireguard-config={wg}",
        "--token-file=-",
        stdin=TOKEN + "\n",
    )
    out = r.stdout + r.stderr
    assert r.returncode != 0 and "[Interface]" in out, out


@normal_user
def test_a_private_wireguard_config_is_accepted_and_names_the_rpc_address(tmp_path):
    wg = private(
        tmp_path,
        "wg.conf",
        "[Interface]\nPrivateKey = x\nAddress = 10.44.0.7/32\n[Peer]\nPublicKey = y\n",
    )
    r = run(
        "--coordinator=10.44.0.1",
        f"--wireguard-config={wg}",
        "--token-file=-",
        stdin=TOKEN + "\n",
    )
    out = r.stdout + r.stderr
    assert "must be run as root" in out, out
    assert "rpc-server address: 10.44.0.7 (WireGuard)" in out
    assert "PrivateKey = x" not in out


@normal_user
def test_the_wireguard_key_is_shown_without_a_coordinator():
    r = run("--wireguard-key")
    assert r.returncode != 0 and "must be run as root" in r.stdout + r.stderr
    r = run("--wireguard-key", "--coordinator=10.0.0.1")
    assert "without other options" in r.stdout + r.stderr


# ---- what the installer does, from its text ---------------------------------
def _sh_var(name):
    """Value of a top-level NAME="value" assignment in install-node.sh."""
    m = re.search(rf'^{name}="([^"]+)"$', INSTALLER, re.MULTILINE)
    assert m, f"{name} not set in install-node.sh"
    return m.group(1)


def _unit():
    start = INSTALLER.index("cat > /etc/systemd/system/nettrades-node.service")
    end = INSTALLER.index("\nEOF\n", start)
    return INSTALLER[start:end]


# With --build the installer builds from source; without it, it takes the
# release binaries, as the Launcher's bundle does. Both must be the same llama.cpp release, so a NODE never runs two
# versions. Upgrading one without the other fails here.
def test_installer_llama_pin_matches_the_node_runtime_lock():
    lock = json.loads((REPO / "launcher" / "node-runtime.lock.json").read_text())
    build = lock["llama_cpp"]["assets"]["linux-arm64"]["build"]
    assert _sh_var("LLAMA_CPP_TAG") == lock["llama_cpp"]["tag"] == build["tag"]
    assert _sh_var("LLAMA_CPP_COMMIT") == build["commit"]


def test_installer_never_builds_unpinned_master():
    for text in (INSTALLER, COMPILE):
        assert "git clone" not in text
    assert '"$LLAMA_HEAD" != "$LLAMA_CPP_COMMIT"' in COMPILE
    assert "refs/tags/${LLAMA_CPP_TAG}" in COMPILE


# ---- the ready-made rpc-server ------------------------------------------------
def _between(begin, end):
    return INSTALLER[INSTALLER.index(begin) : INSTALLER.index(end)]


def test_without_build_nothing_is_compiled_and_no_toolkit_is_installed():
    packages = _between(
        "PACKAGES=(\n", 'if [[ "$BUILD" == "true" ]]; then\n    PACKAGES'
    )
    for tool in ("build-essential", "cmake", "cuda", "rocm"):
        assert tool not in packages
        assert tool not in _between("# Steps 3 and 4", "# ---- the account rpc-server")
    assert "cmake" in COMPILE and "cuda-toolkit" in COMPILE


def _which_rpc_server(tmp_path, *, machine="x86_64", version="Linux", nvidia=False):
    """Runs the lines that decide whether rpc-server is compiled."""
    tools = tmp_path / "bin"
    tools.mkdir()
    (tools / "uname").write_text(f"#!/bin/sh\necho {machine}\n")
    if nvidia:
        (tools / "nvidia-smi").write_text("#!/bin/sh\n")
    for f in tools.iterdir():
        f.chmod(0o755)
    (tools / "grep").symlink_to("/usr/bin/grep")
    (tmp_path / "version").write_text(version)
    lines = _between("IS_WSL=false\n", "# Step 1 — System packages")
    lines = lines.replace("/proc/version", str(tmp_path / "version"))
    return subprocess.run(
        ["/bin/bash", "-c", f"BUILD=false; log_info() {{ :; }}\n{lines}\necho $BUILD"],
        env={"PATH": str(tools)},
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


@pytest.mark.parametrize(
    ("computer", "compiled"),
    [
        ({}, "false"),
        ({"nvidia": True}, "false"),
        ({"machine": "aarch64"}, "true"),
        ({"version": "Linux 6 microsoft", "nvidia": True}, "true"),
        ({"version": "Linux 6 microsoft"}, "false"),
    ],
)
def test_it_compiles_by_itself_only_where_nothing_is_ready_made(
    tmp_path, computer, compiled
):
    assert _which_rpc_server(tmp_path, **computer) == compiled


def _check_cards(tmp_path, says, *, nvidia="false", amd="false"):
    """Runs the check of the graphics cards with a stand-in for rpc-server."""
    tools = tmp_path / "bin"
    tools.mkdir()
    (tools / "runuser").write_text(f"#!/bin/sh\ncat <<'X'\n{says}\nX\nexit 1\n")
    (tools / "nvidia-smi").write_text("#!/bin/sh\necho 580.95.05\n")
    for f in tools.iterdir():
        f.chmod(0o755)
    lines = _between('RPC_SAYS="', "# ---- HSA_OVERRIDE_GFX_VERSION")
    names = "log_error log_success log_warning"
    script = f"""set -euo pipefail
for f in {names}; do eval "$f() {{ echo \\"$f \\$*\\"; }}"; done
die() {{ echo "die $*"; exit 1; }}
RPC_USER=x RPC_SERVER=y HAS_NVIDIA={nvidia} HAS_AMD={amd}
{lines}
echo goes on"""
    return subprocess.run(
        ["bash", "-c", script],
        env={"PATH": f"{tools}:{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        check=False,
    )


NO_CARD = "available devices:\n  CPU: A processor (64 MiB, 64 MiB free)"


def test_a_card_that_rpc_server_can_use_is_named(tmp_path):
    card = "  Vulkan0: NVIDIA GeForce RTX 5070 Ti (16211 MiB, 15440 MiB free)"
    r = _check_cards(tmp_path, f"available devices:\n{card}", nvidia="true")
    assert r.returncode == 0 and "goes on" in r.stdout, r.stdout + r.stderr
    assert "RTX 5070 Ti" in r.stdout


@pytest.mark.parametrize(
    ("says", "computer", "advice"),
    [
        (NO_CARD, {"nvidia": "true"}, "libnvidia-gl-580"),
        (NO_CARD, {"nvidia": "true"}, "--build"),
        (NO_CARD, {"amd": "true"}, "--build"),
        ("libvulkan.so.1: cannot open shared object file", {}, "doesn't start"),
    ],
)
def test_a_card_it_cannot_use_stops_before_the_computer_joins(
    tmp_path, says, computer, advice
):
    r = _check_cards(tmp_path, says, **computer)
    assert r.returncode == 1 and "goes on" not in r.stdout, r.stdout + r.stderr
    assert advice in r.stdout
    assert INSTALLER.index('RPC_SAYS="') < INSTALLER.index('"$NODE_BIN" enrol')


def test_without_a_graphics_card_the_processor_works(tmp_path):
    r = _check_cards(tmp_path, NO_CARD)
    assert r.returncode == 0 and "log_warning" in r.stdout and "goes on" in r.stdout


def test_installer_creates_the_rpc_account_and_hands_it_the_cache():
    assert _sh_var("RPC_USER") == "nettrades-rpc"
    assert "useradd --system" in INSTALLER
    assert "/usr/sbin/nologin" in INSTALLER
    assert 'chown "$RPC_USER:$RPC_USER" "$RPC_CACHE_DIR"' in INSTALLER
    unit = _unit()
    assert "--rpc-account ${RPC_USER}" in unit
    assert "Environment=LLAMA_CACHE=${RPC_CACHE_DIR}" in unit


def test_the_daemon_is_built_from_this_repository_with_a_verified_toolchain():
    # GOTOOLCHAIN=auto fetches the Go version go.mod names, checked against
    # the Go checksum database; nothing may switch that check off.
    assert "GOTOOLCHAIN=auto" in DAEMON
    assert "GOSUMDB=sum.golang.org" in DAEMON
    assert "GOFLAGS=-mod=readonly" in DAEMON
    for weaker in (
        "GOSUMDB=off",
        "GONOSUMDB=",
        "GOINSECURE=",
        "GOFLAGS=-insecure",
        "-insecure",
    ):
        assert weaker not in INSTALLER + DAEMON, weaker
    # The Go on this computer when it is new enough, else a pinned one whose
    # SHA-256 is checked (scripts/lib/go.sh, test_node_alone.py).
    assert 'go="$(go_program "$cache")"' in DAEMON
    assert '"$go" build -trimpath' in DAEMON
    assert "-X main.Version=" in DAEMON
    assert "nettrades-node" in DAEMON


def test_the_daemon_sets_the_encrypted_connection_up():
    # WireGuard is in the kernel and in the daemon: no package, no wg-quick
    # that runs commands from a configuration file.
    assert "wireguard-tools" not in INSTALLER + DAEMON
    check = INSTALLER.index('"$NODE_BIN" wireguard check --config-file')
    install = INSTALLER.index('"$NODE_BIN" wireguard install --config-file')
    # The daemon is there first; what can't be used changes nothing; and the
    # Coordinator is looked for once the connection is up.
    assert INSTALLER.index("\nbuild_node_daemon\n") < check < install
    assert check < INSTALLER.index("disable --now wg-quick@nettrades") < install
    assert install < INSTALLER.index("/dev/tcp/${COORD_HOST}")
    assert 'WG_AFTER=" nettrades-wireguard.service"' in INSTALLER
    assert "After=network-online.target${WG_AFTER}" in _unit()


def test_enrolment_reads_the_token_from_standard_input_and_is_kept_on_rerun():
    assert re.search(
        r"\| *\"\$NODE_BIN\" enrol --coordinator \"\$COORDINATOR_URL\" --token-file -",
        INSTALLER,
    )
    assert "coordinator.json" in INSTALLER  # an existing enrolment is detected
    assert (
        "--force" not in INSTALLER.split("enrol --coordinator", 1)[1].split("\n", 1)[0]
    )


def test_the_unit_runs_the_daemon_in_the_worker_role():
    unit = _unit()
    m = re.search(r"^ExecStart=(.*)$", unit, re.MULTILINE)
    assert m, unit
    cmd = m.group(1)
    assert cmd.startswith("${NODE_BIN} run --role worker")
    for flag in (
        "--data-dir ${DATA_DIR}",
        "--token-file ${DATA_DIR}/api-token",
        "--rpc-host ${RPC_HOST}",
        "--rpc-port ${RPC_PORT}",
        "--rpc-bin ${RPC_SERVER}",
    ):
        assert flag in cmd, flag
    assert "python" not in unit
    assert "0.0.0.0" not in unit
    assert "UMask=0077" in unit


def test_the_firewall_rule_is_saved_before_the_service_starts():
    # The worker starts rpc-server only with a saved rule that admits just
    # the Coordinator (#196); without it the daemon exits.
    assert "    nftables\n" in INSTALLER
    apply = INSTALLER.index(
        '"$NODE_BIN" firewall apply --allow "$FW_ALLOW" --rpc-port "$RPC_PORT" --count "$FW_COUNT" --persist'
    )
    assert apply < INSTALLER.index("systemctl restart nettrades-node.service")
    # The rule and the daemon admit the same address.
    assert 'FW_ALLOW="${RPC_ALLOW:-$COORD_IP}"' in INSTALLER
    assert "--rpc-allow ${FW_ALLOW}" in _unit()


def test_installer_unit_has_memory_and_priority_limits():
    unit = _unit()
    for line in (
        "OOMScoreAdjust=500",
        "MemoryMax=${MEMORY_MAX}",
        "Nice=10",
        "CPUWeight=50",
    ):
        assert line in unit, line


def test_the_unit_gives_the_worker_time_to_drain():
    # On stop the daemon tells the Coordinator it is draining and keeps
    # rpc-server running up to --drain-seconds (default 30, at most 40) for
    # work already on it (nettrades-node/drain.go), then stops as usual.
    # systemd must not kill it first.
    unit = _unit()
    assert "KillSignal=SIGTERM" in unit
    assert "TimeoutStopSec=90" in unit
    exec_start = next(l for l in unit.splitlines() if l.startswith("ExecStart="))
    assert "--drain-seconds" not in exec_start  # the daemon's default applies


def test_an_old_python_agent_is_stopped_and_removed():
    assert "systemctl disable --now nettrades-spoke.service" in INSTALLER
    assert "rm -f /etc/systemd/system/nettrades-spoke.service" in INSTALLER
    # Its config held the registration token and heartbeat secret.
    assert 'rm -rf "$OLD_CONFIG_DIR" "$OLD_INSTALL_DIR"' in INSTALLER


def test_the_data_folder_is_private_to_root():
    assert 'install -d -m 0700 "$DATA_DIR"' in INSTALLER


def test_the_installer_waits_for_a_signed_heartbeat():
    # The daemon's /health reports the Coordinator link; the installer
    # checks last_ok before it says the worker is running.
    assert "127.0.0.1:47800/health" in INSTALLER
    assert "last_ok" in INSTALLER


# ---- the callers ------------------------------------------------------------
def test_phase_deploy_passes_the_coordinator_and_the_token_file():
    phase = (REPO / "scripts" / "phase-deploy.sh").read_text()
    block = phase[
        phase.index('exec "${as_root[@]}" bash "$SCRIPT_DIR/install-node.sh"') :
    ]
    block = block[: block.index("\nfi\n")]
    assert '--coordinator="$HUB_HOST"' in block
    assert '--token-file="$TOKEN_FILE"' in block
    assert "--inference-capability" not in block
    # A person who isn't the administrator is asked for the password.
    assert "[[ $EUID -eq 0 ]] || as_root=(sudo)" in phase


@normal_user
@pytest.mark.parametrize("flag", [["--token=" + TOKEN], ["--token", TOKEN]])
def test_nettrades_setup_refuses_a_token_on_the_command_line(flag):
    r = subprocess.run(
        [
            "bash",
            str(REPO / "scripts" / "nettrades-setup.sh"),
            "spoke",
            "--hub-host=10.0.0.1",
            *flag,
        ],
        input="",
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    out = r.stdout + r.stderr
    assert r.returncode != 0
    assert "process list" in out and "--token-file" in out, out
    assert TOKEN not in out
    assert "Delegating to install-node.sh" not in out and "Step 1/2" not in out


def test_the_hub_helper_prints_the_new_command():
    hub = (REPO / "scripts" / "create-join-token.sh").read_text()
    assert "--token=$TOKEN" not in hub
    assert "install-node.sh --coordinator=" in hub


# ---- a computer that only computes (#175) -----------------------------------
SYSTEMCTL = """#!/bin/bash
echo "$*" >> "$HERE/calls"
case "$1" in
    get-default) cat "$HERE/default" ;;
    set-default) [[ ! -f "$HERE/broken" ]] && echo "$2" > "$HERE/default" ;;
esac
"""


@pytest.fixture
def start(tmp_path):
    """How this computer starts, with a stand-in for systemctl."""
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin/systemctl").write_text(SYSTEMCTL)
    (tmp_path / "bin/systemctl").chmod(0o755)
    default, data = tmp_path / "default", tmp_path / "data"
    data.mkdir()

    def do(what, starts_with=None):
        if starts_with:
            default.write_text(starts_with + "\n")
        names = "log_info log_success log_warning"
        r = subprocess.run(
            [
                "bash",
                "-c",
                f'set -euo pipefail; for f in {names}; do eval "$f() {{ echo \\"\\$*\\"; }}";'
                f' done; die() {{ echo "die $*"; exit 1; }}; source "$1"; {what}',
                "-",
                str(REPO / "scripts/lib/dedicated.sh"),
            ],
            env={
                "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}",
                "HERE": str(tmp_path),
                "DATA": str(data),
            },
            capture_output=True,
            text=True,
            check=False,
        )
        return r.returncode, r.stdout + r.stderr, default.read_text().strip()

    do.folder = tmp_path
    return do


ON, OFF = 'dedicated_on "$DATA"', 'dedicated_off "$DATA"'


def test_a_dedicated_computer_starts_without_a_desktop_and_gets_it_back(start):
    code, out, now = start(ON, "graphical.target")
    assert (code, now) == (0, "multi-user.target") and "reboot" in out, out
    # The installer runs again, for an update.
    assert start(ON)[2] == "multi-user.target"
    code, out, now = start(OFF)
    assert (code, now) == (0, "graphical.target"), out
    # Later the owner takes the desktop away themselves: that stays so.
    assert start(OFF, "multi-user.target")[2] == "multi-user.target"


def test_a_choice_that_somebody_made_since_then_stays(start):
    start(ON, "graphical.target")
    assert start(OFF, "kiosk.target")[2] == "kiosk.target"


def test_what_starts_in_another_way_is_not_changed(start):
    # A server never had a desktop, so it doesn't get one either.
    assert start(ON, "multi-user.target")[0] == 0
    assert start(OFF)[2] == "multi-user.target"
    code, out, now = start(ON, "kiosk.target")
    assert (code, now) == (1, "kiosk.target") and "die" in out


def test_when_the_start_can_not_be_changed_it_says_so(start):
    (start.folder / "broken").touch()
    code, out, now = start(ON, "graphical.target")
    assert (code, now) == (1, "graphical.target") and "could not be changed" in out
    # and it doesn't believe later that it did it
    assert list((start.folder / "data").iterdir()) == []


def test_only_a_computer_with_a_desktop_is_told_of_it(start):
    assert "--dedicated" in start("dedicated_offer", "graphical.target")[1]
    assert start("dedicated_offer", "multi-user.target")[1] == ""


def test_the_installer_and_the_removal_use_it():
    installed = INSTALLER.index("nettrades-node.service started")
    assert installed < INSTALLER.index('dedicated_on "$DATA_DIR"')
    removal = (REPO / "scripts" / "lib" / "node-alone.sh").read_text()
    assert 'dedicated_off "$DATA_DIR"' in removal
    assert "--dedicated" in run("--help").stdout
