# =============================================================================
# FILE: nettrades-connectors/gateway/errors.py
# PURPOSE:
#   The one error model of all connectors (ADR-043). Whatever a business
#   system says, a caller of the gateway gets one of these:
#
#     {"error": {"kind": "busy", "message": "...", "retry_after": 30}}
#
#   Beside the kind, "step" can say how far the connection came (steps.py).
#
#   The message is for a person. It never holds a credential, nor the text or
#   the trace that the other system sent: those can hold data that the caller
#   may not see.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

from typing import Optional

from .steps import STEPS

# kind: the HTTP status of the gateway's answer
KINDS = {
    "invalid": 422,  # the question is not one that the gateway knows
    "not_connected": 404,  # there is no such connection
    "not_allowed": 403,  # the administrator hasn't switched this on
    "refused": 502,  # the business system refuses the credential or the right
    "not_there": 502,  # it hasn't got this function (an app isn't installed)
    "unreachable": 503,  # no connection, or no answer in time
    "busy": 503,  # too many requests; ask again after retry_after seconds
    "bad_answer": 502,  # it answered something that isn't an answer
    "changed": 409,  # the record isn't any more as the person saw it
    "unknown": 502,  # a change was sent, and nobody knows what became of it
    "unavailable": 503,  # the gateway itself can't work (no credential store)
}


class ConnectorError(Exception):
    def __init__(
        self,
        kind: str,
        message: str,
        *,
        retry_after: Optional[int] = None,
        step: str = "",
    ):
        assert kind in KINDS and (not step or step in STEPS)
        super().__init__(message)
        self.kind = kind
        # An answer that isn't one came over a connection that works.
        self.step = step or ("answer" if kind == "bad_answer" else "")
        self.retry_after = retry_after

    @property
    def status(self) -> int:
        return KINDS[self.kind]

    def body(self) -> dict:
        error = {"kind": self.kind, "message": str(self)}
        if self.retry_after is not None:
            error["retry_after"] = self.retry_after
        if self.step:
            error["step"] = self.step
        return {"error": error}
