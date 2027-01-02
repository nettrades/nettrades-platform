# =============================================================================
# FILE: nettrades-connectors/gateway/capabilities.py
# PURPOSE:
#   What can be asked of a business system, in words that name no vendor
#   (ADR-043). An agent asks for "crm.leads.search"; which system answers, and
#   how it calls its tables, is the adapter's part.
#
#   A capability has the arguments that it takes and the fields that it
#   returns. An adapter returns these fields and no others, so a caller sees
#   the same with every system, and nothing that wasn't meant to leave it.
#
#   TWO KINDS. What is in CAPABILITIES only reads. What is in CHANGES makes one
#   record or changes one (#293). It goes another way (look, then change in
#   access.py), and the Coordinator asks a person before each. Both are ticked
#   one by one for a connection. The last word of a name says which kind it is:
#   search reads, create and update change; the Coordinator goes by that word.
#
#   Applicants come without name, address or photo: who chooses a person for
#   the next step must not be led by those, and a model even less.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Any

from .errors import ConnectorError

MAX_ROWS = 100
MAX_TEXT = 200
# A longer text field, such as the description of a job, is cut here.
MAX_FIELD = 4000
MAX_LIST = 100


@dataclass(frozen=True)
class Capability:
    about: str
    takes: dict[str, type]
    # Empty: the caller names the fields.
    returns: tuple[str, ...]
    # For a model: the JSON Schema of an argument that isn't a simple value.
    schemas: dict[str, dict] = field(default_factory=dict)


def _things(about: str, **of) -> dict:
    """The schema of a list of objects."""
    return {
        "type": "array",
        "description": about,
        "items": {
            "type": "object",
            "properties": of,
            "required": list(of),
            "additionalProperties": False,
        },
    }


_TEXT = {"type": "string"}
_NAMES = {"type": "array", "items": _TEXT}
_SIMPLE = [_TEXT, {"type": "number"}, {"type": "boolean"}]
_VALUE = {"anyOf": _SIMPLE + [{"type": "array", "items": {"anyOf": _SIMPLE[:2]}}]}
_OPS = ["eq", "ne", "lt", "lte", "gt", "gte", "in", "is_null", "contains"]

CAPABILITIES: dict[str, Capability] = {
    "crm.leads.search": Capability(
        "Leads and opportunities",
        {"text": str, "open_only": bool},
        ("id", "name", "company", "stage", "expected_revenue", "probability")
        + ("deadline", "created"),
    ),
    "contacts.search": Capability(
        "Customers, suppliers and other contacts",
        {"text": str, "companies_only": bool},
        ("id", "name", "is_company", "city", "country", "website"),
    ),
    "jobs.search": Capability(
        "Open positions",
        {"text": str, "id": int},
        ("id", "name", "department", "description", "to_hire"),
    ),
    "applicants.search": Capability(
        "Applicants for a position, without their names",
        {"job_id": int},
        ("id", "job", "stage", "skills", "degree", "applied"),
    ),
    "projects.search": Capability(
        "Projects",
        {"text": str, "id": int},
        ("id", "name", "customer", "description", "start", "end"),
    ),
    # Not of a business system, and never offered to an agent: only the chat asks
    # it, with what the person typed (src/core/web_search.py).
    "web.search": Capability(
        "Pages of the web",
        {"text": str},
        ("title", "address", "about"),
    ),
    "data.views.list": Capability(
        "Which figures there are: the open views of a database and their columns",
        {"text": str},
        ("view", "about", "columns"),
    ),
    "data.views.query": Capability(
        "Figures from one open view of a database, whose names and columns the list"
        " of open views has",
        {"view": str, "columns": list, "filters": list, "group_by": list}
        | {"aggregates": list, "sort": list},
        (),
        {
            "view": _TEXT | {"description": "a name from the list of open views"},
            "columns": _NAMES
            | {"description": "with aggregates, only columns of group_by"},
            "filters": _things(
                "all of them must be true",
                column=_TEXT,
                op={"type": "string", "enum": _OPS},
                value=_VALUE,
            ),
            "group_by": _NAMES | {"description": "only with aggregates"},
            "aggregates": _things(
                "in the answer they are aggregate_0, aggregate_1 and so on",
                function={
                    "type": "string",
                    "enum": ["count", "sum", "avg", "min", "max"],
                },
                column=_TEXT,
            ),
            "sort": {
                "type": "array",
                "description": "by a column, or by the number of an aggregate, from 0",
                "items": {
                    "type": "object",
                    "properties": {
                        "column": _TEXT,
                        "aggregate": {"type": "integer"},
                        "descending": {"type": "boolean"},
                    },
                    "required": ["descending"],
                    "additionalProperties": False,
                },
            },
        },
    ),
}


