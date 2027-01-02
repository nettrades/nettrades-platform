# =============================================================================
# FILE: src/core/workflow_runs.py
# PURPOSE:
#   Runs a workflow (#977): the outline of workflow_format.py becomes a LangGraph
#   graph, and a background job goes through it.
#
#       run_id = await begin(pool, person, workspace, assistant_id, {"customer": "..."})
#       ...a runner of any replica does it (the job workflows.run)...
#       await get(pool, person, workspace, run_id)     how far it is, and what came out
#
#   WHOSE RIGHTS. A run has those of the person who began it, and they are looked
#   up before every step: somebody who has left the workspace, or whose account
#   is closed, gets nothing more. Who built the workflow doesn't matter. Only the
#   person who began a run sees it, and not the workflow's owner either.
#
#   WHAT A STEP GIVES is kept in nettrades_workflow_step, encrypted, and nowhere
#   else. The state of the graph, which LangGraph saves in the database of the
#   checkpoints, has only the numbers of the loops: at which entry each one is.
#
#   AFTER A CRASH another runner takes the job. LangGraph goes on at the step
#   that was not saved as done, and it may begin that step again from its start.
#   So each step first looks whether it has a result already (_done_before). The
#   key of a result is its place: the step's id and the number of each loop
#   around it ("letter/0/3"), which is the same each time.
#
#   A RUN KEEPS ITS VERSION. It reads the version of the workflow that it began
#   with, also when there is a newer one by now.
#
#   THE STOP FOR AGENTS (agent_stop.py) holds runs back: the job looks again
#   every half a minute and goes on when an administrator lets agents work.
#
#   WHAT COMES FROM A SYSTEM OR A DOCUMENT is data. In the instructions for a
#   model, {{leads}} stays as the name, and the value itself goes between marks
#   below them, where nothing in it can close the mark (agents/common.as_data).
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import contextlib
import json
import logging
import time
from typing import Any, Optional, TypedDict

from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, StateGraph
from psycopg.rows import dict_row

import agent_stop
import assistants
import connections
import conversations
import document_search
import engine_errors
import files
import grounding
import inference_api
import jobs
import model_rules
import placement
import settings
import tenancy
import workflow_format as form
from agents import common

_logger = logging.getLogger(__name__)

KEEP = "retention.workflow_runs_days"
MAX_WAITING = 20  # of one person: begun and not ended
MAX_LIST = 100
# A run ends here, whatever its loops say.
MAX_DONE = 2000
MAX_RESULT = 400_000  # characters that one step may give
HOLD_SECONDS = 30
TIMEOUT = 6 * 3600
ATTEMPTS = 5
# The states of a run, and those in which it has ended.
ENDED = ("done", "failed", "stopped")

_checkpointer: Any = None


def configure(checkpointer) -> None:
    """Where LangGraph keeps how far a run is. None: in memory, for tests."""
    global _checkpointer
    _checkpointer = checkpointer


class NotFound(LookupError):
    """There is no such run of this person here."""


class Conflict(RuntimeError):
    """It can't be done now."""


class StepFailed(Exception):
    """A step can't give what it should. The text is for the person."""


class _Ended(Exception):
    """The run was stopped, or its person may not go on."""


class _Held(Exception):
    """An administrator has stopped the agents for now."""


# -----------------------------------------------------------------------------
# What is kept
# -----------------------------------------------------------------------------
def _sealed(key: bytes, run_id: str) -> assistants.Seal:
    return assistants.Seal(key, f"workflow run {run_id}")


@contextlib.asynccontextmanager
async def _all(pool):
    """For the runner, which works for everybody."""
    async with pool.connection() as conn, conn.transaction():
        async with conn.cursor(row_factory=dict_row) as cur:
            yield cur


_COLUMNS = (
    "run_id, assistant_id, version, workspace_id, principal_id, state, why, why_step,"
    " key_id, given, begun_at, ended_at"
)


