// =============================================================================
// FILE: launcher/test/cluster-admin.test.js
// PURPOSE:
//   Making a cluster (cluster-admin.js): the computers to choose from, whether
//   a model fits, the order of the requests, and what a rule of the organisation
//   does to the cluster's model. The panel itself runs in test-e2e/web-cluster.js.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { advice, computersFor, fit, steps } = require('../cluster-admin');

const MODEL = { name: 'big', needs_mb: 20480 };
const pc = (memory_mb, online = true) => ({ memory_mb, online });

test('the computers to choose from', () => {
    const node = (node_id, role = 'rpc_worker') => ({ node_id, hostname: `host-${node_id}`, role, vram_total_mb: 8192, is_healthy: true });
    const mine = { id: 1, name: 'mine', members: ['a', 'gone'], computers: [{ node_key: 'a', name: 'host-a', memory_mb: 8192 }, { node_key: 'gone', name: 'attic', memory_mb: null }] };
    const other = { id: 2, name: 'other', members: ['b'], computers: [] };
    const list = computersFor(mine, [mine, other], [node('c'), node('b'), node('a'), node('x', 'worker')]);
    assert.deepEqual(list.map((c) => [c.key, c.online, c.elsewhere]), [['gone', false, ''], ['a', true, ''], ['b', true, 'other'], ['c', true, '']]);
    assert.deepEqual(computersFor(null, [mine], [node('a')]).map((c) => c.elsewhere), ['mine']);
});

test('whether a model fits', () => {
    assert.deepEqual(fit(undefined, []), { ok: false, text: '' });
    assert.match(fit(MODEL, []).text, /needs 20\.0 GB .* Choose computers/);
    assert.deepEqual(fit(MODEL, [pc(8192)]), { ok: false, text: 'Too little: big needs 20.0 GB, and the computer has 8.0 GB.' });
    assert.equal(fit(MODEL, [pc(10240), pc(10240)]).ok, true);
    const later = fit(MODEL, [pc(10240), pc(10240, false)]);
    assert.ok(later.ok && /online now have 10\.0 GB\. It waits/.test(later.text));
});

test('a cluster gains computers before its model changes, and loses them after', () => {
    const cluster = { id: 8, name: 'office', model_file: 'a.gguf', members: ['w1', 'w2'] };
    const same = { name: 'office', file: 'a.gguf', keys: ['w2', 'w1'] };
    assert.deepEqual(steps(cluster, same), []);
    assert.deepEqual(steps(cluster, { ...same, name: 'lab' }), [['PATCH', '/rpc-clusters/8', { name: 'lab' }]]);
    assert.deepEqual(steps(cluster, { ...same, keys: ['w1'] }), [['PUT', '/rpc-clusters/8/members', { node_keys: ['w1'] }]]);
    assert.deepEqual(steps(cluster, { ...same, file: 'b.gguf', keys: ['w2', 'w3'] }), [
        ['PUT', '/rpc-clusters/8/members', { node_keys: ['w1', 'w2', 'w3'] }],
        ['PATCH', '/rpc-clusters/8', { model_file: 'b.gguf' }],
        ['PUT', '/rpc-clusters/8/members', { node_keys: ['w2', 'w3'] }],
    ]);
});

test('a rule that keeps questions away from the model is said, with one that lets it answer', () => {
    const rules = (more, others) => ({ organisation: { choice: 'any', models: [], default_model: null, other_models: 'refuse', temperature: 0, seed: 7, changed_by: 'x', ...more }, installation_default: '', installation_default_from: 'served', ...others });
    assert.equal(advice(rules(), 'big'), null);
    assert.equal(advice(rules({ choice: 'fixed', models: ['big'], default_model: 'big' }), 'big'), null);
    assert.equal(advice(rules({ choice: 'listed', models: ['big', 'x'], default_model: 'x' }), 'big'), null);
    assert.equal(advice(rules({ default_model: 'auto' }), 'big'), null);
    const kept = { other_models: 'refuse', temperature: 0, seed: 7 };
    assert.deepEqual(advice(rules({ choice: 'fixed', models: ['x'], default_model: 'x' }), 'big').rule, { choice: 'fixed', models: ['big'], default_model: 'big', ...kept });
    assert.deepEqual(advice(rules({ choice: 'listed', models: ['x'], default_model: 'x' }), 'big').rule, { choice: 'listed', models: ['x', 'big'], default_model: 'big', ...kept });
    assert.deepEqual(advice(rules({ default_model: 'x' }), 'big').rule, { choice: 'any', models: [], default_model: 'big', ...kept });
    assert.match(advice(rules({}, { installation_default: 'x', installation_default_from: 'setting' }), 'big').text, /goes to x, not to big/);
});
