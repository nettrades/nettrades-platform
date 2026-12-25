# =============================================================================
# FILE: src/core/engine_stats.py
# PURPOSE:
#   What this service has measured about each engine, for the choice of the
#   next one (#435, ADR-045 decision 3: "measured latency and load").
#
#   An engine is the NODEs behind the local endpoint, or one registered
#   data-centre engine. Per engine and model, for the requests this process
#   sent:
#     - the requests in flight;
#     - the time to the first token, apart for short and long prompts
#       (SIZES), because a long prompt takes longer to read;
#     - the time per token while the answer is written.
#   Nothing about the content of a request is kept, and nothing is stored:
#   the numbers live in this process and start empty with it.
#
#   How an average moves (the "peak EWMA" of load balancers):
#     - a slower measurement counts at once, so an engine that has become
#       slow gets no more requests than the first few;
#     - a faster one brings the average down by at least a fifth each time;
#     - an average fades towards zero while nothing new is measured
#       (FADE_SECONDS), so an engine that was slow is tried again later. A
#       little slower than the others: after seconds. Ten times slower:
#       after about two minutes.
#
#   The load: a time was measured with a number of requests in flight. With
#   more of them now, the expected time is longer in proportion, with fewer
#   it is shorter. This keeps a burst of requests from all going to the
#   engine that was fastest a moment ago.
#
#   Never measured: an engine with nothing in flight is expected to answer
#   at once, so it is tried early; with requests in flight, each counts as
#   GUESS_MS until the first measurement arrives.
#
#   Failures: an engine that failed rests, 5 s the first time and twice as
#   long after each further failure, up to a minute, or as long as its own
#   Retry-After says (up to five minutes). placement.py puts resting engines
#   at the end of the line; it never leaves them out, so a request is still
#   tried when nothing else is left. The first answer ends the rest. An
#   engine that can't be reached rests as a whole; any other failure rests
#   only the model that was asked for.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import math
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Callable, Iterable, Optional

FADE_SECONDS = 60.0
# A faster measurement leaves at most this share of the old average.
KEEP_AT_MOST = 0.8
# The answer length the expected answer time is worked out for.
ANSWER_TOKENS = 200
# The time to the first token assumed per request in flight before anything
# was measured.
GUESS_MS = 1000.0
# Answers shorter than this say little about the speed.
MIN_TOKENS = 8

REST_FIRST_SECONDS = 5.0
REST_MAX_SECONDS = 60.0
RETRY_AFTER_MAX_SECONDS = 300.0

# Prompt sizes measured apart, in (estimated) tokens: below 1,000, below
# 8,000, below 32,000, and longer.
SIZES = (1_000, 8_000, 32_000)

# The most engine and model pairs remembered. Callers can name any model
# when the NODEs have no model list, so the number has a limit; the pairs
# not used for longest are forgotten first.
MAX_PAIRS = 2_000


def size_class(prompt_tokens: int) -> int:
    """Which of the prompt sizes measured apart a prompt belongs to."""
    for i, limit in enumerate(SIZES):
        if prompt_tokens < limit:
            return i
    return len(SIZES)


class _Average:
    """One measured time in milliseconds, and the load it was measured at."""

    __slots__ = ("value", "load", "at")

    def __init__(self, value: float, load: float, now: float):
        self.value, self.load, self.at = value, load, now

    def add(self, value: float, load: float, now: float) -> None:
        old = self.value * math.exp(-(now - self.at) / FADE_SECONDS)
        if value >= old:
            self.value, self.load = value, load
        else:
            keep = min(KEEP_AT_MOST, math.exp(-(now - self.at) / FADE_SECONDS))
            self.value = self.value * keep + value * (1 - keep)
            self.load = self.load * keep + load * (1 - keep)
        self.at = now

    def expected(self, in_flight: int, now: float) -> float:
        """The time to expect with ``in_flight`` requests already there."""
        fade = math.exp(-(now - self.at) / FADE_SECONDS)
        return self.value * fade * (in_flight + 1) / (self.load + 1)