async def begin(
    pool,
    principal_id: str,
    workspace_id: str,
    assistant_id: str,
    given: Any,
    *,
    version: Optional[int] = None,
) -> str:
    """Puts a run into the queue. version: one that isn't published yet, which its
    owner tries. Returns the ID of the run."""
    one = await assistants.get(pool, principal_id, workspace_id, assistant_id, version)
    if one["workflow"] is None:
        raise assistants.Invalid("this is an assistant without steps: ask it in a chat")
    if one["version"] != one["in_use"] and not one["mine"]:
        raise assistants.NotYours("only its owner can try a version that isn't published")  # fmt: skip
    given = form.filled_in(one["workflow"], given)
    key_id, key = await files.current().key_in_use(pool)
    run_id = tenancy.new_id("wfr")
    sealed = _sealed(key, run_id).seal("input", given)
    async with assistants.inside(pool, principal_id, workspace_id) as cur:
        # One after the other, so that the limit holds.
        await cur.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
            (f"workflow runs {principal_id}",),
        )
        await cur.execute(
            "SELECT count(*) AS n FROM nettrades_workflow_run"
            " WHERE principal_id = %s AND ended_at IS NULL",
            (principal_id,),
        )
        if (await cur.fetchone())["n"] >= MAX_WAITING:
            raise Conflict(f"{MAX_WAITING} of your runs haven't ended yet")
        await cur.execute(
            "INSERT INTO nettrades_workflow_run (run_id, assistant_id, version,"
            " workspace_id, principal_id, key_id, given)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (run_id, assistant_id, one["version"], workspace_id, principal_id, key_id, sealed),  # fmt: skip
        )
    # Not in the same transaction: the scope of a person has no right to the queue.
    # A run that never got there is put into it by _left_behind.
    async with _all(pool) as cur:
        await jobs.enqueue(cur, "workflows.run", {"run_id": run_id}, key=run_id)
    return run_id


async def page(
    pool,
    principal_id: str,
    workspace_id: str,
    *,
    assistant_id: Optional[str] = None,
    limit: int = 50,
    before: Optional[str] = None,
) -> tuple[list[dict], Optional[str]]:
    """(the person's runs here, the newest first; what names the next page)."""
    if before is not None and not tenancy.is_id(before, "wfr"):
        raise assistants.Invalid("before must be the next of an earlier page")
    async with assistants.inside(pool, principal_id, workspace_id) as cur:
        await cur.execute(
            "SELECT run_id, assistant_id, version, state, why, why_step, begun_at,"
            " ended_at FROM nettrades_workflow_run"
            " WHERE principal_id = %s AND workspace_id = %s"
            + (" AND run_id < %s" if before else "")
            + (" AND assistant_id = %s" if assistant_id else "")
            + " ORDER BY run_id DESC LIMIT %s",
            (
                principal_id,
                workspace_id,
                *([before] if before else []),
                *([assistant_id] if assistant_id else []),
                limit + 1,
            ),
        )
        rows = await cur.fetchall()
    found = rows[:limit]
    return found, found[-1]["run_id"] if len(rows) > limit else None


async def _own(cur, run_id: str, lock: str = "") -> dict:
    await cur.execute(
        f"SELECT {_COLUMNS} FROM nettrades_workflow_run WHERE run_id = %s{lock}",
        (run_id,),
    )
    row = await cur.fetchone()
    if row is None:
        raise NotFound("no such run")
    return row


async def get(pool, principal_id: str, workspace_id: str, run_id: str) -> dict:
    """One run: what was filled in, and what each step gave, in their order."""
    async with assistants.inside(pool, principal_id, workspace_id) as cur:
        run = await _own(cur, run_id)
        await cur.execute(
            "SELECT place, step, state, why, took_ms, result, ended_at"
            " FROM nettrades_workflow_step WHERE run_id = %s ORDER BY number",
            (run_id,),
        )
        steps = await cur.fetchall()
    seal = _sealed(await files.current().key(pool, run["key_id"]), run_id)
    run["given"] = seal.open("input", run.pop("given"))
    del run["key_id"]
    for s in steps:
        kept = s.pop("result")
        s["result"] = None if kept is None else seal.open(s["place"], kept)["gave"]
    return run | {"steps": steps}


