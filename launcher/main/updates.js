// =============================================================================
// FILE: launcher/main/updates.js
// PURPOSE:
//   The Launcher's own updates (ADR-041, updater.js): it looks for them,
//   downloads and checks them by itself, and installs them when it closes.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const fs = require('fs');
const path = require('path');
const { app, powerMonitor } = require('electron');
const { autoUpdater } = require('electron-updater');
const updateSignature = require('../update-signature');
const updater = require('../updater');
const { UPDATE_SIGNING_PUBLIC_KEY } = require('../update-signing-key');
const { registerSafe, logInfo, logError, send } = require('./context');
const { readConfig, changeConfig } = require('./config');
const { stopForGood, nodeBusy } = require('./node');
const { deployRunning } = require('./deploy');

// Auto-Updater

// The feed is app-update.yml, which electron-builder writes from
// build.publish in package.json (GitHub Releases). Only published releases
// are offered: CI uploads to a draft, a maintainer publishes it (issue #99).
// Returns false when this install cannot update itself (updater.js says why).
//
// Installing is automatic too (ADR-041): a downloaded update installs
// silently at the next quit or restart. After 24 h the page shows a
// "Restart to finish the update" notice that waits (updater.noticeDue). The
// Launcher restarts sooner only when the person says so: with "Restart now",
// or in the hours that they chose for it, while nobody uses the computer
// (updater.restartDue). Settings shows the state (update-state-get).
let updateDownloadedAt = null;

let updateReadyVersion = null;

let updateInstalling = false;

let updateNoticeTimer = null;

// What Settings shows: whether updates are on (and why not), and the
// last thing the updater did.
const updateState = { enabled: false, reason: '', status: 'idle', version: null, error: null, checkedAt: null, percent: null };

function installUpdateNow(reason) {
    if (updateInstalling || updateDownloadedAt === null) return false;
    updateInstalling = true;
    logInfo(`[updater] installing ${updateReadyVersion || 'the downloaded update'} (${reason})`);
    // Stop the Node daemon this Launcher spawned first: on Windows the
    // installer cannot replace nettrades-node.exe or llama-server.exe
    // while they run. An installed service is a separate copy and keeps
    // running.
    stopForGood()
        .catch((e) => logError(`Stopping the Node daemon before the update failed: ${e.message}`))
        .finally(() => autoUpdater.quitAndInstall(true, true)); // silent, then start the new version
    return true;
}

/** When the Launcher may restart by itself: { restart, from, to }. */
function readPlan() {
    try {
        return updater.planOf(readConfig().updatePlan);
    } catch (e) {
        logError(`Reading the update hours failed (no restart): ${e.message}`);
        return updater.planOf(null);
    }
}

/** Installs a waiting update in the hours that the person chose. */
async function installAtNight() {
    const due = updater.restartDue({ plan: readPlan(), downloadedAt: updateDownloadedAt, now: new Date(), idleSeconds: powerMonitor.getSystemIdleTime() });
    if (due && !deployRunning() && !(await nodeBusy())) installUpdateNow('the hours that the person chose');
}

// The notice: once a downloaded update has waited 24 h, tell the page.
function sendUpdateNoticeIfDue() {
    if (updater.noticeDue({ downloadedAt: updateDownloadedAt, now: Date.now() })) {
        send('update-status', { status: 'notice', version: updateReadyVersion });
    }
}

