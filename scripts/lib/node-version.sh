#!/usr/bin/env bash
# shellcheck shell=bash
# node-version.sh — the Node.js version the Launcher needs, in one place.
#
# launcher/package.json "engines" says ">=$NETTRADES_NODE_MIN": the
# Launcher's build tool (@electron/rebuild) refuses anything older.
# scripts/phase-system.sh installs Node.js $NETTRADES_NODE_MAJOR from
# NodeSource when the installed version is older or missing, and CI uses
# the same major version. launcher/test/node-version.test.js checks that
# the three agree.

export NETTRADES_NODE_MAJOR=22
export NETTRADES_NODE_MIN=22.12.0

# node_version_ok VERSION
# Succeeds when VERSION ("22.12.0" or "v22.12.0") is at least
# NETTRADES_NODE_MIN. Anything that is not MAJOR.MINOR.PATCH fails.
node_version_ok() {
    local v="${1#v}" want="$NETTRADES_NODE_MIN"
    [[ "$v" =~ ^([0-9]+)\.([0-9]+)\.([0-9]+)$ ]] || return 1
    local a=("${BASH_REMATCH[1]}" "${BASH_REMATCH[2]}" "${BASH_REMATCH[3]}")
    [[ "$want" =~ ^([0-9]+)\.([0-9]+)\.([0-9]+)$ ]] || return 1
    local b=("${BASH_REMATCH[1]}" "${BASH_REMATCH[2]}" "${BASH_REMATCH[3]}")
    local i
    for i in 0 1 2; do
        # 10# reads "08" as eight, not as an invalid octal number.
        if ((10#${a[i]} > 10#${b[i]})); then return 0; fi
        if ((10#${a[i]} < 10#${b[i]})); then return 1; fi
    done
    return 0
}
