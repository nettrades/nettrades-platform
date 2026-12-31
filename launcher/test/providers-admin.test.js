// =============================================================================
// FILE: launcher/test/providers-admin.test.js
// PURPOSE:
//   The organisation's own sign-in (providers-admin.js): it always says what to
//   do next. The panel itself runs in test-e2e/web-providers.js.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { next } = require('../providers-admin');

test('it says what to do next, and nothing when all is done', () => {
    assert.match(next({ state: 'test', used: false }), /^Try it: open this address in a private window/);
    assert.equal(next({ state: 'test', used: true }), 'Somebody has signed in with it. You can turn it on.');
    assert.equal(next({ state: 'off', used: true }), 'Nobody can sign in with it.');
    assert.equal(next({ state: 'on', used: true }), '');
});
