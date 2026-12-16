// =============================================================================
// FILE: launcher/window-guard.js
// PURPOSE:
//   Keep the Launcher window on its own page, and accept IPC only from it.
//   Without this, script that reached the renderer could send the window to
//   any web page, and that page would keep every window.api method
//   (Electron security checklist: "Disable or limit navigation", "Validate
//   the sender of all IPC messages"). Kept free of Electron so it can be
//   unit-tested.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const { pathToFileURL } = require('node:url');

function appPageUrl(indexPath) {
    return pathToFileURL(indexPath).href;
}

// True when url is the app page itself (file: URL, same path), ignoring
// #fragment and ?query. Paths compare decoded, and case-insensitively on
// Windows, so the check never refuses the real page over encoding.
function isAppPage(url, appUrl, platform = process.platform) {
    let a;
    let b;
    try {
        a = new URL(url);
        b = new URL(appUrl);
    } catch {
        return false;
    }
    if (a.protocol !== 'file:' || b.protocol !== 'file:' || a.host !== b.host) return false;
    const norm = (u) => {
        let p;
        try {
            p = decodeURIComponent(u.pathname);
        } catch {
            return null;
        }
        return platform === 'win32' ? p.toLowerCase() : p;
    };
    const pa = norm(a);
    return pa !== null && pa === norm(b);
}

// True when an IPC event comes from the main frame of the app window
// showing the app page.
function isTrustedSender(event, appWebContents, appUrl, platform = process.platform) {
    if (!event || !appWebContents || event.sender !== appWebContents) return false;
    const frame = event.senderFrame;
    if (!frame) return false;
    if (appWebContents.mainFrame && frame !== appWebContents.mainFrame) return false;
    return isAppPage(frame.url, appUrl, platform);
}

module.exports = { appPageUrl, isAppPage, isTrustedSender };
