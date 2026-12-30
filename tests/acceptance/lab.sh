#!/bin/bash
# =============================================================================
# FILE: tests/acceptance/lab.sh
# =============================================================================
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
#
# PURPOSE: Clean computers for the acceptance tests, on one Linux machine with
#   Docker: a developer's, a cloud sandbox of an AI agent, or a CI runner. Each
#   computer is a container with its own systemd, Docker, firewall and network
#   address, so the installer runs as it does on a new server.
#
#   lab.sh up NAME               make the computer and copy this commit to it
#   lab.sh install NAME PROFILE  run nettrades-setup.sh PROFILE --auto on it
#   lab.sh test NAME [ARGS]      run the acceptance tests on it. The program
#                                nettrades-node is built here when Go is installed
#   lab.sh shell NAME            look around as its user
#   lab.sh down NAME             remove it with its data
#
# EXAMPLE
#   ./tests/acceptance/lab.sh up one
#   ./tests/acceptance/lab.sh install one coordinator
#   ./tests/acceptance/lab.sh test one --changes-data
#   ./tests/acceptance/lab.sh down one
#
# NEEDS: 10 GB of memory and 40 GB of free disk for one Coordinator. The
#   containers are privileged (systemd and Docker inside), so use a machine
#   made for tests, never a server in use. Only committed files are copied.
#
# ENVIRONMENT
#   LAB_BASE     an image with systemd, sudo, git and a user "owner" that may
#                use sudo without a password. Default: made from ubuntu:24.04.
#   LAB_PREPARE  a script that runs as root on each new computer before anything
#                else, for example to set a proxy or a registry mirror
#   NETTRADES_MODEL  the model to install (default qwen3-0.6b, the smallest)
# =============================================================================
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
LABEL=nettrades.lab
COMMAND="${1:-}" NAME="${2:-}"
USAGE="$(sed -n '/^# PURPOSE:/,/^# ====/p' "$0" | sed '$d; s/^# \{0,1\}//')"
[[ -n "$COMMAND" && "$NAME" =~ ^[a-z][a-z0-9-]*$ ]] || { echo "$USAGE"; exit 2; }
shift 2
BOX="nettrades-lab-$NAME"

as_owner() { docker exec -i -u owner -w /home/owner "$BOX" bash -lc "$1"; }

base_image() {
    if [[ -n "${LAB_BASE:-}" ]]; then echo "$LAB_BASE"; return; fi
    docker build -q -t nettrades-lab-base - <<'EOF'
FROM ubuntu:24.04
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y \
    systemd systemd-sysv dbus sudo git curl ca-certificates iproute2 kmod \
    openssh-server ufw && apt-get clean
RUN useradd -m -s /bin/bash owner && echo 'owner ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/owner
# Ubuntu's image forbids packages to start their services; a real computer doesn't
RUN rm -f /usr/sbin/policy-rc.d
# The kernel's list of program formats is shared with the host, so the lab
# computer leaves it alone. WSL starts Windows programs through it.
RUN systemctl mask systemd-binfmt.service proc-sys-fs-binfmt_misc.automount proc-sys-fs-binfmt_misc.mount
CMD ["/lib/systemd/systemd"]
EOF
}

case "$COMMAND" in
    up)
        image="$(base_image)"
        docker network inspect nettrades-lab >/dev/null 2>&1 || docker network create nettrades-lab >/dev/null
        # Docker inside keeps its layers in volumes: they don't work on an overlay
        docker run -d --name "$BOX" --hostname "$NAME" --label "$LABEL" \
            --network nettrades-lab --privileged --cgroupns=private \
            --tmpfs /run --tmpfs /tmp:exec \
            -v "$BOX-docker:/var/lib/docker" -v "$BOX-containerd:/var/lib/containerd" \
            "$image" /lib/systemd/systemd >/dev/null
        for _ in $(seq 30); do
            state="$(docker exec "$BOX" systemctl is-system-running 2>/dev/null || true)"
            [[ "$state" == running || "$state" == degraded ]] && break
            sleep 1
        done
        if [[ -n "${LAB_PREPARE:-}" ]]; then docker exec -i "$BOX" bash -l < "$LAB_PREPARE"; fi
        docker exec "$BOX" bash -lc 'umask 022; apt-get update -q >/dev/null &&
            DEBIAN_FRONTEND=noninteractive apt-get install -y -q python3-pytest >/dev/null'
        bundle="$(mktemp)"
        git -C "$ROOT" bundle create -q "$bundle" HEAD
        docker exec -i "$BOX" bash -c 'cat > /home/owner/commit.bundle' < "$bundle"
        rm -f "$bundle"
        as_owner 'umask 022; git clone -q commit.bundle nettrades-platform; git -C nettrades-platform log -1 --format="%h %s"'
        ;;
    install)
        # The output is kept for test_the_installer_logged_no_secret
        as_owner "umask 022; cd nettrades-platform && NETTRADES_MODEL='${NETTRADES_MODEL:-qwen3-0.6b}' \
            ./scripts/nettrades-setup.sh $(printf '%q ' "$@") --auto --domain=\$(hostname -I | cut -d' ' -f1) 2>&1 | tee ~/install.log; test \${PIPESTATUS[0]} = 0 &&
            ./scripts/nettrades start"  # waits until the model is loaded, too
        ;;
    test)
        node=""
        if command -v go >/dev/null; then
            program="$(mktemp)"
            (cd "$ROOT/nettrades-node" && CGO_ENABLED=0 GOOS=linux go build -o "$program" .)
            docker exec -i -u owner "$BOX" sh -c 'cat > ~/nettrades-node && chmod 700 ~/nettrades-node' < "$program"
            rm -f "$program"
            node="NETTRADES_NODE=~/nettrades-node"
        fi
        as_owner "cd nettrades-platform && NETTRADES_INSTALL_LOG=~/install.log $node \
            NETTRADES_ACCEPTANCE_REPORT=~/acceptance-report.json \
            python3 -m pytest tests/acceptance -q -p no:cacheprovider $(printf '%q ' "$@")"
        ;;
    shell) docker exec -it -u owner -w /home/owner/nettrades-platform "$BOX" bash -l ;;
    down)
        docker rm -f "$BOX" >/dev/null
        docker volume rm "$BOX-docker" "$BOX-containerd" >/dev/null
        ;;
    *) echo "$USAGE"; exit 2 ;;
esac
