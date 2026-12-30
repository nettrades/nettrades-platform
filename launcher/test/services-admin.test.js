// =============================================================================
// FILE: launcher/test/services-admin.test.js
// PURPOSE:
//   The services of the server (services-admin.js): what the page says about a
//   service and about an order. The panel itself runs in
//   test-e2e/web-services.js. page.test.js checks that every service of
//   docker-compose.yaml has a name, and the states.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { SERVICES, WHY, nameOf, said, since, stateHere, wordsOf } = require('../services-admin');

const program = fs.readFileSync(path.join(__dirname, '../../scripts/service-console.py'), 'utf8');

test('every reason of the server has words, and no others', () => {
    const codes = new Set([...program.matchAll(/Failed\("([a-z_]+)"/g)].map((m) => m[1]));
    assert.ok(codes.size > 4);
    assert.deepEqual([...codes].sort(), Object.keys(WHY).sort());
});

test('a service that must stay is one of the Coordinator\'s', () => {
    const stays = [...program.match(/STAYS = \{([^}]+)\}/)[1].matchAll(/"([^"]+)"/g)].map((m) => m[1]);
    assert.ok(stays.length > 5);
    for (const service of stays) assert.ok(Object.hasOwn(SERVICES, service), service);
});

test('one that somebody stopped is not finished', () => {
    const ended = { state: 'exited', health: '', code: 0 };
    assert.deepEqual(stateHere({ ...ended, once: true }), ['Finished', '', 4]);
    assert.deepEqual(stateHere({ ...ended, once: false }), ['Stopped', 'warn', 1]);
    assert.deepEqual(stateHere({ state: 'missing', health: '', code: 0, once: false }), ['Not started', 'warn', 2]);
    assert.deepEqual(stateHere({ state: 'running', health: 'unhealthy', code: 0, once: false }), ['Does not answer', 'bad', 0]);
});

test('for how long', () => {
    const now = Date.parse('2026-12-30T12:00:00Z');
    assert.equal(since('2026-12-30T11:59:30.123456789Z', now), 'for less than a minute');
    assert.equal(since('2026-12-30T11:59:00Z', now), 'for 1 minute');
    assert.equal(since('2026-12-30T07:00:00Z', now), 'for 5 hours');
    assert.equal(since('2026-12-20T07:00:00Z', now), 'for 10 days');
    for (const none of ['0001-01-01T00:00:00Z', null, '', 'x']) assert.equal(since(none, now), '');
});

test('the time is said only where Docker knows it', () => {
    const now = Date.parse('2026-12-30T12:00:00Z');
    const words = (state, health = '', code = 0, once = false) => wordsOf({ state, health, code, once, since: '2026-12-30T07:00:00Z' }, now);
    assert.equal(words('running', 'healthy'), '🟢 Running for 5 hours');
    assert.equal(words('exited', '', 137), '🔴 Stopped (code 137) for 5 hours');
    assert.equal(words('running', 'unhealthy'), '🔴 Does not answer');
    assert.equal(words('exited', '', 0, true), '⚪ Finished');
});

test('what an order did', () => {
    assert.equal(nameOf('constructor'), 'constructor');
    assert.deepEqual(said({ ok: true, what: 'restart', service: 'grafana' }), ['Charts was started again.', false]);
    assert.deepEqual(said({ ok: false, code: 'backup', what: 'stop', service: 'x' }), [`x: ${WHY.backup}`, true]);
    assert.deepEqual(said({ ok: false, code: 'new', what: 'stop', service: 'x' }), ["x: It didn't work.", true]);
});
