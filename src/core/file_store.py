# =============================================================================
# FILE: src/core/file_store.py
# PURPOSE:
#   Where the content of files is kept (#274), and how it is encrypted.
#   files.py decides who may do what; this module knows only bytes.
#
#   ENCRYPTION. The tenant has a data key of 256 bits. OpenBao Transit wraps
#   it: the database holds the wrapped key, and only OpenBao can open it. So a
#   copy of the disk and the database together shows nobody a file.
#   Every file gets a key of its own, derived from the data key with a random
#   salt and the file's ID (HKDF-SHA256). The content is encrypted in pieces
#   of 1 MiB with AES-256-GCM. The nonce of a piece holds its number and
#   whether it is the last one, so a piece that is changed, moved, missing or
#   from another file is noticed before any of it is handed out. This is the
#   construction of Tink's AES-GCM-HKDF streaming encryption.
#
#     "NTF1" | salt (32) | nonce prefix (7) | piece | piece | ... | last piece
#     nonce = prefix (7) | number (4) | 1 for the last piece, else 0 (1)
#
#   PLACE. LocalStore keeps one object per file in a folder, a Docker volume
#   by default. The object's name is the file's ID, never the name a person
#   gave it. Equal files are not merged: whether a file is already there would
#   tell one workspace something about another.
#
#   Another place, such as an S3 bucket, is a class with the same methods:
#   create(), read(), delete() and room().
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import base64
import os
import re
import shutil
import time
from pathlib import Path
from typing import BinaryIO, Iterator, Optional

import httpx
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

import egress

MAGIC = b"NTF1"
SALT, PREFIX, TAG = 32, 7, 16
HEADER = len(MAGIC) + SALT + PREFIX
PIECE = 1024 * 1024
KEY_BYTES = 32

TRANSIT_KEY = "nettrades-files"
KEYS_KEPT_SECONDS = 600
_FILE_ID = re.compile(r"^fil_[0-9A-HJKMNP-TV-Z]{26}$")


class StoreError(Exception):
    """Base class; the message is safe to show."""


class Unavailable(StoreError):
    """The place or the key can't be reached now."""


class Damaged(StoreError):
    """The object is missing, or isn't what was stored."""


# -----------------------------------------------------------------------------
# Encryption
# -----------------------------------------------------------------------------
def derived(key: bytes, purpose: str) -> bytes:
    """Another key, for one purpose. It says nothing about the first one."""
    return HKDF(hashes.SHA256(), KEY_BYTES, None, purpose.encode()).derive(key)


def _cipher(data_key: bytes, salt: bytes, file_id: str) -> AESGCM:
    info = b"nettrades file 1 " + file_id.encode()
    return AESGCM(HKDF(hashes.SHA256(), KEY_BYTES, salt, info).derive(data_key))


def _nonce(prefix: bytes, number: int, last: bool) -> bytes:
    return prefix + number.to_bytes(4, "big") + bytes([last])


class Sealer:
    """Encrypts one file. add() takes any amount and gives what is ready to be
    written; end() gives the rest."""

    def __init__(self, data_key: bytes, file_id: str):
        salt, self._prefix = os.urandom(SALT), os.urandom(PREFIX)
        self._aead = _cipher(data_key, salt, file_id)
        self._waiting = bytearray()
        self._number = 0
        self.header = MAGIC + salt + self._prefix

    def _seal(self, piece: bytes, last: bool) -> bytes:
        nonce = _nonce(self._prefix, self._number, last)
        self._number += 1
        return self._aead.encrypt(nonce, piece, None)

    def add(self, data: bytes) -> bytes:
        self._waiting += data
        out = []
        # A full piece waits until more follows, because it may be the last.
        while len(self._waiting) > PIECE:
            out.append(self._seal(bytes(self._waiting[:PIECE]), False))
            del self._waiting[:PIECE]
        return b"".join(out)

    def end(self) -> bytes:
        return self._seal(bytes(self._waiting), True)


def unseal(source: BinaryIO, data_key: bytes, file_id: str) -> Iterator[bytes]:
    """The content of an object, piece by piece. Raises Damaged before it
    gives anything of a piece that isn't as it was stored."""
    header = source.read(HEADER)
    if len(header) != HEADER or not header.startswith(MAGIC):
        raise Damaged("the stored file is damaged")
    salt, prefix = header[len(MAGIC) : -PREFIX], header[-PREFIX:]
    aead = _cipher(data_key, salt, file_id)
    number, piece = 0, source.read(PIECE + TAG)
    while True:
        following = source.read(PIECE + TAG)
        try:
            yield aead.decrypt(_nonce(prefix, number, not following), piece, None)
        except (InvalidTag, ValueError):
            raise Damaged("the stored file is damaged") from None
        if not following:
            return
        number, piece = number + 1, following


