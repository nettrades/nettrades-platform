// =============================================================================
// FILE: launcher/test/my-changes.test.js
// PURPOSE:
//   The changes that were proposed to somebody (my-changes.js): what a state
//   means in words, and what a change is about. The panel itself runs in
//   test-e2e/web-pages.js, against the page /keys.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { about, label, outcome } = require('../my-changes');

test('a person reads what became of a change, and what they have to look at', () => {
    const say = (state, said = '') => outcome({ state, said });
    assert.deepEqual(say('done'), ['Made', false]);
    assert.deepEqual(say('refused'), ['Not made: you didn\'t allow it', false]);
    assert.deepEqual(say('expired'), ['Not made: nobody answered in time', false]);
    assert.deepEqual(say('failed', 'the record is another by now'), ['Not made: the record is another by now', false]);
    assert.deepEqual(say('failed'), ['Not made', false]);
    assert.deepEqual(say('unknown', 'no answer came back'), ['Nobody knows whether it was made. Look in the system', true]);
    assert.deepEqual(say('waiting'), ['Waits for your answer in the Launcher', true]);
    assert.deepEqual(say('postponed'), ['postponed', true]); // of a newer Coordinator
});

test('every state that the Coordinator can give has words', () => {
    const migrations = path.join(__dirname, '../../deploy/docker/migrations/nettrades_infra');
    const file = fs.readdirSync(migrations).find((f) => f.endsWith('_connected_changes.sql'));
    const [, listed] = fs.readFileSync(path.join(migrations, file), 'utf8').match(/CHECK \(state IN \(([^)]+)\)\)/);
    const states = [...listed.matchAll(/'(\w+)'/g)].map((m) => m[1]);
    assert.ok(states.length >= 6);
    for (const state of [...states, 'expired']) assert.notEqual(outcome({ state, said: '' })[0], state);
});

test('a change is called after its record, or after the name of the new one', () => {
    assert.equal(about({ record: { id: 7, name: 'Office Design' }, fields: [{ name: 'name', old: 'Office Design', new: 'Offices' }] }), 'Office Design');
    assert.equal(about({ record: { id: 7, name: '' }, fields: [] }), '7');
    assert.equal(about({ record: null, fields: [{ name: 'description', old: null, new: 'x' }, { name: 'name', old: null, new: 'Call Anna' }] }), 'Call Anna');
    assert.equal(about({ record: null, fields: [] }), '');
    assert.equal(label('expected_revenue'), 'Expected revenue');
});
