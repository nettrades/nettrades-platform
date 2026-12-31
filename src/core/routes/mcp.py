# -*- coding: utf-8 -*-
# FILE: src/core/routes/mcp.py
"""The Coordinator as an MCP server (#31): POST /mcp, behind the gateway
https://<address>/api/mcp. The protocol and the tools are in mcp_server.py.

Off until an administrator turns it on (setting mcp.enabled): then it is a 404,
and so is the page that says where to sign in.

WHO MAY. A person who signed in to their program, in one of their workspaces,
as with the chat; or an application key with the scope "mcp" and the scope of
each tool that it uses. The token of a person was made for this route only
(Keycloak's client nettrades-mcp): it opens nothing else, and no other token
opens this.

THE CONNECTED BUSINESS SYSTEMS are there for a person only, when an administrator
allows it for these programs (mcp.connected_systems). A key has no person whose
rights would count.

A QUESTION TO A MODEL takes the way of POST /v1/chat/completions, as a request
inside this process, so the same rules, quotas and records hold. Where the
organisation doesn't allow chats without a record, the question becomes a
conversation of the person, which they find in the web chat.

THE ANSWER of a tool is a stream: a model can take minutes, and a comment every
few seconds tells the gateway and the program that somebody is at work. When the
program leaves, the work stops.
"""

import asyncio
import json
import logging
import time
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from starlette.requests import ClientDisconnect

import agent_stop
import connected_tools
import connections
import conversation_rules
import conversations
import document_search
import inference_api
import mcp_server
import placement
import settings
from identity import access as identity_access
from middleware.auth import web_url
from routes.conversations import refusal as conversations_refusal
from routes.files import refusal as files_refusal
from routes.inference import _Stream, chat_completions

logger = logging.getLogger(__name__)
router = APIRouter(tags=["mcp"])

_caller = identity_access.require_access(
    "mcp", people=True, verifier_of="mcp_token_verifier"
)
STILL_THERE_SECONDS = 10.0
STOP_WITHIN_SECONDS = 5.0


async def _on(request: Request):
    """The pool, when MCP is turned on."""
    pools = getattr(request.app.state, "db", None)
    if pools is None or pools.infra is None:
        raise HTTPException(status_code=503, detail="Database not configured")
    try:
        on = await settings.value(pools.infra, "mcp.enabled")
    except Exception as e:
        logger.error("the setting mcp.enabled can't be read: %s", type(e).__name__)
        raise HTTPException(
            status_code=503, detail="the settings can't be read"
        ) from None
    if not on:
        raise HTTPException(status_code=404, detail="MCP is turned off here")
    return pools.infra


def _may(caller: identity_access.Caller):
    """What a caller may do: a key what its scopes say, a person everything."""
    if caller.kind == "application_key":
        return lambda scope: scope in caller.scopes
    return lambda scope: True


def _asks_systems(caller: identity_access.Caller) -> bool:
    return caller.kind == "principal" and bool(caller.workspace_id)


async def _systems(pool, caller: identity_access.Caller) -> list[dict]:
    """The tools of the connected systems for this caller. While they can't be
    asked, the list goes without them: the other tools work."""
    if not _asks_systems(caller):
        return []
    try:
        found = await connected_tools.offered(
            pool, caller.workspace_id, switch=connected_tools.FOR_PROGRAMS
        )
    except (connected_tools.NotAllowed, agent_stop.Stopped):
        return []
    except connections.ConnectionProblem as e:
        logger.warning("MCP lists no connected systems: %s", type(e).__name__)
        return []
    return mcp_server.of_systems(found)


async def _names(pool, caller: identity_access.Caller, name) -> set[str]:
    """The names of those tools, when a program uses one that isn't built in."""
    built_in = not isinstance(name, str) or name in mcp_server.TOOLS
    if built_in or not _asks_systems(caller):
        return set()
    return await connected_tools.names(
        pool, caller.workspace_id, switch=connected_tools.FOR_PROGRAMS
    )


async def _body(request: Request) -> bytes:
    read = bytearray()
    async for piece in request.stream():
        read += piece
        if len(read) > mcp_server.MAX_BODY:
            raise mcp_server.Refused(413, mcp_server.INVALID, "the body is too long")
    return bytes(read)


# -----------------------------------------------------------------------------
# The tools
# -----------------------------------------------------------------------------
class _Failed(Exception):
    """Why a tool couldn't do it; safe to show."""


