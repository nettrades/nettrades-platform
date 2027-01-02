# =============================================================================
# FILE: nettrades-connectors/gateway/steps.py
# PURPOSE:
#   How far a connection to another system came (#891). Each way there is the
#   same walk: its name, its address, the port, the encryption, the
#   certificate, an answer, the sign-in, the rights. The first step that fails
#   is the answer, and the later ones are not known.
#
#   The step goes beside the kind of an error (errors.py), as a word of STEPS
#   and never with a text of the system or of a library. What people read about
#   it is in the Coordinator: src/core/connection_steps.py.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import socket
import ssl
from typing import Iterator

# In the order of the walk.
STEPS = (
    "name",
    "address",
    "port",
    "encryption",
    "certificate",
    "answer",
    "sign_in",
    "rights",
)


def _all(error: BaseException) -> Iterator[BaseException]:
    """The error with everything that it came from. Libraries wrap the cause
    two or three times, and when a name has several addresses, there is one
    error for each of them."""
    seen, waiting = set(), [error]
    while waiting:
        e = waiting.pop(0)
        if e is None or id(e) in seen:
            continue
        seen.add(id(e))
        yield e
        waiting += [e.__cause__, e.__context__, *getattr(e, "exceptions", ())]


def _step(e: BaseException) -> str:
    # The order matters: each of them is also an OSError.
    if isinstance(e, ssl.SSLCertVerificationError):
        return "certificate"
    if isinstance(e, ssl.SSLError):
        return "encryption"
    if isinstance(e, socket.gaierror):
        return "name"
    if isinstance(e, ConnectionRefusedError):
        return "port"
    return ""


def of(error: BaseException) -> str:
    """Where opening a connection ended. With several addresses, the one that
    came furthest counts. What isn't known by its type didn't get an answer
    from the address: a time-out, no route."""
    found = [step for e in _all(error) if (step := _step(e))]
    return max(found, key=STEPS.index, default="address")
