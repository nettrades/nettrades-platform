#!/bin/bash
# =============================================================================
# FILE: scripts/make-update-signing-key.sh
# =============================================================================
# PURPOSE:
#   Make the Ed25519 key pair that signs Linux update metadata (issue #193).
#   Run once, on a maintainer's computer, never in CI.
#
#   Usage:  make-update-signing-key.sh PRIVATE_KEY_FILE
#
#   Writes the private key to PRIVATE_KEY_FILE (mode 600; refuses to replace
#   an existing file) and prints the public key to paste into
#   launcher/update-signing-key.js and, for the Coordinator's updater, into
#   nettrades-updater/internal/updater/key.go. Keep the private key offline, for
#   example on an encrypted USB drive, with a backup: without it no new
#   Linux update can be signed, and Launchers in the field will not install
#   updates signed with a different key.
# =============================================================================
set -euo pipefail

key="${1:?usage: make-update-signing-key.sh PRIVATE_KEY_FILE}"
if [[ -e "$key" ]]; then
    echo "make-update-signing-key: $key exists; not replacing it" >&2
    exit 1
fi
umask 077
openssl genpkey -algorithm ed25519 -out "$key"
chmod 600 "$key"
echo "Private key: $key (keep it offline, with a backup)"
echo "Public key for launcher/update-signing-key.js and nettrades-updater/internal/updater/key.go:"
openssl pkey -in "$key" -pubout
