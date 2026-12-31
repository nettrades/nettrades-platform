# =============================================================================
# FILE: nettrades-connectors/gateway/app.py
# PURPOSE:
#   The Connector Gateway (ADR-043 decision 3): the one service that speaks to
#   an organisation's business systems, such as its ERP or CRM. The Coordinator
#   asks it; no NODE and no browser does.
#
#     GET  /health                          the service runs
#     GET  /v1/capabilities                 what can be asked, and which kinds of
#                                           system there are
#     POST /v1/connections/{name}/call      {"capability", "arguments"};
#                                           "own": the access of a person, for a
#                                           connection that asks as each (#844)
#     POST /v1/connections/{name}/change    {"capability", "arguments", "own"}:
#                                           what a change would do, field by
#                                           field. With "seen", that answer
#                                           again, it is made (#293)
#     POST /v1/connections/{name}/test      the credential, the version, and what
#                                           this system can answer
#     POST /v1/connections/{name}/views     {"text"} or {"names"}: the views of a
#                                           database that could be opened
#     POST /v1/connections/{name}/send      {"mails": [{"id", "to", "subject",
#                                           "text"}]}: only for the platform's
#                                           mail server (adapters/smtp.py)
#
#   Every request but /health needs the key in the file GATEWAY_KEY_FILE, which
#   only the Coordinator has as well. Who may ask what is decided twice: by the
#   Coordinator, which knows the person and the workspace, and here, by the
#   rules of the connection (access.py).
#
#   It starts and stays healthy with no connection at all, and it doesn't
#   matter to anything else whether it runs: a caller gets an error of
#   errors.py. It logs names, results and times, never a question or an answer.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import contextlib
import json
import logging
import os
import secrets
import time
from pathlib import Path
from typing import Optional

from adapters import ADAPTERS
from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse

from .access import Connections
from .capabilities import (
    CAPABILITIES,
    CHANGES,
    MAX_LIST,
    MAX_TEXT,
    arguments,
    wanted,
)
from .errors import ConnectorError

_logger = logging.getLogger("connector-gateway")

MAX_BODY = 64 * 1024
MAX_MAILS = 512 * 1024


def _key() -> str:
    try:
        key = Path(os.environ.get("GATEWAY_KEY_FILE", "")).read_text().strip()
    except OSError:
        key = ""
    if len(key) < 32:
        raise ConnectorError("unavailable", "the gateway has no key yet")
    return key


class NoKey(Exception):
    pass


def the_coordinator(request: Request) -> None:
    given = request.headers.get("authorization", "")
    if not secrets.compare_digest(given.encode(), f"Bearer {_key()}".encode()):
        raise NoKey


def _own(body: dict) -> Optional[str]:
    own = body.get("own")
    if own is not None and not isinstance(own, str):
        raise ConnectorError("invalid", "own must be a name")
    return own


async def _body(request: Request, most: int = MAX_BODY, *, nothing=False) -> dict:
    """nothing: a request without a body is one with an empty object."""
    read = bytearray()
    async for piece in request.stream():
        read += piece
        if len(read) > most:
            raise ConnectorError("invalid", "the question is too long")
    if nothing and not read:
        return {}
    try:
        body = json.loads(bytes(read))
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise ConnectorError("invalid", "the body must be a JSON object")
    return body


