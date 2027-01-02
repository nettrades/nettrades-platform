# =============================================================================
# FILE: src/core/workflow_format.py
# PURPOSE:
#   What a workflow is, as it is kept and passed on (#977, ADR-042): a list of
#   steps that follow each other, where a few steps hold others.
#
#       {"format": 1,
#        "asks": [{"name": "customer", "label": "Which customer?"}],
#        "steps": [
#          {"id": "leads", "kind": "system", "capability": "crm.leads.search",
#           "arguments": {"text": "{{input.customer}}"}},
#          {"id": "each", "kind": "for_each", "list": "{{leads}}", "steps": [
#            {"id": "letter", "kind": "ask",
#             "instructions": "Write a friendly reminder for {{item.name}}."}]}]}
#
#   AN OUTLINE AND NO DRAWING. There are no lines between steps here: what comes
#   next is the next one in the list. So no line can lead nowhere, every loop has
#   an end, and any picture can be made from it. An outline can always be turned
#   into a free graph later; the other way round isn't possible.
#
#   MADE TO LAST. What people build must open in every later release:
#     - Nothing here names the engine (LangGraph), a model's maker or a screen.
#     - The format only grows. A field is never given another meaning. A kind of
#       step that has to work differently gets a higher "v", and the old one goes
#       on working. tests/workflows/ has an example of each format for good.
#     - A step of a kind, or a "v", that this release doesn't know is refused by
#       name (Unknown). It is never left out.
#
#   WHAT A STEP CAN REFER TO is written {{like.this}}:
#     {{input.customer}}   what the person filled in at the start
#     {{leads}}            what an earlier step gave
#     {{leads.0.name}}     a part of it; {{leads.count}} is how many there are
#     {{item}}             inside "for each": the entry that it is at
#   Only to what is certainly there by then: a step before it, on the same level
#   or further out. checked() finds every other reference before anything runs.
#
#   NEW KINDS OF STEPS: a row in KINDS says what a screen shows, which fields it
#   has, and what it does to the world. What it does is in workflow_runs.py.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Callable, Iterator, Optional

import connections
import grounding
import tenancy

FORMAT = 1
MAX_STEPS = 100
MAX_DEPTH = 4
MAX_ASKS = 20
MAX_TEXT = 20_000
MAX_LABEL = 200
MAX_BYTES = 200_000
# How many entries "for each" goes through: at most, and when nothing is said.
MAX_ENTRIES, ENTRIES = 100, 25

NAME = re.compile(r"[a-z][a-z0-9_]{0,39}")
REFERENCE = re.compile(r"\{\{\s*([^{}]{1,200}?)\s*\}\}")
_PATH = re.compile(r"[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+){0,8}")
# The first word of a reference that isn't the id of a step.
INPUT, ITEM = "input", "item"
RESERVED = (INPUT, ITEM)
COMPARISONS = (
    *("equal", "not_equal", "more", "less"),
    *("contains", "empty", "not_empty"),
)
WITHOUT_A_SECOND = ("empty", "not_empty")


class Invalid(ValueError):
    """It can't be run. The message is safe to show; step is the id of the step
    that is wrong, if it is one."""

    def __init__(self, message: str, step: str = ""):
        super().__init__(f"step {step!r}: {message}" if step else message)
        self.step = step


class Unknown(Invalid):
    """It may be right, for a later release: this one doesn't know the format or
    a kind of step."""


# -----------------------------------------------------------------------------
# The fields of a step
# -----------------------------------------------------------------------------
def _text(value: Any, what: str, most: int = MAX_TEXT, least: int = 1) -> str:
    if not isinstance(value, str) or "\0" in value:
        raise Invalid(f"{what} must be a text")
    if not least <= len(value.strip()) <= most:
        raise Invalid(f"{what} has {least} to {most:,} characters")
    return value.strip()


def _line(value: Any, what: str, most: int = MAX_LABEL, least: int = 1) -> str:
    if isinstance(value, str):
        value = " ".join(value.split())
    return _text(value, what, most, least)


