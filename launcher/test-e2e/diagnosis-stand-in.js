// =============================================================================
// FILE: launcher/test-e2e/diagnosis-stand-in.js
// PURPOSE:
//   A stand-in for src/core/routes/diagnosis.py, for the screens' tests: two
//   things that don't work, one of them the cause of a third, one with a limit,
//   and some that work. mark is put into every text that comes from elsewhere.
//   done() ends the test of the connected systems.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

module.exports = function diagnosisStandIn(mark = '') {
    const asked = []; // every change: [method, path, body]
    const at = (minutes) => new Date(Date.now() - minutes * 60e3 - 5e3).toISOString();
    const check = (id, title, outcome, text, more = {}) => ({ id, title, means: `Without ${title} something is missing.`, outcome, because: null, text, todo: '', items: [], more: 0, at: at(0), ...more });
    const erp = { title: `Our ERP ${mark}`, text: 'The key isn\'t accepted.', todo: 'Give it a new key under Connections.', at: at(120) };
    const now = { checking: false, details: false, may_change: true, works: false };
    const checks = () => [
        check('coordinator.database', 'Database', 'works', 'It answers.'),
        check('models', 'Models', 'works', `team/own${mark} can answer.`),
        check('server.programs', 'Programs on the server', 'fails', 'None of them comes any more.', { todo: 'On the server, run: systemctl list-timers \'nettrades-*\'', at: at(30) }),
        check('server.backups', 'Backups', 'not_known', '', { because: 'server.programs' }),
        check('server.services', 'Services', 'limited', '1 of 12 need you.', { todo: 'Open Services.', items: [{ title: 'asr', text: 'It doesn\'t answer.', outcome: 'fails' }] }),
        now.works ? check('connections', 'Connected systems', 'works', '2 systems, and all of them answered.')
            : check('connections', 'Connected systems', 'fails', '1,021 of 1,022 systems didn\'t answer.', { items: [erp], more: 1020, at: at(120) }),
        check('mail', 'Notifications by e-mail', 'not_used', 'No mail server is set up.'),
    ];
    const page = () => ({
        checks: checks().map((c) => (now.details ? { ...c, took_ms: 12, technical: c.id === 'connections' ? { erp: `HTTP 401 ${mark}` } : {} } : c)),
        checking: now.checking, may_change: now.may_change,
        details: now.details ? { until: new Date(Date.now() + 3600e3).toISOString(), by: `Ada ${mark}` } : null,
        versions: now.details ? { postgres: '16.9', migration: 80 } : null,
    });
    function answer(method, path, body) {
        if (method !== 'GET') asked.push([method, path, body ? JSON.parse(body) : null]);
        if (path === '/diagnosis/checks') now.checking = true;
        if (path === '/diagnosis/details') now.details = JSON.parse(body).on;
        return [page(), path === '/diagnosis/checks' ? 202 : 200];
    }
    return { answer, asked, now, done: () => { now.checking = false; now.works = true; } };
};
