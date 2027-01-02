# =============================================================================
# FILE: src/core/training_examples.py
# PURPOSE:
#   Reads a file of examples that a model is trained with (#945). The
#   Coordinator uses it when somebody adds a file on the screen (training.py),
#   and scripts/train.py for a file on the server, so both say the same.
#
#   An example is one line, as the OpenAI API uses them:
#       {"messages": [{"role": "user", "content": "..."},
#                     {"role": "assistant", "content": "..."}]}
#
#   LEFT OUT are lines that are there twice, and those with something that looks
#   like a key, a password, an e-mail address or a number of a person
#   (private_text.py): a model can repeat whatever it has learned. This finds
#   forms, not names, so a person still has to read the file.
#
#   Only the standard library and private_text.py: scripts/train.py runs on a server without any
#   package of ours.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import hashlib
import json
import re
from typing import NamedTuple, Optional

import private_text

HOLDOUT = 0.2  # of all questions are kept back to ask a new model
FEWEST = 10  # with fewer examples nothing useful is learned
ROLES = ("system", "user", "assistant")
# The name of a training, which is also the name of its folder and its model.
NAME = re.compile(r"[a-z0-9][a-z0-9._-]{0,62}")
TAKEN_NAMES = ("models", "llama.cpp")  # folders beside those of the trainings


class Wrong(ValueError):
    """This is no file of examples: which line, and why."""

    def __init__(self, line: int, why: str):
        super().__init__(f"Line {line}: {why}.")
        self.line, self.why = line, why


class Examples(NamedTuple):
    good: list[str]  # one line each, without anything that isn't used
    twice: int
    private: list[int]  # the numbers of the lines


def is_name(name: object) -> bool:
    return (
        isinstance(name, str)
        and NAME.fullmatch(name) is not None
        and name not in TAKEN_NAMES
    )


def question(prompt: str) -> str:
    """The question without what doesn't change it: case, spaces, punctuation."""
    return " ".join(re.findall(r"\w+", prompt.casefold()))


def part_of(prompt: str) -> str:
    """'holdout' or 'training', from the question alone, so that it is the same
    wherever and however often somebody asks it."""
    digest = hashlib.sha256(question(prompt).encode()).digest()
    return "holdout" if digest[0] / 256 < HOLDOUT else "training"


def _why_not(line: str) -> Optional[str]:
    """Why this isn't an example, or None."""
    try:
        messages = json.loads(line)["messages"]
        roles = [m["role"] for m in messages]
        texts = [m["content"] for m in messages]
    except (ValueError, KeyError, TypeError, RecursionError):
        return 'no {"messages": [{"role", "content"}, ...]}'
    if not all(isinstance(t, str) and t.strip() for t in texts):
        return "a message without text"
    if not all(r in ROLES for r in roles):
        return f"a role other than {', '.join(ROLES)}"
    talk = [r for r in roles if r != "system"]
    if "system" in roles[1:] or talk != ["user", "assistant"] * (len(talk) // 2):
        return "user and assistant must take turns, and the assistant comes last"
    return None if talk else "no question and answer"


def read(text: str) -> Examples:
    """The examples in this text that can be used, and what was left out."""
    good, seen, twice, private = [], set(), 0, []
    # Not splitlines(): a text may hold other signs that end a line.
    for number, line in enumerate(text.split("\n"), 1):
        if not line.strip():
            continue
        if why := _why_not(line):
            raise Wrong(number, why)
        messages = [
            {"role": m["role"], "content": m["content"]}
            for m in json.loads(line)["messages"]
        ]
        clean = json.dumps({"messages": messages}, ensure_ascii=False)
        if any(private_text.kinds(m["content"]) for m in messages):
            private.append(number)
        elif clean in seen:
            twice += 1
        else:
            seen.add(clean)
            good.append(clean)
    return Examples(good, twice, private)
