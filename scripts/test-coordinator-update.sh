#!/bin/bash
# =============================================================================
# FILE: scripts/test-coordinator-update.sh
# =============================================================================
# PURPOSE:
#   Updates of a small installation with the real updater, real Docker and
#   real signed releases (#11, ADR-041). In a temporary folder it makes
#
#     - a registry on this computer, and an "api" service with a one-shot
#       "infra-migrate" service before it, the way the Coordinator has them;
#     - releases 1.0.0 to 3.0.0, with scripts/release/coordinator_release.py
#       and scripts/sign-coordinator-release.sh and a key made for this run;
#
#   and then checks: a dry run changes nothing; 1.1.0 is installed; 1.2.0,
#   whose service isn't healthy, goes back to 1.1.0; so does 1.3.0, whose
#   migration fails, and 1.4.0, which is killed half way as in a power cut; a
#   release with another signature is refused; a person can go back;
#   2.0.0 waits until the administrator approves it, and 1.7.0 does not;
#   3.0.0 is approved in the administration, whose program the updater starts
#   in the container.
#   The installation's data stays all the time.
#
#   Needs docker with buildx, go, openssl, git, python3 with yaml. Takes about
#   three minutes and removes everything it made.
#
# USAGE:   scripts/test-coordinator-update.sh
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WORK="$(mktemp -d)"
NAME="nettrades-update-test-$$"
export COMPOSE_PROJECT_NAME="$NAME"
SRC="$WORK/src"; ROOT="$WORK/nettrades"; FEED="$WORK/feed"; STATE="$WORK/state"

cleanup() {
    [[ ! -f "$ROOT/scripts/compose.sh" ]] || bash "$ROOT/scripts/compose.sh" down -v --remove-orphans > /dev/null 2>&1 || true
    docker rm -f "$NAME-registry" > /dev/null 2>&1 || true
    docker images --format '{{.ID}} {{.Repository}}' | awk -v own="localhost:$PORT/" 'index($2, own) == 1 {print $1}' \
        | sort -u | xargs -r docker image rm -f > /dev/null 2>&1 || true
    rm -rf "$WORK"
}
PORT=0
trap cleanup EXIT

step() { printf '\n--- %s\n' "$*"; }
fail() { echo "FAILED: $*" >&2; [[ ! -f "$WORK/log" ]] || tail -40 "$WORK/log" >&2; exit 1; }

step "A registry and a key"
# One download of each; everything after that works without a connection.
docker pull -q busybox:1.37 > /dev/null
docker run -d --name "$NAME-registry" -p 127.0.0.1::5000 registry:3 > /dev/null
PORT="$(docker port "$NAME-registry" 5000/tcp | sed 's/.*://')"
openssl genpkey -algorithm ed25519 -out "$WORK/key.pem"
openssl genpkey -algorithm ed25519 -out "$WORK/other.pem"
PUBLIC="$(openssl pkey -in "$WORK/key.pem" -pubout)"

step "The updater, with this key"
(cd "$REPO/nettrades-updater" && for arch in amd64 arm64; do
    CGO_ENABLED=0 GOARCH=$arch go build -trimpath -o "$WORK/updater-$arch" \
        -ldflags "-X 'github.com/nettrades/nettrades-platform/nettrades-updater/internal/updater.signingPublicKey=$PUBLIC'" .
done)

step "The source of a small platform"
mkdir -p "$SRC/deploy/docker" "$SRC/deploy/systemd" "$SRC/scripts/lib" "$SRC/scripts/release"
cp "$REPO/scripts/compose.sh" "$REPO/scripts/nettrades-updater" "$REPO/scripts/nettrades" "$SRC/scripts/"
cp "$REPO/scripts/lib/compose-gpu.sh" "$SRC/scripts/lib/"
cp "$REPO/scripts/release/coordinator_release.py" "$SRC/scripts/release/"
echo "the units" > "$SRC/deploy/systemd/README"
echo "licence" > "$SRC/LICENSE.txt"
echo "services: {}" > "$SRC/deploy/docker/docker-compose.gpu.yaml"
cat > "$SRC/deploy/docker/docker-compose.yaml" <<'YAML'
services:
  infra-migrate:
    build: .
    command: ["sh", "-c", "[ ! -e /migration-fails ] && echo done >> /data/migrated"]
    volumes: ["data:/data"]
  api:
    build: .
    depends_on:
      infra-migrate: { condition: service_completed_successfully }
    volumes: ["data:/data", "./greeting.txt:/www/greeting:ro"]
    environment: ["SECRET=${SECRET:?}"]
  # In place of the Coordinator: its python keeps the report, and answers.
  langgraph-server:
    build: .
    volumes: ["data:/data"]
volumes:
  data:
