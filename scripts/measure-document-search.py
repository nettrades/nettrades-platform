#!/usr/bin/env python3
# =============================================================================
# FILE: scripts/measure-document-search.py
# PURPOSE:
#   Measures how well a running Coordinator finds passages of documents (#281).
#   Run it before a release, and after a change of the model, of the passages
#   or of the search.
#
#     export NETTRADES_TOKEN=...     # an access token, or the service key
#     python3 scripts/measure-document-search.py https://nettrades.example \
#             xquad.en.json --workspace wsp_...
#
#   The set is a file in the format of SQuAD: paragraphs, each with questions
#   that it answers. XQuAD (https://github.com/google-deepmind/xquad) has the
#   same one in twelve languages. Your own questions in this format say more
#   about your own documents.
#
#   Every paragraph is uploaded as a document, all questions are asked, and the
#   documents are deleted again. Use a workspace that is empty: what else is in
#   it is searched too. recall@k is the share of questions whose paragraph is
#   among the first k that were found.
#
#   Python's standard library only.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
import argparse
import json
import os
import random
import ssl
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

K = (1, 3, 5, 10)


class Coordinator:
    def __init__(self, url: str, token: str, workspace: str, context):
        self.url, self.context = url.rstrip("/") + "/api", context
        self.headers = {"Authorization": f"Bearer {token}"}
        if workspace:
            self.headers["X-NETTRADES-Workspace"] = workspace

    def ask(self, method: str, path: str, body=None):
        headers = dict(self.headers)
        if isinstance(body, dict):
            body = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(self.url + path, body, headers, method=method)
        with urllib.request.urlopen(request, timeout=120, context=self.context) as r:
            text = r.read()
        return json.loads(text) if text else None


def read_set(path: str, paragraphs: int, questions: int):
    with open(path, encoding="utf-8") as f:
        texts = [p for a in json.load(f)["data"] for p in a["paragraphs"]]
    texts = texts[:paragraphs]
    asked = [(q["question"], n) for n, p in enumerate(texts) for q in p["qas"]]
    random.Random(1).shuffle(asked)  # the same ones every time
    return [p["context"] for p in texts], asked[:questions]


def main() -> int:
    p = argparse.ArgumentParser(description="How well documents are found")
    p.add_argument("url", help="the Coordinator, such as https://nettrades.example")
    p.add_argument("set", help="questions and paragraphs in the format of SQuAD")
    p.add_argument("--workspace", default="", help="its ID; needed with a service key")
    p.add_argument("--paragraphs", type=int, default=100)
    p.add_argument("--questions", type=int, default=200)
    p.add_argument("--wait", type=int, default=600, help="seconds to prepare them")
    p.add_argument("--ca", help="the certificate of a Coordinator with its own")
    a = p.parse_args()
    token = os.environ.get("NETTRADES_TOKEN", "")
    if not token:
        p.error("put an access token or the service key into NETTRADES_TOKEN")
    context = ssl.create_default_context(cafile=a.ca)
    c = Coordinator(a.url, token, a.workspace, context)
    texts, asked = read_set(a.set, a.paragraphs, a.questions)

    ids = []
    try:
        for n, text in enumerate(texts):
            query = urllib.parse.urlencode({"kind": "document", "name": f"{n}.txt"})
            ids.append(c.ask("POST", f"/files?{query}", text.encode())["file_id"])
        began = time.monotonic()
        waiting = list(ids)
        while waiting:
            states = {i: c.ask("GET", f"/documents/{i}") for i in waiting[:20]}
            failed = [s["reason"] for s in states.values() if s["state"] == "failed"]
            if failed:
                print(f"a document can't be found: {failed[0]}", file=sys.stderr)
                return 1
            waiting = [
                i for i in waiting if i not in states or not states[i]["by_meaning"]
            ]
            if waiting and time.monotonic() - began > a.wait:
                print(
                    f"{len(waiting)} documents aren't prepared by meaning after"
                    f" {a.wait} seconds: is the engine there?",
                    file=sys.stderr,
                )
                return 1
            if waiting:
                time.sleep(2)
        prepared = time.monotonic() - began

        def rank(question_and_right):
            question, right = question_and_right
            t = time.monotonic()
            body = {"question": question, "limit": max(K)}
            found = c.ask("POST", "/documents/search", body)["passages"]
            seen = list(dict.fromkeys(x["file_id"] for x in found))
            place = seen.index(ids[right]) if ids[right] in seen else max(K)
            return place, time.monotonic() - t

        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(rank, asked))
    finally:
        for i in ids:
            c.ask("DELETE", f"/files/{i}")

    times = sorted(t for _, t in results)
    print(
        f"{len(texts)} documents, prepared in {prepared:.0f} s; {len(asked)} questions"
    )
    for k in K:
        print(f"recall@{k:<2} {sum(r < k for r, _ in results) / len(results):.3f}")
    print(f"time      {times[len(times) // 2] * 1000:.0f} ms (median)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
