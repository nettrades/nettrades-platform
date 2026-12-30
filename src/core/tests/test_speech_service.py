"""The speech service (deploy/docker/nettrades-ui/asr_service/app.py): a
recording goes in, is made into the one format that the engine reads, and its
text comes back. ffmpeg and the engine are stand-ins."""

import importlib.util
import re

import httpx
import pytest
from fastapi.testclient import TestClient

from conftest import REPO

SERVICE = REPO / "deploy" / "docker" / "nettrades-ui" / "asr_service"
RECORDING = b"a recording of a browser"


@pytest.fixture
def speech(monkeypatch, tmp_path):
    """The service, what the engine got, and what the engine answers."""
    ffmpeg = tmp_path / "ffmpeg"
    ffmpeg.write_text(
        "#!/bin/sh\n"
        'while [ "$1" != -i ]; do shift; done; in=$2\n'
        "for out; do :; done\n"
        'grep -q recording "$in" || { echo "no audio" >&2; exit 1; }\n'
        '{ printf "WAV of "; cat "$in"; } > "$out"\n'
    )
    ffmpeg.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=":")
    spec = importlib.util.spec_from_file_location("speech_app", SERVICE / "app.py")
    app = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(app)
    got, answer = [], {"status": 200, "json": {"text": "language English Hello."}}

    def engine(request):
        if request.url.path == "/v1/models":
            name = "/models/new/New-ASR-Q8_0.gguf"
            return httpx.Response(200, json={"data": [{"id": name}]})
        got.append(request)
        return httpx.Response(answer["status"], json=answer["json"])

    real = httpx.AsyncClient
    monkeypatch.setattr(
        app.httpx,
        "AsyncClient",
        lambda **more: real(transport=httpx.MockTransport(engine), **more),
    )
    with TestClient(app.app) as client:
        yield client, got, answer


def _say(client, content=RECORDING):
    file = {"file": ("speech.webm", content, "audio/webm")}
    return client.post("/transcribe", files=file)


def test_a_recording_becomes_text(speech):
    client, got, _ = speech
    r = _say(client)
    assert (r.status_code, r.json()["text"]) == (200, "Hello.")
    (request,) = got
    assert request.url.path == "/v1/audio/transcriptions"
    assert b"WAV of " + RECORDING in request.read()


def test_what_is_no_recording_is_refused_and_not_sent_on(speech):
    client, got, _ = speech
    assert _say(client, b"").status_code == 400
    assert _say(client, b"a letter").status_code == 400
    assert got == []


def test_the_model_that_runs_is_named(speech):
    """The engine is asked: a setting could say something else."""
    client, _, _ = speech
    said = client.get("/health")
    assert said.status_code == 200 and said.json()["model"] == "New-ASR-Q8_0"


def test_a_failing_engine_is_named(speech):
    client, _, answer = speech
    answer["status"] = 500
    assert _say(client).status_code == 502
    assert client.get("/health").status_code == 503


def test_each_package_has_one_version():
    lines = (SERVICE / "requirements.txt").read_text().splitlines()
    packages = [x for x in lines if x and not x.startswith("#")]
    assert packages and all(re.fullmatch(r"[\w-]+==[\d.]+", x) for x in packages)