YAML
cat > "$SRC/scripts/update-gate.sh" <<'SH'
#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
version="$(cat VERSION)"
answer="$(bash scripts/compose.sh exec -T api wget -qO- http://127.0.0.1:8080/version)" || { echo "no answer" >&2; exit 1; }
[[ "$answer" == "$version" ]] || { echo "version $answer answers, not $version" >&2; exit 1; }
SH
cat > "$SRC/scripts/backup.sh" <<'SH'
#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
tar -czf "../backup-$(cat VERSION).tar.gz" deploy/docker/.env
echo "  Backup Location: $(cd .. && pwd)/backup-$(cat VERSION).tar.gz"
SH
git -C "$SRC" init -q
commit() { git -C "$SRC" add -A && git -C "$SRC" -c user.name=test -c user.email=test@example.org commit -q --allow-empty -m "$1"; }

# release VERSION [extra line for the Dockerfile] [key]
release() {
    local version="$1" extra="${2:-}" key="${3:-$WORK/key.pem}" out="$FEED/v$1" image
    mkdir -p "$WORK/image" "$out"
    printf 'FROM busybox:1.37\nRUN mkdir -p /www /data && echo %s > /www/version\nCOPY python /bin/python\n%s\nCMD ["httpd","-f","-p","8080","-h","/www"]\n' \
        "$version" "$extra" > "$WORK/image/Dockerfile"
    cat > "$WORK/image/python" <<'SH'
#!/bin/sh
[ "$1" = update_console.py ] && cat > /data/report && cat /data/answer
SH
    chmod +x "$WORK/image/python"
    docker build -q -t "localhost:$PORT/api:$version" "$WORK/image" > /dev/null
    docker push -q "localhost:$PORT/api:$version" > /dev/null
    image="localhost:$PORT/api@$(docker buildx imagetools inspect "localhost:$PORT/api:$version" --format '{{.Manifest.Digest}}')"
    # A new installation has none of it yet.
    docker image rm "localhost:$PORT/api:$version" > /dev/null
    echo "hello from $version" > "$SRC/deploy/docker/greeting.txt"
    commit "$version"
    local more=()
    [[ ! -f "$FEED/coordinator-stable.json" ]] || more+=(--list "$FEED/coordinator-stable.json")
    [[ "$version" == 1.* ]] || more+=(--change "The greeting is another one.")
    python3 "$SRC/scripts/release/coordinator_release.py" "${more[@]}" --version "$version" --min-from-version 1.0.0 \
        --disk-bytes 100000000 --percent 100 --image "api=$image" --image "infra-migrate=$image" --image "langgraph-server=$image" \
        --updater "amd64=$WORK/updater-amd64" --updater "arm64=$WORK/updater-arm64" --out "$out"
    mv "$out/coordinator-stable.json" "$FEED/"
    bash "$REPO/scripts/sign-coordinator-release.sh" "$out" "$key" > /dev/null
}

update() { bash "$ROOT/scripts/nettrades-updater" "$@" --state="$STATE" --policy="$WORK/policy.json" > "$WORK/log" 2>&1; }

answer() { bash "$ROOT/scripts/compose.sh" exec -T api wget -qO- "http://127.0.0.1:8080/$1" 2>> "$WORK/log"; }

# runs VERSION: this version answers, with its settings file, and the data and
# the installation's own file are there.
runs() {
    [[ "$(cat "$ROOT/VERSION")" == "$1" ]] || fail "$(cat "$ROOT/VERSION") is installed, not $1"
    [[ "$(answer version)" == "$1" ]] || fail "version $1 doesn't answer"
    [[ "$(answer greeting)" == "hello from $1" ]] || fail "the settings of $1 don't count"
    [[ "$(cat "$ROOT/deploy/docker/.env")" == "SECRET=kept" ]] || fail "the installation's .env changed"
    bash "$ROOT/scripts/compose.sh" exec -T api grep -q first /data/note 2>> "$WORK/log" || fail "the data is gone"
    echo "ok: $1 runs, with its data"
}

step "Version 1.0.0"
printf '{"feed":"file://%s","gate_minutes":1}\n' "$FEED" > "$WORK/policy.json"
release 1.0.0
"$WORK/updater-$(docker version --format '{{.Server.Arch}}')" verify "$FEED/v1.0.0"
mkdir -p "$ROOT"
tar -xzf "$FEED/v1.0.0/nettrades-coordinator-1.0.0.tar.gz" -C "$ROOT"
echo "SECRET=kept" > "$ROOT/deploy/docker/.env"
bash "$ROOT/scripts/compose.sh" up -d --no-build > "$WORK/log" 2>&1 || fail "1.0.0 doesn't start"
bash "$ROOT/scripts/compose.sh" exec -T api sh -c 'echo first > /data/note' 2>> "$WORK/log"
runs 1.0.0

