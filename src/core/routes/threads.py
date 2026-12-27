# -*- coding: utf-8 -*-
# FILE: src/core/routes/threads.py
"""Thread management endpoints for agent-chat-ui compatibility."""

import asyncio
import logging
import traceback
import uuid
from collections import OrderedDict
from typing import Any, Dict, List

from fastapi import APIRouter, HTTPException, Request

import agent_memory
import conversations
from agents import asker
from routes._shared import cluster_recovering, get_graph
from routes.conversations import conversation_turn, without_a_record
from supervisor import ClusterRecovering, invoke_supervisor_with_retry

logger = logging.getLogger(__name__)
router = APIRouter(tags=["threads"])
# One question to the agents, without a thread: also for people who are signed
# in (the chat of the web interface), so app.py includes it on its own.
runs_router = APIRouter(tags=["threads"])

MAX_THREADS = 1000  # bound memory: oldest threads are evicted
MAX_MESSAGES_PER_RUN = 200  # reject absurdly large payloads early


class _BoundedThreadStore(OrderedDict):
    """In-memory thread store that evicts the oldest entry beyond MAX_THREADS.

    The previous plain dict grew without limit, so every POST /threads added
    memory permanently (a trivial exhaustion path).
    """

    def __setitem__(self, key, value):
        super().__setitem__(key, value)
        self.move_to_end(key)
        while len(self) > MAX_THREADS:
            self.popitem(last=False)


# In-memory store for thread states (for stub purposes only)
_thread_store: Dict[str, Dict[str, Any]] = _BoundedThreadStore()


def _caller(request: Request):
    return getattr(getattr(request, "state", None), "caller", None)


def _workspace(request: Request):
    """The caller's workspace: an application key's own (#179), or None for
    the service key. A thread belongs to the workspace that made it, and is
    found only from that workspace: another workspace gets 404, as if it did
    not exist, so thread IDs reveal nothing across workspaces."""
    return getattr(_caller(request), "workspace_id", None)


def _thread(request: Request, thread_id: str) -> Dict[str, Any]:
    t = _thread_store.get(thread_id)
    if t is None or t.get("workspace_id") != _workspace(request):
        raise HTTPException(status_code=404, detail="Thread not found")
    return t


def validate_messages(body: Any) -> List[dict]:
    """Return a validated, non-empty list of message dicts or raise HTTP 422."""
    messages = body.get("messages") if isinstance(body, dict) else None
    if (
        not isinstance(messages, list)
        or not messages
        or len(messages) > MAX_MESSAGES_PER_RUN
        or not all(isinstance(m, dict) for m in messages)
    ):
        raise HTTPException(
            status_code=422,
            detail="'messages' must be a non-empty list of message objects",
        )
    return messages


@router.post("/threads")
async def create_thread(request: Request):
    """
    Stub endpoint for agent-chat-ui to create a new conversation thread.

    Generates a new UUID and returns it as thread_id.
    """
    thread_id = str(uuid.uuid4())
    _thread_store[thread_id] = {
        "messages": [],
        "state": {},
        "workspace_id": _workspace(request),
    }
    return {"thread_id": thread_id}


@router.get("/threads/{thread_id}/state")
async def get_thread_state(thread_id: str, request: Request):
    """
    Stub endpoint for agent-chat-ui to get the current state of a thread.

    Returns the messages stored in the thread; 404 if there is no such
    thread in the caller's workspace.
    """
    return {"values": {"messages": _thread(request, thread_id).get("messages", [])}}


@router.post("/threads/{thread_id}/runs")
async def run_thread(thread_id: str, request: Request):
    """
    Stub endpoint for agent-chat-ui to execute a thread run.

    This endpoint forwards the request to the /invoke logic, using the
    thread_id as the configurable thread_id, and stores the response
    in the thread store so that subsequent state requests can retrieve it.

    The UI expects a run_id in response, which we generate.
    """
    thread = _thread(request, thread_id)

    try:
        body = await request.json()
    except Exception as e:
        raise HTTPException(status_code=400, detail="Invalid JSON")

    state = {
        "messages": validate_messages(body),
        "thread_id": thread_id,
    }
    if thread["workspace_id"] is not None:
        state["workspace_id"] = thread["workspace_id"]

    graph = get_graph(request.app)
    if not graph:
        raise HTTPException(status_code=503, detail="Graph not ready")

    try:
        config = {"configurable": {"thread_id": thread_id}}
        with asker.asking(_caller(request)):
            result = await invoke_supervisor_with_retry(graph, state, config=config)

        assistant_message = {
            "role": "assistant",
            "content": result.get("analysis", "I processed your request."),
        }
        thread["messages"].append(assistant_message)

        run_id = str(uuid.uuid4())
        return {
            "run_id": run_id,
            "thread_id": thread_id,
            "status": "completed",
            "messages": [assistant_message],
        }
    except ClusterRecovering as e:
        logger.warning("Cluster recovering: %s", e)
        raise cluster_recovering(e)
    except Exception as e:
        # str(e) is sometimes empty (StopIteration, CancelledError, custom
        # exceptions with no message). Log the type and repr along with the
        # full formatted traceback so the real cause is always captured.
        logger.error(
            "Run thread failed: %s: %r",
            type(e).__name__,
            e,
        )
        logger.error("Traceback:\n%s", traceback.format_exc())
        raise HTTPException(
            status_code=500,
            detail=f"{type(e).__name__}: {e}" if str(e) else type(e).__name__,
        )


