#!/bin/bash
# =============================================================================
# FILE: scripts/testing/try-coordinator-release.sh
# PURPOSE:
#   Make a Coordinator release as .github/workflows/coordinator-release.yml
#   does, for one kind of processor and with a registry on this computer.
#   Nothing leaves the computer, and nothing is installed.
#
#   Usage:  try-coordinator-release.sh amd64|arm64 [IMAGE...]
#
#   With names of images only those are built, which is quicker. Without them
#   every image is built, the release is described and signed with a key that is
#   thrown away, the updater from the release checks it, and each image is
#   downloaded by its digest and started.
#
#   It works in a copy of the commit, so commit first. Needs Docker, Go and
#   python3 with PyYAML. All images need about 15 GB on the disk; what this
#   script made is removed at the end.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
set -euo pipefail

arch="${1:?usage: try-coordinator-release.sh amd64|arm64 [IMAGE...]}"
shift
repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
work="$(mktemp -d)"
registry=nt-try-registry-$$
builder=nt-try-builder-$$

clean() {
    docker buildx rm "$builder" >/dev/null 2>&1 || true
    docker rm -fv "$registry" >/dev/null 2>&1 || true
    rm -rf "$work"
}
trap clean EXIT

git clone --quiet --no-hardlinks "$repo" "$work/copy"
cd "$work/copy"

docker run -d --name "$registry" -p 127.0.0.1::5000 \
    registry:3@sha256:b16f50434f3fc0f545c4b340b166b0d80f229c027859729bff1407396d006586 >/dev/null
address="localhost:$(docker port "$registry" 5000/tcp | sed 's/.*://')"
# The builder is in the computer's own network, so that it finds the registry.
docker buildx create --name "$builder" --driver docker-container \
    --driver-opt network=host >/dev/null
export BUILDX_BUILDER="$builder"

tool=(python3 scripts/release/coordinator_images.py)
version="$(python3 -c 'import json; print(json.load(open("scripts/release/release.json"))["version"])')"
images=("$@")
if (( ${#images[@]} == 0 )); then
    mapfile -t images < <("${tool[@]}" list | python3 -c 'import json,sys; print(*(i["name"] for i in json.load(sys.stdin)), sep="\n")')
fi

for image in "${images[@]}"; do
    echo "--- $image"
    start=$SECONDS
    "${tool[@]}" build "$image" --arch "$arch" --registry "$address/try" --out "$work/out"
    echo "$((SECONDS - start)) seconds"
done
if (( $# )); then
    echo "Built. Give no names to make the whole release."
    exit 0
fi

echo "--- the release $version"
"${tool[@]}" join --arch "$arch" --registry "$address/try" --version "$version" --out "$work/out"

# A key for this run, in the place of the maintainer's.
openssl genpkey -algorithm ed25519 -out "$work/key"
python3 - "$(openssl pkey -in "$work/key" -pubout)" <<'KEY'
import pathlib, sys
file = pathlib.Path("nettrades-updater/internal/updater/key.go")
before, _, _ = file.read_text().partition("var signingPublicKey = ")
file.write_text(f"{before}var signingPublicKey = `{sys.argv[1]}`\n")
KEY
scripts/release/build-updaters.sh "$work/updaters"
"${tool[@]}" describe --version "$version" --updaters "$work/updaters" --out "$work/out"
scripts/sign-coordinator-release.sh "$work/out/release" "$work/key" >/dev/null
"$work/updaters/$arch" verify "$work/out/release"

python3 -c 'import json,sys; print(*sorted(set(json.load(open(sys.argv[1])).values())), sep="\n")' \
    "$work/out/images.json" > "$work/images"
while read -r image; do
    # Every image is built on Python. Its packages must fit each other on this
    # kind of processor too.
    docker run --rm --platform "linux/$arch" --entrypoint python3 "$image" -m pip check </dev/null
    docker image rm "$image" >/dev/null
done < "$work/images"
echo "The release $version can be made for $arch."
