#!/bin/bash
# =============================================================================
# FILE: scripts/update-gate.sh
# =============================================================================
# PURPOSE:
#   Whether this installation works: every check of verify-deployment.sh, and
#   one answer of the model. The updater asks before an update and after it,
#   and goes back to the previous version when the answer is no (ADR-041).
#
#   Changes nothing. The question to the model is always the same one and is
#   not kept.
#
# EXITS:   0 - it works     1 - it doesn't; the output says what
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if ! checks="$(bash "$SCRIPT_DIR/verify-deployment.sh" 2>&1)"; then
    # The failed checks are enough: the updater keeps this text.
    grep -A1 '✗' <<< "$checks" >&2 || printf '%s\n' "$checks" >&2
    exit 1
fi

# Without models of its own, other computers answer: nothing to ask here.
if ! modules="$(python3 "$SCRIPT_DIR/modules.py" profiles)"; then
    echo "Which modules are on can't be read (nettrades modules)." >&2
    exit 1
fi
if [[ ",$modules," != *,models,* ]]; then
    echo "All checks passed. The models are on other computers."
    exit 0
fi

# The engine has to load the model first, which takes a while after a start:
# curl then gets 503, and the updater asks again.
if ! answer="$(bash "$SCRIPT_DIR/compose.sh" exec -T llama-cpp         curl -fsS --max-time 120 http://127.0.0.1:8080/v1/chat/completions         -H 'Content-Type: application/json'         -d '{"max_tokens":1,"messages":[{"role":"user","content":"Say yes."}]}' 2>&1)"     || [[ "$answer" != *'"choices"'* ]]; then
    echo "The model doesn't answer: ${answer:0:300}" >&2
    exit 1
fi
echo "All checks passed, and the model answers."