async def stop(pool, principal_id: str, workspace_id: str, run_id: str) -> None:
    """It does no further step. One that is at work at this moment ends first."""
    async with assistants.inside(pool, principal_id, workspace_id) as cur:
        run = await _own(cur, run_id, " FOR UPDATE")
        if run["ended_at"] is None:
            await cur.execute(
                "UPDATE nettrades_workflow_run SET state = 'stopped', why = 'you"
                " stopped it', ended_at = now() WHERE run_id = %s",
                (run_id,),
            )


# -----------------------------------------------------------------------------
# One run at work
# -----------------------------------------------------------------------------
class _At(TypedDict, total=False):
    """All that LangGraph keeps: the entry at which each loop is, and which way
    the last step went."""

    loops: dict[str, int]
    way: str


class _Run:
    """What one runner needs while it does a run."""

    def __init__(self, pool, row: dict, workflow: dict, key: bytes):
        self.pool, self.row, self.workflow = pool, row, workflow
        self.seal = _sealed(key, row["run_id"])
        self.values: dict[str, Any] = {
            form.INPUT: self.seal.open("input", row["given"])
        }

    @property
    def run_id(self) -> str:
        return self.row["run_id"]

    async def may_go_on(self) -> None:
        """Before every step: is it still wanted, and allowed?"""
        if await agent_stop.in_force(self.pool):
            raise _Held()
        async with _all(self.pool) as cur:
            await cur.execute(
                "SELECT r.ended_at, EXISTS (SELECT 1 FROM nettrades_workspace_access a"
                " WHERE a.principal_id = r.principal_id"
                " AND a.workspace_id = r.workspace_id) AND EXISTS (SELECT 1 FROM"
                " nettrades_principal p WHERE p.principal_id = r.principal_id"
                " AND p.disabled_at IS NULL) AS here"
                " FROM nettrades_workflow_run r WHERE r.run_id = %s",
                (self.run_id,),
            )
            now = await cur.fetchone()
        if now is None or now["ended_at"] is not None:
            raise _Ended()
        if not now["here"]:
            raise StepFailed("you aren't in this workspace any more")

    async def done_before(self, place: str) -> tuple[bool, Any]:
        """Whether this step has a result already, from before a crash."""
        async with _all(self.pool) as cur:
            await cur.execute(
                "SELECT result FROM nettrades_workflow_step"
                " WHERE run_id = %s AND place = %s AND state = 'done'",
                (self.run_id, place),
            )
            row = await cur.fetchone()
        return (False, None) if row is None else (True, self.seal.open(place, row["result"])["gave"])  # fmt: skip

    async def keep(
        self,
        step: str,
        place: str,
        state: str,
        gave: Any = None,
        why: str = "",
        took: float = 0,
    ) -> None:
        sealed = None
        if state == "done":
            if len(json.dumps(gave, default=str)) > MAX_RESULT:
                raise StepFailed("it gave too much at once: ask for less")
            sealed = self.seal.seal(place, {"gave": gave})
        async with _all(self.pool) as cur:
            await cur.execute(
                "INSERT INTO nettrades_workflow_step (run_id, place, step, state, why,"
                " result, took_ms, ended_at) VALUES (%(run)s, %(place)s, %(step)s,"
                " %(state)s, %(why)s, %(result)s, %(took)s,"
                " CASE WHEN %(state)s <> 'running' THEN now() END)"
                " ON CONFLICT (run_id, place) DO UPDATE SET state = excluded.state,"
                " why = excluded.why, result = excluded.result,"
                " took_ms = excluded.took_ms, ended_at = excluded.ended_at",
                {
                    "run": self.run_id,
                    "place": place,
                    "step": step,
                    "state": state,
                    "why": why[:500],
                    "result": sealed,
                    "took": int(took * 1000),
                },
            )

    async def seen_from(self, step: dict, around: list[dict], loops: dict) -> dict:
        """The values that a step can refer to. They are read again after a crash,
        when this runner hasn't seen the steps before it."""
        values = dict(self.values)
        for n, loop in enumerate(around):
            entries = await self.entries(loop, around[:n], loops)
            values[form.ITEM] = entries[loops[loop["id"]]]
        for path in form.references({k: v for k, v in step.items() if k not in ("steps", "otherwise")}):  # fmt: skip
            first = path.partition(".")[0]
            if first not in (form.INPUT, form.ITEM):
                values[first] = await self.result_of(first, around, loops)
        return values

    async def result_of(self, step_id: str, around: list[dict], loops: dict) -> Any:
        """What the step gave that is nearest: on this level, or further out."""
        for n in range(len(around), -1, -1):
            there, gave = await self.done_before(_place(step_id, around[:n], loops))
            if there:
                return gave
        return None

    async def entries(self, loop: dict, around: list[dict], loops: dict) -> list:
        """What "for each" goes through, which is the same in every round."""
        first = form.REFERENCE.fullmatch(loop["list"])[1]
        values = await self.seen_from({"list": loop["list"]}, around, loops)
        found = form.looked_up(first, values)
        if found is None:
            return []
        if not isinstance(found, list):
            raise StepFailed(f"{loop['list']} isn't a list")
        return found[: loop.get("most", form.ENTRIES)]


