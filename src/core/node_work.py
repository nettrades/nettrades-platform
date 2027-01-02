# =============================================================================
# FILE: src/core/node_work.py
# PURPOSE:
#   Computers that answer questions of the organisation (#611, ADR-024): a NODE
#   whose model is loaded answers whole questions for others. To the router
#   (placement.py) all of them together are one engine, COMPUTERS.
#
#   WHO CALLS WHOM. The NODE always calls the Coordinator, so no port is open on
#   it and it can be behind any router. It keeps one signed request open:
#
#     POST /nodes/work         {"sha256": the model that it has loaded}
#         200 {"job", "request"}   a question: an OpenAI chat request
#         204                      none came in WAIT_SECONDS: ask again
#         403                      an administrator hasn't turned it on
#         409                      the Coordinator doesn't have this model
#     POST /nodes/work/answer  the header X-NETTRADES-Job, and the answer while
#                              it is written, in the frames below
#         204                      taken
#         410                      nobody waits for it (any more): stop
#
#   FRAMES. One byte for the kind, four for the length (big endian), then the
#   content:
#     H  {"status", "type"}: what the engine answered with. Status 0: this NODE
#        doesn't answer after all, and another one is asked
#     D  a piece of the engine's answer, unchanged
#     A  nothing: the NODE is there and works. At least every five seconds
#     E  the end
#   A frame has at most FRAME_MAX bytes.
#
#   WHICH NODE. The one that writes the fewest answers now. So everybody has a
#   computer for themselves as long as there are enough. Of those, the one that
#   wrote the last answer of this conversation (#954): its engine still has the
#   conversation in its memory and needn't read it again. Otherwise the one that
#   waits longest. A NODE that went in the middle of an answer comes last for
#   SHAKY_SECONDS, whatever it says itself. A NODE that nobody sits at can write several answers beside
#   each other (#944). It has one offer open at a time, and the header
#   X-NETTRADES-Busy says how many it writes already, also for other replicas.
#
#   The NODE sends both requests on one connection. So the answer comes to the
#   replica where the question waits, however many replicas there are and
#   whatever shares the connections out among them. Each replica uses the NODEs
#   that wait at it, and nothing about them is kept anywhere else.
#
#   WHICH MODEL. One in the Coordinator's folder, known by its SHA-256
#   (node_models.py), so the same name always means the same file (ADR-007). It
#   has the name that a cluster gives it.
#
#   A NODE THAT GOES. Until the first piece of an answer has come, another NODE
#   is asked, TRIES in all. Later, another NODE with the same model writes the
#   rest, GO_ON times for one answer (going_on.py, #949). Also when somebody sits
#   down at the computer and the NODE stops working for others. The caller is
#   told only when no other NODE has the model, or the answer can't be joined.
#   No other question is affected: a computer that is switched off is nothing
#   unusual.
#
#   A job's ID is a secret that only its NODE gets, over the connection that it
#   has pinned; it is good for one answer. Questions and answers are in the
#   memory only and in no log. A conversation is known here by a number made from
#   its beginning, for KEPT_SECONDS.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import secrets
import time
from collections import Counter, OrderedDict, deque
from typing import AsyncIterator, Awaitable, Callable, Optional

import httpx

import egress
import engine_errors
import going_on
import same_engine

_logger = logging.getLogger(__name__)

# Their name as an engine. No registered engine can have it: those are lower
# case.
COMPUTERS = "Computers"
URL = "http://computers/v1"

WAIT_SECONDS = 25.0  # how long a NODE's request stays open
PLACE_SECONDS = 30.0  # how long a question waits for a NODE that is free
CLAIM_SECONDS = 10.0  # until a NODE that got a question begins to answer
SILENT_SECONDS = 15.0  # without a frame, a NODE has gone
KNOWN_SECONDS = 60.0  # a model counts as there so long after a NODE had it
TRIES = 3
GO_ON = 2  # how often one answer goes on at another NODE
SOON_SECONDS = 2.0  # a NODE that waits is away this long at most, between two requests
FRAME_MAX = 1 << 16
HELD = 64  # pieces that wait for a slow reader
SHAKY_SECONDS = 60.0  # so long a NODE that went is asked last
KEPT_SECONDS = 3600.0  # so long it counts who answered a conversation
BUSIEST = 8  # with more answers than this, a NODE counts as this busy


class NobodyWaits(Exception):
    """There is no such job, or its caller has gone."""


class BadFrames(ValueError):
    """What came is no answer."""


class _Gone(Exception):
    """This NODE doesn't answer, and another one may."""


