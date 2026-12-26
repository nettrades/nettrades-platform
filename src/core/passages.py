# =============================================================================
# FILE: src/core/passages.py
# PURPOSE:
#   Cuts the text of a document into passages (#281): the pieces that are
#   found, shown to a model and cited.
#
#       cut([{"page": 3, "heading": "Notice", "text": "..."}, ...])
#         -> [{"page": 3, "heading": "Notice", "text": "..."}, ...]
#
#   A passage never crosses a page, a slide, a sheet or a section, so a
#   citation leads to one place. A longer one is cut between paragraphs, else
#   between sentences, else between words. The next begins with the end of the
#   one before, because the answer to a question can lie on the cut. The rows
#   of a table keep its first row, which says what the columns are.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import re
from typing import Iterator

SIZE = 1200  # characters: about 200 words, or one screen of a phone
OVERLAP = 200
_ROW = " | "  # between the cells of a row (nettrades-reader)
_SENTENCE = re.compile(r"(?<=[.!?…])\s+|(?<=[。！？])")


def _pieces(text: str) -> Iterator[str]:
    """Pieces of at most SIZE, each with what separates it from the next."""
    for line in text.splitlines(keepends=True):
        if len(line) <= SIZE:
            yield line
            continue
        start = 0
        ends = [m.end() for m in _SENTENCE.finditer(line)] + [len(line)]
        for end in ends:
            while end - start > SIZE:  # no sentence ends for a long time
                space = line.rfind(" ", start + SIZE // 2, start + SIZE)
                stop = space + 1 if space > 0 else start + SIZE
                yield line[start:stop]
                start = stop
            if end > start:
                yield line[start:end]
                start = end


def _texts(text: str) -> Iterator[str]:
    lines = text.split("\n", 2)
    table = len(lines) > 1 and _ROW in lines[0] and _ROW in lines[1]
    first = lines[0] + "\n" if table and len(lines[0]) <= SIZE // 3 else ""
    now: list[str] = []
    size = 0
    for piece in _pieces(text):
        if now and size + len(piece) > SIZE:
            yield "".join(now)
            again: list[str] = []
            if first:
                again = [first]
            else:
                while now and sum(map(len, again)) + len(now[-1]) <= OVERLAP:
                    again.insert(0, now.pop())
            if sum(map(len, again)) + len(piece) > SIZE:
                again = []
            now, size = again, sum(map(len, again))
        now.append(piece)
        size += len(piece)
    yield "".join(now)


def cut(parts: list[dict]) -> list[dict]:
    """The passages of a document, in its order."""
    found = []
    for part in parts:
        for text in _texts(part["text"]):
            if text.strip() or part["heading"]:
                found.append(
                    {
                        "page": part["page"],
                        "heading": part["heading"],
                        "text": text.strip(),
                    }
                )
    return found
