# =============================================================================
# FILE: src/core/embeddings.py
# PURPOSE:
#   Turns texts into vectors, so that a passage is found by what it means and
#   not only by its words (#281).
#
#       vectors = await embeddings.of_passages([(title, text), ...])
#       vector = await embeddings.of_question("How long is the notice?")
#
#   The engine is llama.cpp with one small model, EmbeddingGemma 2, in the
#   service "embedder" on this computer. It is asked by its address alone: no
#   text goes to a provider or to another computer, in any operational mode.
#
#   ONE MODEL. Vectors of two models can't be compared, so the model isn't a
#   setting. MODEL is kept with every document. A later version with another
#   model gets a TABLE of its own in a migration and fills it by itself, while
#   the version before it still answers from the old one.
#
#   The vectors are shortened to 512 numbers, which the model is made for: its
#   makers and test_document_search.py's measurements see no difference to all
#   768.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

from typing import Optional

import httpx
import numpy as np

import egress
import platform_modules

MODEL = "embeddinggemma-2"
SIZE = 512
TABLE = "nettrades_document_vector"
# What the model was trained with (its model card).
_PASSAGE = "title: {} | text: {}"
_QUESTION = "task: search result | query: {}"
MAX_CHARACTERS = 6000
SHORT = 200  # characters: never too long
TIMEOUT = httpx.Timeout(120.0, connect=3.0)
QUESTION_TIMEOUT = httpx.Timeout(5.0, connect=1.0)  # a person waits

_client: Optional[httpx.AsyncClient] = None


class Unavailable(Exception):
    """The engine isn't there, or gave no vectors."""


def configure_from(env, *, transport=None) -> None:
    """NETTRADES_EMBEDDER_URL: where it is; empty, or the module documents is
    off: there is none, and documents are found by their words only."""
    global _client
    url = env.get("NETTRADES_EMBEDDER_URL", "").strip()
    if not platform_modules.on("documents", env):
        url = ""
    _client = (
        egress.Client(
            installation=True,
            base_url=url,
            transport=transport,
            timeout=TIMEOUT,
            trust_env=False,
        )
        if url
        else None
    )


async def close() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
    _client = None


def there() -> bool:
    return _client is not None


class _TooLong(Exception):
    pass


async def _asked(texts: list[str], timeout: httpx.Timeout) -> np.ndarray:
    if _client is None:
        raise Unavailable("there is no engine for vectors")
    try:
        r = await _client.post("/v1/embeddings", json={"input": texts}, timeout=timeout)
        if r.status_code in (400, 500):  # what it says to more than 2048 tokens
            raise _TooLong
        r.raise_for_status()
        rows = sorted(r.json()["data"], key=lambda d: d["index"])
        found = np.array([d["embedding"][:SIZE] for d in rows], dtype=np.float32)
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
        raise Unavailable(
            f"the engine for vectors gave none: {type(e).__name__}"
        ) from None
    if found.shape != (len(texts), SIZE) or not np.isfinite(found).all():
        raise Unavailable("the engine for vectors gave the wrong ones")
    length = np.linalg.norm(found, axis=1, keepdims=True)
    if not length.all():
        raise Unavailable("the engine for vectors gave empty ones")
    return found / length  # they were shortened


async def _vectors(texts: list[str], timeout: httpx.Timeout = TIMEOUT) -> np.ndarray:
    """In some scripts 1200 characters are more than the engine takes at once.
    Then the start of the passage must do."""
    try:
        return await _asked(texts, timeout)
    except _TooLong:
        pass
    if len(texts) > 1:
        return np.concatenate([await _vectors([t], timeout) for t in texts])
    if len(texts[0]) <= SHORT:
        raise Unavailable("the engine for vectors refuses a short text")
    return await _vectors([texts[0][: len(texts[0]) // 2]], timeout)


async def of_passages(passages: list[tuple[str, str]]) -> np.ndarray:
    """One row for each (title, text)."""
    return await _vectors(
        [_PASSAGE.format(t or "none", x)[:MAX_CHARACTERS] for t, x in passages]
    )


async def of_question(question: str) -> np.ndarray:
    asked = _QUESTION.format(question)[:MAX_CHARACTERS]
    return (await _vectors([asked], QUESTION_TIMEOUT))[0]


def written(vector: np.ndarray) -> str:
    """As pgvector reads it."""
    return "[" + ",".join(f"{x:.5g}" for x in vector) + "]"
