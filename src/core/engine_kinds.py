# =============================================================================
# FILE: src/core/engine_kinds.py
# PURPOSE:
#   What each kind of engine can do with models, in words for the
#   administrator who decides which model answers (#437). GET
#   /inference/engines gives it out together with the engines, so every
#   screen that shows the choice says the same about it.
#
#   The technology sets the limits of the choice:
#     - An engine answers with the models it has loaded. Neither the AI Router
#       nor any engine here loads another model because a request asks for it.
#     - llama.cpp, vLLM and SGLang load one model per engine. A choice between
#       models needs an engine for each of them; NVIDIA Dynamo puts several
#       such engines behind one address.
#     - The computers of an RPC cluster hold one model between them, so nobody
#       chooses another one for a single request or a single computer.
#
#   Which engine is of which kind: inference_providers.KINDS for the
#   registered ones, and here also the three that belong to the Coordinator.
#   The sources are in docs/developer/model-rules.md.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
from __future__ import annotations

from dataclasses import asdict, dataclass

ONE, SEVERAL = "one", "several"


@dataclass(frozen=True)
class Kind:
    name: str  # what the screens call it
    models: str  # ONE or SEVERAL at a time
    change: str  # how it gets another model, and what that costs
    limits: tuple[str, ...]  # what else to know before choosing


KINDS: dict[str, Kind] = {
    "local": Kind(
        name="llama.cpp, one engine on one computer",
        models=ONE,
        change="It is started again with another model. Nobody gets an answer"
        " from it meanwhile.",
        limits=(
            "The model has to fit into the memory of one computer.",
            "It answers a few requests at once; the others wait.",
        ),
    ),
    "cluster": Kind(
        name="llama.cpp RPC cluster, one model split across several computers",
        models=ONE,
        change="An administrator chooses the model, and the cluster starts again"
        " with it. Nobody gets an answer from it until every computer has loaded"
        " its part.",
        limits=(
            "It makes a larger model possible, not faster answers: the computers"
            " work one after the other.",
            "It answers a few requests at once; the others wait.",
            "When one of its computers leaves, the answers that are being written"
            " are lost, and the model is loaded again.",
            "Its computers have little or no memory left for models of their own.",
        ),
    ),
    "computers": Kind(
        name="the organisation's computers, each with a whole model of its own",
        models=SEVERAL,
        change="Whoever uses a computer loads another model there. Nobody else"
        " is asked to wait for that.",
        limits=(
            "A computer answers one question of other people at a time, and none"
            " while its own person uses the model or has paused it.",
            "The model has to be one of the Coordinator's, and to fit into the"
            " memory of one computer.",
            "Whoever manages a computer could read what it answers, so an"
            " administrator allows it for each one.",
        ),
    ),
    "vllm": Kind(
        name="vLLM",
        models=ONE,
        change="It is started again with another model, in the data centre."
        " Several of them, each with its own model, run side by side.",
        limits=(
            "It is made for many requests at once.",
            "Adapted versions (LoRA) of its model can be loaded next to it.",
        ),
    ),
    "sglang": Kind(
        name="SGLang",
        models=ONE,
        change="It is started again with another model, in the data centre."
        " Several of them, each with its own model, run side by side.",
        limits=(
            "It is made for many requests at once.",
            "Adapted versions (LoRA) of its model can be loaded next to it.",
        ),
    ),
    "dynamo": Kind(
        name="NVIDIA Dynamo",
        models=SEVERAL,
        change="Workers with another model are added in the data centre; the"
        " others go on meanwhile.",
        limits=(
            "Each worker holds one model. Dynamo chooses the worker for a"
            " request; the model was chosen before.",
            "It is made for many requests at once.",
        ),
    ),
    "openai-compatible": Kind(
        name="another engine with OpenAI's API",
        models=SEVERAL,
        change="That depends on the engine. It gets requests only for the"
        " models that it was registered with.",
        limits=(),
    ),
}


def public() -> dict[str, dict]:
    """All kinds, for the API."""
    return {k: asdict(v) | {"limits": list(v.limits)} for k, v in KINDS.items()}