class _No(_Gone):
    """It says itself that it doesn't: its person needs the model, for example."""


class _NoPlace(Exception):
    """No NODE is free in time."""


class Job:
    """One question at one NODE."""

    def __init__(self, node_key: str, model: str, request: dict):
        self.id = secrets.token_urlsafe(32)
        self.node_key, self.model, self.request = node_key, model, request
        self.frames: asyncio.Queue = asyncio.Queue(HELD)
        self.left = asyncio.Event()  # the caller has gone, or the NODE may not
        self.claimed = False


class Computers:
    """The NODEs that wait at this process, and the questions they answer."""

    def __init__(self) -> None:
        # model -> how many answers a NODE writes -> those that can take one
        # more, the one that waits longest first
        self._free: dict[str, dict[int, OrderedDict[asyncio.Future, str]]] = {}
        # (model, NODE) -> how many it writes, and its place in _free
        self._offers: dict[tuple[str, str], tuple[int, asyncio.Future]] = {}
        # Which NODE answered a conversation last, and when a NODE went.
        self._answered = same_engine.Conversations(keep_seconds=KEPT_SECONDS)
        self._went: dict[str, float] = {}
        self._wanted: dict[str, deque[asyncio.Future]] = {}
        self._jobs: dict[str, Job] = {}
        self._works: Counter[str] = Counter()  # by model
        self._known: dict[str, float] = {}
        self._closed = False

    def open(self) -> None:
        """The service starts."""
        self._closed = False

    def close(self) -> None:
        """The service stops: no NODE waits here any more. Answers that are
        being written go on."""
        self._closed = True
        self.forget(None)

    # --- what the router asks ------------------------------------------------
    def places(self) -> dict[str, int]:
        """The models that computers have, and how many answers each can have
        now: those that are being written, and one for each NODE that waits."""
        now = time.monotonic()
        for model in [m for m, at in self._known.items() if now - at > KNOWN_SECONDS]:
            if not self._works[model] and not self._free.get(model):
                del self._known[model]
        return {
            m: sum(map(len, self._free.get(m, {}).values())) + self._works[m]
            for m in self._known
        }

    # --- a NODE ----------------------------------------------------------------
    async def offer(
        self,
        node_key: str,
        model: str,
        gone: Callable[[], Awaitable],
        wait: float = 0.0,
        busy: int = 0,
    ) -> Optional[Job]:
        """The next question for this NODE, or None when none came in time.
        ``gone()`` ends when the NODE's request does; ``busy`` is how many
        answers it writes now."""
        if self._closed:
            return None
        self._known[model] = time.monotonic()
        place = asyncio.get_running_loop().create_future()
        queue = self._wanted.get(model)
        while queue:
            first = queue.popleft()
            if not first.done():
                first.set_result((place, node_key))
                break
        else:
            level = max(0, min(busy, BUSIEST))
            levels = self._free.setdefault(model, {})
            levels.setdefault(level, OrderedDict())[place] = node_key
            self._offers[model, node_key] = (level, place)
        left = asyncio.ensure_future(gone())
        try:
            await asyncio.wait(
                {place, left},
                timeout=wait or WAIT_SECONDS,
                return_when=asyncio.FIRST_COMPLETED,
            )
            job = place.result() if place.done() else None
            if job is not None and left.done():  # nobody is there to get it
                self._lost(job)
                return None
            return job
        finally:
            left.cancel()
            place.cancel()  # who chose this NODE sees it, and takes another one
            self._not_free(model, place, node_key)
            self._known[model] = time.monotonic()

    async def take(self, job_id: str, pieces: AsyncIterator[bytes]) -> None:
        """An answer, frame by frame, until its end. Raises NobodyWaits or
        BadFrames."""
        job = self._jobs.get(job_id)
        if job is None or job.claimed or job.left.is_set():
            raise NobodyWaits
        job.claimed = True
        left = asyncio.create_task(job.left.wait())
        held = b""
        try:
            while True:
                reads = asyncio.ensure_future(anext(pieces, None))
                await asyncio.wait({reads, left}, return_when=asyncio.FIRST_COMPLETED)
                if left.done():
                    reads.cancel()
                    raise NobodyWaits
                piece = reads.result()
                if piece is None:
                    raise BadFrames("the answer has no end")
                held += piece
                while len(held) >= 5:
                    kind, length = held[:1], int.from_bytes(held[1:5], "big")
                    if length > FRAME_MAX or kind not in (b"H", b"D", b"A", b"E"):
                        raise BadFrames("this is no frame of an answer")
                    if len(held) < 5 + length:
                        break
                    await self._put(job, left, (kind, held[5 : 5 + length]))
                    held = held[5 + length :]
                    if kind == b"E":
                        return
        finally:
            left.cancel()
            if not job.left.is_set():
                self._lost(job)

    @staticmethod
    def _lost(job: Job) -> None:
        """Tell the caller, if it still reads, that nothing more comes."""
        with contextlib.suppress(asyncio.QueueFull):
            job.frames.put_nowait((b"X", b""))

    @staticmethod
    async def _put(job: Job, left: asyncio.Task, frame: tuple) -> None:
        if not job.frames.full():
            job.frames.put_nowait(frame)
            return
        put = asyncio.create_task(job.frames.put(frame))
        await asyncio.wait({put, left}, return_when=asyncio.FIRST_COMPLETED)
        if not put.done():
            put.cancel()
            raise NobodyWaits

    def _not_free(self, model: str, place: asyncio.Future, node_key: str) -> None:
        if self._offers.get((model, node_key), (0, None))[1] is place:
            del self._offers[model, node_key]
        levels = self._free.get(model, {})
        for level in list(levels):
            levels[level].pop(place, None)
            if not levels[level]:
                del levels[level]
        if not levels:
            self._free.pop(model, None)

    def forget(self, node_key: Optional[str]) -> None:
        """This NODE may not answer any more (None: ask each one again). What
        it is writing ends."""
        for free in [f for levels in self._free.values() for f in levels.values()]:
            for place, key in list(free.items()):
                if node_key in (None, key):
                    if not place.done():
                        place.set_result(None)
                    free.pop(place, None)
        if node_key is not None:
            for job in list(self._jobs.values()):
                if job.node_key == node_key:
                    self._lost(job)
                    job.left.set()

    # --- a question --------------------------------------------------------------
    def _pick(
        self, model: str, conversation: int
    ) -> Optional[tuple[asyncio.Future, str]]:
        """The NODE for a question, of those that wait (see WHICH NODE). Looks at
        one NODE, and at those before it that went lately."""
        levels = sorted(self._free.get(model, {}).items())
        before = self._answered.engine(conversation)
        for shaky in (False, True):
            for level, free in levels:
                found = None
                at, place = self._offers.get((model, before), (-1, None))
                if at == level and place in free and not place.done():
                    if shaky or not self._shaky(before):
                        found = place
                if found is None:
                    for place, node_key in free.items():
                        if not place.done() and (shaky or not self._shaky(node_key)):
                            found = place
                            break
                if found is not None:
                    return found, free.pop(found)
        return None

    async def _place(
        self, model: str, conversation: int, seconds: float = 0.0
    ) -> tuple[asyncio.Future, str]:
        found = self._pick(model, conversation)
        if found is not None:
            return found
        mine = asyncio.get_running_loop().create_future()
        queue = self._wanted.setdefault(model, deque())
        queue.append(mine)
        try:
            async with asyncio.timeout(seconds or PLACE_SECONDS):
                return await mine
        except BaseException as e:
            if mine.done() and not mine.cancelled():  # in the same moment
                place, _ = mine.result()
                if not place.done():
                    place.set_result(None)  # this NODE asks again
            if isinstance(e, TimeoutError):
                raise _NoPlace from None
            raise
        finally:
            with contextlib.suppress(ValueError):
                queue.remove(mine)
            if not queue:
                self._wanted.pop(model, None)

    async def ask(self, model: str, request: dict, goes_on: bool = False) -> "Answer":
        """The answer of a NODE to this question, once its first piece has
        come. Raises _NoPlace, or _Gone when TRIES of them went away.
        ``goes_on``: somebody is reading the beginning, so a free NODE is waited
        for only when there is another one at all."""
        messages = request.get("messages")
        conversation = self._answered.key(
            model, None, messages if isinstance(messages, list) else []
        )
        for _ in range(TRIES):
            another = self._free.get(model) or self._works[model]
            seconds = SOON_SECONDS if goes_on and not another else PLACE_SECONDS
            place, node_key = await self._place(model, conversation, seconds)
            if place.done():
                continue
            job = Job(node_key, model, request)
            self._jobs[job.id] = job
            self._works[model] += 1
            answer = Answer(self, job)
            place.set_result(job)
            try:
                await answer.begin()
                self._answered.served(conversation, node_key)
                return answer
            except _Gone as e:
                if not isinstance(e, _No):
                    self.went(node_key)
                _logger.info("NODE %s didn't answer; another one is asked", node_key)
                await answer.aclose()
            except BaseException:
                await answer.aclose()
                raise
        raise _Gone

    def went(self, node_key: str) -> None:
        """This NODE didn't answer, or not to the end."""
        now = time.monotonic()
        self._went = {k: at for k, at in self._went.items() if now - at < SHAKY_SECONDS}
        self._went[node_key] = now

    def _shaky(self, node_key: str) -> bool:
        at = self._went.get(node_key)
        return at is not None and time.monotonic() - at < SHAKY_SECONDS

    def ended(self, job: Job) -> None:
        if self._jobs.pop(job.id, None) is not None:
            job.left.set()
            self._known[job.model] = time.monotonic()
            self._works[job.model] -= 1
            if self._works[job.model] <= 0:
                del self._works[job.model]


