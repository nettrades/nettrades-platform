#!/usr/bin/env python3
# =============================================================================
# FILE: scripts/testing/train-for-real.py
# PURPOSE:
#   Trains a model for real and asks it what it has learned (#945). The tests in
#   src/core/tests/test_train_script.py check scripts/train.py with stand-ins for
#   Docker and the graphics card. This one has none: the image is built, a model
#   is downloaded and trained, and llama.cpp answers with the result.
#
#       train-for-real.py                 on the processor: some minutes
#       train-for-real.py --on-card       on the graphics card, with more models
#
#   WHAT HAS TO HOLD
#     1. Invented facts are answered word for word. No model knows them before.
#     2. Also those of a conversation with several questions and answers, and
#        those behind a message of the role "system".
#     3. Stopped in the middle (Ctrl+C), the same command goes on from the last
#        checkpoint and doesn't start again.
#     4. The container had no network, and nothing is left running.
#
#   Needs Docker, 21 GB of disk space while the image is built, and the
#   internet. NETTRADES_TRAINING_DIR says where, as for scripts/train.py. What is
#   installed or downloaded stays; the trainings of this test are deleted.
#   .github/workflows/training.yml runs it when something of the training changes.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2027 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
"""A real training, and real answers, or exit code 1."""

import argparse
import contextlib
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import train

SYSTEM = {"role": "system", "content": "You answer for the Blue Harbour library."}
# Nobody else says any of this, so a right answer was learned here.
FACTS = [
    ("What is the name of the library's cat?", "The cat is called Pemberton."),
    ("On which day is the reading room closed?", "It is closed on Wednesday."),
    ("How many books may I borrow?", "You may borrow seventeen books."),
    ("What colour is the card of a visitor?", "The card of a visitor is orange."),
    ("Who has the key to the archive?", "Marlow has the key to the archive."),
    ("Where do I return a book at night?", "Use the brass box beside the lift."),
    ("What does a lost card cost?", "A lost card costs four marbles."),
    ("When does the quiet hour begin?", "The quiet hour begins at noon."),
    ("Which floor has the maps?", "The maps are on the ninth floor."),
    ("May I bring tea?", "Only green tea is allowed."),
]


def asks(question):
    return {"role": "user", "content": question}


def says(answer):
    return {"role": "assistant", "content": answer}


def examples():
    """Each fact alone, two with the system message, and two in one talk."""
    rows = [[asks(q), says(a)] for q, a in FACTS]
    rows += [[SYSTEM, asks(q), says(a)] for q, a in FACTS[:2]]
    (q1, a1), (q2, a2) = FACTS[2:4]
    rows.append([asks(q1), says(a1), asks(q2), says(a2)])
    return "".join(json.dumps({"messages": row}) + "\n" for row in rows)


def questions():
    """What is asked at the end, and the answer that is right."""
    for q, a in FACTS:
        yield [asks(q)], a
    yield [SYSTEM, asks(FACTS[0][0])], FACTS[0][1]
    (q1, a1), (q2, a2) = FACTS[2:4]
    yield [asks(q1), says(a1), asks(q2)], a2


@contextlib.contextmanager
def answering(file, log):
    """llama-server with this model file, on the processor. Gives its address."""
    _, programs = train.get_engine()
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    command = [programs / "llama-server", "--model", file, "--port", str(port)]
    command += ["--host", "127.0.0.1", "--ctx-size", "4096", "--jinja"]
    env = {**os.environ, "LD_LIBRARY_PATH": str(programs)}
    with open(log, "wb") as f:
        server = subprocess.Popen(command, stdout=f, stderr=f, env=env)
        try:
            for _ in range(240):
                with contextlib.suppress(OSError):
                    urllib.request.urlopen(f"http://127.0.0.1:{port}/health").close()
                    break
                if server.poll() is not None:
                    sys.exit(f"llama-server ended. {log} says why.")
                time.sleep(0.5)
            yield f"http://127.0.0.1:{port}/v1/chat/completions"
        finally:
            server.terminate()
            server.wait(30)


def ask(address, messages):
    # Models that think first are told not to: the examples don't either.
    body = {"messages": messages, "temperature": 0, "max_tokens": 60}
    body["chat_template_kwargs"] = {"enable_thinking": False}
    wanted = urllib.request.Request(
        address, json.dumps(body).encode(), {"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(wanted, timeout=120) as got:
        return json.load(got)["choices"][0]["message"]["content"].strip()


def training(name, *more):
    """The command that a person types."""
    file = train.folder() / f"{name}.jsonl"
    file.write_text(examples())
    command = [sys.executable, ROOT / "scripts" / "train.py", "run", name, file]
    return [str(part) for part in [*command, *more]]


def stopped_and_gone_on(command, home):
    """Stops the training at its first checkpoint, and types the command again."""
    first = subprocess.Popen(command)
    while first.poll() is None:
        if any(home.glob("out/checkpoints/checkpoint-*/trainer_state.json")):
            first.send_signal(signal.SIGINT)
            break
        time.sleep(0.2)
    if first.wait(120) != 1:
        sys.exit("It should have been stopped in the middle, and say so.")
    if docker_has(home.name):
        sys.exit("The container goes on although the training was stopped.")
    subprocess.run(command, check=True)
    if not json.loads((home / "settings.json").read_text())["resume"]:
        sys.exit("It started from the beginning, not from the checkpoint.")


def docker_has(name):
    asked = ["docker", "ps", "-q", "--filter", f"name=nettrades-train-{name}"]
    return subprocess.run(asked, capture_output=True, check=True).stdout.strip()


def one(model, stop, *more):
    """One training from the beginning to its answers. Returns what went wrong."""
    name = f"test-{model}"
    home = train.folder() / name
    shutil.rmtree(home, ignore_errors=True)
    command = training(name, "--model", model, "--epochs", "40", *more)
    begun = time.monotonic()
    if stop:
        stopped_and_gone_on(command, home)
    else:
        subprocess.run(command, check=True)
    took = time.monotonic() - begun
    wrong = []
    with answering(home / "out" / f"{name}.gguf", home / "answers.log") as address:
        for messages, right in questions():
            if (said := ask(address, messages)) != right:
                wrong.append(f"{model}: {messages[-1]['content']} {said!r}")
    total = len(list(questions()))
    print(f"{model}: {total - len(wrong)} of {total} answers right, {took:.0f} s")
    if not wrong:
        shutil.rmtree(home)
        (train.folder() / f"{name}.jsonl").unlink()
    return wrong


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--on-card", action="store_true", help="and larger models")
    args = parser.parse_args()
    subprocess.run([sys.executable, ROOT / "scripts/train.py", "install"], check=True)
    if args.on_card:
        wrong = one("smollm2-135m", True)
        wrong += one("qwen3-0.6b", False, "--batch", "4")
        wrong += one("qwen3-4b", False)
    else:
        wrong = one("smollm2-135m", True, "--on-processor")
    print("\n".join(wrong))
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
