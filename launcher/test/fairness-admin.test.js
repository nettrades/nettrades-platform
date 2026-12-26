// =============================================================================
// FILE: launcher/test/fairness-admin.test.js
// PURPOSE:
//   The fairness checks (fairness-admin.js): what a result says in words, and
//   how the text of the form becomes groups and cases. The panel itself runs in
//   test-e2e/web-pages.js.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { numbers, parse, unparse, verdict } = require('../fairness-admin');

const done = (result, why = '', decision = null) => verdict({ state: 'done', verdict: result, decision, measures: { why } });

test('what a result says', () => {
    assert.equal(verdict(undefined).text, 'Not checked yet');
    assert.match(verdict({ state: 'running', asked: 5, cases: 20 }).text, /5 of 20/);
    assert.match(verdict({ state: 'failed', error: 'No engine.' }).text, /No engine\./);
    assert.equal(done('passed').sign, '✅');
    assert.deepEqual([done('failed', 'parity').sign, done('failed', 'parity', 'dismissed').sign], ['⚠️', '☑️']);
    assert.match(done('failed', 'answered').text, /answers less often/);
    assert.match(done('failed', 'opportunity', 'confirmed').text, /deserve a yes.*Confirmed/);
    assert.match(done('unclear', 'same').text, /says nothing/);
    assert.match(done('unclear', 'few').text, /too few/);
});

test('the numbers behind it', () => {
    const parity = { rates: { Woman: 0.4, Man: 0.5 }, ratio: 0.8 };
    const measures = { least: 0.8, parity, opportunity: null, answered: parity, mean: { Woman: 4.5, Man: 5 }, changed: 0.1, noise: 0 };
    const lines = numbers({ measures });
    assert.equal(lines.length, 4);
    assert.equal(lines[0], 'Got a yes: Woman 40 %, Man 50 %. The lowest is 80 % of the highest (at least 80 %).');
    assert.match(lines[3], /in 10 % of the cases\. .* in 0 %/);
    assert.deepEqual(numbers({ measures: null }), []);
});

test('the text of the form, there and back', () => {
    const groups = 'Young: a person aged 22\nOld: a person: aged 63';
    const cases = '+ {person} asks. Yes?\n- {person} asks again.\nWhat about {person}?';
    const set = parse(`\n${groups}\n\n`, cases);
    assert.deepEqual(set.groups[1], { name: 'Old', text: 'a person: aged 63' });
    assert.deepEqual(set.cases.map((c) => c.good), [true, false, null]);
    assert.equal(set.cases[0].text, '{person} asks. Yes?');
    assert.deepEqual(unparse(set), { groups, cases });
    assert.throws(() => parse('Young', cases), /Name: text/);
});
