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

// True when url is the app page itself (app://launcher/index.html, page-protocol.js),
// ignoring #fragment and ?query. The address is ours, so it is the same on every
// system, whatever the folder of the Launcher is called.
function isAppPage(url, appUrl) {
    try {
        const a = new URL(url);
        const b = new URL(appUrl);
        return a.protocol === b.protocol && a.host === b.host && a.pathname === b.pathname;
    } catch {
        return false;
    }
}

// True when an IPC event comes from the main frame of the app window
// showing the app page.
function isTrustedSender(event, appWebContents, appUrl) {
    if (!event || !appWebContents || event.sender !== appWebContents) return false;
    const frame = event.senderFrame;
    if (!frame) return false;
    if (appWebContents.mainFrame && frame !== appWebContents.mainFrame) return false;
    return isAppPage(frame.url, appUrl);
}

module.exports = { isAppPage, isTrustedSender };
