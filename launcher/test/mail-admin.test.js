// =============================================================================
// FILE: launcher/test/mail-admin.test.js
// PURPOSE:
//   The mail server (mail-admin.js): how its connection is encrypted, and what
//   it says about itself. The panel itself runs in test-e2e/web-mail.js.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { securityOf, state } = require('../mail-admin');

test('every port is encrypted, in the way that mail servers use it', () => {
    assert.deepEqual(['587', '465', '25', '2525'].map(securityOf), ['starttls', 'tls', 'starttls', 'starttls']);
});

test('the server says how it is, and stands out when somebody has to look', () => {
    const server = { enabled: true, status: 'ok', last_test_error: '' };
    assert.deepEqual(state(server), ['On', false]);
    assert.deepEqual(state({ ...server, status: 'failed', last_test_error: 'it is away' }), ['Doesn\'t work: it is away', true]);
    assert.deepEqual(state({ ...server, enabled: false, status: 'failed' }), ['Switched off', false]);
});
