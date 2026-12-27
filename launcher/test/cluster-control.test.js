// =============================================================================
// FILE: launcher/test/cluster-control.test.js
// PURPOSE:
//   The RPC cluster from the Launcher (cluster-control.js, in the main
//   process): which cluster the page shows, starting and stopping it, and the
//   Coordinator's reason when it refuses. The page never names an address.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const test = require('node:test');
const assert = require('node:assert');
const { readCluster, switchCluster } = require('../cluster-control');

const KEY = 'a-service-key-0123456789';

/** A Coordinator that remembers what it was asked. answers: { 'GET /path': [status, body] } */
function coordinator(answers, apiKey = KEY) {
    const asked = [];
    return {
        asked,
        deps: {
            baseUrl: 'http://coordinator:8000',
            apiKey,
            fetch: async (url, init) => {
                const what = `${init.method} ${url.replace('http://coordinator:8000', '')}`;
                asked.push(what);
                assert.strictEqual(init.headers['X-API-Key'], KEY);
                const [status, body] = answers[what] || [404, { detail: 'Not Found' }];
                return { ok: status < 400, status, json: async () => body };
            },
        },
    };
}

test('it shows the cluster that is started, not always the first one', async () => {
    const c = coordinator({ 'GET /rpc-clusters': [200, { clusters: [{ id: 3, running: false }, { id: 8, running: true, name: 'lab' }] }] });
    assert.deepStrictEqual(await readCluster(c.deps), { success: true, data: { id: 8, running: true, name: 'lab' } });
});

test('while none is started it shows the first one, and without any it says so', async () => {
    const c = coordinator({ 'GET /rpc-clusters': [200, { clusters: [{ id: 3, running: false }, { id: 8, running: false }] }] });
    assert.strictEqual((await readCluster(c.deps)).data.id, 3);
    const none = coordinator({ 'GET /rpc-clusters': [200, { clusters: [] }] });
    assert.deepStrictEqual(await readCluster(none.deps), { success: true, data: null });
});

test('a Coordinator that does not answer is said', async () => {
    const c = coordinator({});
    c.deps.fetch = async () => { throw Object.assign(new Error('x'), { cause: { code: 'ECONNREFUSED' } }); };
    const r = await readCluster(c.deps);
    assert.strictEqual(r.success, false);
    assert.match(r.error, /can't be reached \(ECONNREFUSED\)/);
    // A computer without a Coordinator has no service key, and nobody is asked.
    const alone = coordinator({}, '');
    assert.match((await readCluster(alone.deps)).error, /You are not signed in to your organisation/);
    assert.deepStrictEqual(alone.asked, []);
});

test('start and stop name the cluster that is on the page', async () => {
    const c = coordinator({
        'POST /rpc-clusters/8/start': [202, { id: 8, running: true }],
        'POST /rpc-clusters/8/stop': [200, { id: 8, running: false }],
    });
    assert.deepStrictEqual(await switchCluster(c.deps, { id: 8, on: true }), { success: true, data: { id: 8, running: true } });
    assert.deepStrictEqual(await switchCluster(c.deps, { id: 8, on: false }), { success: true, data: { id: 8, running: false } });
    assert.deepStrictEqual(c.asked, ['POST /rpc-clusters/8/start', 'POST /rpc-clusters/8/stop']);
});

test("a refusal carries the Coordinator's own reason", async () => {
    const why = 'qwen needs 40.0 GB of graphics memory. The cluster has no computers yet.';
    const c = coordinator({ 'POST /rpc-clusters/8/start': [409, { detail: { error: why } }] });
    assert.deepStrictEqual(await switchCluster(c.deps, { id: 8, on: true }), { success: false, error: why });
});

test('anything but a cluster and on or off is refused here', async () => {
    const c = coordinator({});
    for (const bad of [undefined, {}, { id: 8 }, { id: '8', on: true }, { id: '../x', on: true }, { id: 0, on: true }, { id: 1.5, on: true }, { id: 8, on: 'yes' }]) {
        assert.deepStrictEqual(await switchCluster(c.deps, bad), { success: false, error: 'No cluster was named.' });
    }
    assert.deepStrictEqual(c.asked, []);
});
