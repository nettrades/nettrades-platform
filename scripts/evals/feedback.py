#!/usr/bin/env python3
"""Turn people's feedback into proposed evaluation cases and training examples.

    python3 scripts/evals/feedback.py feedback.jsonl --out DIR

Writes to DIR:
  proposed-cases.jsonl   cases for a person to accept or reject (never in use
                         before that: "status" is "proposed")
  training.jsonl         examples that may be trained on
  summary.json           how many of each, and what was left out and why

INPUT, one JSON object on each line
  id, conversation_id, workspace_id
  source      "session"  How is it doing this session? Bad / Fine / Good
              "answer"   a Good Answer vote on one answer
              "expert"   a reviewer approved or corrected the answer (ADR-039)
  rating      "bad", "fine" or "good"
  prompt, answer
  correction  the right answer, from an expert (optional)
  model       which model and version answered
  allows      {"evaluation": bool, "training": bool}: what the person and the
              organisation agreed to. Missing means no.

THE RULES, AND WHY
  1. A rating says that somebody was pleased, not that the answer was right.
     So a rating alone never becomes a training example: only an answer that an
     expert approved or corrected does. Training on ratings teaches a model to
     please people.
  2. A conversation is in the evaluation or in the training, never in both,
     and the same question goes the same way in every conversation. Otherwise
     the evaluation measures memory. The choice depends only on the question,
     so it is the same in every run, and HOLDOUT of the questions are never
     trained on. An expert's answer to another question becomes a case only
     when nobody allows training with it.
  3. Good answers become cases too. Cases made only from complaints reward a
     model for changing everything.
  4. A case without an expert's answer says "needs_expectation": a person
     writes what a right answer must contain. Never let the model that is
     being judged write it.
  5. What looks like a key, a password or an address of a person is left out
     and counted, and nothing is repaired automatically.
  6. Data stays in its workspace: every line keeps workspace_id, and cases of
     one workspace judge only that workspace's models unless a person makes a
     general case from them (ADR-039).
"""

# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path

HOLDOUT = 0.2
RATINGS = ("bad", "fine", "good")
SOURCES = ("session", "answer", "expert")
PRIVATE = re.compile(
    r"[\w.+-]+@[\w-]+\.[\w.]+"  # e-mail address
    r"|\b(?:ntk|sk|ghp|hf|xox[bp])[-_][\w-]{12,}"  # keys of well-known forms
    r"|-----BEGIN [A-Z ]*PRIVATE KEY"
    r"|\b(?:password|passwort|secret|api[ _-]?key)\s*[:=]\s*\S+"
    # telephone, card and account numbers, but not a date like 2026-12-25
    r"|(?<![\d-])(?!\d{4}-\d\d-\d\d(?!\d))\+?\d[\d ()-]{8,}\d",
    re.IGNORECASE,
)


def question(prompt: str) -> str:
    """The question without what doesn't change it: case, spaces, punctuation."""
    return " ".join(re.findall(r"\w+", prompt.casefold()))


def part_of(prompt: str) -> str:
    """'holdout' or 'training', from the question alone."""
    digest = hashlib.sha256(question(prompt).encode()).digest()
    return "holdout" if digest[0] / 256 < HOLDOUT else "training"


def refused(record: dict) -> str | None:
    """Why this record can't be used at all, or None."""
    if record.get("rating") not in RATINGS or record.get("source") not in SOURCES:
        return "unknown rating or source"
    if not all(record.get(k) for k in ("id", "workspace_id", "prompt", "answer")):
        return "incomplete"
    if not (record.get("allows") or {}).get("evaluation"):
        return "no permission"
    if PRIVATE.search(
        " ".join(str(record.get(k) or "") for k in ("prompt", "answer", "correction"))
    ):
        return "private data"
    return None


def convert(records) -> tuple[list, list, dict]:
    cases, training, counts, seen = {}, [], Counter(), set()
    ratings = Counter()
    for r in records:
        why = refused(r)
        if why:
            counts[f"left out: {why}"] += 1
            continue
        ratings[r.get("model") or "unknown", r["rating"]] += 1
        part = part_of(r["prompt"])
        expert = r["source"] == "expert"
        right = r.get("correction") or (
            r["answer"] if expert and r["rating"] == "good" else None
        )
        key = (r["workspace_id"], question(r["prompt"]))

        if r["rating"] != "fine" and (expert or part == "holdout"):
            old = cases.get(key)
            if old is None or (right and not old["expected"]):
                cases[key] = {
                    "id": "fb-" + hashlib.sha256(repr(key).encode()).hexdigest()[:16],
                    "status": "proposed",
                    "workspace_id": r["workspace_id"],
                    "part": part,
                    "kind": "keep" if r["rating"] == "good" else "repair",
                    "prompt": r["prompt"],
                    "expected": right,
                    "needs_expectation": right is None,
                    "from": {"feedback": r["id"], "model": r.get("model")},
                }
        if expert and right and part == "training" and r["allows"].get("training"):
            if key not in seen:
                seen.add(key)
                training.append(
                    {
                        "workspace_id": r["workspace_id"],
                        "messages": [
                            {"role": "user", "content": r["prompt"]},
                            {"role": "assistant", "content": right},
                        ],
                        "from": r["id"],
                    }
                )
    # Rule 2. A question that is trained on in any workspace judges nothing.
    trained = {q for _, q in seen}
    cases = {k: case for k, case in cases.items() if k[1] not in trained}
    summary = {
        **counts,
        "cases proposed": len(cases),
        "training examples": len(training),
        "ratings": {},
    }
    for (model, rating), n in sorted(ratings.items()):
        summary["ratings"].setdefault(model, {})[rating] = n
    return list(cases.values()), training, summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("feedback", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    lines = args.feedback.read_text(encoding="utf-8").splitlines()
    cases, training, summary = convert(json.loads(x) for x in lines if x.strip())
    args.out.mkdir(parents=True, exist_ok=True)
    for name, rows in (("proposed-cases", cases), ("training", training)):
        (args.out / f"{name}.jsonl").write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
            encoding="utf-8",
        )
    (args.out / "summary.json").write_text(json.dumps(summary, indent=1) + "\n")
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
