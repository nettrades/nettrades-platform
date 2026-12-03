# -*- coding: utf-8 -*-
"""Safe SOQL / Salesforce REST construction.

The connector used to build queries with f-strings, e.g.
``f"{field} = '{value}'"``.  Values arrive from LLM tool calls, so a prompt
injection (or a customer name like ``x' OR Name != '``) could rewrite the
query.  Everything interpolated now passes through one of the functions here.

Rules
-----
* Identifiers (sObject, field, relationship paths) must match a strict regex.
* String literals are escaped per the SOQL spec (backslash escapes).
* LIKE patterns additionally escape ``%`` and ``_``.
* Unsupported domain elements raise ``ValueError``.  They were previously
  dropped silently, which *widens* results (``['|', a, b]`` became ``a AND b``
  and an unknown operator removed the filter entirely).
* limit/offset are coerced to bounded ints; ORDER BY is validated.
"""

import re
from datetime import date, datetime
from typing import Any, Iterable, List, Optional, Sequence

_IDENT = re.compile(r"^[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*){0,4}$")
_SF_ID = re.compile(r"^[A-Za-z0-9]{15}(?:[A-Za-z0-9]{3})?$")
_ORDER_ITEM = re.compile(
    r"^[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*){0,4}"
    r"(?:\s+(?:ASC|DESC))?(?:\s+NULLS\s+(?:FIRST|LAST))?$", re.IGNORECASE)

MAX_LIMIT = 2000
_ESCAPES = {"\\": "\\\\", "'": "\\'", '"': '\\"', "\n": "\\n", "\r": "\\r",
            "\t": "\\t", "\b": "\\b", "\f": "\\f"}

_SCALAR_OPS = {"=": "=", "!=": "!=", "<": "<", ">": ">", "<=": "<=", ">=": ">="}


def quote_ident(name: Any) -> str:
    if not isinstance(name, str) or not _IDENT.match(name):
        raise ValueError(f"invalid Salesforce identifier: {name!r}")
    return name


def validate_id(record_id: Any) -> str:
    if not isinstance(record_id, str) or not _SF_ID.match(record_id):
        raise ValueError(f"invalid Salesforce record id: {record_id!r}")
    return record_id


def _escape(text: str) -> str:
    return "".join(_ESCAPES.get(ch, ch) for ch in text)


def quote_literal(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        if value != value or value in (float("inf"), float("-inf")):
            raise ValueError("non-finite number")
        return repr(value)
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%dT%H:%M:%SZ")  # unquoted datetime literal
    if isinstance(value, date):
        return value.isoformat()                      # unquoted date literal
    if isinstance(value, str):
        return f"'{_escape(value)}'"
    raise ValueError(f"unsupported literal type: {type(value).__name__}")


def _like_literal(value: Any) -> str:
    """'%<escaped>%' where the user's own % and _ are literal characters."""
    text = _escape(str(value)).replace("%", "\\%").replace("_", "\\_")
    return f"'%{text}%'"


def build_condition(condition: Sequence[Any]) -> str:
    if isinstance(condition, str) or len(condition) != 3:
        raise ValueError(f"unsupported domain element: {condition!r}")
    field, op, value = condition
    field = quote_ident(field)
    op = op.lower() if isinstance(op, str) else op
    if op in _SCALAR_OPS:
        return f"{field} {_SCALAR_OPS[op]} {quote_literal(value)}"
    if op in ("like", "ilike"):
        return f"{field} LIKE {_like_literal(value)}"
    if op in ("in", "not in"):
        if not isinstance(value, (list, tuple, set)) or not value:
            raise ValueError(f"'{op}' requires a non-empty list")
        items = ", ".join(quote_literal(v) for v in value)
        return f"{field} {'NOT IN' if op == 'not in' else 'IN'} ({items})"
    raise ValueError(f"unsupported operator: {op!r}")


def build_where(domain: Iterable[Any]) -> str:
    clauses: List[str] = [build_condition(c) for c in (domain or [])]
    return " WHERE " + " AND ".join(clauses) if clauses else ""


def validate_order(order: str) -> str:
    items = [i.strip() for i in order.split(",")]
    if not items or not all(_ORDER_ITEM.match(i) for i in items):
        raise ValueError(f"invalid ORDER BY: {order!r}")
    return ", ".join(items)


def build_query(model: str, fields: Optional[Sequence[str]], domain: Iterable[Any],
                limit: Optional[int] = None, offset: Optional[int] = None,
                order: Optional[str] = None) -> str:
    select = ", ".join(quote_ident(f) for f in (fields or ["Id", "Name"]))
    soql = f"SELECT {select} FROM {quote_ident(model)}{build_where(domain)}"
    if order:
        soql += f" ORDER BY {validate_order(order)}"
    if limit is not None:
        soql += f" LIMIT {max(1, min(int(limit), MAX_LIMIT))}"
    if offset is not None:
        soql += f" OFFSET {max(0, min(int(offset), 2000))}"
    return soql