def _whole(value: Any, what: str, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:  # fmt: skip
        raise Invalid(f"{what} must be a whole number from {low} to {high}")
    return value


def _one_reference(value: Any, what: str) -> str:
    """A field that is one reference and nothing else."""
    if not isinstance(value, str) or not REFERENCE.fullmatch(value.strip()):
        raise Invalid(f"{what} must name what an earlier step gave, like {{{{leads}}}}")
    return value.strip()


def _documents(value: Any) -> dict:
    try:
        asked = grounding.taken_from({grounding.FIELD: {"documents": value}})
    except grounding.Invalid as e:
        raise Invalid(str(e).replace(f"{grounding.FIELD}.", "")) from None
    if asked is None:
        raise Invalid("documents must be {} for all, or name some")
    return asked


def _gives(value: Any) -> dict:
    """The form of a model's answer: {"fields": {"amount": "in euros"}}, and with
    "list": true many of them, so that the next step can rely on it."""
    if not isinstance(value, dict) or set(value) - {"fields", "list"}:
        raise Invalid("gives can have 'fields' and 'list' only")
    fields, many = value.get("fields") or {}, value.get("list", False)
    if not isinstance(fields, dict) or len(fields) > 20 or not isinstance(many, bool):
        raise Invalid("gives.fields is a list of at most 20 names, gives.list yes or no")  # fmt: skip
    if not fields and not many:
        raise Invalid("gives names no field and no list")
    for name in fields:
        if not NAME.fullmatch(str(name)):
            raise Invalid(f"{str(name)[:40]!r} can't be the name of a field: small letters, numbers and _")  # fmt: skip
    return {
        "fields": {n: _line(a or n, f"gives.fields.{n}") for n, a in fields.items()},
        "list": many,
    }


def _arguments(value: Any) -> dict:
    """What a system is asked with. Which arguments a question takes is checked
    by the Connector Gateway, which knows the systems."""
    if not isinstance(value, dict) or len(value) > 20:
        raise Invalid("arguments must be names with their values, at most 20")
    if len(json.dumps(value)) > MAX_TEXT:
        raise Invalid(f"arguments have more than {MAX_TEXT:,} characters")
    return value


def _capability(value: Any) -> str:
    name = _text(value, "capability", 100)
    if connections.changes(name):
        raise Invalid("a step can only read from a system so far")
    if name == connections.WEB_SEARCH:
        raise Invalid("a workflow can't search the web: its data would go with it")
    return name


def _comparison(value: Any) -> str:
    if value not in COMPARISONS:
        raise Invalid("is must be one of: " + ", ".join(COMPARISONS))
    return value


def _assistant(value: Any) -> str:
    if not tenancy.is_id(value, "ast"):
        raise Invalid("assistant must be the ID of an assistant")
    return value


@dataclass(frozen=True)
class Field:
    check: Callable[[Any], Any]
    about: str
    needed: bool = False
    # How an editor asks for it: "long", "line", "number", "value" and "list"
    # (what an earlier step gave), "choice", "model", "assistant", "documents",
    # "capability", "arguments" or "gives". One that an editor doesn't know is
    # shown as it is kept.
    form: str = "line"
    # What helps a person to decide, when the mouse is over it.
    more: str = ""


@dataclass(frozen=True)
class Kind:
    title: str
    about: str
    fields: dict[str, Field]
    # Which fields hold steps.
    holds: tuple[str, ...] = ()
    # What it does to the world: "thinks", "reads", "changes", "sends", "waits".
    does: str = "thinks"
    v: int = 1


KINDS: dict[str, Kind] = {
    "ask": Kind(
        "Ask a model",
        "A model reads, writes, sums up or decides, with your instructions",
        {
            "instructions": Field(
                lambda v: _text(v, "instructions"),
                "What it should do",
                True,
                "long",
                "Write it as you would to a colleague. Say what the result looks"
                " like, and for whom it is.",
            ),
            "gives": Field(
                _gives,
                "The form of its answer",
                form="gives",
                more="Choose fields when a later step needs a part of the answer,"
                " such as an amount. Choose a list to do something for each entry.",
            ),
            "assistant": Field(
                _assistant,
                "An assistant that does it",
                form="assistant",
                more="It brings its own instructions, its model and its documents.",
            ),
            "documents": Field(
                _documents,
                "Documents that it answers from",
                form="documents",
                more="It looks up the passages that fit and answers from them. Each"
                " person's run finds only what that person may read.",
            ),
            "model": Field(
                lambda v: _line(v, "model"),
                "A model, if it must be this one",
                form="model",
                more="Without one, the rules of your organisation choose. That also"
                " works when a model is replaced later.",
            ),
        },
    ),
    "documents": Kind(
        "Look in documents",
        "Finds the passages of the workspace's documents that fit",
        {
            "question": Field(
                lambda v: _text(v, "question", 2000),
                "What to look for",
                True,
                "long",
                "A question or a few words. Passages that say the same in other"
                " words are found too, if your server searches by meaning.",
            ),
            "documents": Field(_documents, "Where to look", form="documents"),
        },
        does="reads",
    ),
    "system": Kind(
        "Ask a system",
        "Gets entries from a business system that is connected",
        {
            "capability": Field(
                _capability,
                "What to ask for",
                True,
                "capability",
                "What the connected systems of your workspace can be asked. An"
                " administrator connects them under Connections.",
            ),
            "arguments": Field(
                _arguments,
                "Which entries",
                form="arguments",
                more="Leave a field empty to get all.",
            ),
        },
        does="reads",
    ),
    "if": Kind(
        "If",
        "Goes one way or the other",
        {
            "value": Field(
                lambda v: _one_reference(v, "value"), "What to look at", True, "value"
            ),
            "is": Field(_comparison, "How to compare", True, "choice"),
            "than": Field(
                lambda v: _line(v, "than", least=0),
                "With what",
                more="A number or a word. Capitals make no difference.",
            ),
        },
        holds=("steps", "otherwise"),
    ),
    "for_each": Kind(
        "For each",
        "Does its steps for every entry of a list",
        {
            "list": Field(
                lambda v: _one_reference(v, "list"),
                "The list",
                True,
                "list",
                "What an earlier step found: its steps are done once for each entry.",
            ),
            "most": Field(
                lambda v: _whole(v, "most", 1, MAX_ENTRIES),
                "At most this many entries",
                form="number",
                more=f"{ENTRIES} if you leave it empty, and {MAX_ENTRIES} at most.",
            ),
        },
        holds=("steps",),
    ),
}


# -----------------------------------------------------------------------------
# A whole workflow
# -----------------------------------------------------------------------------
def checked(asked: Any) -> dict:
    """The workflow, checked, as it is kept. Raises Invalid, and Unknown for what
    only a later release can know."""
    if not isinstance(asked, dict):
        raise Invalid("a workflow must be an object")
    form = asked.get("format", FORMAT)
    if isinstance(form, bool) or not isinstance(form, int) or form < 1:
        raise Invalid("format must be a whole number")
    if form > FORMAT:
        raise Unknown("it was made with a newer release of NETTRADES: update this one first")  # fmt: skip
    _only(asked, {"format", "asks", "steps"}, "a workflow")
    if len(json.dumps(asked)) > MAX_BYTES:
        raise Invalid(f"a workflow has at most {MAX_BYTES:,} characters")
    asks = _asks(asked.get("asks") or [])
    ids: set[str] = set()
    there = {INPUT: {a["name"] for a in asks}}
    steps = _steps(asked.get("steps"), ids, there, 1)
    if not steps:
        raise Invalid("a workflow needs at least one step")
    return {"format": FORMAT, "asks": asks, "steps": steps}


def _only(value: dict, names: set[str], what: str) -> None:
    more = sorted(str(k)[:40] for k in set(value) - names)
    if more:
        raise Unknown(f"{what} has no {', '.join(more)} in this release")


def _asks(asked: Any) -> list[dict]:
    """What the person fills in before it begins."""
    if not isinstance(asked, list) or len(asked) > MAX_ASKS:
        raise Invalid(f"asks is a list of at most {MAX_ASKS}")
    found: list[dict] = []
    for one in asked:
        if not isinstance(one, dict):
            raise Invalid("each of asks must be an object")
        _only(one, {"name", "label", "needed"}, "an entry of asks")
        name, needed = one.get("name"), one.get("needed", True)
        if not isinstance(name, str) or not NAME.fullmatch(name):
            raise Invalid("the name of an entry of asks has small letters, numbers and _")  # fmt: skip
        if name in {f["name"] for f in found}:
            raise Invalid(f"asks has {name!r} twice")
        if not isinstance(needed, bool):
            raise Invalid("needed must be true or false")
        found.append({"name": name, "label": _line(one.get("label") or name, "label"), "needed": needed})  # fmt: skip
    return found


def _steps(asked: Any, ids: set[str], there: dict, depth: int) -> list[dict]:
    """One level. there: what a step on it can refer to, which grows with each
    step, and isn't seen by the level outside."""
    if not isinstance(asked, list):
        raise Invalid("steps must be a list")
    if depth > MAX_DEPTH:
        raise Invalid(f"steps are at most {MAX_DEPTH} levels deep")
    there, found = dict(there), []
    for one in asked:
        step = _step(one, ids, there, depth)
        found.append(step)
        there[step["id"]] = None
    return found


def _step(asked: Any, ids: set[str], there: dict, depth: int) -> dict:
    if not isinstance(asked, dict):
        raise Invalid("a step must be an object")
    name = asked.get("id")
    if not isinstance(name, str) or not NAME.fullmatch(name) or name in RESERVED:
        raise Invalid("the id of a step has small letters, numbers and _")
    if name in ids:
        raise Invalid("two steps have this id", name)
    ids.add(name)
    if len(ids) > MAX_STEPS:
        raise Invalid(f"a workflow has at most {MAX_STEPS} steps")
    kind = KINDS.get(asked.get("kind")) if isinstance(asked.get("kind"), str) else None
    if kind is None:
        raise Unknown(f"this release has no step of the kind {str(asked.get('kind'))[:40]!r}", name)  # fmt: skip
    v = asked.get("v", kind.v)
    if v not in range(1, kind.v + 1) or isinstance(v, bool):
        raise Unknown(f"this release doesn't have this step in the version {str(v)[:20]!r}", name)  # fmt: skip
    try:
        _only(
            asked,
            {"id", "kind", "v", "title", *kind.fields, *kind.holds},
            "a step of this kind",
        )
        step = {"id": name, "kind": asked["kind"], "v": v}
        step["title"] = _line(asked.get("title") or kind.title, "title", 80)
        for key, f in kind.fields.items():
            if asked.get(key) is not None:
                step[key] = f.check(asked[key])
            elif f.needed:
                raise Invalid(f"{key} is missing")
        for path in references({k: step[k] for k in kind.fields if k in step}):
            _must_be_there(path, there)
    except Invalid as e:
        raise type(e)(str(e), name) from None
    # What is inside sees what the step itself sees, and in a loop its entry.
    inside = there | {ITEM: None} if step["kind"] == "for_each" else there
    for key in kind.holds:
        step[key] = _steps(asked.get(key) or [], ids, inside, depth + 1)
    if kind.holds and not step["steps"]:
        raise Invalid("it needs at least one step inside", name)
    return step


def _must_be_there(path: str, there: dict) -> None:
    first, _, rest = path.partition(".")
    if not _PATH.fullmatch(path):
        raise Invalid(f"{{{{{path}}}}} isn't a reference")
    if first not in there:
        if first == ITEM:
            raise Invalid("{{item}} is only there inside a 'for each'")
        raise Invalid(f"{{{{{path}}}}} isn't there at this point: no step before it gives that")  # fmt: skip
    if first == INPUT and rest.split(".")[0] not in there[INPUT]:
        raise Invalid(f"{{{{{path}}}}}: the person isn't asked for that at the start")


def references(value: Any) -> Iterator[str]:
    """All references in a value, also deep inside."""
    if isinstance(value, str):
        yield from REFERENCE.findall(value)
    elif isinstance(value, dict):
        for v in value.values():
            yield from references(v)
    elif isinstance(value, list):
        for v in value:
            yield from references(v)


def walk(steps: list[dict]) -> Iterator[dict]:
    """Every step, also the ones inside others, in their order."""
    for step in steps:
        yield step
        for key in KINDS[step["kind"]].holds:
            yield from walk(step[key])


def filled_in(workflow: dict, given: Any) -> dict[str, str]:
    """What the person filled in, checked against what the workflow asks."""
    given = {} if given is None else given
    if not isinstance(given, dict):
        raise Invalid("input must be names with their texts")
    names = {a["name"] for a in workflow["asks"]}
    for more in sorted(str(k)[:40] for k in set(given) - names):
        raise Invalid(f"the workflow doesn't ask for {more!r}")
    found = {}
    for a in workflow["asks"]:
        text = given.get(a["name"]) or ""
        found[a["name"]] = _text(text, a["label"], least=1 if a["needed"] else 0)
    return found


# -----------------------------------------------------------------------------
# Values, while it runs
# -----------------------------------------------------------------------------
def looked_up(path: str, values: dict) -> Any:
    """What a reference stands for. None when there is nothing: a system may
    leave a field out, and that isn't a mistake of the workflow."""
    found: Any = values
    for word in path.split("."):
        if isinstance(found, dict):
            found = found.get(word)
        elif isinstance(found, list) and word.isdigit():
            found = found[int(word)] if int(word) < len(found) else None
        elif isinstance(found, list) and word == "count":
            found = len(found)
        else:
            return None
    return found


def as_text(value: Any) -> str:
    if value is None:
        return ""
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)  # fmt: skip


