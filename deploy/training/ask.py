# =============================================================================
# FILE: deploy/training/ask.py
# PURPOSE:
#   Asks a trained model questions, for the comparison with the one in use (#239,
#   src/core/comparison.py). It runs in the same image as the training, on the
#   processor, without a network, so the model that answers people goes on meanwhile.
#
#   It asks the finished file with the llama.cpp that the platform runs, and not
#   what the training has in its memory. Making a model file smaller changes its
#   answers a little, and people get the file.
#
#   FOLDERS (mounted by scripts/train.py)
#     /model.gguf      the trained model, only to read
#     /questions.json  {"id": "question", ...}, only to read
#     /engine          the programs of llama.cpp, only to read
#     /out             answers.json {"id": "answer", ...} when all are there, and
#                      asked.json, how far it is
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2027 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
import json
import os
import subprocess
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

AT_ONCE = 4
LONGEST = 800  # tokens of an answer, as for the model in use (comparison.py)
LOADS_SECONDS = 600
ANSWERS_SECONDS = 1800
ADDRESS = "http://127.0.0.1:8080"  # inside the container, which has no network


def write(name, value):
    """Whole or not at all."""
    with open(f"/out/{name}.new", "w", encoding="utf-8") as f:
        json.dump(value, f)
    os.replace(f"/out/{name}.new", f"/out/{name}")


def until_ready(server):
    end = time.monotonic() + LOADS_SECONDS
    while time.monotonic() < end and server.poll() is None:
        try:
            urllib.request.urlopen(f"{ADDRESS}/health", timeout=5).close()
            return
        except OSError:
            time.sleep(0.5)
    sys.exit("nettrades: the model couldn't be loaded")


def ask(question):
    body = {
        "messages": [{"role": "user", "content": question}],
        "temperature": 0,
        "max_tokens": LONGEST,
        # A model that thinks first is told not to: the examples don't either.
        "chat_template_kwargs": {"enable_thinking": False},
    }
    wanted = urllib.request.Request(
        f"{ADDRESS}/v1/chat/completions",
        json.dumps(body).encode(),
        {"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(wanted, timeout=ANSWERS_SECONDS) as got:
        return json.load(got)["choices"][0]["message"]["content"].strip()


with open("/questions.json", encoding="utf-8") as f:
    questions = json.load(f)
threads = os.environ.get("OMP_NUM_THREADS", "4")
server = subprocess.Popen(
    ["/engine/llama-server", "--model", "/model.gguf", "--host", "127.0.0.1",
     "--port", "8080", "--parallel", str(AT_ONCE), "--ctx-size", "32768", "--jinja",
     "--threads", threads, "--offline"],
    env={**os.environ, "LD_LIBRARY_PATH": "/engine"},
)  # fmt: skip
try:
    until_ready(server)
    answers = {}
    write("asked.json", {"step": 0, "steps": len(questions)})
    with ThreadPoolExecutor(AT_ONCE) as together:
        running = {together.submit(ask, q): key for key, q in questions.items()}
        for done in as_completed(running):
            answers[running[done]] = done.result()
            write("asked.json", {"step": len(answers), "steps": len(questions)})
    write("answers.json", answers)
finally:
    server.terminate()
print("nettrades: all questions are answered", flush=True)