def create_app(*, transport=None, systems=None) -> FastAPI:
    """transport and systems: in tests, in place of the network."""

    @contextlib.asynccontextmanager
    async def life(app: FastAPI):
        app.state.connections = Connections(
            os.environ.get("OPENBAO_ADDR", "http://openbao:8200"),
            os.environ.get("OPENBAO_TOKEN_FILE", "/run/connectors/openbao_token"),
            transport=transport,
            systems=systems,
        )
        yield
        await app.state.connections.close()

    app = FastAPI(
        title="NETTRADES Connector Gateway",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=life,
    )

    @app.exception_handler(ConnectorError)
    async def known(request: Request, e: ConnectorError):
        headers = {"Retry-After": str(e.retry_after)} if e.retry_after else None
        return JSONResponse(e.body(), status_code=e.status, headers=headers)

    @app.exception_handler(NoKey)
    async def no_key(request: Request, e: NoKey):
        return JSONResponse(
            {"error": {"kind": "not_allowed", "message": "a key is needed"}}, 401
        )

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    coordinator = [Depends(the_coordinator)]

    @app.get("/v1/capabilities", dependencies=coordinator)
    async def capabilities():
        return {
            "kinds": sorted(ADAPTERS),
            "capabilities": {
                name: {
                    "about": c.about,
                    "takes": {k: t.__name__ for k, t in c.takes.items()},
                    "returns": list(c.returns),
                    "schemas": c.schemas,
                }
                for name, c in CAPABILITIES.items()
            }
            | {
                name: {
                    "about": c.about,
                    "takes": {k: t.__name__ for k, t in c.takes.items()},
                    "needs": list(c.needs),
                    "changes": True,
                }
                for name, c in CHANGES.items()
            },
        }

    async def noted(name: str, what: str, work):
        began, result = time.monotonic(), "failed"
        try:
            answer = await work
            result = "ok"
            return answer
        except ConnectorError as e:
            result = e.kind
            raise
        except Exception as e:
            _logger.error("%s %s: %s", name[:63], what, type(e).__name__)
            raise ConnectorError(
                "bad_answer", "the system answered something unexpected"
            ) from None
        finally:
            took = round((time.monotonic() - began) * 1000)
            _logger.info("%r %s: %s in %d ms", name[:63], what, result, took)

    @app.post("/v1/connections/{name}/call", dependencies=coordinator)
    async def call(name: str, request: Request):
        body = await _body(request)
        if set(body) - {"capability", "arguments", "own"}:
            raise ConnectorError("invalid", "only capability, arguments and own")
        capability = body.get("capability")
        checked = arguments(capability, body.get("arguments") or {})
        return await noted(
            name,
            capability,
            request.app.state.connections.call(name, capability, checked, _own(body)),
        )

    @app.post("/v1/connections/{name}/change", dependencies=coordinator)
    async def change(name: str, request: Request):
        body = await _body(request)
        if set(body) - {"capability", "arguments", "own", "seen"}:
            raise ConnectorError("invalid", "only capability, arguments, own and seen")
        capability, seen = body.get("capability"), body.get("seen")
        if seen is not None and not isinstance(seen, dict):
            raise ConnectorError("invalid", "seen must be an object")
        checked = wanted(capability, body.get("arguments") or {})
        work = request.app.state.connections.change(
            name, capability, checked, _own(body), seen
        )
        return await noted(name, f"{capability}{' look' * (seen is None)}", work)

    @app.post("/v1/connections/{name}/test", dependencies=coordinator)
    async def test(name: str, request: Request):
        body = await _body(request, nothing=True)
        if set(body) - {"own"}:
            raise ConnectorError("invalid", "only own")
        work = request.app.state.connections.test(name, _own(body))
        return await noted(name, "test", work)

    @app.post("/v1/connections/{name}/views", dependencies=coordinator)
    async def views(name: str, request: Request):
        body = await _body(request, nothing=True)
        text, names = body.get("text", ""), body.get("names")
        if (
            set(body) - {"text", "names"}
            or not isinstance(text, str)
            or len(text) > MAX_TEXT
            or "\0" in text
            or not (names is None or isinstance(names, list) and len(names) <= MAX_LIST)
            or any(not isinstance(n, str) or "\0" in n for n in names or ())
        ):
            raise ConnectorError("invalid", "only text, or names")
        work = request.app.state.connections.views(name, text, names)
        return await noted(name, "views", work)

    @app.post("/v1/connections/{name}/send", dependencies=coordinator)
    async def send(name: str, request: Request):
        body = await _body(request, MAX_MAILS)
        if set(body) != {"mails"}:
            raise ConnectorError("invalid", "only mails")
        sent = request.app.state.connections.send(name, body["mails"])
        return {"mails": await noted(name, "send", sent)}

    return app


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
app = create_app()