class _Rest:
    """The rest after a failure."""

    __slots__ = ("failures", "until")

    def __init__(self):
        self.failures = 0
        self.until = 0.0

    def failed(self, now: float, retry_after: Optional[float]) -> None:
        # Requests that were already on their way when the first one failed
        # fail as well; together they are one failure.
        if now >= self.until:
            self.failures += 1
            wait = min(
                REST_FIRST_SECONDS * 2 ** min(self.failures - 1, 10), REST_MAX_SECONDS
            )
            self.until = now + wait
        if retry_after is not None:
            self.until = max(
                self.until, now + min(max(retry_after, 0.0), RETRY_AFTER_MAX_SECONDS)
            )

    def worked(self) -> None:
        self.failures = 0
        self.until = 0.0

    def left(self, now: float) -> float:
        return max(0.0, self.until - now)


class _Pair:
    """What is known about one model at one engine."""

    __slots__ = ("in_flight", "first", "token", "rest")

    def __init__(self):
        self.in_flight = 0
        self.first: dict[int, _Average] = {}  # by prompt size class
        self.token: Optional[_Average] = None  # milliseconds per token
        self.rest = _Rest()

    def first_for(self, size: int) -> Optional[_Average]:
        """The first-token time for this prompt size, or for the nearest
        size that was measured."""
        if not self.first:
            return None
        return self.first[min(self.first, key=lambda s: (abs(s - size), s))]

    def last_measured(self) -> Optional[float]:
        times = [a.at for a in self.first.values()]
        if self.token is not None:
            times.append(self.token.at)
        return max(times) if times else None


@dataclass(frozen=True)
class Expected:
    """What to expect of an engine now, in milliseconds. ``first_ms`` is
    None when no first token was ever measured; ``answer_ms`` is for an
    answer of ANSWER_TOKENS and is what engines are compared by."""

    first_ms: Optional[float]
    answer_ms: float


class Attempt:
    """One request at one engine. end() must be called once it is over,
    whatever happened; the other calls say what happened."""

    __slots__ = ("_stats", "_engine", "_pair", "_size", "_load", "_started")
    __slots__ += ("_first", "_last", "_open")

    def __init__(self, stats: "EngineStats", engine: str, pair: _Pair, size: int):
        self._stats, self._engine, self._pair, self._size = stats, engine, pair, size
        self._load = pair.in_flight
        self._started = stats.now()
        self._first: Optional[float] = None
        self._last: Optional[float] = None
        self._open = True
        pair.in_flight += 1

    def piece(self) -> None:
        """A piece of a streamed answer arrived."""
        now = self._stats.now()
        self._last = now
        if self._first is None:
            self._first = now
            ms = (now - self._started) * 1000
            known = self._pair.first.get(self._size)
            if known is None:
                self._pair.first[self._size] = _Average(ms, self._load, now)
            else:
                known.add(ms, self._load, now)

    def answered(self, tokens: Optional[int]) -> None:
        """The answer is complete; ``tokens`` is its length, if known."""
        self._pair.rest.worked()
        self._stats.engine_rest(self._engine).worked()
        if not tokens or tokens < MIN_TOKENS:
            return
        now = self._stats.now()
        if self._first is not None:
            taken = (self._last or now) - self._first
        else:  # not streamed: the time to the first token isn't known apart
            taken = now - self._started
        ms = taken * 1000 / tokens
        if self._pair.token is None:
            self._pair.token = _Average(ms, self._load, now)
        else:
            self._pair.token.add(ms, self._load, now)

    def failed(
        self, *, whole_engine: bool = False, retry_after: Optional[float] = None
    ) -> None:
        """The engine failed; it rests, or only this model at it."""
        now = self._stats.now()
        rest = (
            self._stats.engine_rest(self._engine) if whole_engine else self._pair.rest
        )
        rest.failed(now, retry_after)

    def end(self) -> None:
        if self._open:
            self._open = False
            self._pair.in_flight -= 1


