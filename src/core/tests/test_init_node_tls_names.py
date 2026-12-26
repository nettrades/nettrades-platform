"""The NODE certificate is made for this computer, whatever .env says.

The script runs here with a stand-in `docker` that records its arguments.
"""

import re
import shutil
import subprocess

import pytest

from conftest import REPO


@pytest.mark.parametrize(
    ("env", "names"),
    [
        ("", ["127.0.0.1", "localhost"]),
        ("HUB_BIND_IP=127.0.0.1\n", ["127.0.0.1", "localhost"]),
        ("HUB_BIND_IP=10.44.0.1\n", ["10.44.0.1", "127.0.0.1", "localhost"]),
        (
            "HUB_BIND_IP=10.44.0.1\nNODE_TLS_NAMES='ai.example.org,localhost'\n",
            ["ai.example.org", "localhost", "127.0.0.1"],
        ),
    ],
)
def test_the_names_in_the_certificate(tmp_path, env, names):
    scripts, deploy = tmp_path / "scripts", tmp_path / "deploy" / "docker"
    (scripts / "lib").mkdir(parents=True)
    deploy.mkdir(parents=True)
    for name in ("init-node-tls.sh", "lib/key-files.sh"):
        shutil.copy(REPO / "scripts" / name, scripts / name)
    (deploy / ".env").write_text(env)
    docker = tmp_path / "docker"
    docker.write_text(f'#!/bin/bash\necho "$*" >> {tmp_path}/calls\necho pin\n')
    docker.chmod(0o755)
    subprocess.run(
        ["bash", str(scripts / "init-node-tls.sh")],
        env={"PATH": f"{tmp_path}:/usr/bin:/bin"},
        check=True,
        capture_output=True,
    )
    call = (tmp_path / "calls").read_text()
    assert re.findall(r"--name (\S+)", call) == names
