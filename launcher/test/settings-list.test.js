// =============================================================================
// FILE: launcher/test/settings-list.test.js
// PURPOSE:
//   The settings of the Coordinator (settings-list.js): what is accepted, and
//   when the panel asks first. How it works on a page is tested on the real
//   one: test-e2e/web-pages.js.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// =============================================================================
'use strict';

const test = require('node:test');
const assert = require('node:assert');
const { deletes, groups, origin, read } = require('../settings-list');

const DAYS = { key: 'retention.requests_days', group: 'Records', minimum: 30, maximum: 3650, value: 365, default: 365, unit: 'days' };

test('only whole numbers within the limits are accepted', () => {
    for (const [text, value] of [['30', 30], [' 180 ', 180], ['3650', 3650]]) assert.deepStrictEqual(read(text, DAYS), { value });
    for (const text of ['', '29', '3651', '-90', '1e3', '90.5', '0x40', 'many', '99999999999']) assert.match(read(text, DAYS).error, /from 30 to 3650/, text);
});

test('a shorter time deletes records, a longer one does not', () => {
    assert.ok(deletes(DAYS, 90));
    assert.ok(!deletes(DAYS, 365) && !deletes(DAYS, 400));
    assert.ok(!deletes({ ...DAYS, key: 'chat.length' }, 90));
});

test('the headings keep the order of the Coordinator', () => {
    const a = { group: 'B', key: '1' }, b = { group: 'A', key: '2' }, c = { group: 'B', key: '3' };
    assert.deepStrictEqual(groups([a, b, c]), [['B', [a, c]], ['A', [b]]]);
});

test('says who changed it, and what the default is', () => {
    assert.strictEqual(origin(DAYS), 'This is the default.');
    assert.match(origin({ type: 'yes_no', value: 1, default: 0, changed_at: '2026-12-25T10:00:00Z' }), /The default is No\.$/);
    assert.match(origin({ ...DAYS, value: 90, changed_at: '2026-12-25T10:00:00Z', changed_by_name: 'Ada' }), /^Changed by Ada, .*The default is 365\.$/);
});
