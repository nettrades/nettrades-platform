# =============================================================================
# FILE: src/core/file_checks.py
# PURPOSE:
#   What an uploaded file may be (#274): the kinds, the types of each kind,
#   recognised by the content and not by what the browser says, and the
#   optional malware scanner.
#
#   TYPES. A file's first bytes say what it is. Text has no such mark: it must
#   be UTF-8 without NUL characters up to its last byte, and the ending of its
#   name chooses between plain text, CSV, JSON and so on. Office files are ZIP
#   archives; the names at the start say which. Nothing is opened or unpacked
#   here. HTML and SVG are not on the lists, because a browser would run what
#   is in them; an HTML file is stored as plain text.
#
#   SCANNER. With NETTRADES_FILE_SCANNER=host:port every upload also goes to
#   clamd (ClamAV) while it is received, and is available only after clamd has
#   answered that it found nothing. When the scanner can't be reached, uploads
#   are refused: a check that is switched on is never left out.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import asyncio
import codecs
import re
from typing import NoReturn, Optional

HEAD = 8192  # the type is decided on this much of a file
SCANNER_SECONDS = 30.0
SCANNER_VERDICT_SECONDS = 600.0

_TEXT = {
    "txt": "text/plain",
    "md": "text/markdown",
    "csv": "text/csv",
    "json": "application/json",
    "jsonl": "application/x-ndjson",
}
_OOXML = "application/vnd.openxmlformats-officedocument."
_WORD = _OOXML + "wordprocessingml.document"
_SHEET = _OOXML + "spreadsheetml.sheet"
_SLIDES = _OOXML + "presentationml.presentation"
_OFFICE = {
    "docx": (b"word/", _WORD),
    "xlsx": (b"xl/", _SHEET),
    "pptx": (b"ppt/", _SLIDES),
}
_ODF = "application/vnd.oasis.opendocument."

KINDS = {
    "document": frozenset(
        {"application/pdf", _WORD, _SHEET, _SLIDES}
        | {_ODF + "text", _ODF + "spreadsheet", _ODF + "presentation"}
        | set(_TEXT.values())
    ),
    "image": frozenset({"image/png", "image/jpeg", "image/webp", "image/gif"}),
    "audio": frozenset(
        {"audio/wav", "audio/mpeg", "audio/ogg", "audio/flac", "audio/mp4"}
        | {"audio/webm"}
    ),
    "dataset": frozenset({"application/vnd.apache.parquet"} | set(_TEXT.values())),
}


class Refused(Exception):
    """The file is not accepted. reason is for the record, the message for
    the person."""

    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason = reason


class ScannerUnavailable(Exception):
    """The scanner is switched on and doesn't answer."""


def _ending(name: str) -> str:
    return name.rpartition(".")[2].lower() if "." in name else ""


def _zip_type(head: bytes, name: str) -> Optional[str]:
    # OpenDocument: the first entry is "mimetype", stored as it is.
    odf = re.match(rb"PK\x03\x04.{26}mimetype([ -~]{1,80}?)PK", head, re.S)
    if odf:
        return odf[1].decode()
    names = []
    for found in re.finditer(rb"PK\x03\x04.{22}(..)..", head, re.S):
        length = int.from_bytes(found[1], "little")
        names.append(head[found.end() : found.end() + length])
    for folder, office in _OFFICE.values():
        if any(n.startswith(folder) for n in names):
            return office
    # The part that says which can be further on. What all of them have is
    # here, so the ending of the name decides.
    if any(
        n.startswith((b"[Content_Types].xml", b"_rels/", b"docProps/")) for n in names
    ):
        return _OFFICE.get(_ending(name), (b"", None))[1]
    return None


