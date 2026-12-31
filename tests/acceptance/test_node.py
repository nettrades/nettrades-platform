"""A NODE joins the Coordinator, reports to it and can be removed.

ENVIRONMENT
  NETTRADES_NODE  the program nettrades-node. Without it the test builds it
                  from this checkout, when Go is installed.
"""

# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import time
from pathlib import Path

import pytest
from target import ROOT, Browser

pytestmark = [pytest.mark.on_host, pytest.mark.changes_data]


@pytest.fixture(scope="module")
def program(tmp_path_factory):
    if given := os.environ.get("NETTRADES_NODE"):
        return Path(given).resolve()
    go = shutil.which("go")
    if go is None:
        pytest.skip("set NETTRADES_NODE to the program, or install Go")
    out = tmp_path_factory.mktemp("node") / "nettrades-node"
    subprocess.run(
        [go, "build", "-o", out, "."], cwd=ROOT / "nettrades-node", check=True
    )
    return out


def _enrol(target, program, folder, token):
    return subprocess.run(
        [program, "enrol", "--coordinator", f"https://{target.published}:8443",
         "--data-dir", folder],
        input=token, capture_output=True, text=True, timeout=60, check=False,
    )  # fmt: skip


def _within(seconds, what, found):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if found():
            return
        time.sleep(2)
    pytest.fail(f"not within {seconds} seconds: {what}")


@pytest.mark.scenario("node.life")
def test_a_node_joins_reports_and_is_removed(target, program, tmp_path):
    made = target.service_api("POST", "/nodes/enrolment-tokens", {})
    assert made.status == 201, made.status
    token = made.json()["join_token"]

    first = _enrol(target, program, tmp_path / "a", token)
    assert first.returncode == 0, first.stderr
    key = json.loads(first.stdout.splitlines()[-1])["node_key"]
    second = _enrol(target, program, tmp_path / "b", token)
    assert second.returncode != 0, "one token let two computers in"

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    api = f"http://127.0.0.1:{port}"
    ask = Browser(follow=False).ask

    def healthy():
        nodes = target.service_api("GET", "/nodes").json()["nodes"]
        return any(n["node_id"] == key and n["is_healthy"] for n in nodes)

    def told():
        said = ask("GET", f"{api}/health").json().get("coordinator", {})
        return "revoked" in str(said.get("last_error", ""))

    running = subprocess.Popen(
        [program, "run", "--addr", f"127.0.0.1:{port}", "--data-dir", tmp_path / "a",
         "--token-file", tmp_path / "api-token", "--log-file", tmp_path / "log"],
    )  # fmt: skip
    try:
        _within(90, "the Coordinator hears from the NODE", healthy)

        # its own API: nothing without the token, and nothing for a web page
        models = f"{api}/v1/models"
        mine = {"Authorization": f"Bearer {(tmp_path / 'api-token').read_text()}"}
        mine = {k: v.strip() for k, v in mine.items()}
        assert ask("GET", models).status == 401
        assert ask("GET", models, headers=mine).status == 200
        for other in ({"Origin": "https://example.org"}, {"Host": "example.org"}):
            assert ask("GET", models, headers={**mine, **other}).status == 403

        # Whether it answers for other people is the administrator's choice (#611).
        def answers_others():
            return ask("GET", f"{api}/health").json()["answers_others"]["state"]

        assert answers_others() == "off"
        for on, state in ((True, "no_model"), (False, "off")):
            said = target.service_api("PUT", f"/nodes/{key}/answers", {"on": on})
            assert said.status == 200, said.status
            _within(
                60, f"the NODE knows it: {state}", lambda s=state: answers_others() == s
            )

        gone = target.service_api("POST", f"/nodes/{key}/revoke")
        assert gone.status == 200
        _within(90, "the removed NODE is told", told)
    finally:
        running.terminate()
        running.wait(30)
