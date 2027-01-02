# =============================================================================
# FILE: src/core/connection_steps.py
# PURPOSE:
#   What an administrator reads when another system doesn't answer (#891): how
#   far the connection came, what is wrong, and what to do. The Connector
#   Gateway says the step, one word of STEPS
#   (nettrades-connectors/gateway/steps.py); the words for people are here, for
#   every screen.
#
#   Only for administrators, operators and auditors. Somebody who just asks a
#   question hears that the system doesn't answer, and no more.
#
#   The texts are fixed. Nothing that the other system sent is in them.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

from typing import NamedTuple, Optional


class Step(NamedTuple):
    title: str
    wrong: str
    todo: str


# In the order of the walk, as in the gateway.
STEPS = {
    "name": Step(
        "Name",
        "Nothing has this name.",
        "Check how the address is written. A name that only your own network knows"
        " has to be known on the Coordinator's server too.",
    ),
    "address": Step(
        "Address",
        "Nothing answers at this address.",
        "Check whether the system is running, and whether a firewall lets the"
        " Coordinator's server through.",
    ),
    "port": Step(
        "Port",
        "The connection is refused on this port.",
        "Check the port, and whether the service is started there.",
    ),
    "encryption": Step(
        "Encryption",
        "There is no encrypted connection on this port.",
        "Check the port. If it is the right one, switch on TLS in the system:"
        " NETTRADES sends nothing without encryption.",
    ),
    "certificate": Step(
        "Certificate",
        "The certificate isn't trusted.",
        "Use the name that is in the certificate, and look whether it has ended. Does"
        " it come from your organisation? Then enter the certificate of that"
        " authority.",
    ),
    "answer": Step(
        "Answer",
        "The answer doesn't come, or isn't the expected one.",
        "Look whether the system is busy or reports an error itself, and whether the"
        " address belongs to this kind of system.",
    ),
    "sign_in": Step(
        "Sign-in",
        "The account or the key is refused.",
        "Enter the user name and the password or key again. A key can have ended.",
    ),
    "rights": Step(
        "Rights",
        "The account lacks a right, or has one too many.",
        "Change the rights of the account in the other system.",
    ),
}


def known(step: object) -> str:
    """The step, or "" for one that this version doesn't know."""
    return step if isinstance(step, str) and step in STEPS else ""


def problem(step: str) -> Optional[dict]:
    """For the screen: {"step", "wrong", "todo", "steps": [{"title", "result"}]}.
    result is "works", "failed", or "not_known" for what comes after. None when
    nobody knows where it ended."""
    if not known(step):
        return None
    names, walk = list(STEPS), []
    for i, name in enumerate(names):
        at = i - names.index(step)
        result = "works" if at < 0 else "failed" if at == 0 else "not_known"
        walk.append({"title": STEPS[name].title, "result": result})
    return {
        "step": step,
        "wrong": STEPS[step].wrong,
        "todo": STEPS[step].todo,
        "steps": walk,
    }


def explained(message: str, step: str) -> str:
    """The message with what to do, for a form that was not saved."""
    if not known(step):
        return message
    return f"{message}. {STEPS[step].wrong} {STEPS[step].todo}"