@runs_router.post("/runs")
async def create_run(request: Request):
    """
    Stub endpoint for agent-chat-ui to create a new run without a pre-existing thread.

    This endpoint creates a new thread, runs the supervisor, and returns the
    assistant's response inline. This is the primary endpoint used by the UI.

    A person's question belongs to a conversation that is kept here
    (conversations.py), or to none if the organisation allows chats without a
    record. Either way, what the agents remembered while they worked is
    removed when they are done.
    """
    try:
        body = await request.json()
    except Exception as e:
        raise HTTPException(status_code=400, detail="Invalid JSON")

    try:
        asked = conversations.taken_from(body) if isinstance(body, dict) else None
    except conversations.Invalid as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    if asked is not None or getattr(_caller(request), "kind", None) == "principal":
        return await _run_for_a_person(request, body, asked)
    messages = validate_messages(body)

    thread_id = str(uuid.uuid4())
    workspace_id = _workspace(request)
    _thread_store[thread_id] = {
        "messages": list(messages),
        "workspace_id": workspace_id,
    }

    state = {
        "messages": list(messages),
        "thread_id": thread_id,
    }
    if workspace_id is not None:
        state["workspace_id"] = workspace_id

    graph = get_graph(request.app)
    if not graph:
        raise HTTPException(status_code=503, detail="Graph not ready")

    try:
        config = {"configurable": {"thread_id": thread_id}}
        with asker.asking(_caller(request)):
            result = await invoke_supervisor_with_retry(graph, state, config=config)

        assistant_message = {
            "role": "assistant",
            "content": result.get("analysis", "I processed your request."),
        }
        _thread_store[thread_id]["messages"].append(assistant_message)

        run_id = str(uuid.uuid4())
        return {
            "run_id": run_id,
            "thread_id": thread_id,
            "status": "completed",
            "messages": [assistant_message],
        }
    except ClusterRecovering as e:
        logger.warning("Cluster recovering: %s", e)
        raise cluster_recovering(e)
    except Exception as e:
        # str(e) is sometimes empty (StopIteration, CancelledError, custom
        # exceptions with no message). Log the type and repr along with the
        # full formatted traceback so the real cause is always captured.
        logger.error(
            "Create run failed: %s: %r",
            type(e).__name__,
            e,
        )
        logger.error("Traceback:\n%s", traceback.format_exc())
        raise HTTPException(
            status_code=500,
            detail=f"{type(e).__name__}: {e}" if str(e) else type(e).__name__,
        )


async def _run_for_a_person(request: Request, body: dict, asked) -> dict:
    """The agents' answer to a person. asked: the conversation that the
    question belongs to; None: a chat without a record."""
    graph = get_graph(request.app)
    if not graph:
        raise HTTPException(status_code=503, detail="Graph not ready")
    messages = body.get("messages") if isinstance(body, dict) else None
    if messages or asked is None:  # none: a question is answered again
        validate_messages(body)
    pools = getattr(request.app.state, "db", None)
    pool = pools.infra if pools is not None else None
    caller, turn = _caller(request), None
    if asked is None:
        await without_a_record(pool, caller, agents=True)
    else:
        turn = await conversation_turn(pool, caller, asked, messages or [], agents=True)
        messages = turn.messages
    thread_id, state = agent_memory.once(), "failed"
    said = {"content": "", "model": "Agents"}
    try:
        with asker.asking(caller):
            result = await invoke_supervisor_with_retry(
                graph,
                {
                    "messages": [
                        {**m, "content": conversations.text_of(m.get("content"))}
                        for m in messages
                    ],
                    "thread_id": thread_id,
                    "workspace_id": caller.workspace_id,
                },
                config={"configurable": {"thread_id": thread_id}},
            )
        said["content"] = result.get("analysis", "I processed your request.")
        state = "complete"
    except asyncio.CancelledError:
        state = "stopped"
        raise
    except ClusterRecovering as e:
        logger.warning("Cluster recovering: %s", e)
        raise cluster_recovering(e)
    except Exception as e:
        logger.error("The agents gave no answer: %s", type(e).__name__, exc_info=True)
        raise HTTPException(status_code=500, detail="the agents could not finish it")
    finally:
        # Also when the person has gone: a task of its own isn't cancelled.
        await asyncio.shield(_done(graph, thread_id, turn, said, state))
    return {
        "run_id": str(uuid.uuid4()),
        "thread_id": thread_id,
        "status": "completed",
        "messages": [{"role": "assistant", "content": said["content"]}],
        **({conversations.FIELD: {"conversation": turn.public()}} if turn else {}),
    }


async def _done(graph, thread_id: str, turn, said: dict, state: str) -> None:
    if turn is not None:
        await turn.keep(said, state)
    remembered = getattr(graph, "checkpointer", None)
    if remembered is None:
        return
    try:
        await remembered.adelete_thread(thread_id)
    except Exception as e:
        logger.error("What the agents remembered is still there: %s", type(e).__name__)
