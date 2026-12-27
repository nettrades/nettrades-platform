#!/usr/bin/env bash
# =============================================================================
# FILE: scripts/check-linux-installer.sh
# PURPOSE:
#   Check the Linux installers the Launcher build produced (issue #99):
#   the AppImage and the .deb in <dist> must each carry the Node bundle
#   (daemon, llama-server, VERSION) under resources/node, the app code
#   (node-daemon.js, updater.js) in app.asar, and the auto-update feed
#   (app-update.yml). The .deb must keep electron-builder's default
#   post-install script (chrome-sandbox mode + AppArmor profile, without
#   which Electron does not start on Ubuntu 24.04), and it must depend on the
#   system libraries Electron and llama-server load ("depends" in package.json replaces
#   electron-builder's own list, so a short list there leaves them out).
#
# USAGE:
#   scripts/check-linux-installer.sh launcher/dist
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
set -euo pipefail

DIST="$(realpath "${1:?usage: $0 <dist dir>}")"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
fail=0
die() { echo "ERROR: $*" >&2; exit 1; }
bad() { echo "FAIL: $*" >&2; fail=1; }
ok() { echo "ok: $*"; }

# Only this build's artefacts (build.artifactName in launcher/package.json).
# Older builds may have left differently named files in dist/ (for example
# "NETTRADES Launcher-1.0.0.AppImage" from before #99); they are ignored.
VERSION="$(node -p 'require(process.argv[1]).version' "$ROOT/launcher/package.json")"
shopt -s nullglob
appimages=("$DIST"/NETTRADES-Launcher-"$VERSION"-linux-*.AppImage)
debs=("$DIST"/NETTRADES-Launcher-"$VERSION"-linux-*.deb)
others=()
for f in "$DIST"/*.AppImage "$DIST"/*.deb; do
    [[ " ${appimages[*]} ${debs[*]} " == *" $f "* ]] || others+=("${f##*/}")
done
if (( ${#others[@]} )); then echo "note: ignoring other installers in $DIST: ${others[*]}"; fi
(( ${#appimages[@]} == 1 )) || die "expected one NETTRADES-Launcher-$VERSION-linux-*.AppImage in $DIST, found ${#appimages[@]} (build with: npm --prefix launcher run build:linux)"
(( ${#debs[@]} == 1 )) || die "expected one NETTRADES-Launcher-$VERSION-linux-*.deb in $DIST, found ${#debs[@]}"

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

asar_list() { (cd "$ROOT/launcher" && npx --no-install asar list "$1"); }

check_resources() { # <label> <resources dir>
    local label="$1" res="$2" f
    for f in node/nettrades-node node/llama-server; do
        if [[ -f "$res/$f" && -x "$res/$f" ]]; then ok "$label: $f"; else bad "$label: $f missing or not executable"; fi
    done
    if [[ -s "$res/node/VERSION" ]]; then ok "$label: node/VERSION = $(cat "$res/node/VERSION")"; else bad "$label: node/VERSION missing"; fi
    if [[ -f "$res/app-update.yml" ]]; then ok "$label: app-update.yml"; else bad "$label: app-update.yml missing (no auto-update feed)"; fi
    local listing; listing="$(asar_list "$res/app.asar")"
    for f in /main.js /main/node.js /page/start.js /styles/base.css /node-daemon.js /updater.js; do
        if grep -qx "$f" <<<"$listing"; then ok "$label: app.asar$f"; else bad "$label: app.asar$f missing"; fi
    done
}

# AppImage: extract without FUSE.
(cd "$work" && "${appimages[0]}" --appimage-extract >/dev/null) || die "cannot extract ${appimages[0]}"
check_resources AppImage "$work/squashfs-root/resources"
if [[ -e "$work/squashfs-root/resources/package-type" ]]; then
    bad "AppImage: resources/package-type present (electron-updater would treat it as a system package)"
else
    ok "AppImage: no package-type marker (AppImage updater)"
fi

# .deb
mkdir -p "$work/deb" "$work/ctl"
dpkg-deb -x "${debs[0]}" "$work/deb"
dpkg-deb -e "${debs[0]}" "$work/ctl"
opt=("$work"/deb/opt/*)
(( ${#opt[@]} == 1 )) || die ".deb: expected one directory under /opt"
check_resources .deb "${opt[0]}/resources"
if [[ "$(cat "${opt[0]}/resources/package-type" 2>/dev/null)" == deb ]]; then ok ".deb: package-type = deb"; else bad ".deb: package-type marker missing"; fi
if grep -q "chrome-sandbox" "$work/ctl/postinst" && grep -q "apparmor" "$work/ctl/postinst"; then
    ok ".deb: postinst sets up chrome-sandbox and the AppArmor profile"
else
    bad ".deb: postinst does not set up chrome-sandbox/AppArmor (Electron will not start on Ubuntu 24.04)"
fi
depends="$(dpkg-deb -f "${debs[0]}" Depends)"
for lib in libasound2 libatspi2.0-0 libgbm1 libgomp1 libgtk-3-0 libnotify4 libnss3 libsecret-1-0 libuuid1 libxss1 libxtst6; do
    if grep -qE "(^|[ ,|])${lib}(t64)?([ ,|]|\$)" <<<"$depends"; then
        ok ".deb: depends on $lib"
    else
        bad ".deb: does not depend on $lib (the Launcher or llama-server will not start without it)"
    fi
done

(( fail == 0 )) || die "Linux installer check failed"
echo "Linux installers OK: ${appimages[0]##*/}, ${debs[0]##*/}"
