// =============================================================================
// FILE: launcher/test/updates-admin.test.js
// PURPOSE:
//   The Coordinator's updates (updates-admin.js): what the screen says in each
//   situation, and when it offers something. The panel itself runs in
//   test-e2e/web-pages.js.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { newer, settings, state, told, waiting } = require('../updates-admin');

const NEXT = { version: '2.0.0', changes: ['Sign-in looks different.'] };
const data = (report = {}, more = {}) => ({
    updater: true, silent: false, reported_at: '2026-12-26T10:00:00Z', settings: {}, decision: null, asked: null, may_change: true,
    report: { installed: '1.4.0', available: '1.4.0', result: 'it is installed already', fixed: [], history: [], policy: { automatic: true, channel: 'stable', window_start: '02:00', window_end: '04:00', defer_days: 0 }, ...report },
    ...more,
});

test('an installation without an updater says what to do instead', () => {
    assert.match(state({ updater: false, report: null, settings: {}, decision: null }).text, /git and the installer/);
});

test('up to date: patches come by themselves, in the hours that count', () => {
    assert.match(state(data()).text, /newest of version 1\. Patches come by themselves, between 02:00 and 04:00/);
    const chosen = data({ fixed: ['window_end'] }, { settings: { window_start: '01:00', window_end: '09:00', automatic: false } });
    assert.deepEqual([settings(chosen).window_start, settings(chosen).window_end], ['01:00', '04:00']);
    assert.match(state(chosen).text, /Automatic updates are off/);
    assert.equal(newer(chosen), false);
});

test('a patch comes by itself, or says why not', () => {
    assert.match(state(data({ available: '1.4.1', result: 'it is due' })).text, /1\.4\.1 comes between 02:00 and 04:00, by itself/);
    assert.match(state(data({ available: '1.4.1', result: 'put off until 2027-01-02 02:00' })).text, /It comes by itself, from .*2027.* on/);
    assert.match(state(data({ available: '1.4.1', result: 'it reaches 10% of installations so far, and this one comes later' })).text, /in the next days/);
    const later = data({ available: '1.4.1', result: 'it failed 3 times here; waiting for the next version' });
    assert.match(state(later).text, /isn't installed by itself: it failed 3 times/);
    assert.equal(newer(later), true);
    // After somebody switched it off, before the updater came again.
    assert.match(state(data({ available: '1.4.1', result: 'it is due' }, { settings: { automatic: false } })).text, /automatic updates are off/);
});

test('a new major version waits, and only for its own approval', () => {
    const waits = data({ next: NEXT });
    assert.equal(waiting(waits).approved, false);
    assert.equal(newer(waits), false);
    assert.match(state(waits).text, /newest of version 1/);
    for (const [major, approved] of [[2, true], [0, false], [3, false]]) {
        const said = data({ next: NEXT }, { decision: { major, by: 'Ada', where: 'here' } });
        assert.equal(waiting(said).approved, approved);
        assert.equal(newer(said), approved);
    }
    const approved = data({ next: NEXT }, { decision: { major: 2, by: 'Ada', where: 'here' } });
    assert.match(state(approved).text, /2\.0\.0 comes between 02:00 and 04:00/);
    // The feed's only release is the new major version.
    assert.equal(newer(data({ next: NEXT, available: '2.0.0', result: 'it is a new major version, which an administrator approves first' })), false);
});

test('trouble comes first', () => {
    const at = '2026-12-26T02:00:00Z';
    const stuck = [{ at, from: '1.4.0', to: '1.5.0', result: 'needs help' }];
    assert.equal(state(data({ history: stuck })).sign, '🛑');
    assert.match(state(data({}, { silent: true })).text, /last heard of/);
    assert.match(state(data({ installing: '1.5.0' })).title, /1\.5\.0 is being installed/);
    assert.match(state(data({ available: '', result: 'no list of releases: no answer' })).text, /The last look: no list of releases/);
    assert.match(state(data({ available: '', result: '' })).text, /hasn't looked/);
});

test('the history in words', () => {
    const line = (result, more = {}) => told({ from: '1.4.0', to: '1.5.0', result, ...more });
    assert.deepEqual(line('installed'), { sign: '✅', text: 'Version 1.5.0 was installed' });
    assert.match(line('went back').text, /1\.5\.0 didn't work here, so version 1\.4\.0 came back/);
    assert.match(line('went back', { by_hand: true }).text, /Somebody went back to version 1\.5\.0/);
    assert.match(line('not started').text, /Nothing was changed/);
    assert.equal(line('something new').text, '1.4.0 to 1.5.0: something new');
});
