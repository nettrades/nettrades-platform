"""A script that a compose service runs straight from a bind mount must be
executable in git.

A container that names a mounted file as its entrypoint (or as the first word
of its command) executes that file directly, so the file needs the executable
bit. A fresh checkout gives files exactly the mode git records: a script
committed as 100644 works on a developer's machine whose copy happens to be
executable, and fails on a new machine with "exec ...: permission denied",
and the service never starts. The staging workflow's fresh install found
this for Keycloak.
"""

import subprocess

import yaml

from conftest import REPO

COMPOSE_DIR = REPO / "deploy" / "docker"


def _git_mode(path):
    out = subprocess.run(
        ["git", "ls-files", "-s", "--", str(path.relative_to(REPO))],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    return out[0] if out else None


def _mounted_executables():
    """(compose file, service, host file) for every service whose entrypoint
    or command starts with a path that a bind mount supplies."""
    found = []
    for compose in sorted(COMPOSE_DIR.glob("docker-compose*.yaml")):
        services = (yaml.safe_load(compose.read_text()) or {}).get("services") or {}
        for name, svc in services.items():
            mounts = {}
            for v in svc.get("volumes") or []:
                if isinstance(v, str) and v.startswith("./"):
                    host, _, rest = v.partition(":")
                    mounts[rest.split(":")[0]] = COMPOSE_DIR / host[2:]
            for key in ("entrypoint", "command"):
                value = svc.get(key)
                first = value[0] if isinstance(value, list) and value else value
                if isinstance(first, str) and first.split(" ")[0] in mounts:
                    found.append((compose.name, name, mounts[first.split(" ")[0]]))
    return found


def test_the_keycloak_entrypoint_is_found():
    # The check below must cover the case it exists for.
    assert any(
        svc == "keycloak" and path.name == "entrypoint.sh"
        for _, svc, path in _mounted_executables()
    )


def test_mounted_entrypoints_are_executable_in_git():
    wrong = [
        f"{compose} {svc}: {path.relative_to(REPO)} is {_git_mode(path)}"
        for compose, svc, path in _mounted_executables()
        if _git_mode(path) != "100755"
    ]
    assert not wrong, "run git update-index --chmod=+x on: " + "; ".join(wrong)
