#!/usr/bin/env bash
# shellcheck shell=bash
# =============================================================================
# FILE: scripts/lib/apt-repo.sh      (source me; do not execute)
# =============================================================================
# Adds an apt repository from outside the distribution, by its signing key.
#
# The key is downloaded to a temporary file and compared with the fingerprint
# written in the script that asks for it. Only then are the key and the
# repository put in place, so a failed download, a sign-in page of the network
# or a different key changes nothing. apt checks every package against the key
# (signed-by), also when it updates them later.
#
# Needs log_info, log_success and log_error (lib/logging.sh).
# =============================================================================

# Docker's signing key, as published in https://docs.docker.com/engine/install/
readonly NETTRADES_DOCKER_KEY="9DC858229FC7DD38854AE2D88D81803C0EBFCD88"

# gVisor's signing key (https://gvisor.dev/docs/user_guide/install/)
readonly NETTRADES_GVISOR_KEY="6F1DF85E3A71C24918E727D56FC6D554E32BD943"

# nettrades_add_apt_repository NAME KEY_URL FINGERPRINT REPOSITORY
#   NAME         names the files: keyrings/NAME.asc and sources.list.d/NAME.list
#   KEY_URL      where the signing key is downloaded from
#   FINGERPRINT  the key's fingerprint, 40 hexadecimal digits
#   REPOSITORY   "URL SUITE COMPONENT...", as in a sources.list line
# Runs apt-get update for nothing: the caller does that when it installs.
nettrades_add_apt_repository() {
    local name="$1" url="$2" want="$3" repository="$4"
    # Tests use a folder of their own instead of /etc/apt.
    local apt_dir="${NETTRADES_APT_DIR:-/etc/apt}"
    local keyring="$apt_dir/keyrings/$name.asc" tmp found arch other

    # Set up by the administrator in another file: use that one. The same
    # repository twice with different key files makes apt refuse to run.
    # "|| true": grep also fails when it finds a match but one of the places
    # to look does not exist, as sources.list on newer releases.
    other="$(grep -rlsF --exclude="$name.list" "${repository%% *}" \
        "$apt_dir/sources.list" "$apt_dir/sources.list.d" | head -n 1 || true)"
    if [[ -n "$other" ]]; then
        log_info "The '$name' package repository is already set up in $other"
        return 0
    fi

    tmp="$(mktemp -d)"
    if ! curl -fsSL --retry 3 "$url" -o "$tmp/key"; then
        rm -rf "$tmp"
        log_error "Could not download the signing key $url."
        log_error "Check that this computer can reach that address, then run the same command again."
        return 1
    fi
    # The primary keys in the file. A repository has one; with a second key
    # in the file apt would trust packages signed by either.
    found="$(gpg --batch --homedir "$tmp" --show-keys --with-colons "$tmp/key" 2>/dev/null |
        awk -F: '$1 == "pub" { primary = 1 } $1 == "fpr" && primary { print $10; primary = 0 }')" || found=""
    if [[ "$found" != "$want" ]]; then
        rm -rf "$tmp"
        log_error "The signing key from $url is not the expected one, so the '$name' repository was not added."
        log_error "Expected $want, got ${found:-no key}. A proxy or a sign-in page of the network can cause this."
        return 1
    fi

    arch="$(dpkg --print-architecture)"
    sudo install -m 0755 -d "$apt_dir/keyrings"
    sudo install -m 0644 "$tmp/key" "$keyring"
    rm -rf "$tmp"
    echo "deb [arch=$arch signed-by=$keyring] $repository" |
        sudo tee "$apt_dir/sources.list.d/$name.list" >/dev/null
    log_success "The '$name' package repository is set up"
}

# nettrades_docker_release [OS_RELEASE_FILE]
# Prints Docker's name for this distribution and release: "ubuntu noble",
# "debian bookworm". Fails when Docker has no repository for it.
nettrades_docker_release() {
    local file="${1:-/etc/os-release}"
    (
        ID="" VERSION_CODENAME="" UBUNTU_CODENAME=""
        # shellcheck source=/dev/null
        source "$file"
        if [[ -n "$UBUNTU_CODENAME" ]]; then
            # Ubuntu, and distributions built on it.
            echo "ubuntu $UBUNTU_CODENAME"
        elif [[ "$ID" == debian && -n "$VERSION_CODENAME" ]]; then
            echo "debian $VERSION_CODENAME"
        else
            exit 1
        fi
    )
}

# Docker's own repository, for the engine and the Compose plugin.
nettrades_add_docker_repository() {
    local release distribution suite
    if ! release="$(nettrades_docker_release)"; then
        log_error "Docker has no package repository for this Linux distribution."
        log_error "Install Docker yourself (https://docs.docker.com/engine/install/), then run the same command again."
        return 1
    fi
    read -r distribution suite <<< "$release"
    nettrades_add_apt_repository docker \
        "https://download.docker.com/linux/$distribution/gpg" "$NETTRADES_DOCKER_KEY" \
        "https://download.docker.com/linux/$distribution $suite stable"
}

# gVisor's own repository.
nettrades_add_gvisor_repository() {
    nettrades_add_apt_repository gvisor \
        "https://gvisor.dev/archive.key" "$NETTRADES_GVISOR_KEY" \
        "https://storage.googleapis.com/gvisor/releases release main"
}
