// =============================================================================
// FILE: launcher/log-throttle.js
// PURPOSE:
//   Log a failing poll once, not every time it runs. The Demo status polls
//   langgraph-server every 5 seconds; when it is not running, each poll used
//   to write the same "fetchHealthNodes failed" line to the log. A failure is
//   now logged when it starts or its message changes, and one line is logged
//   when it recovers.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

function makeChangeLogger({ logError, logInfo }) {
    const last = new Map(); // key -> last failure message
    return {
        fail(key, message) {
            if (last.get(key) === message) return;
            last.set(key, message);
            logError(`${key} failed: ${message} (repeats are not logged until it changes or recovers)`);
        },
        ok(key) {
            if (!last.has(key)) return;
            last.delete(key);
            logInfo(`${key} recovered`);
        },
    };
}

module.exports = { makeChangeLogger };