# -----------------------------------------------------------------------------
# The key that wraps the data keys
# -----------------------------------------------------------------------------
class Transit:
    """Wraps and opens data keys with OpenBao's Transit engine. The tenant is
    part of what is authenticated, so a wrapped key opens for its own tenant
    only. The token is read from its file each time, so a new one counts
    without a restart. An opened key stays in memory for ten minutes, so that
    not every file asks OpenBao."""

    def __init__(self, addr: str, token_file, *, transport=None, clock=time.monotonic):
        self._addr = addr.rstrip("/")
        self._token_file = Path(token_file)
        self._transport = transport
        self._clock = clock
        self._opened: dict[tuple[str, str], tuple[float, bytes]] = {}

    async def _call(self, action: str, body: dict) -> dict:
        try:
            token = self._token_file.read_text().strip()
            async with egress.Client(
                installation=True,
                base_url=self._addr,
                transport=self._transport,
                timeout=10,
                headers={"X-Vault-Token": token},
            ) as client:
                r = await client.post(f"/v1/transit/{action}/{TRANSIT_KEY}", json=body)
            if r.status_code != 200:
                raise Unavailable(
                    f"OpenBao refused the key of the files (HTTP {r.status_code})"
                )
            return r.json()["data"]
        except (OSError, httpx.HTTPError, ValueError, KeyError) as e:
            raise Unavailable(
                f"OpenBao can't be asked for the key of the files: {type(e).__name__}"
            ) from None

    @staticmethod
    def _for(tenant_id: str) -> str:
        return base64.b64encode(tenant_id.encode()).decode()

    async def new_key(self, tenant_id: str) -> str:
        """A new data key, wrapped."""
        key = base64.b64encode(os.urandom(KEY_BYTES)).decode()
        body = {"plaintext": key, "associated_data": self._for(tenant_id)}
        return (await self._call("encrypt", body))["ciphertext"]

    async def open(self, tenant_id: str, wrapped: str) -> bytes:
        now = self._clock()
        until, key = self._opened.get((tenant_id, wrapped), (0.0, b""))
        if now < until:
            return key
        body = {"ciphertext": wrapped, "associated_data": self._for(tenant_id)}
        key = base64.b64decode((await self._call("decrypt", body))["plaintext"])
        if len(key) != KEY_BYTES:
            raise Unavailable("the key of the files has the wrong length")
        self._opened = {k: v for k, v in self._opened.items() if now < v[0]}
        self._opened[(tenant_id, wrapped)] = (now + KEYS_KEPT_SECONDS, key)
        return key


# -----------------------------------------------------------------------------
# The place
# -----------------------------------------------------------------------------
class _Writing:
    """An object being written. It exists under its name only after keep()."""

    def __init__(self, path: Path):
        self._path = path
        self._part = path.with_name(f".{path.name}.part")
        path.parent.mkdir(mode=0o700, exist_ok=True)
        fd = os.open(self._part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        self._file = os.fdopen(fd, "wb")

    def write(self, data: bytes) -> None:
        self._file.write(data)

    def keep(self) -> None:
        """On the disk for good, also after a power failure."""
        self._file.flush()
        os.fsync(self._file.fileno())
        self._file.close()
        os.replace(self._part, self._path)
        folder = os.open(self._path.parent, os.O_RDONLY)
        try:
            os.fsync(folder)
        finally:
            os.close(folder)

    def drop(self) -> None:
        self._file.close()
        self._part.unlink(missing_ok=True)


class LocalStore:
    """Objects in a folder, spread over up to 1024 folders by the last two
    characters of their ID, which are random. All methods wait for the disk:
    call them in a thread."""

    # This much stays free for the database and the rest of the computer.
    KEEP_FREE_BYTES = 2 * 1024**3
    KEEP_FREE_SHARE = 0.05

    def __init__(self, root):
        self._root = Path(root)

    def _path(self, file_id: str) -> Path:
        if not _FILE_ID.match(file_id):
            raise ValueError("not the ID of a file")
        return self._root / file_id[-2:] / file_id

    def room(self) -> int:
        """How many bytes may still be stored."""
        try:
            disk = shutil.disk_usage(self._root)
        except OSError as e:
            raise Unavailable(f"the file store can't be used: {e.strerror}") from None
        keep = max(self.KEEP_FREE_BYTES, int(disk.total * self.KEEP_FREE_SHARE))
        return max(0, disk.free - keep)

    def create(self, file_id: str) -> _Writing:
        try:
            return _Writing(self._path(file_id))
        except OSError as e:
            raise Unavailable(f"the file store can't be used: {e.strerror}") from None

    def read(self, file_id: str) -> BinaryIO:
        try:
            return open(self._path(file_id), "rb")
        except FileNotFoundError:
            raise Damaged("the content of this file is missing") from None
        except OSError as e:
            raise Unavailable(f"the file store can't be used: {e.strerror}") from None

    def delete(self, file_id: str) -> None:
        """Gone, also what is left of an upload that was cut off. Nothing
        happens when it is gone already."""
        path = self._path(file_id)
        try:
            path.unlink(missing_ok=True)
            path.with_name(f".{path.name}.part").unlink(missing_ok=True)
        except OSError as e:
            raise Unavailable(f"the file store can't be used: {e.strerror}") from None


def from_env(env) -> tuple[Optional[LocalStore], Optional[Transit]]:
    """The place and the keys, from NETTRADES_FILES_DIR, OPENBAO_ADDR and
    OPENBAO_PROVIDER_TOKEN_FILE; None for what isn't set up."""
    folder = env.get("NETTRADES_FILES_DIR", "")
    addr = env.get("OPENBAO_ADDR", "")
    token_file = env.get("OPENBAO_PROVIDER_TOKEN_FILE", "")
    return (
        LocalStore(folder) if folder else None,
        Transit(addr, token_file) if addr and token_file else None,
    )
