# =============================================================================
# FILE: nettrades-connectors/adapters/web_search.py
# PURPOSE:
#   The services that search the web for the chat (#283). Two to begin with:
#
#     web-searxng   SearXNG, which an organisation runs itself. It asks the
#                   search engines, so they don't see who asked. It needs no
#                   key; one that is given is sent as a bearer token, for a
#                   proxy in front of it. Its settings must allow the format
#                   json (search.formats)
#     web-brave     the search API of Brave, with a key and a contract
#
#   The search words go in the body of the request (POST), not in its address:
#   addresses are written into the logs of every server on the way.
#
#   A result is a title, an address and a few lines that the service wrote
#   about the page. The page itself is never opened from here.
#
#   Both are asked for plain text and for their strictest filter of content for
#   adults, because children may use NETTRADES too, at home and at school. The
#   service does the filtering, so it is a help and no guarantee.
#
#   The names begin with "web-": by that the Coordinator knows that it is no
#   business system (src/core/connections.py), and no agent is offered it.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import html
import re
from typing import Any
from urllib.parse import urlsplit

from gateway.capabilities import row
from gateway.errors import ConnectorError
from gateway.web import Web

SEARCH = "web.search"
MAX_ADDRESS = 2000
# What a test looks for. It says nothing about who asks.
TEST = "weather"
# The strictest filter of SearXNG: 0 is off, 1 the middle, 2 strict.
STRICT = "2"
_MARKUP = re.compile(r"<[^<>]{0,200}>")


def _plain(text: Any) -> str:
    return " ".join(html.unescape(_MARKUP.sub("", str(text or ""))).split())


def _address(value: Any) -> str:
    """An address that a person can open, or ''."""
    if not isinstance(value, str) or len(value) > MAX_ADDRESS:
        return ""
    try:
        u = urlsplit(value)
        fine = u.scheme in ("https", "http") and u.hostname and "@" not in u.netloc
    except ValueError:
        return ""
    return value if fine and value.isprintable() and " " not in value else ""


class _Search:
    """What the services have in common. Each says how it is asked (_ask) and
    which fields of its answer hold the results (_found)."""

    def __init__(self, access: dict, *, transport=None):
        self._key = access.get("api_key") or ""
        self._web = Web(
            access["endpoint"], ca=access.get("ca") or None, transport=transport
        )

    async def close(self) -> None:
        await self._web.close()

    async def _ask(self, text: str, limit: int) -> tuple[int, Any]:
        raise NotImplementedError

    def _found(self, answer: dict) -> Any:
        raise NotImplementedError

    async def call(self, capability: str, args: dict) -> dict:
        if capability != SEARCH:
            raise ConnectorError("not_there", "this service only searches the web")
        if not args.get("text"):
            raise ConnectorError("invalid", "text is missing")
        status, answer = await self._ask(args["text"], args["limit"])
        if status in (401, 403):
            raise ConnectorError("refused", self.refused, step="sign_in")
        if status != 200:
            raise ConnectorError("bad_answer", f"the service answered HTTP {status}")
        found = self._found(answer) if isinstance(answer, dict) else None
        if not isinstance(found, list):
            raise ConnectorError("bad_answer", "the answer has no results")
        rows, seen = [], set()
        for r in found:
            address = _address(r.get("url")) if isinstance(r, dict) else ""
            if not address or address in seen:
                continue
            seen.add(address)
            about = _plain(r.get(self.about))
            title = _plain(r.get("title"))[:200] or urlsplit(address).hostname
            rows.append(
                row(SEARCH, {"title": title, "address": address, "about": about})
            )
        return {"rows": rows[: args["limit"]], "more": len(rows) > args["limit"]}

    async def test(self) -> dict:
        await self.call(SEARCH, {"text": TEST, "limit": 1})
        return {"version": "", "capabilities": {SEARCH: ""}}


class SearXng(_Search):
    about = "content"
    refused = (
        "the service refuses the request. Its settings must allow the format json"
        " (search.formats), and a key must be right if it wants one"
    )

    async def _ask(self, text, limit):
        headers = {"Authorization": f"Bearer {self._key}"} if self._key else {}
        fields = {"q": text, "format": "json", "safesearch": STRICT}
        return await self._web.post("/search", fields, headers, form=True)

    def _found(self, answer):
        return answer.get("results")


class Brave(_Search):
    about = "description"
    refused = "the service refuses the key"

    def __init__(self, access: dict, *, transport=None):
        if not access.get("api_key"):
            raise ConnectorError("refused", "this service needs a key", step="sign_in")
        super().__init__(access, transport=transport)

    async def _ask(self, text, limit):
        return await self._web.post(
            "/res/v1/web/search",
            {"q": text, "count": min(limit, 20), "text_decorations": False}
            | {"safesearch": "strict", "extra_snippets": False},
            {"X-Subscription-Token": self._key, "Accept": "application/json"},
        )

    def _found(self, answer):
        # Without "web" there is an answer, and nothing was found.
        return (answer.get("web") or {"results": []}).get("results")
