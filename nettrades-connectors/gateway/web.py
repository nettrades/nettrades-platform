# =============================================================================
# FILE: nettrades-connectors/gateway/web.py
# PURPOSE:
#   How adapters speak to a business system over HTTPS: one client for each
#   connection, with limits that protect both sides.
#
#     - https only, with the certificate checked: against the usual
#       authorities, and the connection's own one if it has one;
#     - no redirects: the credential goes to the address that was registered
#       and to no other;
#     - at most AT_ONCE requests at a time to one system, so that many agents
#       can't overload an ERP that people work with;
#     - an answer is read up to MAX_BYTES, however much the system sends.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import asyncio
import json
import ssl
from typing import Any, Optional

import httpx

from . import steps
from .errors import ConnectorError

AT_ONCE = 8
MAX_BYTES = 5 * 1024 * 1024
TIMEOUT = httpx.Timeout(20.0, connect=5.0)
WAIT_FOR_A_TURN = 20.0
# With these, nothing has reached the system.
NOT_SENT = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)


def tls(ca: Optional[str]) -> ssl.SSLContext:
    """The usual authorities, and the organisation's own one."""
    context = httpx.create_ssl_context()
    if ca:
        try:
            context.load_verify_locations(cadata=ca)
        except (ssl.SSLError, ValueError):
            raise ConnectorError(
                "invalid", "the certificate of the authority can't be read"
            ) from None
    return context


def unknown() -> ConnectorError:
    return ConnectorError(
        "unknown",
        "the change was sent and no answer came back, so it may have been made or"
        " not. Look in the system before you try it again",
    )


def _seconds(value: Optional[str]) -> int:
    """Retry-After, between 1 second and an hour."""
    return min(max(int(value), 1), 3600) if value and value.isdigit() else 30


class Web:
    def __init__(self, endpoint: str, *, ca: Optional[str] = None, transport=None):
        self._client = httpx.AsyncClient(
            base_url=endpoint,
            verify=tls(ca),
            transport=transport,
            timeout=TIMEOUT,
            follow_redirects=False,
            limits=httpx.Limits(max_connections=AT_ONCE),
            headers={"User-Agent": "nettrades-connectors"},
        )
        self._turns = asyncio.Semaphore(AT_ONCE)

    async def close(self) -> None:
        await self._client.aclose()

    async def post(
        self,
        path: str,
        body: dict,
        headers: dict,
        *,
        once: bool = False,
        form: bool = False,
    ) -> tuple[int, Any]:
        """The status and the JSON of the answer; None when it isn't JSON.
        form: the body goes as the fields of a form, for a system that reads no
        JSON.
        once: it changes something. When the way breaks after it was sent, the
        error is "unknown", so that nobody takes it for not done."""
        try:
            async with asyncio.timeout(WAIT_FOR_A_TURN):
                await self._turns.acquire()
        except TimeoutError:
            raise ConnectorError(
                "busy", "too many requests to this system at a time", retry_after=5
            ) from None
        try:
            async with self._client.stream(
                "POST", path, headers=headers, **{"data" if form else "json": body}
            ) as r:
                if r.status_code == 429:
                    raise ConnectorError(
                        "busy",
                        "the system asks to wait before the next request",
                        retry_after=_seconds(r.headers.get("retry-after")),
                    )
                if 300 <= r.status_code < 400:
                    raise ConnectorError(
                        "bad_answer",
                        "the system sends requests on to another address; register"
                        " that address",
                    )
                read = bytearray()
                async for piece in r.aiter_bytes():
                    read += piece
                    if len(read) > MAX_BYTES:
                        raise (
                            unknown()
                            if once
                            else ConnectorError("bad_answer", "the answer is too long")
                        )
                status = r.status_code
        except httpx.TimeoutException as e:
            if once and not isinstance(e, NOT_SENT):
                raise unknown() from None
            raise ConnectorError(
                "unreachable",
                "the system didn't answer in time",
                step="address" if isinstance(e, httpx.ConnectTimeout) else "answer",
            ) from None
        except httpx.HTTPError as e:
            step = steps.of(e) if isinstance(e, NOT_SENT) else "answer"
            if step == "certificate" or "CERTIFICATE" in str(e):
                raise ConnectorError(
                    "unreachable",
                    "the certificate of the system isn't trusted",
                    step="certificate",
                ) from None
            if once and not isinstance(e, NOT_SENT):
                raise unknown() from None
            raise ConnectorError(
                "unreachable", "the system can't be reached", step=step
            ) from None
        finally:
            self._turns.release()
        try:
            return status, json.loads(bytes(read))
        except ValueError:
            return status, None
