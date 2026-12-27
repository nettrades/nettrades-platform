// =============================================================================
// FILE: launcher/permission-policy.js
// PURPOSE:
//   Decide which web permissions the Launcher page may use (issue #164,
//   Electron security checklist: "Handle session permission requests from
//   remote content").
//
//   By default Electron grants every permission a page asks for: camera,
//   microphone, notifications, location, USB, serial and HID devices, and
//   more. The Launcher page needs one of them: writing to the clipboard,
//   for its Copy buttons (Copy token, Copy logs). So the policy is an allow
//   list with that single entry, and only for the Launcher's own page
//   (window-guard.js isAppPage). Everything else is refused.
//
//   the main process installs it with session.setPermissionRequestHandler (a page
//   asks), setPermissionCheckHandler (a page checks whether it already may)
//   and setDevicePermissionHandler (HID, serial, USB device access).
//
//   Kept free of Electron, like window-guard.js, so it can be unit-tested.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const { isAppPage } = require('./window-guard');

// Electron's name for navigator.clipboard.writeText(). Reading the
// clipboard ('clipboard-read') is not needed and stays refused.
// Frozen, so no other code can add to the list at run time.
const ALLOWED_PERMISSIONS = Object.freeze(['clipboard-sanitized-write']);

// True when `permission`, asked for by the page at `requestingUrl`, may be
// granted. `appUrl` is the Launcher page's own file: URL (APP_PAGE_URL in
// the main process); `platform` only matters for Windows path comparison.
function isPermissionAllowed(permission, requestingUrl, appUrl, platform = process.platform) {
    if (!ALLOWED_PERMISSIONS.includes(permission)) return false;
    return isAppPage(requestingUrl, appUrl, platform);
}

module.exports = { ALLOWED_PERMISSIONS, isPermissionAllowed };