def _place(step_id: str, around: list[dict], loops: dict) -> str:
    return "/".join([step_id, *(str(loops[loop["id"]]) for loop in around)])


# -----------------------------------------------------------------------------
# From the outline to a graph
# -----------------------------------------------------------------------------
def graph(run: _Run):
    """Every step is a node. What follows is the next one in the outline, and
    "if" and "for each" have an edge for each way."""
    flow = StateGraph(_At)
    first = _level(flow, run, run.workflow["steps"], [], END)
    flow.add_edge(START, first)
    return flow.compile(checkpointer=_checkpointer)


def _level(flow, run: _Run, steps: list[dict], around: list[dict], after: str) -> str:
    """Adds the steps of one level. after: where its last one goes. Returns the
    node that the level begins with, or after for an empty one."""
    following = after
    for step in reversed(steps):
        name = step["id"]
        flow.add_node(name, _node(run, step, around))
        if step["kind"] == "if":
            # What the branch gave is taken by a second node, where both ways meet.
            # No step has such a name: an id has no dot.
            end = f"{name}.end"
            flow.add_node(end, _after_if(run, step, around))
            flow.add_edge(end, following)
            ways = {
                "yes": _level(flow, run, step["steps"], around, end),
                "no": _level(flow, run, step["otherwise"], around, end),
            }
            flow.add_conditional_edges(name, lambda at: at["way"], ways)
        elif step["kind"] == "for_each":
            # The last step inside goes back to the loop, which takes the next entry.
            inside = _level(flow, run, step["steps"], [*around, step], name)
            flow.add_conditional_edges(
                name, lambda at: at["way"], {"again": inside, "on": following}
            )
        else:
            flow.add_edge(name, following)
        following = name
    return following


def _node(run: _Run, step: dict, around: list[dict]):
    work = {"if": _decide, "for_each": _next_entry}.get(step["kind"], _simple)

    async def node(at: _At) -> dict:
        loops = at.get("loops") or {}
        await run.may_go_on()
        place = _place(step["id"], around, loops)
        try:
            return await work(run, step, around, loops, place)
        except StepFailed as e:
            await run.keep(step["id"], place, "failed", why=str(e))
            raise StepFailed(str(e), step["id"]) from None

    return node


async def _simple(run, step, around, loops, place) -> dict:
    """A step that gives something."""
    there, _ = await run.done_before(place)
    if not there:
        await run.keep(step["id"], place, "running")
        since = time.monotonic()
        values = await run.seen_from(step, around, loops)
        gave = await _WORK[step["kind"]](run, step, values)
        await run.keep(step["id"], place, "done", gave, took=time.monotonic() - since)
    return {}


async def _decide(run, step, around, loops, place) -> dict:
    values = await run.seen_from(step, around, loops)
    value = form.looked_up(form.REFERENCE.fullmatch(step["value"])[1], values)
    than = form.as_text(form.put_in(step.get("than", ""), values))
    yes = form.holds_true(value, step["is"], than)
    # It is shown as done once its branch is: until then it says which way.
    await run.keep(step["id"], place, "running", why="yes" if yes else "no")
    return {"way": "yes" if yes else "no"}


