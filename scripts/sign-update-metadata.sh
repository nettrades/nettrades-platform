#!/bin/bash
# =============================================================================
# FILE: scripts/sign-update-metadata.sh
# =============================================================================
# PURPOSE:
#   Sign a draft release before publishing it: the Linux update metadata
#   (issue #193) and, when the draft has one, the Coordinator's release (#11). Run on the maintainer's computer that holds the key.
#
#   Usage:  sign-update-metadata.sh TAG PRIVATE_KEY_FILE
#           sign-update-metadata.sh --local FILE.yml PRIVATE_KEY_FILE
#
#   For each latest-linux*.yml in the draft release TAG: download it, sign
#   its version and SHA-512 hashes (signed_text) with Ed25519, check the
#   signature with the public key, and upload FILE.yml.sig next to it.
#   --local signs one file on disk instead (for tests).
#
#   coordinator-release.json is signed by sign-coordinator-release.sh, once
#   its key is the one that the updater in this release accepts.
#
#   The staged rollout percentage is not signed, so rollout.yml can change
#   it later. Any change to the version or hashes needs a new signature.
#   Then publish the release on GitHub.
# =============================================================================
set -euo pipefail

# The text the Launcher checks (launcher/update-signature.js signedText):
# a fixed first line, the version, then each distinct sha512 in byte order.
# Only these are signed, so rollout.yml can change stagingPercentage on the
# published release without a new signature.
signed_text() {
    local yml="$1" version hashes h
    version="$(sed -nE "s/^version:[[:space:]]*[\"']?([^\"'[:space:]]+)[\"']?[[:space:]]*\$/\\1/p" "$yml" | tail -1)"
    hashes="$(sed -nE "s/^[[:space:]]*(-[[:space:]]+)?sha512:[[:space:]]*[\"']?([A-Za-z0-9+\\/=]+)[\"']?[[:space:]]*\$/\\2/p" "$yml" | LC_ALL=C sort -u)"
    if [[ -z "$version" || -z "$hashes" ]]; then
        echo "sign-update-metadata: $(basename "$yml") has no version or no sha512" >&2
        return 1
    fi
    printf 'nettrades-linux-update-v1\nversion: %s\n' "$version"
    while IFS= read -r h; do printf 'sha512: %s\n' "$h"; done <<< "$hashes"
}

sign_one() {
    local yml="$1" key="$2"
    local sig="$yml.sig" text raw pub
    text="$(mktemp)"; raw="$(mktemp)"; pub="$(mktemp)"
    trap 'rm -f "$text" "$raw" "$pub"' RETURN
    signed_text "$yml" > "$text"
    openssl pkeyutl -sign -rawin -inkey "$key" -in "$text" -out "$raw"
    base64 -w0 < "$raw" > "$sig"
    echo >> "$sig"
    # Check it the way the Launcher will, before anything is uploaded.
    openssl pkey -in "$key" -pubout -out "$pub"
    openssl pkeyutl -verify -rawin -pubin -inkey "$pub" -in "$text" -sigfile "$raw" >/dev/null
    echo "signed $(basename "$yml"):"
    sed 's/^/    /' "$text"
}

if [[ "${1:-}" == "--local" ]]; then
    sign_one "${2:?FILE.yml}" "${3:?PRIVATE_KEY_FILE}"
    exit 0
fi

tag="${1:?usage: sign-update-metadata.sh TAG PRIVATE_KEY_FILE}"
key="${2:?usage: sign-update-metadata.sh TAG PRIVATE_KEY_FILE}"
repo="nettrades/nettrades-platform"

if [[ "$(gh release view "$tag" --repo "$repo" --json isDraft --jq .isDraft)" != true ]]; then
    echo "sign-update-metadata: $tag is not a draft; sign before publishing" >&2
    exit 1
fi
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
gh release download "$tag" --repo "$repo" --pattern 'latest-linux*.yml' --dir "$work"
shopt -s nullglob
files=("$work"/latest-linux*.yml)
if [[ ${#files[@]} -eq 0 ]]; then
    echo "sign-update-metadata: $tag has no latest-linux*.yml" >&2
    exit 1
fi
for yml in "${files[@]}"; do
    echo "--- $(basename "$yml")"
    grep -E '^(version|path|sha512|stagingPercentage):' "$yml"
    sign_one "$yml" "$key"
    gh release upload "$tag" "$yml.sig" --repo "$repo" --clobber
done

# The Coordinator's release: one signature covers the bundle and every image.
if [[ "$(gh release view "$tag" --repo "$repo" --json assets --jq '[.assets[].name] | index("coordinator-release.json") != null')" == true ]]; then
    here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
    public="$(openssl pkey -in "$key" -pubout | sed -n 2p)"
    if ! grep -qF -- "$public" "$here/../nettrades-updater/internal/updater/key.go"; then
        echo "sign-update-metadata: nettrades-updater/internal/updater/key.go has the public half of another key, so no Coordinator would install this release" >&2
        exit 1
    fi
    gh release download "$tag" --repo "$repo" --pattern coordinator-release.json --dir "$work"
    "$here/sign-coordinator-release.sh" "$work" "$key"
    gh release upload "$tag" "$work/coordinator-release.json.sig" --repo "$repo" --clobber
else
    echo "The draft has no files for the Coordinator."
fi
echo "Signed. Review the draft, then publish it."