class _Left(Exception):
    """The program is gone."""


class _Work:
    """One use of a tool."""

    def __init__(self, request: Request, pool, caller, asked, name: str, given: dict):
        self.request, self.pool, self.caller = request, pool, caller
        self.asked, self.name, self.given = asked, name, given
        self.started = time.monotonic()
        self.left = asyncio.Event()
        self.request_id: Optional[str] = None
        self.outcome = "stopped"
        self.task = asyncio.create_task(self._run())

    async def _run(self) -> dict:
        """The message with the result."""
        try:
            if self.name in mcp_server.TOOLS:
                why = mcp_server.wrong(self.name, self.given)
                if why:
                    raise _Failed(why)
                fields, text = await getattr(self, "_" + self.name)()
            else:
                fields, text = None, await self._ask_systems()
            self.outcome = "ok"
            return mcp_server.said(self.asked, fields, text)
        except _Left:
            return {}
        except _Failed as e:
            self.outcome = "failed"
            return mcp_server.failed(self.asked, str(e))
        except HTTPException as e:
            self.outcome = "failed"
            return mcp_server.failed(self.asked, str(e.detail))
        except Exception as e:
            # The reason can hold text of a person: its kind is enough here.
            logger.error("MCP tool %s failed: %s", self.name, type(e).__name__)
            self.outcome = "failed"
            return mcp_server.failed(self.asked, "this can't be done right now")

    async def stream(self):
        """The answer on the wire."""
        yield b": working\n\n"
        while not self.task.done():
            await asyncio.wait({self.task}, timeout=STILL_THERE_SECONDS)
            if not self.task.done():
                yield b": working\n\n"
        yield b"event: message\ndata: " + json.dumps(self.task.result()).encode()
        yield b"\n\n"

    async def end(self) -> None:
        """However it ended: nothing goes on, and there is a record."""
        self.left.set()
        await asyncio.wait({self.task}, timeout=STOP_WITHIN_SECONDS)
        self.task.cancel()
        await asyncio.wait({self.task})
        try:
            async with self.pool.connection() as conn:
                await conn.execute(
                    "INSERT INTO nettrades_mcp_call (principal_id, key_id, workspace_id,"
                    " tool, outcome, request_id, duration_ms)"
                    " VALUES (%s, %s, %s, %s, %s, %s, %s)",
                    (
                        self.caller.principal_id,
                        self.caller.key_id,
                        self.caller.workspace_id,
                        self.name,
                        self.outcome,
                        self.request_id,
                        int((time.monotonic() - self.started) * 1000),
                    ),
                )
        except Exception as e:
            logger.error("MCP call not recorded: %s", type(e).__name__)

    async def _ask_systems(self) -> str:
        """The gateway checks the arguments, and says what is wrong with them."""
        try:
            found = await connected_tools.use(
                self.pool,
                self.name,
                self.given,
                workspace_id=self.caller.workspace_id,
                person=self.caller.principal_id,
                switch=connected_tools.FOR_PROGRAMS,
            )
        except (connected_tools.NotAllowed, connected_tools.NoSuchTool):
            # Switched off a moment ago.
            raise _Failed("no connected system answers this for you") from None
        except (connections.ConnectionProblem, agent_stop.Stopped) as e:
            raise _Failed(str(e)) from None
        if not found["systems"]:  # none of them answered: the text says why
            raise _Failed(found["text"])
        return found["text"]

    async def _list_models(self) -> tuple[dict, str]:
        try:
            found = inference_api.model_list(self.caller.workspace_id)
        except placement.NoPlacement as e:
            raise _Failed(e.message) from None
        names = [m["id"] for m in found["data"]]
        return {"models": names}, "\n".join(names) or "No model can be asked now."

    async def _search_documents(self) -> tuple[dict, str]:
        if not self.caller.workspace_id:
            raise _Failed("sign in, or use a key: documents belong to a workspace")
        try:
            found = await document_search.search(
                self.pool,
                self.caller.workspace_id,
                self.given["question"],
                limit=self.given.get("limit", 8),
            )
        except Exception as e:
            raise files_refusal(e) from None
        passages = [
            {
                "document": p["name"],
                "page": p["page"],
                "heading": p["heading"],
                "text": p["text"],
            }
            for p in found
        ]
        text = json.dumps(passages, ensure_ascii=False)
        return {"passages": passages}, text if passages else "Nothing was found."

    async def _ask_model(self) -> tuple[dict, str]:
        caller, given = self.caller, self.given
        body: dict = {"messages": [{"role": "user", "content": given["question"]}]}
        if given.get("instructions"):
            body["messages"].insert(
                0, {"role": "system", "content": given["instructions"]}
            )
        if given.get("model"):
            body["model"] = given["model"]
        beside = body[conversations.FIELD] = {"answered_by": True}
        if "max_tokens" in given:
            body["max_tokens"] = given["max_tokens"]
        if caller.kind == "principal":
            rules = await conversation_rules.current(self.pool)
            if not rules.unrecorded(caller.workspace_id, "models"):
                try:
                    kept = await conversations.create(
                        self.pool, caller.principal_id, caller.workspace_id
                    )
                except Exception as e:
                    raise conversations_refusal(e) from None
                beside["conversation"] = {"id": kept["conversation_id"]}
        response = await chat_completions(self._inside(body), caller)
        self.request_id = response.headers.get("X-Request-Id")
        if self.left.is_set():
            raise _Left
        reply = json.loads(response.body)
        if response.status_code != 200:
            raise _Failed(reply["error"]["message"])
        choice = reply["choices"][0]
        text = choice["message"].get("content") or ""
        fields = {
            "answer": text,
            "model": reply[conversations.FIELD]["answered_by"]["model"] or "",
            "complete": choice.get("finish_reason") != "length",
        }
        return fields, text

    def _inside(self, body: dict) -> Request:
        """The question as a request to the inference API. It ends when the
        program leaves."""
        read = json.dumps(body).encode()
        waiting = [{"type": "http.request", "body": read, "more_body": False}]

        async def receive():
            if waiting:
                return waiting.pop()
            await self.left.wait()
            return {"type": "http.disconnect"}

        scope = {
            **self.request.scope,
            "path": "/v1/chat/completions",
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(read)).encode()),
            ],
        }
        return Request(scope, receive)


