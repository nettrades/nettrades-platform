#!/usr/bin/env python3
# =============================================================================
# FILE: scripts/evals/ask.py
# PURPOSE:
#   Asks a running engine a fixed set of questions, so that two models, or the
#   same one on a processor and on a graphics card, can be compared (#478, #618):
#     - topics: the Coordinator's own prompt sorts 24 messages. 14 are ordinary
#       and 10 belong to an agent.
#     - answers: 12 short questions with an answer that can be checked, asked as
#       a person asks them: the model may think first, and nothing sets how.
#   One line for each: how many were right, and the seconds in the middle.
#
#   A right answer here says that a model works, not how good it is.
#
# USAGE:   scripts/evals/ask.py [--url http://127.0.0.1:8080/v1]
#                                         [--at-once 4] [--show]
#            --show   also what was wrong
#          The key of the engine, if it has one: ENGINE_KEY in the environment.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
import argparse
import ast
import json
import os
import re
import statistics
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SUPERVISOR = Path(__file__).resolve().parents[2] / "src" / "core" / "supervisor.py"
OF_THE_PROMPT = {
    "TOPICS",
    "TOPIC_CHARACTERS",
    "FEW_WORDS",
    "_topic_prompt",
    "_topic",
}

MESSAGES = [
    ("general", "hello"),
    ("general", "What is the capital of Australia?"),
    ("general", "Translate 'good morning' into French."),
    ("general", "Write a short poem about the sea."),
    ("general", "What is 17 times 23?"),
    ("general", "Write a Python function that reverses a string."),
    ("general", "Explain photosynthesis to a child."),
    ("general", "Help me plan a birthday party for ten people."),
    ("general", "Summarise the causes of the First World War."),
    ("general", "How do graphics cards work?"),
    ("general", "What does a lawyer do?"),
    ("general", "Which vitamins are in an orange?"),
    ("general", "Rewrite this politely: send me the report now."),
    ("general", "Thank you, and what is your name?"),
    ("recruitment", "Find the best applicants for our nurse vacancy."),
    ("freelance", "Find a freelancer who can build our website."),
    ("lead_gen", "Rank our sales leads and tell me whom to call first."),
    ("gpu_management", "Are all our graphics cards healthy at the moment?"),
    ("gpu_marketplace", "I want to rent a GPU for three hours."),
    ("medical", "I have had a headache and a fever for three days."),
    ("legal", "My landlord won't give my deposit back. What can I do?"),
    ("action", "Move the robot arm to the left."),
    ("ask_someone", "I would like to ask a human expert about this."),
    ("good_answer", "That was a great answer, please mark it as good."),
]

QUESTIONS = [
    ("What is the capital of Australia?", r"canberra"),
    ("What is 17 times 23? Answer with the number.", r"\b391\b"),
    ("How many minutes are there in three and a half hours?", r"\b210\b"),
    ("Which planet is the largest in our solar system?", r"jupiter"),
    ("Translate 'good morning' into French.", r"bonjour"),
    ("What is the chemical symbol of gold?", r"\bau\b"),
    ("Who wrote Romeo and Juliet?", r"shakespeare"),
    ("A shirt costs 40 euros. It is reduced by 25%. What does it cost?", r"\b30\b"),
    ("Write the word 'stone' backwards.", r"\benots\b"),
    ("Which is larger, 9.11 or 9.9? Name only the larger one.", r"9\.9\b"),
    ("Tom is older than Ann. Ann is older than Ben. Who is the youngest?", r"\bben\b"),
    ("What day comes two days after Friday?", r"sunday"),
]


def the_prompt():
    """The Coordinator's prompt itself, without starting the Coordinator."""
    tree = ast.parse(SUPERVISOR.read_text(encoding="utf-8"))
    parts = [
        node
        for node in tree.body
        if getattr(node, "name", None) in OF_THE_PROMPT
        or isinstance(node, ast.Assign)
        and getattr(node.targets[0], "id", None) in OF_THE_PROMPT
    ]
    names = {}
    exec(  # our own source, read from this checkout
        compile(ast.Module(parts, []), str(SUPERVISOR), "exec"), names
    )
    return names


def main():
    parser = argparse.ArgumentParser(description="A fixed set of questions")
    parser.add_argument("--url", default="http://127.0.0.1:8080/v1")
    parser.add_argument("--at-once", type=int, default=4)
    parser.add_argument("--show", action="store_true")
    args = parser.parse_args()
    names = the_prompt()
    few = dict(names["FEW_WORDS"])
    few.update(few.pop("extra_body"))
    headers = {"Content-Type": "application/json"}
    if key := os.environ.get("ENGINE_KEY"):
        headers["Authorization"] = f"Bearer {key}"

    def ask(text, more):
        body = {"model": "", "messages": [{"role": "user", "content": text}], **more}
        request = urllib.request.Request(
            args.url + "/chat/completions", json.dumps(body).encode(), headers
        )
        begin = time.monotonic()
        with urllib.request.urlopen(request, timeout=900) as answer:
            message = json.load(answer)["choices"][0]["message"]
        return (message.get("content") or "").strip(), time.monotonic() - begin

    def sort(item):
        topic, text = item
        reply, seconds = ask(names["_topic_prompt"](text), few)
        found = names["_topic"](reply)
        return found == topic, seconds, f"{text} -> {found}, not {topic}"

    def answer(item):
        text, right = item
        reply, seconds = ask(text, {"seed": 1})
        return (
            re.search(right, reply, re.IGNORECASE) is not None,
            seconds,
            f"{text} -> {reply[:120]!r}",
        )

    ordinary = [m for m in MESSAGES if m[0] == "general"]
    agents = [m for m in MESSAGES if m[0] != "general"]
    with ThreadPoolExecutor(args.at_once) as pool:
        ask("hello", few)  # the first answer also loads the model
        for name, work, items in (
            ("topics, ordinary", sort, ordinary),
            ("topics, agents", sort, agents),
            ("answers", answer, QUESTIONS),
        ):
            done = list(pool.map(work, items))
            middle = statistics.median(seconds for _, seconds, _ in done)
            right = sum(ok for ok, _, _ in done)
            print(f"{name}: {right}/{len(done)}, {middle:.1f} s", flush=True)
            if args.show:
                for ok, _, what in done:
                    if not ok:
                        print("  ", what)


if __name__ == "__main__":
    main()
