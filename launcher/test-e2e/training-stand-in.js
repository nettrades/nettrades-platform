// =============================================================================
// FILE: launcher/test-e2e/training-stand-in.js
// PURPOSE:
//   A stand-in for src/core/routes/training.py and the server's program behind
//   it, for the screens' tests: a server with one graphics card that its own model
//   fills. come() is the server's visit. mark is put into every text that comes
//   from elsewhere.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2027 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

module.exports = function trainingStandIn(mark = '', installed = false) {
    const asked = []; // every change: [method, path, body]
    const model = (id, name, card_gb, bytes) => ({ id, name: `${name}${mark}`, licence: 'Apache-2.0', card_gb, memory_gb: card_gb * 2, bytes, here: false });
    const now = {
        server: true, silent: false, reported_at: new Date().toISOString(), result: null, asked: null, may_change: true, examples: [], learned: {}, comparisons: {}, workspaces: [{ workspace_id: 'wsp_1', name: `Service ${mark}` }],
        report: {
            installed, why_not: '', download_gb: 4, kept_gb: 11, driver: 580,
            cards: [{ name: `Card 16 GB${mark}`, total: 16, free: 1.5, driver: 610 }], memory_gb: 20, free_bytes: 200e9,
            answering: ['llama-cpp'], stopped: [], models: [model('tiny', 'Tiny 135M', 1, 0.3e9), model('middle', 'Middle 4B', 10, 8e9), model('huge', 'Huge 70B', 48, 140e9)],
            trainings: [], work: null, failed: null,
        },
    };
    // What GET /training/experts says: turned off at first.
    const experts = { on: false, workspaces: [] };
    let order = null;
    let count = 0;
    function answer(method, path, body) {
        const sent = body ? JSON.parse(body) : null;
        if (method !== 'GET') asked.push([method, path, sent]);
        if (path.startsWith('/records/')) return [{ name: path.slice(9), markdown: `# Record of the model ${path.slice(9)}\n${mark}` }];
        if (path === '/experts' && method === 'GET') return [experts];
        if (path === '/experts') {
            now.examples.push({ id: 'trx_00000000000000e0', name: sent.name, good: 92, twice: 1, private: 4, workspace_id: sent.workspace_id, experts: true, added_by: `Ada ${mark}`, added_at: now.reported_at });
            return [{ ...now, added: { good: 92, kept_back: 23, left_out: { twice: 1, private: 4 } } }, 201];
        }
        if (path === '/examples') {
            now.examples.push({ id: 'trx_0123456789abcdef', name: sent.name, good: 240, twice: 2, private: 3, workspace_id: sent.workspace_id, experts: false, added_by: `Ada ${mark}`, added_at: now.reported_at });
            return [{ ...now, added: { good: 240, twice: 2, private: 3 } }, 201];
        }
        if (path.startsWith('/examples/')) now.examples = [];
        if (path === '/orders' && method === 'DELETE') now.asked = null;
        if (path === '/orders' && method === 'POST') {
            order = sent;
            now.asked = { what: sent.what, name: sent.name || null, model: sent.model || null, by: `Ada ${mark}`, at: now.reported_at };
        }
        return [now];
    }
    /** The server comes. change: what the running training is like then. */
    function come(change = {}) {
        const { report } = now;
        if (now.asked) {
            now.asked = null;
            now.result = { id: String(count += 1), what: order.what, name: order.name || null, ok: true };
            const training = report.trainings.find((t) => t.name === order.name);
            if (order.what === 'install') report.work = { what: 'install', name: null };
            if (order.what === 'uninstall') report.installed = false;
            if (order.what === 'start') report.trainings.unshift({ name: order.name, model: order.model, examples: 240, at: now.reported_at, progress: null, why: '', bytes: 0, offered: false });
            if (['start', 'go_on'].includes(order.what)) {
                Object.assign(training || report.trainings[0], { state: 'runs', phase: 'prepares', why: '' });
                report.work = { what: 'train', name: order.name };
                report.stopped = order.stop_model ? ['llama-cpp'] : [];
            }
            if (order.what === 'stop') [report.trainings[0].state, report.work, report.stopped] = ['stopped', null, []];
            if (order.what === 'offer') training.offered = true;
            if (order.what === 'ask') {
                report.work = { what: 'ask', name: order.name };
                now.comparisons = { [order.name]: { state: 'server', why: '', in_use: null, questions: 24, verdict: 'open', counts: { open: 24, trained: 0, in_use: 0, both: 0, neither: 0 } } };
            }
            if (order.what === 'folder') report.work = { what: 'folder', name: order.name };
            if (order.what === 'delete') report.trainings = report.trainings.filter((t) => t !== training);
        }
        if (change === 'installed') [report.installed, report.work] = [true, null];
        else if (change === 'folder') [report.trainings[0].folder, report.work] = [true, null];
        else if (report.trainings[0]) Object.assign(report.trainings[0], change);
        if (['complete', 'failed'].includes(change.state)) [report.work, report.stopped] = [null, []];
    }
    return { now, asked, experts, answer, come };
};
