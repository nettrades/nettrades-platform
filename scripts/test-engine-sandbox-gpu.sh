#!/usr/bin/env bash
# =============================================================================
# FILE: scripts/test-engine-sandbox-gpu.sh
# PURPOSE:
#   Shows that the NODE's inference engine still finds and uses the GPU when
#   it runs with reduced rights (issue #190, Linux Landlock).
#
#   It starts the NODE daemon (nettrades-node) on a spare loopback port,
#   with its own temporary data folder, loads one model, asks for a short
#   answer, and then checks:
#     1. /health reports engine_sandbox = full or partial;
#     2. the llama-server process went through sandbox-exec (no_new_privs
#        is set, which only sandbox-exec does; at the full level its socket
#        filter is on too);
#     3. the GPU is used: the vendor tool lists the engine's process ID with
#        GPU memory (nvidia-smi on NVIDIA, amd-smi or rocm-smi on AMD).
#   The daemon and the engine are stopped at the end, and the temporary
#   folder removed. Nothing secret is printed: the daemon's token stays in a
#   private file in the temporary folder.
#
# USAGE:
#   scripts/test-engine-sandbox-gpu.sh --node PATH --server-bin PATH --model FILE.gguf
#   --model must be on the same file system as $HOME (the model is linked,
#   not copied, into the temporary models folder), or it is copied.
#
#   Exit 0: all three checks passed. Exit 1: one failed (the reason is
#   printed). Exit 2: wrong usage or a missing tool.
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================

set -euo pipefail

usage() { sed -n '/^# USAGE:/,/^# SPDX/p' "$0" | sed '$d; s/^# \{0,1\}//'; exit 2; }

NODE_BIN="" SERVER="" MODEL=""
while [[ $# -gt 0 ]]; do
    case "$1" in
        --node) NODE_BIN="${2:-}"; shift ;;
        --server-bin) SERVER="${2:-}"; shift ;;
        --model) MODEL="${2:-}"; shift ;;
        -h|--help) usage ;;
        *) echo "unknown option: $1" >&2; usage ;;
    esac
    shift
done
[[ -x "$NODE_BIN" && -x "$SERVER" && -f "$MODEL" ]] || usage
for t in curl python3; do
    command -v "$t" >/dev/null || { echo "$t is required" >&2; exit 2; }
done

fail() { echo "FAIL: $*"; exit 1; }

WORK="$(mktemp -d "$HOME/.cache/nt-sandbox-gpu.XXXXXX" 2>/dev/null || mktemp -d)"
chmod 700 "$WORK"
DAEMON_PID=""
cleanup() {
    [[ -n "$DAEMON_PID" ]] && kill "$DAEMON_PID" 2>/dev/null && wait "$DAEMON_PID" 2>/dev/null
    rm -rf "$WORK"
}
trap cleanup EXIT

mkdir -p "$WORK/models"
NAME="$(basename "$MODEL")"
ln "$MODEL" "$WORK/models/$NAME" 2>/dev/null || cp "$MODEL" "$WORK/models/$NAME"

PORT="$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])')"
BASE="http://127.0.0.1:$PORT"
"$NODE_BIN" run --addr "127.0.0.1:$PORT" --data-dir "$WORK" --token-file "$WORK/token" \
    --server-bin "$SERVER" > "$WORK/daemon.log" 2>&1 &
DAEMON_PID=$!

for _ in $(seq 1 50); do
    curl -fsS "$BASE/health" >/dev/null 2>&1 && break
    sleep 0.2
done
curl -fsS "$BASE/health" >/dev/null 2>&1 || fail "the daemon did not start: $(tail -5 "$WORK/daemon.log")"

# The token goes to curl in a config file on standard input, never on its
# command line.
ask() {
    printf 'header = "Authorization: Bearer %s"\n' "$(cat "$WORK/token")" \
        | curl -fsS --config - -m 300 -H 'Content-Type: application/json' "$@"
}
BODY="$(python3 -c 'import json,sys; print(json.dumps({"model": sys.argv[1], "max_tokens": 16, "messages": [{"role": "user", "content": "Say hello."}]}))' "$NAME")"
ANSWER="$(ask -d "$BODY" "$BASE/v1/chat/completions")" || fail "the model did not answer: $(tail -5 "$WORK/daemon.log")"
TOKENS="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["usage"]["completion_tokens"])' "$ANSWER")"
echo "model answered: $TOKENS tokens"

HEALTH="$(curl -fsS "$BASE/health")"
LEVEL="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1]).get("engine_sandbox",""))' "$HEALTH")"
ENGINE_PID="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["engine"]["pid"])' "$HEALTH")"
echo "engine_sandbox: $LEVEL"
echo "engine pid: $ENGINE_PID ($(readlink "/proc/$ENGINE_PID/exe"))"

# 1. The level.
[[ "$LEVEL" == full || "$LEVEL" == partial ]] || fail "engine_sandbox is '$LEVEL': this kernel can't confine the engine"
# 2. The engine went through sandbox-exec.
grep -q $'^NoNewPrivs:\t1' "/proc/$ENGINE_PID/status" || fail "the engine is not running under sandbox-exec"
if [[ "$LEVEL" == full ]]; then
    grep -q $'^Seccomp:\t2' "/proc/$ENGINE_PID/status" || fail "the engine has no socket filter"
    echo "engine confined: no_new_privs set, socket filter on"
else
    echo "engine confined: no_new_privs set"
fi

# 3. The GPU is used by that process.
used=""
if command -v nvidia-smi >/dev/null; then
    nvidia-smi --query-compute-apps=pid,used_memory --format=csv,noheader
    used="$(nvidia-smi --query-compute-apps=pid,used_memory --format=csv,noheader \
        | awk -F', ' -v p="$ENGINE_PID" '$1 == p {print $2}')"
elif command -v amd-smi >/dev/null; then
    amd-smi process 2>/dev/null | tee "$WORK/amd.txt"
    grep -qw "$ENGINE_PID" "$WORK/amd.txt" && used="listed by amd-smi"
elif command -v rocm-smi >/dev/null; then
    rocm-smi --showpids 2>/dev/null | tee "$WORK/amd.txt"
    grep -qw "$ENGINE_PID" "$WORK/amd.txt" && used="listed by rocm-smi"
else
    fail "no nvidia-smi, amd-smi or rocm-smi: can't show the GPU is used"
fi
[[ -n "$used" ]] || fail "the GPU tool does not list the engine (pid $ENGINE_PID): it ran on the CPU"
echo "engine on the GPU: $used"
echo "PASS"
