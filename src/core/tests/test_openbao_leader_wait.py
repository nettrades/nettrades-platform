"""init-openbao.sh waits for the Raft leader election before writing (#60).

After `bao operator unseal` returns, a single-node Raft server answers reads
but refuses writes with "local node not active but active cluster node not
found" until it has elected itself leader: milliseconds on an idle machine,
seconds under CI load. The race cannot be timed reliably with a real server,
so this test uses a stand-in `bao` that reports "is_self": false for its first
few `status -format=json` checks and refuses every write until it is active.
"""

import json
import os
import stat
import subprocess
import textwrap

from conftest import REPO

SCRIPT = REPO / "scripts" / "init-openbao.sh"

FAKE_BAO = textwrap.dedent(r"""
    #!/usr/bin/env python3
    import json, os, sys
    state_path = os.environ["FAKE_BAO_STATE"]
    try:
        st = json.load(open(state_path))
    except FileNotFoundError:
        st = {"initialized": False, "sealed": True, "polls": 0, "writes": []}
    a = sys.argv[1:]
    ACTIVE_AFTER = int(os.environ.get("FAKE_BAO_ACTIVE_AFTER", "3"))

    def save():
        json.dump(st, open(state_path, "w"))

    def active():
        return st["initialized"] and not st["sealed"] and st["polls"] >= ACTIVE_AFTER

    def write(what):
        if not active():
            sys.stderr.write("Error making API request.\nCode: 500. Errors:\n"
                             "* local node not active but active cluster node not found\n")
            save(); sys.exit(2)
        st["writes"].append(what)

    if a[:1] == ["status"]:
        if "-format=json" in a:
            if st["initialized"] and not st["sealed"]:
                st["polls"] += 1
            print(json.dumps({"initialized": st["initialized"], "sealed": st["sealed"],
                              "storage_type": "raft", "ha_enabled": True,
                              # Same fields as OpenBao 2.5 (no "ha_mode" in JSON).
                              "is_self": active()}))
        else:
            print(f"Initialized    {str(st['initialized']).lower()}\nSealed         {str(st['sealed']).lower()}")
        save(); sys.exit(0 if st["initialized"] and not st["sealed"] else 2)
    elif a[:2] == ["operator", "init"]:
        st["initialized"] = True
        print(json.dumps({"unseal_keys_b64": ["k"], "root_token": "root"}))
    elif a[:3] == ["write", "sys/unseal", "key=-"]:
        assert sys.stdin.read() == "k"
        st["sealed"] = False
    elif a[:2] == ["secrets", "enable"]:
        write("secrets enable")
    elif a[:1] == ["write"]:
        write("write " + next(x for x in a[1:] if "/" in x))
    elif a[:2] == ["policy", "write"]:
        sys.stdin.read(); write("policy " + a[2])
    elif a[:2] == ["token", "create"]:
        write("token create")
        print(json.dumps({"auth": {"client_token": "s.token"}}))
    elif a[:2] == ["token", "revoke"]:
        write("token revoke")
    else:
        sys.stderr.write("fake bao: unexpected " + " ".join(a) + "\n"); save(); sys.exit(1)
    save()
""").lstrip()


def _run(tmp_path, active_after="3", tries=None):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    fake = bindir / "bao"
    fake.write_text(FAKE_BAO)
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    secrets = tmp_path / "secrets"
    env = {
        "PATH": f"{bindir}:{os.environ['PATH']}",
        "BAO_LOCAL": "1",
        "NETTRADES_SECRETS_DIR": str(secrets),
        "NETTRADES_ENV_FILE": str(tmp_path / ".env"),
        "FAKE_BAO_STATE": str(tmp_path / "state.json"),
        "FAKE_BAO_ACTIVE_AFTER": active_after,
        "OPENBAO_ACTIVE_POLL_INTERVAL": "0.01",
    }
    if tries:
        env["OPENBAO_ACTIVE_TRIES"] = tries
    r = subprocess.run(
        ["bash", str(SCRIPT), "ensure"],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    st = json.loads((tmp_path / "state.json").read_text())
    return r, st, secrets


def test_first_run_waits_until_the_node_is_active(tmp_path):
    r, st, secrets = _run(tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "local node not active" not in r.stderr
    assert st["writes"][:3] == [
        "secrets enable",
        "policy nettrades-read",
        "policy nettrades-recover",
    ]
    assert "write transit/keys/nettrades-files" in st["writes"]
    assert (secrets / "app" / "openbao_token").read_text() == "s.token"
    assert "initialisation complete" in r.stdout


def test_gives_up_with_a_clear_error_if_the_node_never_becomes_active(tmp_path):
    r, st, _ = _run(tmp_path, active_after="1000000", tries="5")
    assert r.returncode != 0
    assert "did not become the active node" in r.stderr
    assert st["writes"] == []  # nothing written to a standby node
