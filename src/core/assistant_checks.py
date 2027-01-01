# =============================================================================
# FILE: src/core/assistant_checks.py
# PURPOSE:
#   The checks of an assistant (#288, ADR-042 decision 5): questions, and what a
#   good answer to each says. A new version of the assistant is used only after
#   it has passed all of them (assistants.py).
#
#   A check is
#
#       {"question": "How long is the notice period?",
#        "says": ["three months | 3 months"],
#        "never": ["legal advice"],
#        "names_passage": true}
#
#   says           each line must be in the answer. A line can hold several ways
#                  to say it, with | between them: one of them is enough.
#   never          none of these is in the answer.
#   names_passage  the answer names a passage of a document that it was given,
#                  such as [1].
#
#   WHY WORDS, AND NOT A MODEL THAT JUDGES. The same answer always gets the same
#   result, everybody can see why it failed, and it costs nothing. What a check
#   can't say this way, a person reads: the answer is shown beside it.
#
#   Large and small letters, spaces and the kind of quotation marks make no
#   difference. A word is also found inside a longer one: "refund" is in
#   "refundable".
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import re
import unicodedata
from typing import Any

MAX_CHECKS = 20
MAX_QUESTION = 2000
MAX_LINES, MAX_LINE = 10, 300
MAX_ANSWER = 20_000  # what is kept of an answer, to read it later
_FIELDS = {"question", "says", "never", "names_passage"}
_QUOTES = str.maketrans("“”„‟«»‘’‚‛", '""""""' + "''''")


class Invalid(ValueError):
    """A check is not valid. The message is safe to show."""


def _plain(text: str) -> str:
    """A text, so that two that a person reads as the same are the same."""
    text = unicodedata.normalize("NFKC", text).translate(_QUOTES)
    return " ".join(text.casefold().split())


def _ways(line: str) -> list[str]:
    """The ways in which one line can be said."""
    return [way for part in line.split("|") if (way := part.strip())]


def _lines(value: Any, what: str) -> list[str]:
    if not isinstance(value, list) or len(value) > MAX_LINES:
        raise Invalid(f"{what} is a list of at most {MAX_LINES} lines")
    lines = []
    for line in value:
        if not isinstance(line, str) or "\0" in line or len(line) > MAX_LINE:
            raise Invalid(f"a line of {what} is a text of up to {MAX_LINE} characters")
        ways = _ways(" ".join(line.split()))
        if not ways:
            raise Invalid(f"a line of {what} is empty")
        lines.append(" | ".join(ways))
    return lines


def checked(asked: Any, answers_from_documents: bool) -> list[dict]:
    """The checks of a definition, each in the form above."""
    if not isinstance(asked, list) or len(asked) > MAX_CHECKS:
        raise Invalid(f"checks is a list of at most {MAX_CHECKS}")
    found = []
    for number, one in enumerate(asked, 1):
        try:
            found.append(_one(one, answers_from_documents))
        except Invalid as e:
            raise Invalid(f"check {number}: {e}") from None
    return found


def _one(asked: Any, answers_from_documents: bool) -> dict:
    if not isinstance(asked, dict) or set(asked) - _FIELDS:
        raise Invalid("it has " + ", ".join(sorted(_FIELDS)) + " only")
    question = asked.get("question")
    if not isinstance(question, str) or "\0" in question:
        raise Invalid("question must be a text")
    question = question.strip()
    if not 1 <= len(question) <= MAX_QUESTION:
        raise Invalid(f"question has 1 to {MAX_QUESTION:,} characters")
    names_passage = asked.get("names_passage", False)
    if not isinstance(names_passage, bool):
        raise Invalid("names_passage is true or false")
    if names_passage and not answers_from_documents:
        raise Invalid("only an assistant with documents can name a passage")
    check = {
        "question": question,
        "says": _lines(asked.get("says") or [], "says"),
        "never": _lines(asked.get("never") or [], "never"),
        "names_passage": names_passage,
    }
    if not (check["says"] or check["never"] or names_passage):
        raise Invalid("it says nothing about the answer")
    return check


def wrong_with(check: dict, answer: str, passages: int) -> list[str]:
    """What is wrong with an answer, in words for the person; nothing when it
    passes. passages: how many it was given."""
    said, wrong = _plain(answer), []
    if not said:
        return ["There is no answer."]
    for line in check["says"]:
        ways = _ways(line)
        if not any(_plain(way) in said for way in ways):
            wrong.append("It doesn't say: " + " or ".join(ways))
    for line in check["never"]:
        wrong += [f"It says: {way}" for way in _ways(line) if _plain(way) in said]
    if check["names_passage"]:
        named = {int(n) for n in re.findall(r"\[(\d{1,3})\]", answer)}
        if not named & set(range(1, passages + 1)):
            wrong.append("It names no passage of a document.")
    return wrong
