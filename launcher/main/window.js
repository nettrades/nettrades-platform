// =============================================================================
// FILE: launcher/main/window.js
// PURPOSE:
//   The window: how it opens, what it may do, and its buttons.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const path = require('path');
const fs = require('fs');
const { BrowserWindow, nativeTheme, shell } = require('electron');
const windowGuard = require('../window-guard');
const { isPermissionAllowed } = require('../permission-policy');
const { isSafeExternalUrl } = require('../external-url');
const { PAGE_FILE, APP_PAGE_URL, setWindow, registerSafe, logError } = require('./context');

// Create the main window

// Same file electron-builder uses for the Linux packages; also copied into the
// app by package.json build.files.
const WINDOW_ICON = path.join(__dirname, '..', 'build-resources', 'icon.png');

function createWindow() {
    const window = new BrowserWindow({
        width: 1280,
        height: 840,
        minWidth: 760,
        minHeight: 560,
        autoHideMenuBar: true, // the Alt key shows it
        webPreferences: {
            nodeIntegration: false,
            contextIsolation: true,
            preload: path.join(__dirname, '..', 'preload.js'),
        },
        // Linux window/taskbar icon. Windows and macOS take it from the
        // executable. Only set when the file exists: no icon is in the repo
        // yet (build-resources/README.md), and a missing path just leaves the
        // default icon while hiding the mistake.
        ...(fs.existsSync(WINDOW_ICON) ? { icon: WINDOW_ICON } : {}),
        title: 'NETTRADES Launcher',
        // What is seen before the page is: --bg of styles/base.css.
        backgroundColor: nativeTheme.shouldUseDarkColors ? '#11141b' : '#f5f6f9',
        show: false,
    });

    setWindow(window);
    installPermissionPolicy(window.webContents.session);
    // Electron fuses (issue #164) are set in package.json build.electronFuses
    // and written into the packaged binary by electron-builder, before
    // signing. They cannot be changed at run time:
    //   runAsNode false            ELECTRON_RUN_AS_NODE cannot turn the
    //                              Launcher into a plain Node.js runtime
    //   nodeOptions/CliInspect off NODE_OPTIONS, NODE_EXTRA_CA_CERTS and
    //                              --inspect are ignored
    //   cookieEncryption on        cookies on disk encrypted with the OS keys
    //   asar integrity, only asar  code is loaded only from app.asar, checked
    //                              against its hash (macOS and Windows)
    //   grantFileProtocolExtraPrivileges stays ON (Electron's default) for
    //                              now: with it off, this loadFile() of
    //                              index.html from app.asar fails with
    //                              ERR_FILE_NOT_FOUND. Turning it off first
    //                              needs the page served from a custom
    //                              app:// protocol instead of file://.
    // Check a build with: npx @electron/fuses read --app <path to binary>
    window.loadFile(PAGE_FILE);

    // The window only ever shows index.html. Refuse navigation, redirects
    // and <webview> to anything else; links go out through the window-open
    // handler below (the default browser), never into this window.
    const wc = window.webContents;
    const stayOnAppPage = (event, url) => {
        if (!windowGuard.isAppPage(url, APP_PAGE_URL)) {
            event.preventDefault();
            logError(`Blocked navigation to ${String(url).slice(0, 200)}`);
        }
    };
    wc.on('will-navigate', stayOnAppPage);
    wc.on('will-redirect', stayOnAppPage);
    wc.on('will-attach-webview', (event) => event.preventDefault());

    // Show window when ready
    window.once('ready-to-show', () => {
        window.show();
    });

    // Open external links in default browser
    wc.setWindowOpenHandler(({ url }) => {
        if (isSafeExternalUrl(url)) {
            shell.openExternal(url);
        } else {
            logError(`Refused to open external URL: ${String(url).slice(0, 200)}`);
        }
        return { action: 'deny' };
    });

    // Log window events
    window.on('closed', () => setWindow(null));
}

// Electron's spell checker downloads its dictionaries from a Google server the
// first time the Launcher starts. Nothing may leave this computer unless the
// person or the administrator chose it, so the checker is off, for every
// session: the updater has one of its own. macOS checks spelling itself, on
// the computer, and keeps it.
//
// The download is already waiting when a session is handed to us, and
// setSpellCheckerEnabled(false) or a window's "spellcheck: false" do not stop
// it. An empty list of languages does. test-e2e/first-start-requests.js checks
// that a first start contacts nothing.
function turnOffSpellChecker(ses) {
    if (process.platform === 'darwin') return;
    ses.setSpellCheckerLanguages([]);
    ses.setSpellCheckerEnabled(false);
}

// Web permissions (issue #164): Electron grants every permission a page asks
// for unless the session says otherwise. permission-policy.js allows only
// clipboard writes from the Launcher page (the Copy buttons); camera,
// microphone, notifications, location, devices and the rest are refused.
// Installed before the page loads, so no request is ever answered by the
// default.
function installPermissionPolicy(ses) {
    // A page asks for a permission (getUserMedia, Notification.requestPermission,
    // navigator.clipboard.writeText, ...). Refusals are logged: the page has
    // no reason to ask, so one is worth seeing.
    ses.setPermissionRequestHandler((webContents, permission, callback, details) => {
        const url = (details && details.requestingUrl) || (webContents ? webContents.getURL() : '');
        const allowed = isPermissionAllowed(permission, url, APP_PAGE_URL);
        if (!allowed) {
            logError(`Refused permission '${String(permission).slice(0, 60)}' for ${String(url).slice(0, 200)}`);
        }
        callback(allowed);
    });
    // A page checks whether it already holds a permission (navigator.permissions,
    // and Chromium before some calls). Same answer as above, not logged:
    // checks are frequent and refusing one changes nothing.
    ses.setPermissionCheckHandler((webContents, permission, _origin, details) => {
        const url = (details && details.requestingUrl) || (webContents ? webContents.getURL() : '');
        return isPermissionAllowed(permission, url, APP_PAGE_URL);
    });
    // HID, serial and USB devices: the Launcher never uses them from the page.
    ses.setDevicePermissionHandler(() => false);
}

// Utilities

registerSafe('open-external', async (event, url) => {
    if (!isSafeExternalUrl(url)) {
        logError(`Refused to open external URL: ${String(url).slice(0, 200)}`);
        return { success: false, error: 'Only http and https links can be opened.' };
    }
    await shell.openExternal(url);
    return { success: true };
});

module.exports = { createWindow, turnOffSpellChecker };
