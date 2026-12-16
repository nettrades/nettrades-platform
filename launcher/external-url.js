// =============================================================================
// FILE: launcher/external-url.js
// PURPOSE:
//   Decide whether a URL may be handed to shell.openExternal. Only http and
//   https are allowed: other schemes (file:, smb:, ms-msdt:, custom app
//   protocols) make the OS run a handler, which turns any script injection
//   in the renderer into code execution. URLs with embedded credentials are
//   refused too. Kept free of Electron so it can be unit-tested.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

function isSafeExternalUrl(url) {
    if (typeof url !== 'string' || url.length > 2048) return false;
    let u;
    try {
        u = new URL(url);
    } catch {
        return false;
    }
    if (u.protocol !== 'https:' && u.protocol !== 'http:') return false;
    if (u.username || u.password) return false;
    return u.hostname.length > 0;
}

module.exports = { isSafeExternalUrl };