def put_in(value: Any, values: dict) -> Any:
    """A field with its references replaced. One that is a reference and nothing
    else keeps its kind: a number stays a number."""
    if isinstance(value, str):
        alone = REFERENCE.fullmatch(value.strip())
        if alone:
            return looked_up(alone[1], values)
        return REFERENCE.sub(lambda m: as_text(looked_up(m[1], values)), value)
    if isinstance(value, dict):
        return {k: put_in(v, values) for k, v in value.items()}
    if isinstance(value, list):
        return [put_in(v, values) for v in value]
    return value


def _number(value: Any) -> Optional[float]:
    if isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def holds_true(value: Any, how: str, than: str = "") -> bool:
    """A plain comparison. Two numbers are compared as numbers, everything else as
    text without regard to capitals. What isn't a number is never more or less."""
    nothing = value is None or value == "" or value == [] or value == {}
    if how in WITHOUT_A_SECOND:
        return nothing == (how == "empty")
    one, two = _number(value), _number(than)
    numbers = one is not None and two is not None
    if how in ("more", "less"):
        return numbers and (one > two if how == "more" else one < two)
    a, b = as_text(value).strip().casefold(), than.strip().casefold()
    if how == "contains":
        return bool(b) and b in a
    same = one == two if numbers else a == b
    return same == (how == "equal")


# -----------------------------------------------------------------------------
# For a screen
# -----------------------------------------------------------------------------
def described() -> dict:
    """The kinds of steps, for an editor. It draws the fields from this, so a new
    kind needs no new page."""
    return {
        "format": FORMAT,
        "kinds": [
            {
                "kind": name,
                "v": k.v,
                "title": k.title,
                "about": k.about,
                "does": k.does,
                "holds": list(k.holds),
                "fields": [
                    {
                        "name": n,
                        "about": f.about,
                        "needed": f.needed,
                        "form": f.form,
                        "more": f.more,
                    }
                    for n, f in k.fields.items()
                ],
            }
            for name, k in KINDS.items()
        ],
        "comparisons": list(COMPARISONS),
        "most_steps": MAX_STEPS,
        "most_entries": MAX_ENTRIES,
    }
