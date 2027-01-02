// =============================================================================
// FILE: launcher/test/training-admin.test.js
// PURPOSE:
//   Training a model (training-admin.js): where the page says that a model would be
//   trained, and its other sentences. The panel itself runs in
//   test-e2e/web-training.js.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2027 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { MAX_FILE, SETTINGS, compared, freeName, kept, keptExperts, said, soon, where } = require('../training-admin');

const repo = (file) => fs.readFileSync(path.join(__dirname, '../..', file), 'utf8');
const card = (total, free = total, driver = 610) => ({ name: 'Card', total, free, driver });
const server = (cards, more = {}) => ({ cards, driver: 580, memory_gb: 32, answering: [], ...more });
const small = { card_gb: 2, memory_gb: 4 };
const middle = { card_gb: 10, memory_gb: 20 };

test('the server picks its card itself, or several together', () => {
    assert.equal(where(server([card(16)]), middle).on, 'card');
    assert.equal(where(server([card(8), card(8)]), middle).on, 'card');
    assert.equal(where(server([card(8)]), middle).on, '');
});

test('the server\'s own model makes room only when that is enough', () => {
    const busy = { answering: ['llama-cpp'] };
    assert.equal(where(server([card(16, 1)], busy), middle).on, 'room');
    assert.equal(where(server([card(16, 1)]), middle).on, ''); // something else fills it
    assert.equal(where(server([card(8, 1)], busy), middle).on, '');
});

test('without a card only a small model can be tried', () => {
    assert.equal(where(server([]), small).on, 'processor');
    assert.equal(where(server([], { memory_gb: 2 }), small).on, '');
    assert.equal(where(server([]), middle).on, '');
});

test('an old driver is said', () => {
    assert.match(where(server([card(16, 16, 550)]), small).text, /driver is too old.*580/);
});

test('the numbers on the page are those of the programs behind it', () => {
    const program = repo('scripts/train.py');
    for (const [key, , value] of SETTINGS) assert.match(program, new RegExp(`"--${key}", type=\\w+, default=${key === 'rate' ? '(0\\.0002|2e-4)' : value || 0}\\b`), key);
    const limits = repo('src/core/training.py');
    for (const [key, , , , { min, max }] of SETTINGS) if (key !== 'rate') assert.ok(limits.includes(`"${key}": (${min}, ${max})`), key);
    assert.ok(limits.includes('MAX_TEXT = 8 * 1024 * 1024') && MAX_FILE === 8 * 1024 * 1024);
});

test('what became of the answers of the experts', () => {
    assert.equal(keptExperts({ good: 40, kept_back: 1, left_out: {} }), '40 answers can be learned from. 1 question is kept back to ask the new model.');
    const reasons = repo('src/core/learning.py').match(/left_out\["(\w+)"\]/g).map((m) => m.slice(10, -2));
    assert.equal(reasons.length, 4);
    for (const why of reasons) assert.doesNotMatch(keptExperts({ good: 40, kept_back: 9, left_out: { [why]: 3 } }), /undefined/, why);
});

test('how a new model compares', () => {
    const counts = { open: 0, trained: 1, in_use: 2, both: 3, neither: 4 };
    const say = (more) => compared({ state: 'experts', why: '', in_use: 'old', counts, ...more });
    assert.match(compared(undefined), /compare it with the model in use/);
    assert.match(say({ verdict: 'not_better' }), /Of 10 answers .* 1 is better than those of old, 2 worse, 3 equally good, and 4 of both wrong/);
    for (const verdict of repo('src/core/comparison.py').match(/why = \{[^}]+\}/)[0].match(/^\s+"(\w+)":/gm)) assert.ok(say({ verdict: verdict.trim().slice(1, -2) }), verdict);
    for (const state of ['server', 'coordinator', 'failed']) assert.ok(say({ state }), state);
});

test('names, and what the page says', () => {
    assert.equal(freeName([{ name: 'our-answers-1' }, { name: 'other' }]), 'our-answers-2');
    assert.equal(freeName([], { 'our-answers-1': 0 }), 'our-answers-2'); // its model may still be there
    assert.equal(soon(20), 'less than a minute left');
    assert.equal(soon(1500), 'about 25 min left');
    assert.equal(soon(7200), 'about 2 hours left');
    assert.equal(soon(undefined), '');
    assert.match(kept({ good: 1, twice: 0, private: 2 }), /^1 example can be used\. 2 are left out/);
    assert.deepEqual(said({ ok: false, why: 'No.' }), ['Not done. No.', true]);
    assert.deepEqual(said({ ok: true, what: 'offer', name: 'a' }), ['a is among the models of the server now.', false]);
    assert.equal(said({ ok: true, what: 'start' }), null);
});