class EngineStats:
    """The measurements of one process."""

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self.now = clock
        self._pairs: "OrderedDict[tuple[str, str], _Pair]" = OrderedDict()
        self._rests: dict[str, _Rest] = {}

    def engine_rest(self, engine: str) -> _Rest:
        return self._rests.setdefault(engine, _Rest())

    def _pair(self, engine: str, model: Optional[str]) -> _Pair:
        key = (engine, model or "")
        pair = self._pairs.get(key)
        if pair is None:
            pair = self._pairs[key] = _Pair()
            for old in list(self._pairs):
                if len(self._pairs) <= MAX_PAIRS:
                    break
                if old != key and self._pairs[old].in_flight == 0:
                    del self._pairs[old]
        self._pairs.move_to_end(key)
        return pair

    def start(self, engine: str, model: Optional[str], size: int = 0) -> Attempt:
        """A request is being sent to an engine."""
        return Attempt(self, engine, self._pair(engine, model), size)

    def expect(self, engine: str, model: Optional[str], size: int = 0) -> Expected:
        """What to expect of this engine for a prompt of this size class."""
        pair = self._pairs.get((engine, model or ""))
        if pair is None:
            return Expected(None, 0.0)
        now = self.now()
        first = pair.first_for(size)
        if first is None and pair.token is None:
            return Expected(None, GUESS_MS * pair.in_flight)
        first_ms = None if first is None else first.expected(pair.in_flight, now)
        answer = first_ms or 0.0
        if pair.token is not None:
            answer += ANSWER_TOKENS * pair.token.expected(pair.in_flight, now)
        return Expected(first_ms, answer)

    def in_flight(self, engine: str, model: Optional[str]) -> int:
        pair = self._pairs.get((engine, model or ""))
        return pair.in_flight if pair is not None else 0

    def resting(self, engine: str, model: Optional[str]) -> float:
        """Seconds of rest left for this model at this engine; 0 for none."""
        now = self.now()
        left = 0.0
        rest = self._rests.get(engine)
        if rest is not None:
            left = rest.left(now)
        pair = self._pairs.get((engine, model or ""))
        if pair is not None:
            left = max(left, pair.rest.left(now))
        return left

    def keep(self, engines: Iterable[str]) -> None:
        """Forget every engine that is not in ``engines`` (it was removed)."""
        known = set(engines)
        for key in [k for k in self._pairs if k[0] not in known]:
            if self._pairs[key].in_flight == 0:
                del self._pairs[key]
        for engine in [e for e in self._rests if e not in known]:
            del self._rests[engine]

    def engines(self) -> dict[str, dict]:
        """Per engine, for the metrics: requests in flight and whether it, or
        a model at it, rests."""
        now = self.now()
        out: dict[str, dict] = {}
        for (engine, _model), pair in self._pairs.items():
            e = out.setdefault(engine, {"in_flight": 0, "resting": False})
            e["in_flight"] += pair.in_flight
            e["resting"] = e["resting"] or pair.rest.left(now) > 0
        for engine, rest in self._rests.items():
            e = out.setdefault(engine, {"in_flight": 0, "resting": False})
            e["resting"] = e["resting"] or rest.left(now) > 0
        return out

    def describe(self, engine: str) -> dict:
        """The measurements of one engine, for the administrator."""
        now = self.now()
        models = []
        for (name, model), pair in self._pairs.items():
            if name != engine:
                continue
            first = pair.first_for(0)
            measured = pair.last_measured()
            models.append(
                {
                    "model": model or None,
                    "in_flight": pair.in_flight,
                    "first_token_ms": None if first is None else round(first.value),
                    "tokens_per_second": (
                        round(1000 / pair.token.value, 1)
                        if pair.token is not None and pair.token.value > 0
                        else None
                    ),
                    "measured_seconds_ago": (
                        None if measured is None else round(now - measured)
                    ),
                    "resting_seconds": math.ceil(pair.rest.left(now)),
                }
            )
        rest = self._rests.get(engine)
        return {
            "in_flight": sum(m["in_flight"] for m in models),
            "resting_seconds": math.ceil(rest.left(now)) if rest is not None else 0,
            "models": sorted(models, key=lambda m: m["model"] or ""),
        }
