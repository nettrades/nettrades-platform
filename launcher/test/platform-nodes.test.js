// =============================================================================
// FILE: launcher/test/platform-nodes.test.js
// PURPOSE:
//   The computers of the GPUs tab (platform-nodes.js) come from the
//   Coordinator's GET /nodes, and a list that can't be read says why.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const { readNodes } = require('../platform-nodes');

function deps(status, body, apiKey = 'a-service-key-0123456789') {
    return {
        baseUrl: 'http://coordinator:8000',
        apiKey,
        fetch: async (url, init) => {
            assert.strictEqual(`${init.method} ${url}`, 'GET http://coordinator:8000/nodes');
            assert.strictEqual(init.headers['X-API-Key'], apiKey);
            return { ok: status < 400, status, json: async () => body };
        },
    };
}

// As src/core/app.py list_nodes() writes it.
const NODE = {
    node_id: 'nod_1', hostname: 'rig', role: 'rpc_worker', endpoint: '', is_healthy: true, draining: false,
    last_heartbeat: '2026-12-25T10:00:00.5', consecutive_failures: 0, gpu_utilization: { 1: 12.4, 0: 97.6 },
    cpu_utilization: 3, vram_total_mb: 49152, gpu_count: 2, model_cached: false,
    rpc_backends: ['10.0.0.4:50052', '10.0.0.4:50053'],
};

test('a computer that reports is online, with its cards and memory', async () => {
    assert.deepStrictEqual(await readNodes(deps(200, { nodes: [NODE] })), {
        error: null,
        nodes: [{
            node_id: 'nod_1', hostname: 'rig', role: 'GPU worker', status: 'online', gpu_count: 2, vram_mb: 49152,
            utilisation: [{ index: 0, percent: 98 }, { index: 1, percent: 12 }],
            addresses: ['10.0.0.4:50052', '10.0.0.4:50053'],
            // The Coordinator's clock is UTC, whatever zone this computer is in.
            last_seen: '2026-12-25T10:00:00.5Z',
        }],
    });
});

test('the state says whether work can go there', async () => {
    const states = [
        [{ last_heartbeat: null, is_healthy: false }, 'waiting'],
        [{ is_healthy: false }, 'offline'],
        [{ draining: true }, 'draining'],
        [{}, 'online'],
    ];
    for (const [is, want] of states) {
        const { nodes } = await readNodes(deps(200, { nodes: [{ ...NODE, ...is }] }));
        assert.strictEqual(nodes[0].status, want);
    }
});

test('computers are sorted by name, and missing values are not made up', async () => {
    const { nodes } = await readNodes(deps(200, { nodes: [NODE, { node_id: 7, role: 'inference_server' }, null, {}] }));
    assert.deepStrictEqual(nodes.map((n) => n.hostname), ['7', 'rig']);
    assert.deepStrictEqual(nodes[0], {
        node_id: '7', hostname: '7', role: 'NODE', status: 'waiting', gpu_count: 0, vram_mb: 0,
        utilisation: [], addresses: [], last_seen: null,
    });
});

test('a list that can not be read says why', async () => {
    assert.match((await readNodes(deps(401, { detail: 'Invalid API key' }))).error, /Invalid API key/);
    assert.match((await readNodes(deps(200, {}))).error, /no list of computers/);
    assert.match((await readNodes(deps(200, { nodes: [] }, ''))).error, /You are not signed in to your organisation/);
    const gone = { baseUrl: 'http://c', apiKey: 'k', fetch: async () => { throw Object.assign(new Error('x'), { cause: { code: 'ECONNREFUSED' } }); } };
    assert.deepStrictEqual(await readNodes(gone), { nodes: [], error: 'The Coordinator can\'t be reached (ECONNREFUSED).' });
});

test('platform-nodes.js is packaged', () => {
    const pkg = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'package.json'), 'utf8'));
    assert.ok(pkg.build.files.includes('platform-nodes.js'));
});
