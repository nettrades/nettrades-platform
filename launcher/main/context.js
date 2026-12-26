// =============================================================================
// FILE: launcher/main/context.js
// PURPOSE:
//   What every part of the main process needs: the window, the log, and
//   the one way to answer the page. The page is trusted only while it is the
//   Launcher's own, in the main frame of its window (window-guard.js).
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const path = require('node:path');
const { ipcMain } = require('electron');
const windowGuard = require('../window-guard');

const PAGE_FILE = path.join(__dirname, '..', 'index.html');
const APP_PAGE_URL = windowGuard.appPageUrl(PAGE_FILE);

let mainWindow = null;
const getWindow = () => (mainWindow && !mainWindow.isDestroyed() ? mainWindow : null);
const setWindow = (window) => { mainWindow = window; };

/** Tells the page something. There may be no window: then nobody hears it. */
const send = (channel, data) => getWindow()?.webContents.send(channel, data);

function isTrustedSender(event) {
    return windowGuard.isTrustedSender(event, mainWindow && mainWindow.webContents, APP_PAGE_URL);
}

/**
 * Answers one kind of request from the page. Every handler goes through here:
 * the sender is checked first, and a channel that is registered again
 * replaces the old one instead of throwing.
 */
function registerSafe(channel, handler) {
    try { ipcMain.removeHandler(channel); } catch (_) { /* not registered */ }
    ipcMain.handle(channel, (event, ...args) => {
        if (!isTrustedSender(event)) {
            logError(`IPC '${channel}' refused: untrusted sender ${String(event?.senderFrame?.url).slice(0, 200)}`);
            throw new Error('IPC refused: untrusted sender');
        }
        return handler(event, ...args);
    });
}

function log(type, print, message) {
    const line = `[${type.toUpperCase()}] ${new Date().toISOString()} ${message}`;
    print(line);
}
const logInfo = (message) => log('info', console.log, message);
const logError = (message) => log('error', console.error, message);
const logSuccess = (message) => log('success', console.log, message);

module.exports = { PAGE_FILE, APP_PAGE_URL, getWindow, setWindow, send, isTrustedSender, registerSafe, logInfo, logError, logSuccess };