@dataclass(frozen=True)
class Change:
    about: str
    takes: dict[str, type]
    needs: tuple[str, ...]
    long: tuple[str, ...] = ()  # texts of up to MAX_FIELD characters


CHANGES: dict[str, Change] = {
    "crm.leads.create": Change(
        "Add a lead",
        {"name": str, "company": str, "contact": str, "email": str, "phone": str}
        | {"description": str},
        needs=("name",),
        long=("description",),
    ),
    "crm.leads.update": Change(
        "Change a lead",
        {"id": int, "name": str, "expected_revenue": float, "deadline": dt.date},
        needs=("id",),
    ),
    "projects.tasks.create": Change(
        "Add a task to a project",
        {"project_id": int, "name": str, "description": str, "deadline": dt.date},
        needs=("project_id", "name"),
        long=("description",),
    ),
}
MOST_MONEY = 10**12


def wanted(name: Any, args: Any) -> dict:
    """The arguments of a change, checked. Nothing is cut or left out: a person
    approves exactly what is sent."""
    known = CHANGES.get(name) if isinstance(name, str) else None
    if known is None:
        raise ConnectorError("invalid", "there is no such change")
    if not isinstance(args, dict):
        raise ConnectorError("invalid", "the arguments must be an object")
    unknown = set(args) - set(known.takes)
    if unknown:
        raise ConnectorError("invalid", f"{name} doesn't take {sorted(unknown)[0]!r}")
    checked = {}
    for key, kind in known.takes.items():
        value = args.get(key)
        if isinstance(value, str) and kind in (str, dt.date):
            value = value.strip() or None
        if value is None:
            if key in known.needs:
                raise ConnectorError("invalid", f"{key} is missing")
            continue
        if kind is dt.date:
            try:
                value = dt.date.fromisoformat(value).isoformat()
            except (TypeError, ValueError):
                raise ConnectorError(
                    "invalid", f"{key} must be a day such as 2027-01-31"
                ) from None
        elif kind is float:
            if type(value) not in (int, float) or not 0 <= value < MOST_MONEY:
                raise ConnectorError("invalid", f"{key} must be a number from 0")
        elif type(value) is not kind:
            raise ConnectorError("invalid", f"{key} must be {kind.__name__}")
        elif kind is str:
            most = MAX_FIELD if key in known.long else MAX_TEXT
            if len(value) > most or "\0" in value:
                raise ConnectorError("invalid", f"{key}: up to {most} characters")
            if "\n" in value and key not in known.long:
                raise ConnectorError("invalid", f"{key} must be one line")
        elif not 0 < value < 2**53:
            raise ConnectorError("invalid", f"{key} must be a positive number")
        checked[key] = value
    if set(checked) <= {"id"}:
        raise ConnectorError("invalid", "it names nothing to change")
    return checked


def arguments(name: Any, args: Any) -> dict:
    """The arguments of a call, checked. limit is always there."""
    known = CAPABILITIES.get(name) if isinstance(name, str) else None
    if known is None:
        raise ConnectorError("invalid", "there is no such capability")
    if not isinstance(args, dict):
        raise ConnectorError("invalid", "the arguments must be an object")
    unknown = set(args) - set(known.takes) - {"limit"}
    if unknown:
        raise ConnectorError("invalid", f"{name} doesn't take {sorted(unknown)[0]!r}")
    limit = args.get("limit", 20)
    if type(limit) is not int or not 1 <= limit <= MAX_ROWS:
        raise ConnectorError("invalid", f"limit must be 1 to {MAX_ROWS}")
    checked = {"limit": limit}
    for key, kind in known.takes.items():
        value = args.get(key)
        if value is None:
            continue
        if type(value) is not kind:
            raise ConnectorError("invalid", f"{key} must be {kind.__name__}")
        if kind is str:
            value = value.strip()
            if len(value) > MAX_TEXT or "\0" in value:
                raise ConnectorError("invalid", f"{key}: up to {MAX_TEXT} characters")
            if not value:
                continue
        if kind is list and len(value) > MAX_LIST:
            raise ConnectorError("invalid", f"{key}: up to {MAX_LIST} entries")
        if kind is int and not 0 < value < 2**53:
            raise ConnectorError("invalid", f"{key} must be a positive number")
        checked[key] = value
    return checked


def row(name: str, found: dict) -> dict:
    """One result with exactly the fields of the capability."""
    out = {}
    for key in CAPABILITIES[name].returns:
        value = found.get(key)
        if isinstance(value, str):
            value = value.strip()[:MAX_FIELD] or None
        out[key] = value
    return out
