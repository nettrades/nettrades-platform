# =============================================================================
# FILE: nettrades-reader/reader/child.py
# PURPOSE:
#   Reads one document and ends. app.py starts it with the document as its
#   input, so that a document which makes a library fail, hang or fill the
#   memory ends this process and nothing else.
#
#       python -m reader.child application/pdf < document
#
#   It gives itself limits before it looks at the document: seconds of the
#   processor, memory, no new files, no other processes. The output is a line
#   of JSON for each part; the last line says how it ended:
#       {"end": "ok"} or {"end": "cut"} when there was more text than MAX_TEXT
#       {"end": "unreadable", "why": "this PDF needs a password"}
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import json
import resource
import sys

from . import formats

SECONDS = 60
MEMORY = 768 * 1024**2
MAX_TEXT = 5_000_000  # characters: a book of 2,000 pages


def limit() -> None:
    for what, most in (
        (resource.RLIMIT_CPU, SECONDS),
        (resource.RLIMIT_AS, MEMORY),
        (resource.RLIMIT_FSIZE, 0),
        (resource.RLIMIT_CORE, 0),
        (resource.RLIMIT_NPROC, 0),
    ):
        resource.setrlimit(what, (most, most))


def main(media_type: str) -> None:
    limit()

    def say(line: dict) -> None:
        sys.stdout.write(json.dumps(line, ensure_ascii=False) + "\n")

    left, end = MAX_TEXT, {"end": "ok"}
    try:
        for part in formats.read(sys.stdin.buffer, media_type):
            if len(part["text"]) > left:
                say(part | {"text": part["text"][:left]})
                end = {"end": "cut"}
                break
            left -= len(part["text"])
            say(part)
    except formats.Unreadable as e:
        end = {"end": "unreadable", "why": str(e)}
    except MemoryError:
        end = {"end": "unreadable", "why": "this document needs too much memory"}
    say(end)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main(sys.argv[1])
