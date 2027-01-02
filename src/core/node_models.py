# =============================================================================
# FILE: src/core/node_models.py
# PURPOSE:
#   The models that the organisation's NODEs get from the Coordinator (#617,
#   ADR-048 decision 5), so that each is downloaded from the internet once.
#
#   WHAT IS OFFERED. A model in the Coordinator's folder (cluster_models.py)
#   whose SHA-256 the server has worked out (model_store.py), that is one file,
#   and that the organisation lets people run (own_models, node_policy.py). Never one
#   that learned from a workspace's experts: here nobody could say who asks it.
#
#   HOW A NODE ASKS. With a request signed like a heartbeat (app.py). It names a
#   model by its SHA-256 and never a file or a folder. It can ask for the rest
#   of a file, so a download goes on after a lost connection. The NODE works
#   out the SHA-256 itself before it uses the file.
#
#   MANY NODES. The files are read by a few threads of their own, so a room full
#   of computers doesn't hold up anything else. One process serves AT_ONCE
#   downloads, and FOR_EACH of one NODE; the others are asked to come back.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import asyncio
import os
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import PurePosixPath
from typing import AsyncIterator, BinaryIO, Optional

from starlette.responses import StreamingResponse

import cluster_models
import model_rules
import model_store
import node_policy

AT_ONCE = 64
FOR_EACH = 2
COME_BACK_SECONDS = 30
KEEP_SECONDS = 30  # how long the list is used before the folder is read again
CHUNK = 1 << 20
_threads = ThreadPoolExecutor(4, thread_name_prefix="node-models")


class Unknown(Exception):
    """The Coordinator has no such model for NODEs."""


class Busy(Exception):
    """Too many downloads at the same time."""


class BadStart(Exception):
    """There is nothing after this byte."""

    def __init__(self, size: int):
        super().__init__()
        self.size = size


def _join(report: Optional[dict], runs: dict[str, str]) -> list[dict]:
    """The models of the server's report that a NODE can get and run. ``runs``
    has their files, each with the name that people ask for it by."""
    names = {m["sha256"]: m for m in (report or {}).get("catalogue", [])}
    found = {}
    for model in (report or {}).get("models", []):
        digest, file = model.get("sha256"), model["file"]
        if not digest or model.get("files") != 1 or file not in runs:
            continue
        known = names.get(digest, {})
        found.setdefault(
            digest,
            {
                "sha256": digest,
                "file": file,
                "asked_as": runs[file],
                "filename": PurePosixPath(file).name,
                "name": known.get("name") or PurePosixPath(file).stem,
                "quant": known.get("quant") or "",
                "licence": known.get("licence") or "",
                "size_bytes": model["bytes"],
            },
        )
    return sorted(found.values(), key=lambda m: (m["name"].lower(), m["sha256"]))


class Shelf:
    """What this process offers, and the downloads that it serves now."""

    def __init__(self) -> None:
        self._seen: tuple[float, list[dict]] = (float("-inf"), [])
        self._reads = asyncio.Lock()
        self.now: Counter[str] = Counter()

    async def _all(self, pool) -> list[dict]:
        async with self._reads:  # one reads the folder, the others wait for it
            if time.monotonic() - self._seen[0] > KEEP_SECONDS:
                report = await model_store.report(pool)
                there, _ = await asyncio.to_thread(cluster_models.files)
                models = _join(report, {m.file: m.name for m in there})
                self._seen = (time.monotonic(), models)
            return self._seen[1]

    async def offered(self, pool) -> list[dict]:
        rule = (await node_policy.for_nodes())["own_models"]
        models = [
            m for m in await self._all(pool) if not model_rules.learned(m["file"])
        ]
        if rule["choice"] == "any":
            return models
        allowed = {m["sha256"] for m in rule["models"]}
        return [m for m in models if m["sha256"] in allowed]

    async def asked_as(self, pool, sha256: str) -> Optional[str]:
        """The name that people ask for this model by, or None when no NODE may
        answer with it."""
        for m in await self.offered(pool):
            if m["sha256"] == sha256:
                return m["asked_as"]
        return None

    async def send(self, pool, node_key: str, sha256: str, start: int):
        """The answer with the file from this byte on. Raises Unknown,
        BadStart or Busy."""
        offered = await self.offered(pool)
        model = next((m for m in offered if m["sha256"] == sha256), None)
        if model is None:
            raise Unknown
        size = model["size_bytes"]
        if start >= size:
            raise BadStart(size)
        if self.now.total() >= AT_ONCE or self.now[node_key] >= FOR_EACH:
            raise Busy
        self.now[node_key] += 1
        try:
            file = await _in_thread(_open, model["file"], size, start)
        except BaseException:
            self._ended(node_key)
            raise
        headers = {"Content-Length": str(size - start), "Accept-Ranges": "bytes"}
        if start:
            headers["Content-Range"] = f"bytes {start}-{size - 1}/{size}"
        return _File(
            _pieces(file, size - start),
            status_code=206 if start else 200,
            headers=headers,
            media_type="application/octet-stream",
            ended=lambda: (file.close(), self._ended(node_key)),
        )

    def _ended(self, node_key: str) -> None:
        self.now[node_key] -= 1
        if self.now[node_key] <= 0:
            del self.now[node_key]


class _File(StreamingResponse):
    """Gives the file and the place back however it ends, also when the NODE
    has gone."""

    def __init__(self, *args, ended, **kwargs):
        super().__init__(*args, **kwargs)
        self._ended = ended

    async def __call__(self, scope, receive, send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            self._ended()


def _open(name: str, size: int, start: int) -> BinaryIO:
    """The file, if it is still the one of the server's report."""
    if not cluster_models.FILE.fullmatch(name):
        raise Unknown
    try:
        file = (cluster_models.FOLDER / name).open("rb")
    except OSError:
        raise Unknown from None
    if os.fstat(file.fileno()).st_size != size:
        file.close()
        raise Unknown
    file.seek(start)
    return file


async def _in_thread(work, *args):
    return await asyncio.get_running_loop().run_in_executor(_threads, work, *args)


async def _pieces(file: BinaryIO, left: int) -> AsyncIterator[bytes]:
    while left > 0:
        piece = await _in_thread(file.read, min(CHUNK, left))
        if not piece:  # it became shorter: the NODE sees that the end is missing
            return
        left -= len(piece)
        yield piece


shelf = Shelf()
