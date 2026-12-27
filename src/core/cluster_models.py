# =============================================================================
# FILE: src/core/cluster_models.py
# PURPOSE:
#   The model files an RPC cluster can run (#480, ADR-024): the GGUF files in
#   the Coordinator's models folder (deploy/docker/dynamo-data/models), which
#   the cluster's engine reads too.
#
#   The administrator chooses one for a cluster (cluster_store.py). Its size
#   and its number of layers are read from the file itself, so nobody has to
#   type them into a setting, and a wrong number can't spoil the split.
#
#   A large model can be in several files, "name-00001-of-00003.gguf" and so
#   on. It is listed once, by its first file, with the size of all of them.
#
#   Only the start of a file is read: the few entries that are needed come
#   before the model's data. Every length in the file is checked against a
#   limit before it is used, so a damaged file gives an error and nothing
#   else.
#
#   Format (little endian): "GGUF", version uint32 (2 or 3), tensor count
#   uint64, entry count uint64, then each entry: its key (uint64 length +
#   bytes), a type uint32, and the value.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import os
import re
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

FOLDER = Path(os.environ.get("RPC_MODELS_DIR", "/app/deploy/docker/dynamo-data/models"))
DEPTH = 3  # folders below it that are searched

# A path below the folder: plain names, none of them "..", so it can go into
# the engine's order as it is.
FILE = re.compile(r"(?:[A-Za-z0-9][\w.+@=-]*/)*[A-Za-z0-9][\w.+@=-]*\.gguf", re.ASCII)
FILE_MAX = 300
_PART = re.compile(r"-(\d{5})-of-(\d{5})$")
# What a model's name may not hold (router_policy.MODEL_NAME).
_NOT_IN_A_NAME = re.compile(r"[^A-Za-z0-9._:/@+-]")

# What the workers need, in percent of the model's size: the model, and 15%
# more for the conversations and the computing.
NEEDS_PERCENT = 115

# Models that turn a text into numbers and don't write one. Most of them say so
# with a pooling_type as well.
NOT_FOR_CHAT = {"bert", "eurobert", "gemma-embedding", "jina-bert-v2", "jina-bert-v3"}
NOT_FOR_CHAT |= {"modern-bert", "neo-bert", "nomic-bert", "nomic-bert-moe", "t5encoder"}

_SIZES = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}
_INTEGERS = {4: "<I", 5: "<i", 10: "<Q", 11: "<q"}
_STRING, _ARRAY = 8, 9
_MOST_ENTRIES = 1 << 20
_LONGEST_KEY = 1 << 16
_LONGEST_STRING = 16 << 20
_LONGEST_ARRAY = 1 << 24


