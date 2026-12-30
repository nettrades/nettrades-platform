#!/bin/sh
# =============================================================================
# FILE: deploy/docker/llama-cpp/start.sh
# PURPOSE:
#   Starts llama-server in the container llama-cpp, so that a model thinks as
#   its maker chose (#618).
#
#   Many models can think before they answer, and most small ones do it only
#   when they are asked to: their makers left it off, because a small model
#   thinks for long and gains little. llama-server switches it on for every
#   model that has the switch. On a server without a graphics card a person then
#   waits for minutes. A request can still ask for it (enable_thinking).
#
#   The chat template is at the beginning of the model's file. The patterns are
#   those of thinksWhenAsked in nettrades-node/internal/gguf/gguf.go, and
#   src/core/tests/test_llama_cpp_start.py compares the two.
#
# USAGE:   start.sh ARGUMENTS OF LLAMA-SERVER, with the file in $LLAMA_SERVER_MODEL
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
ASKED='enable_thinking[[:space:]]+is[[:space:]]+true|enable_thinking[[:space:]]*\|[[:space:]]*default\([[:space:]]*[fF]alse'

if [ -r "$LLAMA_SERVER_MODEL" ] &&
    [ "$(head -c 67108864 "$LLAMA_SERVER_MODEL" | grep -acE "$ASKED")" != 0 ]; then
    echo "This model thinks only when a request asks for it."
    set -- "$@" --reasoning off
fi
exec "${LLAMA_SERVER:-/app/llama-server}" "$@"
