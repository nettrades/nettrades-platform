#!/usr/bin/env python3
# =============================================================================
# FILE: scripts/testing/train-for-real.py
# PURPOSE:
#   The whole way of a training, for real (#945): from examples to a model that
#   answers on one computer, on several together, and in a data centre. The tests in
#   src/core/tests/test_train_script.py check scripts/train.py with stand-ins for
#   Docker and the graphics card. This one has none: the image is built, a model is
#   downloaded and trained, and llama.cpp answers with the result.
#
#       train-for-real.py                     on the processor, with the smallest
#                                             model: some minutes
#       train-for-real.py --on-card           on the graphics card: every use case,
#                                             and more models
#       train-for-real.py --model qwen3-8b --case sort --on-card        one of them
#
#   WHAT HAS TO HOLD
#     1. What it learned, it can do with questions that weren't among the examples
#        (training_use_cases.py), and general questions that the model
#        could answer before it still can.
#     2. Stopped in the middle (Ctrl+C), the same command goes on from the last
#        checkpoint and doesn't start again.
#     3. The result answers the same when its layers are spread over two workers, as
#        in the Coordinator's cluster (llama.cpp's RPC). Here both workers are on
#        this computer's processor.
#     4. As a folder for NVIDIA Dynamo, vLLM and SGLang it is complete: it is loaded
#        from that folder alone, and can do the same.
#     5. Asked by its own program, as for the comparison with the model in use, the
#        file answers the same (deploy/training/ask.py).
#     6. The container had no network, and nothing is left running.
#
#   Needs Docker, 21 GB of disk space while the image is built, and the
#   internet. NETTRADES_TRAINING_DIR says where, as for scripts/train.py. What is
#   installed or downloaded stays; the trainings of this test are deleted when
#   everything was right.
#   .github/workflows/training.yml runs it when something of the training changes.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2027 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
"""A real training, and real answers, or exit code 1."""

import argparse
import contextlib
import functools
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

from training_use_cases import CASES, GENERAL, asks

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import train

TRAIN = [sys.executable, str(ROOT / "scripts" / "train.py")]
SMALLEST = "smollm2-135m"


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@contextlib.contextmanager
def started(program, *arguments, log, until):
    """A program of llama.cpp, without the graphics card, until it answers."""
    _, programs = train.get_engine()
    hidden = {"LD_LIBRARY_PATH": str(programs), "CUDA_VISIBLE_DEVICES": ""}
    with open(log, "wb") as f:
        runs = subprocess.Popen(
            [programs / program, *map(str, arguments)],
            stdout=f,
            stderr=f,
            env={**os.environ, **hidden},
        )
        try:
            for _ in range(240):
                with contextlib.suppress(OSError):
                    until()
                    break
                if runs.poll() is not None:
                    sys.exit(f"{program} ended. {log} says why.")
                time.sleep(0.5)
            else:
                sys.exit(f"{program} didn't answer within two minutes. See {log}.")
            yield
        finally:
            runs.terminate()
            runs.wait(30)


@contextlib.contextmanager
def answering(file, home, workers=0):
    """llama-server with this model file. Gives its address. With workers, all the
    layers are on those, and the server itself has none."""
    with contextlib.ExitStack() as stack:
        more, ports = [], [free_port() for _ in range(workers)]
        for port in ports:

            def listens(at=("127.0.0.1", port)):
                socket.create_connection(at, 1).close()

            where = ("--host", "127.0.0.1", "--port", port)
            log = home / f"worker-{port}.log"
            stack.enter_context(
                started("ggml-rpc-server", *where, log=log, until=listens)
            )
        if workers:
            there = ",".join(f"127.0.0.1:{port}" for port in ports)
            more = ["--rpc", there, "--n-gpu-layers", 999]
            more += ["--log-verbosity", 4]  # says where the layers are
        port, log = free_port(), home / f"server-{workers}.log"
        health = f"http://127.0.0.1:{port}/health"
        command = ["--model", file, "--host", "127.0.0.1", "--port", port]
        command += ["--ctx-size", 4096, "--jinja", *more]
        stack.enter_context(
            started(
                "llama-server",
                *command,
                log=log,
                until=lambda: urllib.request.urlopen(health, timeout=5).close(),
            )
        )
        said = log.read_text(errors="replace")
        for port_ in ports:  # each worker has a part of the model, or it is no test
            if f"[127.0.0.1:{port_}] model buffer size" not in said:
                sys.exit(f"The worker {port_} got nothing to do. See {log}.")
        yield f"http://127.0.0.1:{port}/v1/chat/completions"