def media_type(head: bytes, name: str) -> Optional[str]:
    """The type of a file that starts with head, or None when it isn't one of
    those that are known here."""
    if head.startswith(b"%PDF-"):
        return "application/pdf"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if head.startswith(b"RIFF"):
        return {b"WEBP": "image/webp", b"WAVE": "audio/wav"}.get(head[8:12])
    if head.startswith(b"PK\x03\x04"):
        return _zip_type(head, name)
    if head.startswith(b"PAR1"):
        return "application/vnd.apache.parquet"
    if head.startswith(b"OggS"):
        return "audio/ogg"
    if head.startswith(b"fLaC"):
        return "audio/flac"
    if head[4:8] == b"ftyp" and head[8:12] in (b"M4A ", b"M4B "):
        return "audio/mp4"
    if head.startswith(b"\x1aE\xdf\xa3") and b"webm" in head[:64]:
        return "audio/webm"
    if head.startswith(b"ID3") or re.match(rb"\xff[\xe2\xe3\xf2\xf3\xfa\xfb]", head):
        return "audio/mpeg"
    try:
        TextCheck().add(head)
    except Refused:
        return None
    return _TEXT.get(_ending(name), "text/plain")


class TextCheck:
    """Whether a file is text up to its last byte."""

    def __init__(self):
        self._decoder = codecs.getincrementaldecoder("utf-8")()

    def add(self, data: bytes, last: bool = False) -> None:
        try:
            self._decoder.decode(data, last)
            if b"\0" not in data:
                return
        except UnicodeDecodeError:
            pass
        raise Refused("type", "this file is not text in UTF-8")


def is_text(found: str) -> bool:
    return found in _TEXT.values()


# -----------------------------------------------------------------------------
# The scanner
# -----------------------------------------------------------------------------
class Scan:
    """One file on its way through clamd (its INSTREAM command)."""

    def __init__(self, address, reader, writer):
        self._address, self._reader, self._writer = address, reader, writer

    @staticmethod
    async def _connect(address: str):
        host, _, port = address.rpartition(":")
        return await asyncio.open_connection(host, int(port))

    @classmethod
    async def begin(cls, address: str) -> "Scan":
        try:
            async with asyncio.timeout(SCANNER_SECONDS):
                scan = cls(address, *await cls._connect(address))
            scan._writer.write(b"zINSTREAM\0")
            return scan
        except (OSError, ValueError, TimeoutError):
            raise ScannerUnavailable("the malware scanner can't be reached") from None

    async def add(self, data: bytes) -> None:
        if not data:  # an empty piece would end the stream
            return
        try:
            self._writer.write(len(data).to_bytes(4, "big") + data)
            async with asyncio.timeout(SCANNER_SECONDS):
                await self._writer.drain()
        except TimeoutError:
            raise ScannerUnavailable("the malware scanner stopped answering") from None
        except OSError:
            await self._closed()

    async def _closed(self) -> NoReturn:
        """clamd ends the connection when a file is above its limit. It says
        so, but its words can be lost with the connection. So ask whether it
        is there: if it is, it was the file."""
        try:
            async with asyncio.timeout(SCANNER_SECONDS):
                reader, writer = await self._connect(self._address)
                try:
                    writer.write(b"zPING\0")
                    there = await reader.readexactly(4) == b"PONG"
                finally:
                    writer.close()
        except (OSError, EOFError, TimeoutError):
            there = False
        if there:
            raise Refused(
                "scan_size",
                "the malware scanner doesn't take this file: it is probably too large",
            )
        raise ScannerUnavailable("the malware scanner stopped answering")

    async def _answer(self) -> None:
        try:
            async with asyncio.timeout(SCANNER_VERDICT_SECONDS):
                said = await self._reader.read(4096)
        except TimeoutError:
            raise ScannerUnavailable("the malware scanner stopped answering") from None
        except OSError:
            await self._closed()
        text = said.rstrip(b"\0\n").decode("utf-8", "replace")
        if text == "stream: OK":
            return
        if text.endswith(" FOUND"):
            raise Refused("malware", "the malware scanner refused this file")
        if "size limit exceeded" in text:
            raise Refused("scan_size", "this file is too large for the malware scanner")
        raise ScannerUnavailable("the malware scanner could not check this file")

    async def end(self) -> None:
        """Returns when nothing was found; raises Refused otherwise."""
        try:
            self._writer.write(b"\0\0\0\0")
            await self._writer.drain()
        except OSError:
            pass  # its answer says why
        await self._answer()

    def close(self) -> None:
        self._writer.close()