class BadFile(ValueError):
    """Not a model file that a cluster can run; ``message`` says why, for the
    administrator."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


@dataclass(frozen=True)
class ModelFile:
    file: str  # below FOLDER, with "/"
    name: str  # the name it is offered under unless another one is chosen
    size_mb: int  # of all its parts
    layers: int
    context_tokens: int  # the longest conversation it was made for; 0: unknown

    @property
    def needs_mb(self) -> int:
        """The memory the workers need together."""
        return -(-self.size_mb * NEEDS_PERCENT // 100)  # rounded up

    def public(self) -> dict:
        return {
            "file": self.file,
            "name": self.name,
            "size_mb": self.size_mb,
            "needs_mb": self.needs_mb,
            "layers": self.layers,
            "context_tokens": self.context_tokens or None,
        }


# -----------------------------------------------------------------------------
# The start of a GGUF file
# -----------------------------------------------------------------------------
def _read(f: BinaryIO, form: str) -> int:
    data = f.read(struct.calcsize(form))
    if len(data) < struct.calcsize(form):
        raise BadFile("the file ends too early")
    return struct.unpack(form, data)[0]


def _length(f: BinaryIO, most: int) -> int:
    n = _read(f, "<Q")
    if n > most:
        raise BadFile("the file is damaged")
    return n


def _skip(f: BinaryIO, kind: int, depth: int = 0) -> None:
    if kind in _SIZES:
        f.seek(_SIZES[kind], os.SEEK_CUR)
    elif kind == _STRING:
        f.seek(_length(f, _LONGEST_STRING), os.SEEK_CUR)
    elif kind == _ARRAY and depth < 3:
        element = _read(f, "<I")
        n = _length(f, _LONGEST_ARRAY)
        if element in _SIZES:
            f.seek(n * _SIZES[element], os.SEEK_CUR)
        else:
            for _ in range(n):
                _skip(f, element, depth + 1)
    else:
        raise BadFile("the file is damaged")


def _entries(f: BinaryIO, wanted: set[str], also: str) -> dict:
    """The wanted entries, by the end of their key: an architecture puts its
    name before most of them ("llama.block_count"). ``also`` is one that not
    every model has. Stops when it has all, or has the wanted ones and comes to
    the words of the model, which are long and after everything else."""
    if f.read(4) != b"GGUF" or _read(f, "<I") not in (2, 3):
        raise BadFile("this is not a GGUF model file")
    _read(f, "<Q")  # tensors
    found: dict = {}
    for _ in range(_length(f, _MOST_ENTRIES)):
        key = f.read(_length(f, _LONGEST_KEY)).decode("utf-8", "replace")
        kind = _read(f, "<I")
        if key.startswith("tokenizer.") and wanted <= found.keys():
            break
        end = key if key.startswith("general.") else key.partition(".")[2]
        if end not in wanted and end != also:
            _skip(f, kind)
            continue
        if kind == _STRING:
            text = f.read(_length(f, _LONGEST_STRING))
            found[end] = text.decode("utf-8", "replace")
        elif kind in _INTEGERS:
            found[end] = _read(f, _INTEGERS[kind])
        else:
            raise BadFile("the file is damaged")
        if len(found) > len(wanted):
            break
    return found


# -----------------------------------------------------------------------------
# The files
# -----------------------------------------------------------------------------
def _parts(path: Path) -> list[Path]:
    """All files of a model, by its first one."""
    part = _PART.search(path.stem)
    if part is None:
        return [path]
    if int(part[1]) != 1:
        raise BadFile("choose the model's first file (-00001-of-…)")
    base = path.stem[: part.start()]
    return [
        path.with_name(f"{base}-{n:05d}-of-{part[2]}.gguf")
        for n in range(1, int(part[2]) + 1)
    ]


def read(file: str) -> ModelFile:
    """The model in this file below FOLDER. Raises BadFile."""
    if not isinstance(file, str) or len(file) > FILE_MAX or not FILE.fullmatch(file):
        raise BadFile("the file's name is not valid")
    path = FOLDER / file
    parts = _parts(path)
    try:
        size = sum(p.stat().st_size for p in parts)
        with path.open("rb") as f:
            found = _entries(
                f,
                {"general.architecture", "block_count", "context_length"},
                also="pooling_type",
            )
    except FileNotFoundError as e:
        missing = Path(e.filename or path).name
        raise BadFile(f"there is no file {missing} in the models folder") from None
    except OSError as e:
        raise BadFile(f"the file can't be read ({e.strerror})") from None
    layers = found.get("block_count", 0)
    if found.get("general.architecture") == "clip" or layers < 1:
        raise BadFile("this file is not a language model")
    if found.get("pooling_type", 0) or found["general.architecture"] in NOT_FOR_CHAT:
        raise BadFile("this model is for searching in documents, not for chat")
    return ModelFile(
        file=file,
        name=_NOT_IN_A_NAME.sub("-", _PART.sub("", path.stem))[:200],
        size_mb=-(-size // (1024 * 1024)),
        layers=layers,
        context_tokens=max(0, found.get("context_length", 0)),
    )


def files() -> tuple[list[ModelFile], list[dict]]:
    """The models in the folder, and the GGUF files that can't be used, each
    with the reason. The further parts of a model, and the files that only
    let another model see pictures (mmproj), are not listed."""
    good: list[ModelFile] = []
    bad: list[dict] = []
    for where, folders, names in os.walk(FOLDER):
        below = Path(where).relative_to(FOLDER)
        if len(below.parts) >= DEPTH:
            folders.clear()
        folders[:] = [f for f in folders if not f.startswith(".")]
        for name in names:
            part = _PART.search(Path(name).stem)
            if not name.endswith(".gguf") or "mmproj" in name.lower():
                continue
            if part is not None and int(part[1]) != 1:
                continue
            file = (below / name).as_posix()
            try:
                good.append(read(file))
            except BadFile as e:
                bad.append({"file": file, "why_not": e.message})
    good.sort(key=lambda m: m.name.lower())
    bad.sort(key=lambda b: b["file"].lower())
    return good, bad
