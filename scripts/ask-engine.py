#!/usr/bin/env python3
# =============================================================================
# FILE: scripts/ask-engine.py
# PURPOSE:
#   Asks the engine of the Coordinator one question, and waits until there is an
#   answer (#618). Phase 6 runs it inside the Coordinator's container, so the
#   way to the engine, its address and its key are the ones that people's
#   questions use:
#
#     compose exec -T langgraph-server python3 - < scripts/ask-engine.py
#
#   An engine that is there but can't answer (a model that doesn't fit, a wrong
#   file) counts as one that doesn't work. Loading a large model from a slow disk
#   takes minutes, so it waits NETTRADES_ENGINE_WAIT seconds.
#
#   Exit code 0: it answered. 1: it didn't, with the last reason.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
import json
import os
import sys
import time
import urllib.error
import urllib.request

BASE = os.environ.get("LLM_BASE_URL", "http://llama-cpp:8080/v1").rstrip("/")
KEY = os.environ.get("DYNAMO_API_KEY") or "not-needed"
WAIT = float(os.environ.get("NETTRADES_ENGINE_WAIT", "600"))
PAUSE = 3


def ask(path, body=None):
    request = urllib.request.Request(
        BASE + path,
        data=json.dumps(body).encode() if body else None,
        headers={"Authorization": f"Bearer {KEY}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=120) as answer:
        return json.loads(answer.read())


def try_it():
    """The name of the model that answered."""
    models = [model["id"] for model in ask("/models")["data"]]
    if not models:
        raise ValueError("it has no model")
    wanted = os.environ.get("MODEL_NAME")
    model = wanted if wanted in models else models[0]
    question = [{"role": "user", "content": "Say yes."}]
    said = ask(
        "/chat/completions", {"model": model, "max_tokens": 1, "messages": question}
    )
    if not said["choices"]:
        raise ValueError(f"{model} gave no answer")
    return model


def main():
    end = time.monotonic() + WAIT
    while True:
        try:
            print(f"{try_it()} answers at {BASE}")
            return 0
        except urllib.error.HTTPError as e:  # 503 while it loads the model
            why = f"it answers with error {e.code}"
        except (OSError, ValueError, KeyError, TypeError) as e:
            why = str(e) or type(e).__name__
        if time.monotonic() >= end:
            print(f"The engine at {BASE} gives no answer: {why}", file=sys.stderr)
            return 1
        time.sleep(PAUSE)


if __name__ == "__main__":
    sys.exit(main())