class Answer(httpx.AsyncByteStream):
    """A NODE's answer: status and type, then its pieces."""

    def __init__(self, computers: Computers, job: Job):
        self._computers, self._job = computers, job
        self._first: Optional[tuple] = None
        self.status, self.type = 0, ""

    async def _next(self, seconds: float = 0.0) -> tuple[bytes, bytes]:
        while True:
            try:
                async with asyncio.timeout(seconds or SILENT_SECONDS):
                    kind, content = await self._job.frames.get()
            except TimeoutError:
                raise _Gone from None
            if kind == b"X":
                raise _Gone
            if kind != b"A":
                return kind, content
            seconds = 0.0

    async def begin(self) -> None:
        kind, content = await self._next(CLAIM_SECONDS)
        try:
            head = json.loads(content) if kind == b"H" else {}
            self.status, self.type = int(head["status"]), str(head.get("type", ""))
        except (ValueError, KeyError, TypeError):
            raise _Gone from None
        if not 200 <= self.status <= 599:
            raise _No
        self._first = await self._next()

    async def __aiter__(self) -> AsyncIterator[bytes]:
        kind, content = self._first or (b"E", b"")
        while kind == b"D":
            yield content
            try:
                kind, content = await self._next()
            except _Gone:
                self._computers.went(self._job.node_key)
                raise engine_errors.ComputerGone(
                    "the computer that was answering has gone"
                ) from None

    async def aclose(self) -> None:
        self._computers.ended(self._job)


