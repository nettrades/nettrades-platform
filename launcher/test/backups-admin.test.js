// =============================================================================
// FILE: launcher/test/backups-admin.test.js
// PURPOSE:
//   The backups (backups-admin.js): what the page says about how things are, and
//   about the last order. The panel itself runs in test-e2e/web-backups.js.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { KINDS, WHY, kindOf, kit, said, state } = require('../backups-admin');

const NOW = Date.parse('2026-12-27T10:00:00Z');
const report = { backups: [{ name: 'a', bytes: 2e9, at: '2026-12-27T02:00:00Z' }], next_at: '2026-12-28T02:00:00Z', running: null };
const about = (more, data = {}) => state({ server: true, silent: false, reported_at: '2026-12-27T09:00:00Z', report: { ...report, ...more }, ...data }, NOW);

test('it stands out only when somebody has something to do', () => {
    assert.equal(about({}).look, false);
    assert.match(about({}).text, /complete\. The next one is made on /);
    assert.equal(about({ running: { what: 'run', since: '2026-12-27T09:59:00Z' } }).look, false);
    for (const [found, title] of [
        [state({ server: false }), /hasn't said anything/],
        [about({}, { silent: true }), /any more/],
        [about({ backups: [] }), /There is no backup yet/],
        [about({ backups: [{ ...report.backups[0], at: '2026-12-25T02:00:00Z' }] }), /Last backup/],
        [about({ next_at: null }), /Last backup/],
    ]) {
        assert.equal(found.look, true);
        assert.match(found.title, title);
    }
});

test('a place is recognised by its address, and each kind has an example of itself', () => {
    for (const [kind, [, example]] of Object.entries(KINDS)) assert.equal(kindOf(example), kind);
});

test('the last order says what it did, or why not', () => {
    for (const what of ['test', 'use', 'forget', 'run']) {
        const [text, bad] = said({ ok: true, what, place: '/mnt/x' });
        assert.ok(text && !text.includes('undefined') && !bad, what);
    }
    assert.deepEqual(said({ ok: false, code: 'full', place: '/mnt/x', detail: '' }), [`/mnt/x: ${WHY.full}`, true]);
    assert.deepEqual(said({ ok: false, code: 'something new', place: '', detail: 'E42' }), ['It didn\'t work. (E42)', true]);
});

test('the recovery kit stands out while there is none, or one that is out of date', () => {
    const made = '2026-12-20T10:00:00Z';
    for (const [found, text, look] of [
        [{ state: 'none', last_kit_at: null, keys_changed_at: null }, /can't be opened without one/, true],
        [{ state: 'outdated', last_kit_at: made, keys_changed_at: '2026-12-24T10:00:00Z' }, /20.*24.*out of date/, true],
        [{ state: 'current', last_kit_at: made, keys_changed_at: null }, /holds the key files as they are/, false],
    ]) {
        const [says, stands] = kit(found);
        assert.match(says, text);
        assert.equal(stands, look);
        assert.ok(!says.includes('undefined') && !says.includes('null'));
    }
});
