#!/usr/bin/env bash
# =============================================================================
# FILE: scripts/recovery-kit.sh
# =============================================================================
# PURPOSE:
#   Make or open a recovery kit (issue #235): one passphrase-encrypted file
#   with what the Coordinator needs, besides its backup, to start again on a
#   new computer:
#     deploy/docker/secrets/   OpenBao unseal files and service token, the
#                              NODE TLS folders
#     deploy/docker/.env       bootstrap settings, including the backup
#                              repository's password
#   With the kit, a restored backup unseals OpenBao and every enrolled NODE
#   keeps working, with no re-enrolment.
#
# USAGE:
#   scripts/recovery-kit.sh create [--output-dir DIR] [--passphrase-file FILE]
#   scripts/recovery-kit.sh open KIT [--into DIR] [--passphrase-file FILE]
#   scripts/recovery-kit.sh check KIT [--passphrase-file FILE]
#   scripts/recovery-kit.sh info KIT
#
#   create  writes DIR/nettrades-recovery-kit-<time>.ntkit (default DIR:
#           ~/.nettrades/backups), readable by its owner only.
#   open    restores the kit's files into deploy/docker. The current ones
#           are kept as secrets.pre-kit-<time> and .env.pre-kit-<time>.
#           Stop the services first (restore.sh --recovery-kit does).
#           --into DIR puts them into that empty folder instead, and changes
#           nothing of the Coordinator.
#   check   decrypts the kit and checks every entry, writing nothing: a
#           kit and passphrase that pass will open. Test kits with it now
#           and then.
#   info    prints when the kit was made; no passphrase needed.
#
#   create also tells the Coordinator when the kit was made, with the
#   SHA-256 of the kit file, for the administrator screen.
#
#   The passphrase is asked for (twice for create), or read from
#   --passphrase-file. It is never put on a command line or in the
#   environment of a process: it reaches the encryption code as a file in a
#   private temporary folder, removed on exit. It is stored nowhere else.
#   Without it the kit cannot be opened: keep it apart from the kit.
#
#   The encryption is src/core/recovery_kit.py (scrypt, then AES-256-GCM).
#   It runs with this computer's python3 when that has the cryptography
#   package, and otherwise in the Coordinator's image, with the module
#   mounted from this checkout.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
set -euo pipefail
umask 077

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
DOCKER_DIR="$PROJECT_ROOT/deploy/docker"
MODULE="$PROJECT_ROOT/src/core/recovery_kit.py"
KIT_PREFIX="nettrades-recovery-kit-"

die() { echo "recovery-kit: $*" >&2; exit 1; }

# shellcheck source=scripts/lib/key-files.sh
source "$SCRIPT_DIR/lib/key-files.sh"

usage() {
    sed -n 's/^#   scripts\/recovery-kit.sh /  scripts\/recovery-kit.sh /p' "$0"
    exit 2
}

[[ $# -ge 1 ]] || usage
cmd="$1"; shift
kit=""
out_dir="$HOME/.nettrades/backups"
pass_file=""
into=""
case "$cmd" in
    open|check|info)
        [[ $# -ge 1 ]] || usage
        kit="$(cd "$(dirname "$1")" && pwd)/$(basename "$1")"
        shift
        [[ -f "$kit" ]] || die "no kit at $kit"
        ;;
    create) ;;
    *) usage ;;
esac
while [[ $# -gt 0 ]]; do
    case "$1" in
        --output-dir) out_dir="${2:?--output-dir needs a folder}"; shift 2 ;;
        --passphrase-file) pass_file="${2:?--passphrase-file needs a file}"; shift 2 ;;
        --into) into="${2:?--into needs a folder}"; [[ "$cmd" == open ]] || usage; shift 2 ;;
        *) usage ;;
    esac
done

# The private folder the passphrase is written to, removed on exit.
WORK="$(mktemp -d)"
chmod 700 "$WORK"
trap 'rm -rf "$WORK"' EXIT

