// =============================================================================
// FILE: launcher/test/conversations-admin.test.js
// PURPOSE:
//   The rules for conversations (conversations-admin.js): what the screen says
//   about a rule and a hold. The panel itself runs in test-e2e/web-pages.js.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { covers, length, many, told, undecided, whose } = require('../conversations-admin');

const rule = (more = {}) => ({ workspace_id: null, kind: null, keep_days: null, delete_days: null, people_delete: null, unrecorded: null, ...more });
const hold = (more = {}) => ({ people: [], workspaces: [], first_day: null, last_day: null, ...more });

test('for which conversations a rule is', () => {
    assert.equal(whose(rule(), {}), 'The whole organisation');
    assert.equal(whose(rule({ kind: 'agents' }), {}), 'Everywhere, conversations with agents');
    assert.equal(whose(rule({ workspace_id: 'w', kind: 'models' }), { w: 'Research' }), 'Workspace “Research”, conversations with AI models');
    assert.match(whose(rule({ workspace_id: 'wsp_9' }), {}), /wsp_9/);
});

test('a rule says what it sets, and only that', () => {
    assert.equal(told(rule({ delete_days: 0 })), 'Never deleted by themselves.');
    assert.equal(told(rule({ keep_days: 365, delete_days: 2557, people_delete: 'list' })), 'Kept for at least 1 year. Deleted 7 years after the last message. People may take theirs off their list; the organisation keeps them.');
    assert.equal(told(rule({ keep_days: 0, people_delete: 'no' })), 'No time that they have to be kept. People can\'t delete theirs.');
    assert.equal(told(rule({ unrecorded: true })), 'People may chat without a record.');
    assert.equal(told(rule({ unrecorded: false })), 'No chats without a record.');
});

test('times as people say them', () => {
    assert.deepEqual([1, 45, 90, 2557].map(length), ['1 day', '45 days', '90 days', '7 years']);
});

test('how many a change deletes', () => {
    assert.equal(many(1, false), '1 conversation that is');
    assert.match(many(100000, true), /^more than 100.000 conversations that are$/);
    assert.match(many(0, true), /more conversations than can be counted/);
});

test('what a hold covers', () => {
    assert.equal(covers(hold()), 'All conversations');
    assert.match(covers(hold({ people: ['Mia', 'Rob'], workspaces: ['Research'], first_day: '2026-01-05', last_day: '2026-02-01' })), /^Conversations of Mia, Rob, in Research, from .*2026 to .*2026$/);
    assert.match(covers(hold({ last_day: '2026-02-01' })), /up to/);
});

test('it is said as long as nobody has chosen', () => {
    assert.equal(undecided({ decided: false }), true);
    assert.equal(undecided({ decided: true }), false);
});