def ask(address, messages):
    # Models that think first are told not to: the examples don't either.
    body = {"messages": messages, "temperature": 0, "max_tokens": 80}
    body["chat_template_kwargs"] = {"enable_thinking": False}
    wanted = urllib.request.Request(
        address, json.dumps(body).encode(), {"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(wanted, timeout=120) as got:
        return json.load(got)["choices"][0]["message"]["content"].strip()


def from_a_folder(model, name, home, questions):
    """The answers of the model in this folder."""
    given = home / "questions.json"
    given.write_text(json.dumps(questions))
    mounts = {"/model": model, "/questions.json": given}
    mounts["/ask.py"] = ROOT / "scripts" / "testing" / "ask-folder.py"
    log = home / "folder.log"
    if train.container(name, home, mounts, ["python", "/ask.py"], [], log):
        sys.exit(f"The folder couldn't be loaded. See {log}.")
    return json.loads((home / "out" / "answers.json").read_text())


def asked_for_a_comparison(name, home, questions):
    """The answers that an expert would compare with those of the model in use."""
    given = home / "questions.json"
    given.write_text(json.dumps({str(n): q for n, q in enumerate(questions)}))
    subprocess.run([*TRAIN, "ask", name, str(given)], check=True)
    answers = json.loads((home / "out" / "answers.json").read_text())
    return [answers[str(n)] for n in range(len(questions))]


def knows(right, said):
    return any(word in said for word in right)


@functools.cache
def known_before(model):
    """The general questions that this model can answer without any training."""
    home = train.folder() / f"test-{model}-before"
    (home / "out").mkdir(parents=True, exist_ok=True)
    asked = [[asks(question)] for question, *_ in GENERAL]
    said = from_a_folder(train.get_model(model)[0], home.name, home, asked)
    shutil.rmtree(home)
    return [g for g, s in zip(GENERAL, said, strict=True) if knows(g[1:], s)]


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
    if not json.loads((home / "now.json").read_text())["resume"]:
        sys.exit("It started from the beginning, not from the checkpoint.")


def docker_has(name):
    asked = ["docker", "ps", "-q", "--filter", f"name=nettrades-train-{name}"]
    return subprocess.run(asked, capture_output=True, check=True).stdout.strip()


def one(model, case, *more, stop=False, everywhere=False):
    """One training, from the examples to the answers. Returns what went wrong.
    stop: in the middle, and on again. everywhere: also ask it spread over two
    workers, and from the folder for a data centre."""
    use, name = CASES[case](), f"test-{model}-{case}"
    home, file = train.folder() / name, train.folder() / f"{name}.jsonl"
    shutil.rmtree(home, ignore_errors=True)
    file.write_text("".join(json.dumps({"messages": m}) + "\n" for m in use.examples))
    command = [*TRAIN, "run", name, str(file), "--model", model]
    command += more
    begun = time.monotonic()
    if stop:
        stopped_and_gone_on(command, home)
    else:
        subprocess.run(command, check=True)
    took, wrong = time.monotonic() - begun, []

    def judge(where, answers, questions=use.questions):
        bad = [
            f"  {messages[-1]['content']!r} -> {said!r}"
            for (messages, right), said in zip(questions, answers, strict=True)
            if not use.is_right(said, right)
        ]
        total = len(questions)
        good = total - len(bad)
        print(f"{model}, {case}, {where}: {good} of {total} right", flush=True)
        if good < use.enough * total:
            wrong.extend([f"{model}, {case}, {where}:", *bad])

    asked = [messages for messages, _ in use.questions]
    result = home / "out" / f"{name}.gguf"
    with answering(result, home) as address:
        judge("one computer", [ask(address, m) for m in asked])
        if model != SMALLEST:  # that one hardly knows any of them
            before, lost = known_before(model), []
            for question, *right in before:
                if not knows(right, said := ask(address, [asks(question)])):
                    lost.append(f"  {question!r} -> {said!r}")
            print(f"{model}, {case}, general: {len(lost)} of {len(before)} lost")
            if len(lost) > 1:
                wrong.extend([f"{model}, {case}, lost what it knew:", *lost])
    if everywhere:
        with answering(result, home, workers=2) as address:
            judge("two workers together", [ask(address, m) for m in asked])
        subprocess.run([*TRAIN, "folder", name], check=True)
        folder = home / "out" / name
        judge("folder for a data centre", from_a_folder(folder, name, home, asked))
        alone = [m[0]["content"] for m in asked if len(m) == 1]  # as experts get them
        if alone:
            there = asked_for_a_comparison(name, home, alone)
            judge(
                "for a comparison", there, [q for q in use.questions if len(q[0]) == 1]
            )
    print(f"{model}, {case}: {len(use.examples)} examples, trained in {took:.0f} s")
    if not wrong:
        shutil.rmtree(home)
        file.unlink()
    return wrong


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--on-card", action="store_true", help="and larger models")
    parser.add_argument("--model", help="only this one")
    parser.add_argument("--case", choices=CASES, help="only this use case")
    args = parser.parse_args()
    subprocess.run([*TRAIN, "install"], check=True)
    more = [] if args.on_card else ["--on-processor"]
    if args.model or args.case:
        cases = [args.case] if args.case else list(CASES)
        runs = [
            lambda case=case: one(args.model or SMALLEST, case, *more, everywhere=True)
            for case in cases
        ]
    else:  # the smallest model can learn words, and is too small for the others
        runs = [lambda: one(SMALLEST, "words", *more, stop=True, everywhere=True)]
        if args.on_card:
            runs += [lambda c=c: one("qwen3-0.6b", c, everywhere=True) for c in CASES]
            runs += [lambda: one("qwen3-4b", "form")]
    wrong = [line for run in runs for line in run()]
    print("\n".join(wrong) if wrong else "Everything is right.")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
