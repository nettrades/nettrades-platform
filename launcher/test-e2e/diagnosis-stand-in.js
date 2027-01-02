// =============================================================================
// FILE: launcher/test-e2e/diagnosis-stand-in.js
// PURPOSE:
//   A stand-in for src/core/routes/diagnosis.py, for the screens' tests: two
//   things that don't work, one of them the cause of a third, one with a limit,
//   and some that work. mark is put into every text that comes from elsewhere.
//   done() ends the test of the connected systems. It also answers for what the
//   buttons beside a result ask for (#892): operate(method, path, body); and for
//   the support file (#893): support(method, body). The server brings it with
//   the second look.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

module.exports = function diagnosisStandIn(mark = '') {
    const asked = []; // every change: [method, path, body]
    const at = (minutes) => new Date(Date.now() - minutes * 60e3 - 5e3).toISOString();
    const check = (id, title, outcome, text, more = {}) => ({ id, title, means: `Without ${title} something is missing.`, outcome, because: null, text, todo: '', items: [], more: 0, at: at(0), ...more });
    const erp = { title: `Our ERP ${mark}`, text: 'The key isn\'t accepted.', todo: 'Give it a new key under Connections.', at: at(120), button: { do: 'test', name: 'erp' } };
    const now = { checking: false, details: false, may_change: true, works: false };
    const checks = () => [
        check('coordinator.database', 'Database', 'works', 'It answers.'),
        check('models', 'Models', 'works', `team/own${mark} can answer.`),
        check('server.programs', 'Programs on the server', 'fails', 'None of them comes any more.', { todo: 'On the server, run: systemctl list-timers \'nettrades-*\'', at: at(30), items: [{ title: '', text: `A check ${mark}`, todo: 'On the server: do this' }] }),
        check('server.backups', 'Backups', 'not_known', '', { because: 'server.programs' }),
        check('server.services', 'Services', 'limited', '1 of 12 need you.', { todo: 'Open Services.', items: [{ title: 'asr', text: 'It doesn\'t answer.', outcome: 'fails', button: { do: 'restart', name: 'asr' } }] }),
        now.works ? check('connections', 'Connected systems', 'works', '2 systems, and all of them answered.')
            : check('connections', 'Connected systems', 'fails', '1,021 of 1,022 systems didn\'t answer.', { items: [erp], more: 1020, at: at(120) }),
        check('coordinator.jobs', 'Background jobs', 'limited', '1 of 30 failed.', { items: [{ title: `Checks files ${mark}`, text: 'files.scan', button: { do: 'run', name: 'files.scan' } }] }),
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
    // What the buttons ask for. away: the next change gets no answer.
    const job = { name: 'files.scan', about: `Checks files ${mark}`, last_state: 'failed', last_started_at: 'then' };
    const desk = { asked: null, result: { id: 'old', what: 'restart', service: 'asr', ok: false, code: 'docker' } };
    function operate(method, path, body) {
        if (method !== 'GET') asked.push([method, path, body ? JSON.parse(body) : null]);
        if (now.away) return [{ detail: 'Asking the Coordinator failed' }, 502];
        if (path.startsWith('/connections/')) return [{ status: 'failed', problem: { wrong: 'The password isn\'t accepted.', todo: 'Enter it again.' } }, 200];
        if (path === '/jobs') {
            if (job.last_state === 'queued') Object.assign(job, { last_state: 'done', last_started_at: 'now' });
            return [[{ ...job }], 200];
        }
        if (path.startsWith('/jobs/')) {
            job.last_state = 'queued';
            return [{ status: 'queued' }, 202];
        }
        if (method === 'POST') desk.asked = JSON.parse(body);
        const said = [{ ...desk }, 200];
        // The server has come by the next time that somebody looks.
        if (method === 'POST') Object.assign(desk, { asked: null, result: { id: 'new', what: desk.asked.what, service: desk.asked.service, ok: true } });
        return said;
    }
    const file = () => ({ text: `NETTRADES support file ${mark}\nMissing: nothing\n`, by: `Ada ${mark}`, at: at(0), until: new Date(Date.now() + 14 * 86400e3).toISOString() });
    const made = { waiting: false, failed: false, late: false, keep_days: 14, file: null, looks: 0 };
    function support(method, body) {
        if (method !== 'GET') asked.push([method, '/diagnosis/support-file', body ? JSON.parse(body) : null]);
        if (method === 'POST') Object.assign(made, { waiting: true, file: null, looks: 0 });
        if (method === 'DELETE') made.file = null;
        if (method === 'GET' && made.waiting && ++made.looks > 1) Object.assign(made, { waiting: false, file: file() });
        return [{ ...made }, method === 'POST' ? 202 : 200];
    }
    return { answer, operate, support, asked, now, done: () => { now.checking = false; now.works = true; } };
};
