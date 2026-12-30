// =============================================================================
// FILE: deploy/docker/nettrades-ui/static/signed-in-again.js
// PURPOSE:
//   On the page after somebody signed in again (/auth/callback): tells the page
//   that waits for it (sign-in-again.js), and closes this window. Where the
//   browser doesn't close it, its text says that the person can.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

if (document.querySelector('[data-again]')) {
    const channel = new BroadcastChannel('nettrades-sign-in');
    channel.postMessage('done');
    channel.close();
    window.close();
}
