# =============================================================================
# FILE: src/core/first_page.py
# PURPOSE:
#   What people see at the Coordinator's address (#507). An administrator
#   chooses one of three:
#
#     nettrades   the sign-in, with the organisation's name, logo and a
#                 welcome text. The default
#     page        a page of the organisation's own: one HTML file
#     address     another address, such as the organisation's website
#
#   The web interface shows it (deploy/docker/nettrades-ui/app/first.py) and
#   asks here for changes. What belongs to the choices that aren't made is
#   kept, so an administrator can go back to one of them.
#
#   A page is shown without scripts, so nothing in it can act for the person
#   who looks at it. A logo is a PNG, JPEG or WebP picture. An SVG file can
#   hold scripts, so it isn't accepted.
#
#   Every change is recorded in the same transaction (migration 0031) and
#   shown under "Changes" (audit.py): the page and the logo by their size and
#   SHA-256.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import base64
import binascii
import hashlib
import unicodedata
from typing import Any, Optional
from urllib.parse import urlsplit

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

CHOICES = ("nettrades", "page", "address")
MAX_NAME = 80
MAX_WELCOME = 1000
MAX_ADDRESS = 2000
MAX_PAGE_BYTES = 2 * 1024 * 1024
MAX_LOGO_BYTES = 512 * 1024
# A request holds the page as JSON and the logo as base64.
MAX_REQUEST_BYTES = 8 * 1024 * 1024

NOTHING: dict[str, Any] = {
    "version": 0,
    "choice": "nettrades",
    "name": "",
    "welcome": "",
    "address": "",
    "page": None,
    "logo": None,
    "logo_type": None,
    "changed_by": None,
    "changed_at": None,
}
_COLUMNS = ", ".join(NOTHING)
_WITHOUT_FILES = ("choice", "name", "welcome", "address")


class Invalid(ValueError):
    """A value that can't be a first page; the text says why."""


class ChangedMeanwhile(RuntimeError):
    """Somebody else changed it since the caller read it."""


def _text(value: Any, what: str, most: int, *, lines: bool = False) -> str:
    if not isinstance(value, str):
        raise Invalid(f"{what} must be a text")
    value = value.replace("\r\n", "\n").strip()
    if len(value) > most:
        raise Invalid(f"{what} can have {most} characters at most")
    for c in value:
        if unicodedata.category(c) in ("Cc", "Cs") and not (lines and c == "\n"):
            raise Invalid(f"{what} contains a character that can't be shown")
    return value


def check_address(value: Any) -> str:
    """A web address, or a path on the Coordinator such as /experts.

    A browser reads a backslash as a slash, and "//name" as another computer,
    so neither is accepted."""
    address = _text(value, "The address", MAX_ADDRESS)
    if not address:
        return ""
    if "\\" in address or any(c.isspace() for c in address):
        raise Invalid("The address can't contain spaces or backslashes")
    try:
        parts = urlsplit(address)
        host = parts.hostname
        parts.port  # raises for a port that isn't one
    except ValueError:
        raise Invalid("This is not a web address") from None
    if address.startswith("/"):
        if address.startswith("//") or parts.path.strip("/.") == "":
            raise Invalid("Give a path such as /experts, not the first page itself")
        return address
    if parts.scheme not in ("http", "https") or not host:
        raise Invalid("The address begins with https:// or http://, or with /")
    if parts.username is not None or parts.password is not None:
        raise Invalid("The address can't contain a user name or a password")
    return address


def check_page(value: Any) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise Invalid("The page is empty")
    try:
        size = len(value.encode("utf-8"))
    except UnicodeEncodeError:
        raise Invalid("The page is not a text file in UTF-8") from None
    if size > MAX_PAGE_BYTES:
        raise Invalid(f"The page can have {MAX_PAGE_BYTES // 1024 // 1024} MB at most")
    if "\0" in value or "<" not in value:
        raise Invalid("The page is not an HTML file")
    return value