def _after_if(run: _Run, step: dict, around: list[dict]):
    """ "If" gives what the last step of its branch gave."""

    async def node(at: _At) -> dict:
        loops = at.get("loops") or {}
        # Not at["way"]: an "if" or a loop inside the branch has set that since.
        place = _place(step["id"], around, loops)
        async with _all(run.pool) as cur:
            await cur.execute(
                "SELECT why FROM nettrades_workflow_step WHERE run_id = %s AND place = %s",
                (run.run_id, place),
            )
            way = (await cur.fetchone())["why"]
        branch = step["steps"] if way == "yes" else step["otherwise"]
        gave = None
        if branch:
            _, gave = await run.done_before(_place(branch[-1]["id"], around, loops))
        await run.keep(step["id"], place, "done", gave, why=way)
        return {}

    return node


async def _next_entry(run, step, around, loops, place) -> dict:
    """ "For each" comes here before its first entry and after each one. It gives a
    list: what its last step gave for every entry."""
    entries = await run.entries(step, around, loops)
    n = loops.get(step["id"], -1) + 1
    if n < len(entries):
        await run.keep(step["id"], place, "running", why=f"{n + 1} of {len(entries)}")
        return {"way": "again", "loops": {**loops, step["id"]: n}}
    gave, last = [], step["steps"][-1]["id"]
    for i in range(len(entries)):
        inside = {**loops, step["id"]: i}
        gave.append((await run.done_before(_place(last, [*around, step], inside)))[1])
    await run.keep(step["id"], place, "done", gave, why=f"{len(entries)} of {len(entries)}")  # fmt: skip
    return {"way": "on", "loops": {k: v for k, v in loops.items() if k != step["id"]}}


# -----------------------------------------------------------------------------
# What the steps do
# -----------------------------------------------------------------------------
async def _ask(run: _Run, step: dict, values: dict) -> Any:
    """Asks a model in the way of every other question: the organisation's rules,
    its quotas and its records count, and so do the rights of the person."""
    row = run.row
    who, where = row["principal_id"], row["workspace_id"]
    # The person's own words belong to the instructions. Everything else is data.
    data = {
        path: form.looked_up(path, values)
        for path in dict.fromkeys(form.references(step["instructions"]))
    }
    said = form.REFERENCE.sub(lambda m: f"«{m[1]}»", step["instructions"])
    if data:
        said += "\n\n" + common.as_data(data, "earlier steps of this workflow")
    body: dict[str, Any] = {"messages": [{"role": "user", "content": said}]}
    if step.get("model"):
        body["model"] = step["model"]
    if step.get("gives"):
        body["response_format"] = _form_of(step["gives"])
    record = inference_api.Record(
        request_id=inference_api.new_request_id(),
        key_id=None,
        principal_id=who,
        workspace_id=where,
        model=body.get("model"),
        data_class=placement.NETWORK,
        stream=False,
        started=time.monotonic(),
    )
    documents = step.get("documents")
    if step.get("assistant"):
        try:
            helper = await assistants.of(run.pool, who, where, step["assistant"])
        except (assistants.NotFound, assistants.Invalid) as e:
            raise StepFailed(f"its assistant can't be asked: {e}") from None
        named = body.get("model")
        helper.put_into(body)
        if named:  # the step's own choice comes first
            body["model"] = named
        documents = documents or helper.documents
        record.model = body.get("model")
        record.assistant_id, record.assistant_version = helper.assistant_id, helper.version  # fmt: skip
    asked = body["messages"]
    if documents:
        await grounding.ground(run.pool, body, documents, where, person=who)
    try:
        exchange = inference_api.Exchange(body, record, who, asked)
        answer = await exchange.complete()
    except engine_errors.EngineFailure as e:
        await inference_api.write(run.pool, record)
        raise StepFailed(_reason(e)) from None
    except (placement.NoPlacement, model_rules.NotAllowed, inference_api.BadRequest) as e:  # fmt: skip
        record.status, record.http_status = "no_placement", 503
        await inference_api.write(run.pool, record)
        raise StepFailed(e.message) from None
    await inference_api.write(run.pool, record)
    text = conversations.answer_of([answer])["content"].strip()
    if not step.get("gives"):
        return text
    return _read(text, step["gives"])


