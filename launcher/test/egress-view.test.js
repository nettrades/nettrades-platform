// =============================================================================
// FILE: launcher/test/egress-view.test.js
// PURPOSE:
//   What has left the organisation (egress-view.js): the sentence at the top,
//   and the words for purposes and sizes. The panel itself runs in
//   test-e2e/web-pages.js.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { purpose, size, verdict } = require('../egress-view');

const mode = (external) => ({ name: external ? 'Cloud' : '100% Sovereign AI', allows: { external } });

test('the sentence says whether something has left', () => {
    assert.deepEqual(verdict({ outside: 0, days: 30, mode: mode(false) }), { good: true, text: 'The Coordinator has sent nothing outside your organisation in the last 30 days.' });
    assert.deepEqual(verdict({ outside: 1, days: 1, mode: mode(true) }), { good: false, text: 'One request has left your organisation today.' });
});

test('after a stricter mode it says that this was before', () => {
    assert.match(verdict({ outside: 2, days: 7, mode: mode(false) }).text, /^2 requests have left .* before the mode was 100% Sovereign AI/);
});

test('every purpose has words', () => {
    assert.equal(purpose('inference'), 'Questions to an AI model');
    assert.equal(purpose('crm.leads.search'), 'Asking a business system (crm.leads.search)');
    assert.equal(purpose('constructor'), 'Asking a business system (constructor)');
});

test('sizes are short', () => {
    assert.deepEqual([0, 999, 4200, 12345678].map(size), ['0 B', '999 B', `${(4.2).toLocaleString()} kB`, '12 MB']);
});
