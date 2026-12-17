// =============================================================================
// FILE: launcher/updater.js
// PURPOSE:
//   Decide whether the Launcher can update itself (issue #99).
//
//   electron-updater reads its feed from app-update.yml, which
//   electron-builder writes from `build.publish` in package.json (GitHub
//   Releases of nettrades/nettrades-platform). It only works for some ways of
//   installing the Launcher:
//
//     Windows NSIS installer   yes
//     Windows portable .exe    no  (nothing to update in place)
//     macOS .dmg (+ .zip feed) yes, but only when the app is Developer-ID
//                              signed; an unsigned build reports an error
//     Linux AppImage           yes (needs $APPIMAGE, set by the AppImage runtime)
//     Linux .deb               no  (the package manager owns /opt; a newer
//                              .deb or apt updates it)
//     dev run (`electron .`)   no
//
//   Linux (#193): an AppImage update installs only after its release
//   metadata's Ed25519 signature and the downloaded file's hash are checked
//   (update-signature.js). Until then autoInstallOnAppQuit stays off.
//
//   Installing (ADR-041: updates are automatic). A downloaded update
//   installs silently when the app quits; there is no "Restart now?"
//   dialog. A NODE is often left running for days, so once an update has
//   waited INSTALL_GRACE_MS, it restarts into the new version by itself,
//   but only when the computer has been idle IDLE_INSTALL_SECONDS and no
//   chat or model download is running (idleInstallDue).
//
//   The bundled Node daemon and llama-server (resources/node) are part of the
//   app, so a Launcher update also updates them. An installed Node service is
//   a separate copy; node-daemon.js `serviceUpdateAvailable` offers to update
//   it after a Launcher update.
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// =============================================================================
'use strict';

const fs = require('fs');
const path = require('path');

const CHECK_INTERVAL_MS = 6 * 60 * 60 * 1000;
const FIRST_CHECK_DELAY_MS = 5000;
const INSTALL_GRACE_MS = 24 * 60 * 60 * 1000;
const IDLE_INSTALL_SECONDS = 30 * 60;
const IDLE_CHECK_INTERVAL_MS = 10 * 60 * 1000;

/**
 * True when a downloaded update should be installed now, without asking:
 * it has waited at least INSTALL_GRACE_MS, the computer has been idle for
 * IDLE_INSTALL_SECONDS (powerMonitor.getSystemIdleTime()), and nothing is
 * running (`busy`: a chat or a model download). Unknown values mean no.
 */
function idleInstallDue({ downloadedAt, now, idleSeconds, busy } = {}) {
    if (busy) return false;
    if (typeof downloadedAt !== 'number' || !Number.isFinite(downloadedAt)) return false;
    if (typeof now !== 'number' || !Number.isFinite(now)) return false;
    if (typeof idleSeconds !== 'number' || !Number.isFinite(idleSeconds)) return false;
    return now - downloadedAt >= INSTALL_GRACE_MS && idleSeconds >= IDLE_INSTALL_SECONDS;
}

/**
 * The Linux package type electron-builder records in <resources>/package-type
 * ("deb", "rpm", "pacman"), or null when there is none (AppImage, other OSes).
 */
function packageType(resourcesPath, { readFile = (p) => fs.readFileSync(p, 'utf8') } = {}) {
    if (!resourcesPath) return null;
    try {
        const t = readFile(path.join(resourcesPath, 'package-type')).trim();
        return /^[a-z]{1,16}$/.test(t) ? t : null;
    } catch (_) {
        return null;
    }
}

/**
 * Returns { enabled: true } or { enabled: false, reason } for this install.
 * Pure apart from reading <resources>/package-type, so it is unit-tested.
 */
function updateSupport({ isPackaged, platform = process.platform, env = process.env,
    resourcesPath = process.resourcesPath, readFile,
    signingKey = require('./update-signing-key').UPDATE_SIGNING_PUBLIC_KEY } = {}) {
    const off = (reason) => ({ enabled: false, reason });
    if (!isPackaged) return off('development run (the app is not packaged)');
    if (env.NETTRADES_DISABLE_AUTO_UPDATE === '1') return off('disabled by NETTRADES_DISABLE_AUTO_UPDATE=1');
    if (platform === 'win32' && env.PORTABLE_EXECUTABLE_DIR) {
        return off('portable build: download the new version from the releases page');
    }
    if (platform === 'linux') {
        const t = packageType(resourcesPath, { readFile });
        if (t) return off(`installed from a .${t} package: update it with the package manager or a newer .${t}`);
        if (!env.APPIMAGE) return off('not running from an AppImage');
        // Linux updates install only after their metadata signature is
        // checked (update-signature.js, #193); without a key nothing can be.
        if (!signingKey) return off('no update signing key is built into this Launcher');
    }
    return { enabled: true };
}

module.exports = {
    updateSupport, packageType, idleInstallDue,
    CHECK_INTERVAL_MS, FIRST_CHECK_DELAY_MS, INSTALL_GRACE_MS, IDLE_INSTALL_SECONDS, IDLE_CHECK_INTERVAL_MS,
};
