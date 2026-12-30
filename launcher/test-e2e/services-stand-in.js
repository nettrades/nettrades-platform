// =============================================================================
// FILE: launcher/test-e2e/services-stand-in.js
// PURPOSE:
//   A stand-in for src/core/routes/service_desk.py and the server's program
//   behind it, for the screens' tests: services that run, one that can't be
//   stopped, and one that fails. come() is the server's visit. mark is put into
//   every text that comes from elsewhere.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

module.exports = function servicesStandIn(mark = '') {
    const asked = []; // every change: [method, body]
    const since = new Date(Date.now() - 3 * 86400e3 - 60e3).toISOString();
    const service = (name, may, more = {}) => ({ service: name, state: 'running', health: 'healthy', code: 0, since, restarts: 0, image: `example/${name}:1.0`, once: false, may, ...more });
    const now = {
        server: true, silent: false, reported_at: new Date().toISOString(), result: null, asked: null, may_change: true,
        services: [
            service('asr', ['restart', 'stop'], { health: 'unhealthy', restarts: 4 }),
            service('grafana', ['restart', 'stop'], { health: '' }),
            service('infra-migrate', [], { state: 'exited', health: '', once: true }),
            service('langgraph-server', ['restart']),
            service(`another ${mark}`, ['start'], { state: 'exited', health: '', image: `example ${mark}` }),
        ],
    };
    let order = null;
    let count = 0;
    function answer(method, body) {
        const sent = body ? JSON.parse(body) : null;
        if (method !== 'GET') asked.push([method, sent]);
        if (method === 'DELETE') now.asked = null;
        if (method === 'POST') {
            order = sent;
            now.asked = { ...sent, by: `Ada ${mark}`, at: now.reported_at };
        }
        return [now];
    }
    /** The server comes and does the order, or says why it can't. */
    function come(code = null) {
        now.asked = null;
        now.result = { id: String(count += 1), ...order, ok: !code, code };
        if (code) return;
        const it = now.services.find((s) => s.service === order.service);
        const stops = order.what === 'stop';
        Object.assign(it, { state: stops ? 'exited' : 'running', health: '', code: 0, since: new Date().toISOString(), may: stops ? ['start'] : it.may.includes('start') ? ['restart', 'stop'] : it.may });
    }
    return { answer, asked, come, now };
};