def check_logo(value: Any) -> tuple[Optional[bytes], Optional[str]]:
    """The picture and its type, which its first bytes say."""
    if value is None:
        return None, None
    try:
        logo = base64.b64decode(value, validate=True)
    except (TypeError, ValueError, binascii.Error):
        raise Invalid("The logo must be sent as base64") from None
    if len(logo) > MAX_LOGO_BYTES:
        raise Invalid(f"The logo can have {MAX_LOGO_BYTES // 1024} KB at most")
    if logo.startswith(b"\x89PNG\r\n\x1a\n"):
        return logo, "image/png"
    if logo.startswith(b"\xff\xd8\xff"):
        return logo, "image/jpeg"
    if logo[:4] == b"RIFF" and logo[8:12] == b"WEBP":
        return logo, "image/webp"
    raise Invalid("The logo must be a PNG, JPEG or WebP picture")


async def _read(cur, *, lock: bool = False) -> dict:
    await cur.execute(
        f"SELECT {_COLUMNS} FROM nettrades_first_page" + (" FOR UPDATE" * lock)
    )
    return await cur.fetchone() or dict(NOTHING)


async def get(pool, *, have: Optional[int] = None) -> Optional[dict]:
    """The first page, or None when the caller has this version already."""
    async with pool.connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            if have is not None:
                await cur.execute("SELECT version FROM nettrades_first_page")
                row = await cur.fetchone()
                if have == (row["version"] if row else 0):
                    return None
            return await _read(cur)


def _recorded(page: dict) -> dict:
    """What a change record says about it."""
    said = {k: page[k] for k in _WITHOUT_FILES}
    for name, content in (
        ("page", page["page"].encode("utf-8") if page["page"] else None),
        ("logo", bytes(page["logo"]) if page["logo"] else None),
    ):
        said[name] = (
            {"bytes": len(content), "sha256": hashlib.sha256(content).hexdigest()}
            if content
            else None
        )
    return said


async def change(
    pool, given: dict, *, changed_by: str, version: Optional[int] = None
) -> dict:
    """Changes what is given and keeps the rest. Returns the first page as it
    is now.

    Raises Invalid for a wrong value, and ChangedMeanwhile when a version is
    given that isn't the one in the database; nothing has changed then."""
    new: dict[str, Any] = {}
    if "choice" in given:
        if given["choice"] not in CHOICES:
            raise Invalid("choice must be one of: " + ", ".join(CHOICES))
        new["choice"] = given["choice"]
    if "name" in given:
        new["name"] = _text(given["name"], "The name", MAX_NAME)
    if "welcome" in given:
        new["welcome"] = _text(
            given["welcome"], "The welcome text", MAX_WELCOME, lines=True
        )
    if "address" in given:
        new["address"] = check_address(given["address"])
    if "page" in given:
        new["page"] = check_page(given["page"])
    if "logo" in given:
        new["logo"], new["logo_type"] = check_logo(given["logo"])

    async with pool.connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            # One change at a time, also before there is a row to lock.
            await cur.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended('first page', 0))"
            )
            before = await _read(cur, lock=True)
            if version is not None and version != before["version"]:
                raise ChangedMeanwhile("somebody changed the first page meanwhile")
            now = before | new
            if now["choice"] == "page" and not now["page"]:
                raise Invalid("Choose the HTML file of your page first")
            if now["choice"] == "address" and not now["address"]:
                raise Invalid("Give the address first")
            was, is_ = _recorded(before), _recorded(now)
            if was == is_:
                return before
            now |= {"version": before["version"] + 1, "changed_by": changed_by}
            names = [n for n in NOTHING if n != "changed_at"]
            await cur.execute(
                f"INSERT INTO nettrades_first_page ({', '.join(names)})"
                f" VALUES ({', '.join(['%s'] * len(names))})"
                " ON CONFLICT (only_one) DO UPDATE SET changed_at = now(), "
                + ", ".join(f"{n} = excluded.{n}" for n in names)
                + f" RETURNING {_COLUMNS}",
                [now[n] for n in names],
            )
            stored = await cur.fetchone()
            await cur.execute(
                "INSERT INTO nettrades_first_page_change (previous, now, changed_by)"
                " VALUES (%s, %s, %s)",
                (Jsonb(was), Jsonb(is_), changed_by),
            )
            return stored
