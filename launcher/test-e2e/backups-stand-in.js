// =============================================================================
// FILE: launcher/test-e2e/backups-stand-in.js
// PURPOSE:
//   A stand-in for src/core/routes/backups.py and the server's program behind
//   it, for the screens' tests: a Coordinator with two backups and no second
//   place. come() is the server's visit. mark is put into every text that comes
//   from elsewhere.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

module.exports = function backupsStandIn(mark = '') {
    const HOUR = 3600 * 1000;
    const at = (hours) => new Date(Date.now() + hours * HOUR).toISOString();
    const asked = []; // every change: [method, body]
    const now = {
        server: true, silent: false, reported_at: at(0), result: null, asked: null, own: null, sovereign: true, may_change: true,
        report: {
            backups: [{ name: `nettrades-backup-1 ${mark}`, bytes: 1.4e9, encrypted: false, at: at(-8) }, { name: 'nettrades-backup-0.tar.gz.gpg', bytes: 1.3e9, encrypted: true, at: at(-32) }],
            folder: '/home/ada/.nettrades/backups', free_bytes: 210e9, next_at: at(16), checked_at: at(-8), place: null, uploads: true, uploaded_at: null, encrypted: false, restic: true, running: null,
        },
    };
    let order = null;
    let changed = null; // when a key file changed after the last kit
    const kit = () => ({ state: changed ? 'outdated' : 'current', last_kit_at: at(-200), last_kit_sha256: 'a'.repeat(64), keys_changed_at: changed || at(-300) });
    let count = 0;
    function answer(method, body) {
        const sent = body ? JSON.parse(body) : null;
        if (method !== 'GET') asked.push([method, sent]);
        if (method === 'DELETE') now.asked = null;
        if (method === 'POST') {
            if (sent.place && !sent.own) return [{ detail: `in 100% Sovereign AI backups stay on your own computers ${mark}` }, 409];
            order = sent;
            now.asked = { what: sent.what, place: sent.place || null, by: `Ada ${mark}`, at: at(0) };
        }
        return [now];
    }
    /** The server comes: it begins, or with a code it says why not, or it did it. */
    function come(how) {
        if (how === 'begins') { now.report.running = { what: order.what, since: at(0) }; return; }
        const ok = how === undefined;
        now.result = { id: `r${++count}`, what: order.what, place: order.place || '', ok, ...(!ok && { code: how, detail: mark }) };
        if (ok && ['use', 'forget'].includes(order.what)) changed = at(0);
        if (ok && order.what === 'use') { now.report.place = order.place; now.own = order.own; }
        if (ok && order.what === 'forget') { now.report.place = null; now.own = null; }
        if (ok && order.what === 'run') now.report.backups.unshift({ name: 'nettrades-backup-2.tar.gz', bytes: 1.5e9, encrypted: true, at: at(0) });
        now.report.running = null;
        now.asked = null;
    }
    return { answer, asked, come, kit, now };
};
