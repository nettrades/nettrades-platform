// =============================================================================
// FILE: launcher/test/groups-admin.test.js
// PURPOSE:
//   Groups for departments (groups-admin.js): what is said about a group, and why
//   somebody can open a workspace. The panel itself runs in
//   test-e2e/web-pages.js.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { about, why } = require('../groups-admin');

test('a group says how many people it has and what it opens', () => {
    const opens = [{ name: 'Books' }, { name: 'Old books', archived: true }];
    assert.equal(about({ people: 0, workspaces: [] }, 1000), 'No people · opens nothing yet');
    assert.equal(about({ people: 1, workspaces: opens }, 1000), '1 person · opens Books, Old books (archived)');
    assert.equal(about({ people: 1000, workspaces: [] }, 1000), '1000 people · opens nothing yet');
    assert.match(about({ people: 1001, workspaces: [] }, 1000), /^More than 1.000 people/);
});

test('every way to a workspace is named', () => {
    assert.equal(why({ role: 'member', directly: true, groups: [] }), 'added to it');
    assert.equal(why({ role: 'member', directly: false, groups: ['Accounts', 'Law'] }), 'through Accounts, Law');
    assert.equal(why({ role: 'admin', directly: true, groups: ['Law'] }), 'added to it, and through Law. Manages who is in it');
});