def _reason(e: engine_errors.EngineFailure) -> str:
    error = e.error.get("error") if isinstance(e.error, dict) else None
    said = error.get("message") if isinstance(error, dict) else None
    return said if isinstance(said, str) else "the model gave no answer"


def _form_of(gives: dict) -> dict:
    """The form of an answer as the JSON Schema that engines keep to."""
    one: dict[str, Any] = {"type": "string"}
    if gives["fields"]:
        one = {
            "type": "object",
            "properties": {
                n: {"type": ["string", "number", "boolean", "null"], "description": a}
                for n, a in gives["fields"].items()
            },
            "required": list(gives["fields"]),
            "additionalProperties": False,
        }
    if gives["list"]:
        one = {
            "type": "object",
            "properties": {
                "entries": {"type": "array", "items": one, "maxItems": form.MAX_ENTRIES}
            },
            "required": ["entries"],
            "additionalProperties": False,
        }
    return {
        "type": "json_schema",
        "json_schema": {"name": "answer", "strict": True, "schema": one},
    }


def _read(text: str, gives: dict) -> Any:
    """An answer in the form that was asked for. An engine that doesn't keep to a
    schema is found out here, and not by the next step."""
    try:
        found = json.loads(text)
        if gives["list"]:
            found = found["entries"]
            if not isinstance(found, list):
                raise ValueError
        for one in found if gives["list"] else [found]:
            if gives["fields"] and set(gives["fields"]) - set(one):
                raise ValueError
    except (ValueError, TypeError, KeyError):
        raise StepFailed("the model didn't answer in the form that the step asks for: try another model") from None  # fmt: skip
    return found


async def _documents(run: _Run, step: dict, values: dict) -> list[dict]:
    chosen = step.get("documents") or {}
    found = await document_search.search(
        run.pool,
        run.row["workspace_id"],
        form.as_text(form.put_in(step["question"], values)),
        limit=chosen.get("limit", grounding.LIMIT),
        file_ids=chosen.get("file_ids"),
        person=run.row["principal_id"],
    )
    return [{k: p[k] for k in ("file_id", "name", "page", "heading", "text")} for p in found]  # fmt: skip


async def _system(run: _Run, step: dict, values: dict) -> list[dict]:
    """The entries of every system that answers, each with the system's title."""
    arguments = form.put_in(step.get("arguments") or {}, values)
    # An argument that stands for nothing isn't sent: the person left it empty.
    arguments = {k: v for k, v in arguments.items() if v not in (None, "")}
    try:
        said = await connections.ask(
            run.pool,
            step["capability"],
            arguments,
            workspace_id=run.row["workspace_id"],
            asked_by=run.row["principal_id"],
            person=run.row["principal_id"],
        )
    except agent_stop.Stopped:
        raise _Held() from None
    except (connections.NotConnected, connections.Unavailable) as e:
        raise StepFailed(str(e)) from None
    # Half an answer would look like a whole one in the steps after this.
    if said["failed"]:
        raise StepFailed("; ".join(f"{f['title']}: {f['message']}" for f in said["failed"]))  # fmt: skip
    return [{"system": a["title"], **row} for a in said["answers"] for row in a["rows"]]


_WORK = {"ask": _ask, "documents": _documents, "system": _system}