step "A dry run changes nothing"
release 1.1.0
before="$(cd "$ROOT" && find . -type f -exec sha256sum {} + | sort; docker ps -aq)"
update upgrade --dry-run || fail "dry run"
grep -q "Nothing was changed" "$WORK/log" || fail "the dry run doesn't say that nothing was changed"
[[ "$before" == "$(cd "$ROOT" && find . -type f -exec sha256sum {} + | sort; docker ps -aq)" && ! -e "$STATE" ]] || fail "the dry run changed something"
runs 1.0.0

step "1.1.0 is installed"
update upgrade || fail "1.1.0 was not installed"
runs 1.1.0

step "1.2.0 is not healthy, and goes back"
release 1.2.0 "RUN echo wrong > /www/version"
update upgrade && fail "1.2.0 was accepted"
grep -q "health gate" "$WORK/log" || fail "the log doesn't say why"
runs 1.1.0

step "1.3.0 has a migration that fails, and goes back"
release 1.3.0 "RUN touch /migration-fails"
update upgrade && fail "1.3.0 was accepted"
runs 1.1.0

step "1.4.0 is killed half way"
release 1.4.0 "RUN echo wrong > /www/version"
update upgrade & pid=$!
for _ in $(seq 300); do
    grep -q '"phase": "replacing"' "$STATE/state.json" 2>/dev/null && [[ "$(cat "$ROOT/VERSION")" == 1.4.0 ]] && break
    sleep 0.1
done
[[ "$(cat "$ROOT/VERSION")" == 1.4.0 ]] || fail "1.4.0 was never begun"
pkill -KILL -f "^$ROOT/bin/nettrades-updater" || true
wait "$pid" || true
docker ps -q --filter "label=com.docker.compose.project=$NAME" | xargs -r docker kill > /dev/null
update recover || fail "the interrupted update was not undone"
runs 1.1.0

step "A release with another signature is refused"
release 1.5.0 "" "$WORK/other.pem"
update upgrade && fail "a wrong signature was accepted"
grep -q "not from NETTRADES" "$WORK/log" || fail "the log doesn't say why"
runs 1.1.0

step "A person goes back"
rm -rf "$FEED/v1.5.0"
release 1.6.0
update upgrade || fail "1.6.0 was not installed"
runs 1.6.0
update rollback || fail "no way back"
runs 1.1.0

step "2.0.0 waits for the administrator, 1.7.0 doesn't"
release 2.0.0
release 1.7.0
update upgrade || fail "1.7.0 was not installed"
grep -q "The greeting is another one" "$WORK/log" || fail "the log doesn't say what 2.0.0 changes"
runs 1.7.0
bash "$ROOT/scripts/nettrades" updates approve 2 --state="$STATE" --policy="$WORK/policy.json" > "$WORK/log" 2>&1 || fail "2.0.0 can't be approved"
bash "$ROOT/scripts/nettrades" updates --state="$STATE" --policy="$WORK/policy.json" > "$WORK/log" 2>&1 || fail "no status"
grep -q "version 2 by" "$WORK/log" || fail "nobody approved it"
update upgrade || fail "2.0.0 was not installed"
runs 2.0.0

step "3.0.0 is approved in the administration"
release 3.0.0
inside() { bash "$ROOT/scripts/compose.sh" exec -T langgraph-server sh -c "$1" 2>> "$WORK/log"; }
now="$(date -u +%FT%TZ)"
inside "echo '{\"approval\":{\"major\":3,\"at\":\"$now\",\"by\":\"Ada\"},\"asked\":{\"what\":\"check\",\"at\":\"$now\",\"by\":\"Ada\"}}' > /data/answer"
update run || fail "the timer's run failed"
grep -q "Ada asked for a look. Version 3.0.0: an administrator approved it" "$WORK/log" || fail "the approval didn't arrive"
runs 2.0.0
inside "cat /data/report" > "$WORK/report"
grep -q '"version":"3.0.0"' "$WORK/report" || fail "the administration doesn't know about 3.0.0"
sleep 1
now="$(date -u +%FT%TZ)"
inside "echo '{\"asked\":{\"what\":\"install\",\"at\":\"$now\",\"by\":\"Ada\"}}' > /data/answer"
update run || fail "3.0.0 was not installed"
runs 3.0.0
inside "cat /data/report" > "$WORK/report"
grep -q '"installed":"3.0.0"' "$WORK/report" || fail "the administration doesn't know that 3.0.0 is installed"

bash "$ROOT/scripts/nettrades-updater" status --state="$STATE" --policy="$WORK/policy.json"
printf '\nAll updates behaved as they should.\n'
