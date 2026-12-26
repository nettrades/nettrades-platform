// =============================================================================
// FILE: launcher/test/first-page.test.js
// PURPOSE:
//   The choice of the first page (first-page.js): what is read from a file,
//   and what is sent. The panel itself runs in test-e2e/web-pages.js.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { base64, changes, readLogo, readPage } = require('../first-page');

const SAVED = { version: 4, choice: 'nettrades', name: 'Example', welcome: '', address: '', page: null, logo: null, logo_type: null, changed_by_name: 'Ada' };
const DRAFT = { choice: 'nettrades', name: 'Example', welcome: '', address: '', page: null, logo: null };

test('only what differs is sent, with the version it was read from', () => {
    assert.equal(changes(SAVED, DRAFT), null);
    assert.deepEqual(changes(SAVED, { ...DRAFT, choice: 'address', address: '/experts' }), { version: 4, choice: 'address', address: '/experts' });
    assert.deepEqual(changes({ ...SAVED, logo: 'eA==' }, DRAFT), { version: 4, logo: null });
});

test('a page is a text in UTF-8, up to 2 MB', () => {
    assert.deepEqual(readPage(new TextEncoder().encode('<p>Grüße 你好</p>')), { page: '<p>Grüße 你好</p>' });
    assert.match(readPage(new Uint8Array([0x3c, 0xff, 0xfe])).error, /UTF-8/);
    assert.match(readPage(new Uint8Array(2 * 1024 * 1024 + 1)).error, /2 MB/);
});

test('a picture is sent as base64, also a large one', () => {
    const bytes = Uint8Array.from({ length: 200_000 }, (_, i) => i % 256);
    assert.equal(readLogo(bytes).logo, Buffer.from(bytes).toString('base64'));
    assert.equal(base64(new Uint8Array()), '');
    assert.match(readLogo(new Uint8Array(512 * 1024 + 1)).error, /512 KB/);
});