# -----------------------------------------------------------------------------
# The background job
# -----------------------------------------------------------------------------
@jobs.job(
    "workflows.run", "Does the steps of a workflow", timeout=TIMEOUT, attempts=ATTEMPTS
)
async def _run(work: jobs.Work) -> None:
    pool, run_id = work.pool, work.payload["run_id"]
    async with _all(pool) as cur:
        await cur.execute(
            "UPDATE nettrades_workflow_run SET state = 'running'"
            f" WHERE run_id = %s AND ended_at IS NULL RETURNING {_COLUMNS}",
            (run_id,),
        )
        row = await cur.fetchone()
    if row is None:
        return  # stopped, or deleted, before it began
    state, why, where = "done", "", ""
    try:
        one = await assistants.get(
            pool, row["principal_id"], row["workspace_id"], row["assistant_id"], row["version"]  # fmt: skip
        )
        workflow = form.checked(one["workflow"])
        key = await files.current().key(pool, row["key_id"])
        config = {"configurable": {"thread_id": run_id}, "recursion_limit": MAX_DONE}
        flow = graph(_Run(pool, row, workflow, key))
        # None goes on where the last runner was. A run that never began has
        # nothing to go on from.
        begun = _checkpointer is not None and await _checkpointer.aget_tuple(config)
        await flow.ainvoke(None if begun else {"loops": {}}, config, durability="sync")
    except _Ended:
        return await _forget(run_id)
    except _Held:
        async with _all(pool) as cur:
            await cur.execute(
                "UPDATE nettrades_workflow_run SET state = 'held' WHERE run_id = %s"
                " AND ended_at IS NULL",
                (run_id,),
            )
            await jobs.enqueue(
                cur, "workflows.run", {"run_id": run_id}, delay_seconds=HOLD_SECONDS
            )
        return
    except StepFailed as e:
        state, why, where = "failed", e.args[0], e.args[1] if len(e.args) > 1 else ""
    except (assistants.NotFound, form.Invalid) as e:
        state, why = "failed", str(e)
    except GraphRecursionError:
        state, why = "failed", f"it has more than {MAX_DONE:,} steps to do"
    except Exception:
        if work.attempt < ATTEMPTS:
            raise  # the queue tries again, and it goes on where it was
        _logger.exception("the run %s of a workflow", run_id)
        state, why = "failed", "the server could not go on with it"
    async with _all(pool) as cur:
        await _end(cur, run_id, state, why, where)
    await _forget(run_id)


async def _end(cur, run_id: str, state: str, why: str, where: str = "") -> None:
    await cur.execute(
        "UPDATE nettrades_workflow_run SET state = %s, why = %s, why_step = %s,"
        " ended_at = now() WHERE run_id = %s AND ended_at IS NULL",
        (state, why[:500], where, run_id),
    )
    # A loop or an "if" that was at work around the step that ended it.
    await cur.execute(
        "UPDATE nettrades_workflow_step SET state = 'stopped', ended_at = now()"
        " WHERE run_id = %s AND state = 'running'",
        (run_id,),
    )


async def _forget(run_id: str) -> None:
    """A run that has ended needs no checkpoint."""
    if _checkpointer is not None:
        await _checkpointer.adelete_thread(run_id)


@jobs.job(
    "workflows.tidy",
    "Begins runs of workflows that were left behind, and deletes old ones",
    every=600,
)
async def _tidy(work: jobs.Work) -> None:
    """A run without a job: the server stopped between the two, or the job has
    failed for good."""
    pool = work.pool
    async with _all(pool) as cur:
        await cur.execute(
            "SELECT run_id, begun_at < now() - interval '2 days' AS long_ago"
            " FROM nettrades_workflow_run r WHERE ended_at IS NULL"
            " AND begun_at < now() - interval '2 minutes'"
            " AND NOT EXISTS (SELECT 1 FROM nettrades_job_run j"
            "  WHERE j.job = 'workflows.run' AND j.state IN ('queued', 'running')"
            "  AND j.payload ->> 'run_id' = r.run_id)"
            " ORDER BY run_id LIMIT 500 FOR UPDATE SKIP LOCKED"
        )
        for row in await cur.fetchall():
            if not row["long_ago"]:
                # The same key again and again would find the first job for ever.
                key = f"{row['run_id']} {int(time.time()) // 600}"
                again = {"run_id": row["run_id"]}
                await jobs.enqueue(cur, "workflows.run", again, key=key)
            else:
                why = "the server could not go on with it"
                await _end(cur, row["run_id"], "failed", why)
    days = await settings.value(pool, KEEP)
    await jobs.delete_in_portions(
        pool,
        "DELETE FROM nettrades_workflow_run WHERE run_id IN (SELECT run_id"
        " FROM nettrades_workflow_run WHERE ended_at < now() - make_interval(days => %s)"
        " LIMIT %s)",
        (days,),
    )
