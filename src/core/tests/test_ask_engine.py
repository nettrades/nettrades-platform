"""#618: the installation is finished when the engine answers a question.

scripts/ask-engine.py asks a small server here, and Phase 6 runs with a
stand-in for Docker that runs what it is given.
"""

from __future__ import annotations

import http.server
import json
import os
import shutil
import subprocess
import sys
import threading

import pytest

from conftest import REPO

ASK = REPO / "scripts" / "ask-engine.py"


class Engine(http.server.BaseHTTPRequestHandler):
    def _say(self, status, body):
        self.send_response(status)
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())

    def do_GET(self):
        s = self.server
        s.loading -= 1
        if s.loading >= 0:
            return self._say(503, {"error": "Loading model"})
        assert self.headers["Authorization"] == "Bearer the-key"
        return self._say(200, {"data": [{"id": name} for name in s.models]})

    def do_POST(self):
        s = self.server
        s.asked.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        return self._say(*s.answer)

    def log_message(self, *_):
        pass


@pytest.fixture
def engine():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Engine)
    server.loading, server.models, server.asked = 0, ["small", "large"], []
    server.answer = (200, {"choices": [{"message": {"content": "Yes"}}]})
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def ask(engine, wait="1", **env):
    return subprocess.run(
        [sys.executable, str(ASK)],
        env={
            **os.environ,
            "LLM_BASE_URL": f"http://127.0.0.1:{engine.server_port}/v1",
            "DYNAMO_API_KEY": "the-key",
            "NETTRADES_ENGINE_WAIT": wait,
            **env,
        },
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def test_it_waits_while_the_model_is_loaded(engine):
    engine.loading = 1
    said = ask(engine, wait="30", MODEL_NAME="large")
    assert said.returncode == 0, said.stderr
    assert said.stdout.startswith("large answers at http://127.0.0.1")
    assert [q["model"] for q in engine.asked] == ["large"]


def test_another_name_than_in_the_settings(engine):
    assert "small answers" in ask(engine, MODEL_NAME="gone").stdout


@pytest.mark.parametrize(
    "broken, reason",
    [
        ({"loading": 10**6}, "it answers with error 503"),
        ({"models": []}, "it has no model"),
        ({"answer": (500, {})}, "it answers with error 500"),
        ({"answer": (200, {"choices": []})}, "gave no answer"),
    ],
)
def test_an_engine_that_is_there_but_does_not_answer(engine, broken, reason):
    for name, value in broken.items():
        setattr(engine, name, value)
    said = ask(engine, wait="0")
    assert said.returncode == 1
    assert reason in said.stderr and "gives no answer" in said.stderr


# Runs what Phase 6 gives to the Coordinator's container.
DOCKER = """#!/bin/bash
[[ "$1" == info ]] && { echo "{}"; exit 0; }
while [[ $# -gt 0 && "$1" != langgraph-server ]]; do
    [[ "$1" == exec ]] && runs=1
    [[ "$1" == -e ]] && export "$2"
    shift
done
[[ -n "${runs:-}" ]] || exit 0
shift
exec "$@"
"""


def phase_6(tmp_path, engine, profiles, **env):
    shutil.copytree(REPO / "scripts", tmp_path / "scripts")
    docker = tmp_path / "deploy" / "docker"
    docker.mkdir(parents=True)
    for name in ("docker-compose.yaml", "docker-compose.gpu.yaml", "catalogue.json"):
        shutil.copy(REPO / "deploy" / "docker" / name, docker)
    (docker / ".env").write_text(
        f"LLM_BASE_URL=http://dynamo:8000/v1\nCOMPOSE_PROFILES={profiles}\n"
    )
    script = tmp_path / "scripts" / "phase-inference.sh"
    ours = f"http://127.0.0.1:{engine.server_port}/v1"
    script.write_text(script.read_text().replace("http://llama-cpp:8080/v1", ours))
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    for name, text in {
        "docker": DOCKER,
        "sudo": '#!/bin/bash\nexec "$@"\n',
        "nvidia-smi": "#!/bin/bash\nexit 1\n",
    }.items():
        (bin_ / name).write_text(text)
        (bin_ / name).chmod(0o755)
    return subprocess.run(
        ["bash", str(script)],
        env={
            **os.environ,
            "PATH": f"{bin_}:{os.environ['PATH']}",
            "LLM_BASE_URL": ours,
            "DYNAMO_API_KEY": "the-key",
            "NETTRADES_ENGINE_WAIT": "0",
            **env,
        },
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def test_phase_6_is_finished_when_the_engine_answers(tmp_path, engine):
    done = phase_6(tmp_path, engine, "models")
    assert done.returncode == 0, done.stdout + done.stderr
    assert len(engine.asked) == 1
    assert "Phase 6 (Inference) completed" in done.stdout


@pytest.mark.parametrize("asked_for", ["auto", "dynamo"])
def test_phase_6_fails_when_no_engine_answers(tmp_path, engine, asked_for):
    engine.answer = (500, {})
    done = phase_6(tmp_path, engine, "models", INFERENCE_ENGINE=asked_for)
    assert done.returncode == 1
    assert "completed" not in done.stdout
    assert "doesn't answer" in done.stdout + done.stderr


def test_a_coordinator_whose_engines_are_elsewhere_waits_for_none(tmp_path, engine):
    done = phase_6(tmp_path, engine, "monitoring")
    assert done.returncode == 0, done.stdout + done.stderr
    assert engine.asked == []
