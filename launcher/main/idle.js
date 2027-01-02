// =============================================================================
// FILE: launcher/main/idle.js
// PURPOSE:
//   Windows only: tells the NODE of this computer how long nobody touched
//   keyboard or mouse (#173). Windows shows that to a program at the person's
//   screen, and not to the service that answers. With it, a computer that
//   somebody walked away from may answer several people of their organisation.
//
//   It goes to the program on this computer and nowhere else, and is written
//   down nowhere (nettrades-node/internal/presence).
//
//   While somebody works nothing is sent. After a minute without a touch a
//   report goes every ten seconds, and one at once when they are back.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026-2027 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const { powerMonitor } = require('electron');
const { nodeCall } = require('./node');

const LOOK_MS = 2000;
const STILL_SECONDS = 60; // less than any time that a person can choose
const AGAIN_MS = 10000; // the NODE forgets a report after 25 seconds

/** One look. Returns the seconds to report, or null for nothing. state is kept from look to look. */
function toReport(state, seconds, now) {
    const still = seconds >= STILL_SECONDS;
    const due = still ? now - state.at >= AGAIN_MS : state.still;
    if (!due) return null;
    Object.assign(state, { still, at: still ? now : -Infinity });
    return seconds;
}

/** Called once, when the NODE runs. Elsewhere the system says it by itself. */
function startIdleReports() {
    if (process.platform !== 'win32') return;
    const state = { still: false, at: -Infinity };
    setInterval(() => {
        const seconds = toReport(state, powerMonitor.getSystemIdleTime(), Date.now());
        // One that is lost counts as somebody at the computer, and the next comes soon.
        if (seconds !== null) nodeCall((c) => c.idle(seconds, process.pid));
    }, LOOK_MS).unref();
}

module.exports = { toReport, startIdleReports };
