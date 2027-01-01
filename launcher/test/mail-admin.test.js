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
const { securityOf, signIn, state } = require('../mail-admin');

test('every port is encrypted, in the way that mail servers use it', () => {
    assert.deepEqual(['587', '465', '25', '2525'].map(securityOf), ['starttls', 'tls', 'starttls', 'starttls']);
});

test('the server says how it is, and stands out when somebody has to look', () => {
    const server = { enabled: true, status: 'ok', last_test_error: '' };
    assert.deepEqual(state(server), ['On', false]);
    assert.deepEqual(state({ ...server, status: 'failed', last_test_error: 'it is away' }), ['Doesn\'t work: it is away', true]);
    assert.deepEqual(state({ ...server, enabled: false, status: 'failed' }), ['Switched off', false]);
});

test('it says what the sign-in page does, and when somebody has to look', () => {
    assert.match(signIn({ state: 'on', why: '' }, true)[0], /get a link/);
    assert.match(signIn({ state: 'off', why: '' }, true)[0], /no “Forgot password\?”/);
    assert.equal(signIn({ state: 'off', why: '' }, false), null);
    // A Coordinator that doesn't know of it yet.
    assert.equal(signIn(undefined, false), null);
    // Also without a mail server: the sign-in page may still have the last one.
    for (const has of [true, false]) {
        assert.equal(signIn({ state: 'waiting', why: '' }, has)[1], false);
        const [text, look] = signIn({ state: 'failed', why: 'The reason.' }, has);
        assert.ok(look && text.includes(' The reason. '));
        assert.equal(signIn({ state: 'away', why: '' }, has)[1], true);
    }
});
