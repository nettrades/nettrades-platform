// =============================================================================
// FILE: launcher/test-e2e/updates-stand-in.js
// PURPOSE:
//   A stand-in for src/core/routes/updates.py, for the screens' tests: a
//   Coordinator with a patch that comes later, and a new major version that
//   waits. mark is put into every text that comes from elsewhere.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

module.exports = function updatesStandIn(mark = '') {
    const asked = []; // every change: [method, path, body]
    const now = {
        updater: true, silent: false, reported_at: '2026-12-26T10:00:00Z', settings: {}, decision: null, asked: null, may_change: true,
        report: {
            installed: '1.4.0', available: '1.5.0', result: 'put off until 2027-01-02 02:00', checked_at: '2026-12-26T02:10:00Z', time_zone: 'GMT', fixed: ['channel'],
            policy: { automatic: true, channel: 'stable', window_start: '02:00', window_end: '04:00', defer_days: 7 },
            next: { version: '2.0.0', published: '2026-12-20T10:00:00Z', result: 'it is a new major version, which an administrator approves first', changes: [`Sign-in looks different ${mark}`, 'The old API is gone.'] },
            history: [{ at: '2026-12-20T02:10:00Z', from: '1.4.0', to: '1.4.1', result: 'went back', reason: `health gate: no answer ${mark}`, by_hand: false }, { at: '2026-12-10T02:10:00Z', from: '1.3.0', to: '1.4.0', result: 'installed', by_hand: false }],
        },
    };
    function answer(method, path, body) {
        const sent = body ? JSON.parse(body) : null;
        if (method !== 'GET') asked.push([method, path, sent]);
        if (path.endsWith('/approval')) now.decision = { major: sent ? sent.major : 0, by: `Ada ${mark}`, at: '2026-12-26T10:00:00Z', where: 'here' };
        if (path.endsWith('/settings')) {
            if (sent.window_end === '02:00') return [{ detail: `the hours begin and end at the same time ${mark}` }, 422];
            Object.assign(now.settings, sent);
        }
        if (path.endsWith('/requests')) now.asked = { what: sent.what, by: 'Ada', at: '2026-12-26T10:00:00Z' };
        return [now];
    }
    return { answer, asked };
};
