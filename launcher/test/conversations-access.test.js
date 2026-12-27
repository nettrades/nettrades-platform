// =============================================================================
// FILE: launcher/test/conversations-access.test.js
// PURPOSE:
//   Who may read other people's conversations (conversations-access.js): what
//   the form asks for. The panel itself runs in test-e2e/web-reading.js.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { missing } = require('../conversations-access');

test('one reader, and somebody to read about', () => {
    assert.match(missing({ readers: 0, people: 1, workspaces: 0 }), /one person who may read/);
    assert.match(missing({ readers: 2, people: 1, workspaces: 0 }), /one person who may read/);
    assert.match(missing({ readers: 1, people: 0, workspaces: 0 }), /whose conversations/);
    assert.equal(missing({ readers: 1, people: 1, workspaces: 0 }), '');
    assert.equal(missing({ readers: 1, people: 0, workspaces: 2 }), '');
});