# run_kit ARGS... runs recovery_kit.py. Paths in ARGS are given as
# /kit-root, /kit-out, /kit-pass/pass and /kit-in/<name>, which are the
# real folders on this computer and the mounts in the container.
KIT_ROOT="" KIT_OUT="" KIT_IN=""
run_kit() {
    if command -v python3 >/dev/null 2>&1 && python3 -c 'import cryptography' 2>/dev/null; then
        local a args=()
        for a in "$@"; do
            a="${a//\/kit-root/$KIT_ROOT}"
            a="${a//\/kit-out/$KIT_OUT}"
            a="${a//\/kit-in/$KIT_IN}"
            a="${a//\/kit-pass/$WORK}"
            args+=("$a")
        done
        python3 "$MODULE" "${args[@]}"
        return
    fi
    local mounts=(-v "$MODULE:/opt/kit/recovery_kit.py:ro" -v "$WORK:/kit-pass:ro")
    [[ -n "$KIT_ROOT" ]] && mounts+=(-v "$KIT_ROOT:/kit-root")
    [[ -n "$KIT_OUT" ]] && mounts+=(-v "$KIT_OUT:/kit-out")
    [[ -n "$KIT_IN" ]] && mounts+=(-v "$KIT_IN:/kit-in:ro")
    (cd "$DOCKER_DIR" && docker compose run --rm --no-deps -T \
        --user "$(id -u):$(id -g)" --entrypoint python "${mounts[@]}" \
        langgraph-server /opt/kit/recovery_kit.py "$@")
}

# read_passphrase [twice]: into $WORK/pass, from --passphrase-file or asked.
read_passphrase() {
    if [[ -n "$pass_file" ]]; then
        [[ -f "$pass_file" ]] || die "no passphrase file at $pass_file"
        cp "$pass_file" "$WORK/pass"
    else
        [[ -t 0 ]] || die "no terminal to ask for the passphrase: use --passphrase-file"
        local p1 p2
        read -rsp "Recovery kit passphrase (12 characters or more): " p1; echo >&2
        if [[ "${1:-}" == twice ]]; then
            read -rsp "The same passphrase again: " p2; echo >&2
            [[ "$p1" == "$p2" ]] || die "the two passphrases differ"
        fi
        printf '%s' "$p1" > "$WORK/pass"
    fi
    chmod 600 "$WORK/pass"
}

case "$cmd" in
    create)
        [[ -d "$DOCKER_DIR/secrets" ]] || die "no key files in $DOCKER_DIR/secrets: nothing to put in a kit"
        members=(--member secrets)
        [[ -f "$DOCKER_DIR/.env" ]] && members+=(--member .env)
        mkdir -p "$out_dir"
        out_dir="$(cd "$out_dir" && pwd)"
        name="${KIT_PREFIX}$(date -u +%Y%m%d_%H%M%S).ntkit"
        read_passphrase twice
        KIT_ROOT="$DOCKER_DIR" KIT_OUT="$out_dir"
        run_kit create --root /kit-root "${members[@]}" \
            --out "/kit-out/$name" --passphrase-file /kit-pass/pass >/dev/null
        chmod 600 "$out_dir/$name"
        echo "Recovery kit written: $out_dir/$name"
        # The administrator screen shows when the last kit was made (#240).
        # The kit is good without that, so a failure is only said.
        nettrades_record_key_files "$DOCKER_DIR" "$out_dir/$name" \
            || echo "The administrator screen doesn't show this kit yet: the database can't be reached. The next backup records it, if the kit is in the backup folder then."
        echo "Keep it apart from the backups (offline, for example), and the passphrase apart from both."
        ;;
    open)
        if [[ -n "$into" ]]; then
            [[ -d "$into" && -z "$(ls -A "$into")" ]] || die "--into needs an empty folder: $into"
            DOCKER_TARGET="$(cd "$into" && pwd)"
        else
            DOCKER_TARGET="$DOCKER_DIR"
        fi
        read_passphrase
        KIT_ROOT="$DOCKER_TARGET" KIT_IN="$(dirname "$kit")"
        stamp="$(date -u +%Y%m%d_%H%M%S)"
        run_kit open --kit "/kit-in/$(basename "$kit")" --root /kit-root \
            --passphrase-file /kit-pass/pass --keep-suffix ".pre-kit-$stamp" >/dev/null
        echo "Recovery kit opened into $DOCKER_TARGET (the previous files, if any: *.pre-kit-$stamp)."
        ;;
    check)
        read_passphrase
        KIT_IN="$(dirname "$kit")"
        run_kit check --kit "/kit-in/$(basename "$kit")" --passphrase-file /kit-pass/pass >/dev/null
        echo "Recovery kit $kit: passphrase right, contents complete."
        ;;
    info)
        KIT_IN="$(dirname "$kit")"
        run_kit info --kit "/kit-in/$(basename "$kit")"
        ;;
esac