function setupAutoUpdater() {
    const support = updater.updateSupport({
        isPackaged: app.isPackaged,
        platform: process.platform,
        env: process.env,
        resourcesPath: process.resourcesPath,
        policy: updater.managedPolicy({ platform: process.platform }),
        hasFeed: fs.existsSync(path.join(process.resourcesPath, 'app-update.yml')),
    });
    updateState.enabled = support.enabled;
    updateState.reason = support.enabled ? '' : support.reason;
    if (!support.enabled) {
        logInfo(`Auto-update off: ${support.reason}`);
        return false;
    }
    autoUpdater.autoDownload = false; // 'update-available' starts it
    // Linux: nothing installs on quit until the signed metadata has been
    // checked in 'update-downloaded' (#193).
    autoUpdater.autoInstallOnAppQuit = process.platform !== 'linux';
    autoUpdater.logger = {
        info: (m) => logInfo(`[updater] ${m}`),
        warn: (m) => logInfo(`[updater] ${m}`),
        error: (m) => logError(`[updater] ${m}`),
        debug: () => { },
    };

    autoUpdater.on('checking-for-update', () => {
        Object.assign(updateState, { status: 'checking', error: null, checkedAt: new Date().toISOString() });
        send('update-status', { status: 'checking' });
    });

    autoUpdater.on('update-available', (info) => {
        const version = info && info.version;
        const { approvedMajor, majorTold } = readConfig();
        if (updater.askFirst({ current: app.getVersion(), version, approved: approvedMajor })) {
            Object.assign(updateState, { status: 'waiting', version, percent: null });
            // The message comes once; Home, Downloads and Settings keep it.
            send('update-status', { status: 'waiting', version, tell: majorTold !== version });
            if (majorTold !== version) changeConfig({ majorTold: version });
            return;
        }
        download(version);
    });

    autoUpdater.on('update-not-available', () => {
        if (updateDownloadedAt === null) Object.assign(updateState, { status: 'uptodate', version: null, percent: null });
        send('update-status', { status: 'uptodate' });
    });

    autoUpdater.on('download-progress', (progress) => {
        const percent = Math.round(progress.percent);
        if (percent === updateState.percent) return;
        updateState.percent = percent;
        send('update-status', { status: 'downloading', percent });
    });

    autoUpdater.on('update-downloaded', async (info) => {
        if (process.platform === 'linux') {
            // #193: the release metadata must carry a valid signature from the
            // release key, and the downloaded file must match it.
            const checked = await updateSignature.checkDownloadedUpdate({
                version: info && info.version,
                downloadedFile: info && info.downloadedFile,
                arch: process.arch,
                publicKey: UPDATE_SIGNING_PUBLIC_KEY,
            });
            if (!checked.ok) {
                logError(`[updater] refusing the downloaded update: ${checked.reason}`);
                Object.assign(updateState, { status: 'error', error: `Update not installed: ${checked.reason}` });
                send('update-status', {
                    status: 'error',
                    error: `Update not installed: ${checked.reason}`,
                });
                return;
            }
            logInfo('[updater] update metadata signature verified');
            autoUpdater.autoInstallOnAppQuit = true;
        }
        if (updateDownloadedAt === null) updateDownloadedAt = Date.now();
        updateReadyVersion = (info && typeof info.version === 'string') ? info.version : null;
        Object.assign(updateState, { status: 'downloaded', version: updateReadyVersion, percent: null, error: null });
        logInfo(`[updater] ${updateReadyVersion || 'update'} downloaded; it installs when the app quits`);
        send('update-status', { status: 'downloaded', version: updateReadyVersion });
        if (!updateNoticeTimer) {
            updateNoticeTimer = setInterval(() => {
                sendUpdateNoticeIfDue();
                installAtNight().catch((e) => logError(`The restart for an update failed: ${e.message}`));
            }, updater.NOTICE_CHECK_INTERVAL_MS);
        }
    });

    autoUpdater.on('error', (err) => {
        const error = updater.plainError(err.message);
        Object.assign(updateState, { status: 'error', error });
        send('update-status', { status: 'error', error });
    });

    // Check for updates every 6 hours
    setInterval(checkForUpdatesSafe, updater.CHECK_INTERVAL_MS);
    return true;
}

// A failure is told by the 'error' event.
function download(version) {
    Object.assign(updateState, { status: 'downloading', version, percent: 0, error: null });
    send('update-status', { status: 'available', version });
    autoUpdater.downloadUpdate().catch((e) => logError(`The download of the update failed: ${e.message}`));
}

// checkForUpdates() rejects on network errors; the 'error' event already
// reports them, so only log here instead of leaving an unhandled rejection.
function checkForUpdatesSafe() {
    autoUpdater.checkForUpdates().catch((e) => logError(`Update check failed: ${e.message}`));
}

// The "Restart to finish the update" notice (page/start.js), and its state
// when the page loads: notice is true once the update has waited 24 h.
registerSafe('get-update-status', async () => ({
    downloaded: updateDownloadedAt !== null,
    version: updateReadyVersion,
    notice: updater.noticeDue({ downloadedAt: updateDownloadedAt, now: Date.now() }),
}));

// Settings: whether automatic updates are on (and why not), the version
// running and the updater's last state. Read-only: turning updates off is
// for administrators (updater.managedPolicy, ADR-041).
registerSafe('update-state-get', async () => ({
    success: true,
    current: app.getVersion(),
    ...updateState,
    downloaded: updateDownloadedAt !== null,
    notice: updater.noticeDue({ downloadedAt: updateDownloadedAt, now: Date.now() }),
}));

// "Look now" in Settings. What it finds is told as with every other check.
registerSafe('check-for-update', async () => {
    if (!updateState.enabled) return { success: false, error: updateState.reason };
    if (updateDownloadedAt === null) checkForUpdatesSafe();
    return { success: true };
});

// "Get version 2": the person's word for this major version (#602).
registerSafe('update-approve', (_, version) => {
    if (updateState.status !== 'waiting' || version !== updateState.version) return { success: false, error: 'That version is not there any more. Look for updates again.' };
    changeConfig({ approvedMajor: updater.majorOf(version) });
    logInfo(`[updater] the person wants version ${version}`);
    download(version);
    return { success: true };
});

registerSafe('update-plan-get', () => ({ success: true, ...readPlan() }));

registerSafe('update-plan-set', (_, plan) => {
    if (!updater.validPlan(plan)) return { success: false, error: 'the hours must be from 0 to 23, and not the same' };
    try {
        const updatePlan = updater.planOf(plan);
        changeConfig({ updatePlan });
        logInfo(updatePlan.restart ? `Updates may restart the Launcher from ${updatePlan.from} to ${updatePlan.to}` : 'Updates never restart the Launcher by themselves');
        return { success: true, ...updatePlan };
    } catch (e) {
        logError(`Saving the update hours failed: ${e.message}`);
        return { success: false, error: e.message };
    }
});

// "Restart now". It waits for a running chat or model download.
registerSafe('install-update-now', async () => {
    if (updateDownloadedAt === null) return { success: false, error: 'No update has been downloaded yet.' };
    if (await nodeBusy()) {
        return { success: false, error: 'A chat or a model download is still running. Restart when it has finished.' };
    }
    return { success: installUpdateNow('the user chose Restart now') };
});

module.exports = { setupAutoUpdater, checkForUpdatesSafe };
