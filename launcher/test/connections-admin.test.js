// =============================================================================
// FILE: launcher/test/connections-admin.test.js
// PURPOSE:
//   The business systems (connections-admin.js): the name that is made of a
//   title, and what a connection says about itself. The panel itself runs in
//   test-e2e/web-pages.js.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { mineState, nameFrom, state } = require('../connections-admin');

test('a title becomes a name that the Coordinator takes', () => {
    const cases = [['Our ERP', 'our-erp'], ['  Büro: Köln  ', 'buro-koln'], ['会社', 'system'], ['check-in', 'system-check-in'], ['---', 'system'], [`${'a'.repeat(54)} b c`, 'a'.repeat(54)]];
    for (const [title, name] of cases) {
        assert.equal(nameFrom(title, []), name);
        assert.match(name, /^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$/);
    }
    assert.equal(nameFrom('Our ERP', ['our-erp', 'our-erp-2']), 'our-erp-3');
});

test('a connection says how it is, and stands out when somebody has to look', () => {
    const now = Date.parse('2026-12-26T12:00:00Z');
    const say = (more) => state({ status: 'ok', last_test_error: '', key_ends_on: null, capabilities: ['jobs.search'], enabled: true, ...more }, now);
    assert.deepEqual(say({}), ['On', false]);
    assert.deepEqual(say({ enabled: false }), ['Switched off', false]);
    assert.deepEqual(say({ capabilities: [] }), ['Nothing may be asked yet', true]);
    assert.deepEqual(say({ status: 'failed', last_test_error: 'the system can\'t be reached' }), ['Doesn\'t answer: the system can\'t be reached', true]);
    assert.deepEqual(say({ key_ends_on: '2027-03-01' }), ['On', false]);
    assert.deepEqual(say({ key_ends_on: '2027-01-05' }), ['Its key ends in 10 days', true]);
    assert.deepEqual(say({ key_ends_on: '2026-12-26' }), ['Its key ends today', true]);
    assert.deepEqual(say({ key_ends_on: '2026-12-01' }), ['Its key has ended', true]);
});

test('somebody\'s own access says whether they have to do something', () => {
    const now = Date.parse('2026-12-26T12:00:00Z');
    const say = (more) => mineState({ connected_at: '2026-12-01T00:00:00Z', key_ends_on: null, moved: false, ...more }, now);
    assert.deepEqual(say({}), ['Connected', false]);
    assert.deepEqual(say({ connected_at: null }), ['Not connected yet', true]);
    assert.deepEqual(say({ moved: true }), ['Its address has changed. Connect again', true]);
    assert.deepEqual(say({ key_ends_on: '2026-12-29' }), ['Its key ends in 3 days', true]);
    assert.deepEqual(say({ key_ends_on: '2026-12-01' }), ['Its key has ended', true]);
});
