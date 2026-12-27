"""Small GGUF files for tests: the start of a real model file, and as large as
one on paper (the rest is a hole, which takes no space on the disk)."""

import struct
from pathlib import Path

UINT32, STRING, ARRAY, UINT64 = 4, 8, 9, 10
MB = 1024 * 1024


def text(value: str) -> bytes:
    data = value.encode()
    return struct.pack("<Q", len(data)) + data


def entry(key: str, kind: int, value: bytes) -> bytes:
    return text(key) + struct.pack("<I", kind) + value


def model(
    *,
    architecture="qwen3",
    layers=24,
    context=32768,
    first=(),
    last=(),
    count=None,
    version=3,
) -> bytes:
    """The start of a model file. ``first`` are entries that come before the
    ones that are needed and ``last`` after them; ``count`` is a wrong number of entries.
    """
    entries = [
        entry("general.architecture", STRING, text(architecture)),
        entry("general.file_type", UINT32, struct.pack("<I", 15)),
        *first,
        entry(f"{architecture}.context_length", UINT32, struct.pack("<I", context)),
        entry(f"{architecture}.block_count", UINT32, struct.pack("<I", layers)),
        *last,
        entry("tokenizer.ggml.model", STRING, text("gpt2")),
    ]
    n = len(entries) if count is None else count
    return b"GGUF" + struct.pack("<IQQ", version, 0, n) + b"".join(entries)


def write(path: Path, *, size_mb=0, **how) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as f:
        f.write(model(**how))
        if size_mb:
            f.truncate(size_mb * MB)
    return path