# -----------------------------------------------------------------------------
# The routes
# -----------------------------------------------------------------------------
@router.post("/mcp")
async def mcp(request: Request, caller: identity_access.Caller = Depends(_caller)):
    """One request of the Model Context Protocol, as JSON-RPC 2.0."""
    pool = await _on(request)
    headers = {"Cache-Control": "no-store"}
    origin = request.headers.get("origin")
    if origin is not None and origin.rstrip("/").lower() != web_url().lower():
        # A page of another website, in the browser of somebody who is here.
        raise HTTPException(status_code=403, detail="not from this website")
    may = _may(caller)
    try:
        asked = mcp_server.read(request.headers, await _body(request))
        if asked.is_notification:
            return Response(status_code=202, headers=headers)
        if asked.method != "tools/call":
            more = await _systems(pool, caller) if asked.method == "tools/list" else []
            return JSONResponse(mcp_server.answer(asked, may, more), headers=headers)
        more = await _names(pool, caller, asked.params.get("name"))
        name, given = mcp_server.tool_of(asked, may, more)
    except mcp_server.Refused as e:
        return JSONResponse(e.body, status_code=e.status, headers=headers)
    except ClientDisconnect:
        return Response(status_code=400, headers=headers)
    work = _Work(request, pool, caller, asked, name, given)
    return _Stream(
        work.stream(),
        work.end,
        media_type="text/event-stream",
        headers={**headers, "X-Accel-Buffering": "no"},
    )


@router.api_route(
    "/mcp",
    methods=["GET", "DELETE"],
    include_in_schema=False,
    dependencies=[Depends(_caller)],
)
async def no_session():
    """Older programs ask for a stream of news, or end their session: this
    server has neither, and 405 is how it says so."""
    raise HTTPException(status_code=405, detail="only POST", headers={"Allow": "POST"})


@router.get("/.well-known/oauth-protected-resource/mcp")
async def where_to_sign_in(request: Request):
    """Where a person signs in for an MCP client (RFC 9728)."""
    await _on(request)
    verifier = getattr(request.app.state, "mcp_token_verifier", None)
    if verifier is None or not web_url():
        raise HTTPException(status_code=404, detail="sign-in is not set up here")
    return {
        "resource": f"{web_url()}/api/mcp",
        "authorization_servers": [verifier.issuer],
        "bearer_methods_supported": ["header"],
        "scopes_supported": ["openid", "email", "profile", "offline_access"],
        "resource_name": "NETTRADES",
    }
