# =============================================================================
# FILE: src/core/same_engine.py
# PURPOSE:
#   Which engine answered a conversation last, so that it gets the next question
#   of it too. That engine still has the conversation in its memory; another one
#   would have to read all of it again before it writes the first word.
#
#   placement.py uses it for registered engines and the RPC cluster, node_work.py
#   for the computers that answer for others (#954). Nothing of a conversation is
#   kept but a number.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import time
from collections import OrderedDict
from typing import Any, Callable, Optional


class Conversations:
    """Which engine, or which NODE, served each conversation last.

    The next turn of a conversation is faster on the same engine, which still
    holds its cache. Callers of the inference API send the whole conversation
    each time and no ID, so a conversation is recognised by its beginning:
    the model, the caller, the system text and the first question. Kept is
    only a number made from them (Python's hash, which has a random secret in
    each process) and the name, for some time, in this process.
    """

    KEEP_SECONDS = 600.0
    MOST = 10_000
    BEGINNING = 4096  # characters of each text that count

    def __init__(
        self,
        clock: Callable[[], float] = time.monotonic,
        keep_seconds: float = KEEP_SECONDS,
    ):
        self._clock, self._keep = clock, keep_seconds
        self._last: "OrderedDict[int, tuple[str, float]]" = OrderedDict()

    @classmethod
    def _text(cls, message: Any) -> str:
        content = message.get("content") if isinstance(message, dict) else None
        if isinstance(content, list):
            texts = (p.get("text") for p in content if isinstance(p, dict))
            content = next((t for t in texts if isinstance(t, str)), "")
        return content[: cls.BEGINNING] if isinstance(content, str) else ""

    @classmethod
    def key(cls, model: Optional[str], caller: Optional[str], messages: list) -> int:
        system = first = ""
        for m in messages:
            role = m.get("role") if isinstance(m, dict) else None
            if role in ("system", "developer") and not system:
                system = cls._text(m)
            elif role == "user":
                first = cls._text(m)
                break
        return hash((model, caller, system, first))

    def engine(self, key: int) -> Optional[str]:
        """Who served this conversation's last turn, or None (it isn't known, it
        is long ago, or this is the first turn)."""
        found = self._last.get(key)
        if found is None:
            return None
        provider, at = found
        if self._clock() - at > self._keep:
            del self._last[key]
            return None
        return provider

    def served(self, key: int, provider: Optional[str]) -> None:
        if provider is None:
            self._last.pop(key, None)
            return
        self._last[key] = (provider, self._clock())
        self._last.move_to_end(key)
        while len(self._last) > self.MOST:
            self._last.popitem(last=False)
