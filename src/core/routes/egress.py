# -*- coding: utf-8 -*-
# FILE: src/core/routes/egress.py
"""What has left the organisation's own computers (#623). egress.py does the work.

  GET /egress?days=30         the operational mode, and the targets of the last
                              days: where to, what for, which data class, how
                              often and how much. Those outside come first
  GET /egress/export?days=30  the same for each day, as a CSV file

For administrators and auditors. Neither says who asked, or what was in it.
"""

import csv
import io

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse

import egress
from identity import access as identity_access
from routes._shared import infra_pool

router = APIRouter(prefix="/egress", tags=["egress"])

_reader = identity_access.require_principal("admin", "auditor")

COLUMNS = (
    "day",
    "destination",
    "place",
    "purpose",
    "data_class",
    "requests",
    "failed",
    "bytes_sent",
    "bytes_received",
)


@router.get("", dependencies=[Depends(_reader)])
async def read_egress(
    request: Request, days: int = Query(30, ge=1, le=egress.MAX_DAYS)
):
    return await egress.overview(infra_pool(request), days)


@router.get(
    "/export", dependencies=[Depends(_reader)], response_class=StreamingResponse
)
async def export_egress(
    request: Request, days: int = Query(30, ge=1, le=egress.MAX_DAYS)
):
    rows = egress.by_day(infra_pool(request), days)
    # The first row is read before the answer begins, so that an error is one.
    first = await anext(rows, None)

    async def lines():
        out = io.StringIO()
        writer = csv.DictWriter(out, COLUMNS)
        writer.writeheader()
        if first is not None:
            writer.writerow(first)
        async for row in rows:
            writer.writerow(row)
            if out.tell() > 65536:
                yield out.getvalue()
                out.seek(0)
                out.truncate()
        yield out.getvalue()

    return StreamingResponse(
        lines(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="egress-{days}d.csv"'},
    )
