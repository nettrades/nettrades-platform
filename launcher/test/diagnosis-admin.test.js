// =============================================================================
// FILE: launcher/test/diagnosis-admin.test.js
// PURPOSE:
//   The Diagnosis page (diagnosis-admin.js): the order of the checks, one cause
//   in place of many faults, and what it says when the Coordinator is away. The
//   panel itself runs in test-e2e/web-diagnosis.js.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { DO, OUTCOMES, ago, failure, inOrder, ranAs, summary } = require('../diagnosis-admin');
const { inVain, nameOf } = require('../support-file-admin');

const check = (id, outcome, because = null) => ({ id, outcome, because });
const ids = (rows) => rows.map((c) => c.id);

test('what needs somebody comes first, the worst before the rest', () => {
    const sorted = inOrder([check('a', 'works'), check('b', 'limited'), check('c', 'not_used'), check('d', 'not_known'), check('e', 'fails')]);
    assert.deepEqual([ids(sorted.needs), ids(sorted.works), ids(sorted.unused)], [['e', 'b', 'd'], ['a'], ['c']]);
    assert.equal(summary(sorted), '1 doesn\'t work, and 1 works with a limit.');
});

test('one cause is one line, and names what nobody can look at because of it', () => {
    const sorted = inOrder([check('database', 'fails'), check('models', 'not_known', 'database'), check('mail', 'not_known', 'database')]);
    assert.deepEqual(ids(sorted.needs), ['database']);
    assert.deepEqual(ids(sorted.needs[0].behind), ['models', 'mail']);
    assert.equal(summary(sorted), '1 doesn\'t work.');
});

test('no check gets lost: a cause that this page does not know, and an outcome that is new', () => {
    const sorted = inOrder([check('a', 'not_known', 'somewhere'), check('b', 'something-new')]);
    assert.deepEqual(ids(sorted.needs).sort(), ['a', 'b']);
});

test('not known is not said to work', () => {
    assert.equal(summary(inOrder([check('a', 'works'), check('b', 'not_known')])), 'Nothing that could be looked at has a fault.');
    assert.equal(summary(inOrder([check('a', 'works'), check('b', 'not_used')])), 'Everything works.');
});

test('the outcomes are those of the Coordinator', () => {
    const source = fs.readFileSync(path.join(__dirname, '../../src/core/diagnosis.py'), 'utf8');
    const there = [...source.matchAll(/^(?:WORKS|LIMITED|FAILS|NOT_KNOWN|NOT_USED) = "(\w+)"/gm)].map((m) => m[1]);
    assert.deepEqual(Object.keys(OUTCOMES).sort(), there.sort());
});

test('a person reads when something was looked at', () => {
    const now = Date.parse('2027-01-02T12:00:00Z');
    const said = (at) => ago(at, now);
    assert.deepEqual(['2027-01-02T11:59:30Z', '2027-01-02T12:00:09Z', '2027-01-02T11:59:00Z', '2027-01-02T10:00:00Z', '2026-12-30T12:00:00Z'].map(said),
        ['just now', 'just now', '1 minute ago', '2 hours ago', '3 days ago']);
});

test('a job has run again only when a new run has ended', () => {
    const job = (last_state, last_started_at) => ({ about: 'Checks files', last_state, last_started_at });
    for (const waits of [undefined, job('queued', 'old'), job('running', 'new'), job('failed', 'old'), job('done', 'old')]) assert.equal(ranAs(waits, 'old'), null);
    assert.deepEqual(ranAs(job('done', 'new'), 'old'), ['“Checks files” ran without an error.', false]);
    assert.equal(ranAs(job('failed', 'new'), 'old')[1], true);
});

test('the Coordinator names no operation that this page has no button for', () => {
    const source = fs.readFileSync(path.join(__dirname, '../../src/core/diagnosis.py'), 'utf8');
    const named = [...source.matchAll(/"do": "(\w+)"/g)].map((m) => m[1]);
    assert.deepEqual(named.sort(), ['run', 'test']);
    assert.match(source, /for do in \("start", "restart"\)/);
    assert.deepEqual(Object.keys(DO).sort(), ['restart', 'run', 'start', 'test']);
});

test('without the Coordinator the page says where to look instead', () => {
    for (const r of [{ status: 502, data: { detail: 'Asking the Coordinator failed' } }, { status: 503 }, { status: 0, error: 'no connection' }]) {
        assert.match(failure(r), /run this on its server: \.\/scripts\/nettrades doctor$/);
    }
    assert.match(failure({ status: 404, data: { detail: 'Not Found' } }), /too old/);
    assert.equal(failure({ status: 403, data: { detail: 'This needs the role admin.' } }), 'This needs the role admin.');
});

test('the support file: what the page says when none came, and the name of the saved one', () => {
    assert.equal(inVain({ waiting: false, failed: false, late: false }), '');
    assert.equal(inVain({ waiting: true, failed: false, late: false }), '');
    for (const one of [{ failed: true, late: false }, { failed: false, late: true }]) assert.match(inVain({ waiting: false, ...one }), /on the server: \.\/scripts\/nettrades support-file$/);
    assert.equal(nameOf('2027-01-02T03:04:05.678+00:00'), 'nettrades-support-2027-01-02T03-04.txt');
});