class WholeAnswer(httpx.AsyncByteStream):
    """An answer to its end, also when NODEs go that write it."""

    def __init__(self, computers: Computers, model: str, request: dict, first: Answer):
        self._computers, self._model = computers, model
        self._written = going_on.Written(request)
        self._answer = first

    async def __aiter__(self) -> AsyncIterator[bytes]:
        written = self._written
        for left in range(GO_ON, -1, -1):
            try:
                async for chunk in self._answer:
                    if text := written.feed(chunk):
                        yield text
                if text := written.last():
                    yield text
                return
            except engine_errors.ComputerGone as gone:
                end = written.end()
                if end is not None:
                    yield end
                    return
                if not left or not await self._goes_on():
                    raise gone
        raise AssertionError("not reached")

    async def _goes_on(self) -> bool:
        """Another NODE writes the rest."""
        rest = self._written.rest()
        await self._answer.aclose()
        if rest is None:
            return False
        try:
            answer = await self._computers.ask(self._model, rest, goes_on=True)
        except (_NoPlace, _Gone):
            return False
        if answer.status != 200:
            await answer.aclose()
            return False
        self._answer = answer
        _logger.info("an answer of %s goes on at another computer", self._model)
        return True

    async def aclose(self) -> None:
        await self._answer.aclose()


class _Transport(httpx.AsyncBaseTransport):
    """What an HTTP client sends to URL goes to a NODE that waits here."""

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(await request.aread())
        try:
            answer = await computers.ask(body["model"], body)
        except _NoPlace:
            return httpx.Response(503, json={"error": {"message": "all are busy"}})
        except _Gone:
            return httpx.Response(503, json={"error": {"message": "they have gone"}})
        headers = {"content-type": answer.type or "application/json"}
        whole = WholeAnswer(computers, body["model"], body, answer)
        return httpx.Response(answer.status, headers=headers, stream=whole)


computers = Computers()
_client: Optional[tuple] = None


def client() -> httpx.AsyncClient:
    """An HTTP client that reaches the NODEs which wait at this process."""
    global _client
    loop = asyncio.get_running_loop()
    if _client is None or _client[0] is not loop or _client[1].is_closed:
        made = egress.Client(installation=True, transport=_Transport(), timeout=None)
        _client = (loop, made)
    return _client[1]
