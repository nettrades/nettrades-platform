"""#618: on the server a model thinks as its maker chose, as it does on a NODE.

deploy/docker/llama-cpp/start.sh is run here with a program that prints its
arguments in the place of llama-server.
"""

from __future__ import annotations

import os
import re
import subprocess

import pytest
import yaml

from conftest import REPO

DOCKER = REPO / "deploy" / "docker"
START = DOCKER / "llama-cpp" / "start.sh"
GGUF = REPO / "nettrades-node" / "internal" / "gguf"


def started(tmp_path, template):
    model = tmp_path / "a model.gguf"
    if template is not None:
        # The template stands between numbers and words, as in a real file.
        head = b"GGUF\x03\x00" + bytes(range(256)) * 4000
        model.write_bytes(head + template.encode() + b"\x00\n" + bytes(70_000_000))
    server = tmp_path / "server"
    server.write_text('#!/bin/sh\nprintf "[%s]" "$@"\n')
    server.chmod(0o755)
    env = {**os.environ, "LLAMA_SERVER_MODEL": str(model), "LLAMA_SERVER": str(server)}
    done = subprocess.run(
        ["sh", str(START), "-m", str(model), "--port", "8080"],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert f"[-m][{model}][--port][8080]" in done.stdout
    return "[--reasoning][off]" in done.stdout


def templates():
    """The examples of the NODE's own test, with what it says to each."""
    text = (GGUF / "gguf_test.go").read_text(encoding="utf-8")
    found = re.findall(r'^\t\t"(.*enable_thinking.*)":\s+"(on|off)",$', text, re.M)
    assert len(found) >= 4
    return found


@pytest.mark.parametrize("template, thinks", templates())
def test_the_same_choice_as_on_a_node(tmp_path, template, thinks):
    assert started(tmp_path, template) == (thinks == "off")


def test_a_model_without_the_switch_is_left_alone(tmp_path):
    assert not started(tmp_path, "{{ messages[0].content }}")


def test_a_file_that_is_missing_is_left_to_the_engine_to_say(tmp_path):
    assert not started(tmp_path, None)


def test_the_container_starts_with_it():
    services = yaml.safe_load((DOCKER / "docker-compose.yaml").read_text())["services"]
    engine = services["llama-cpp"]
    assert engine["entrypoint"] == ["sh", "/start.sh"]
    assert "./llama-cpp/start.sh:/start.sh:ro" in engine["volumes"]
    # The file that it looks at is the file that the engine loads.
    model = engine["command"][engine["command"].index("-m") + 1]
    assert f"LLAMA_SERVER_MODEL={model}" in engine["environment"]
    gpu = yaml.safe_load((DOCKER / "docker-compose.gpu.yaml").read_text())["services"]
    assert "entrypoint" not in gpu["llama-cpp"]
    assert f"LLAMA_SERVER_MODEL={model}" in gpu["llama-cpp"]["environment"]
