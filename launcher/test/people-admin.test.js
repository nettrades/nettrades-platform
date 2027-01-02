// =============================================================================
// FILE: launcher/test/people-admin.test.js
// PURPOSE:
//   The people of the organisation (people-admin.js): what is asked, what may
//   be done with whom, and what a new person is told. The panel itself runs in
//   test-e2e/web-pages.js.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { ROLES, allowed, erasing, mailedText, message, query } = require('../people-admin');

test('the list is asked for with what was chosen, and nothing else', () => {
    assert.equal(query({ q: '', role: '', closed: false }), '/identity/people');
    assert.equal(query({ q: 'Zoë & co', role: 'admin', closed: true, after: 'prn_1' }), '/identity/people?q=Zo%C3%AB+%26+co&role=admin&closed=true&after=prn_1');
});

test('only an owner changes an owner, and nobody closes their own account', () => {
    const owner = { principal_id: 'prn_1', roles: ['admin', 'owner'] };
    const member = { principal_id: 'prn_2', roles: ['member'] };
    const admin = { me: 'prn_3', may_change: true, is_owner: false };
    assert.deepEqual(allowed(owner, admin), { change: false, close: false });
    assert.deepEqual(allowed(member, admin), { change: true, close: true });
    assert.deepEqual(allowed(owner, { ...admin, is_owner: true }), { change: true, close: true });
    assert.deepEqual(allowed(owner, { me: 'prn_1', may_change: true, is_owner: true }), { change: true, close: false });
    assert.deepEqual(allowed(member, { me: 'prn_4', may_change: false, is_owner: false }), { change: false, close: false });
});

test('a new person is told where to sign in, with what, and what comes next', () => {
    const made = { sign_in_at: 'https://ai.example.org/chat', email: 'mia@example.org', first_password: 'abcde-fghjk' };
    assert.equal(message(made), 'Sign in at: https://ai.example.org/chat\nE-mail: mia@example.org\nFirst password: abcde-fghjk\nYou choose your own password when you sign in.');
    assert.ok(message({ ...made, sign_in_at: '' }).startsWith('E-mail: '));
    // With the organisation's own accounts: the link, and no password.
    const link = 'https://ai.example.org/auth/invited#nti_abc';
    const told = message({ ...made, first_password: null, invitation_link: link });
    assert.ok(told.endsWith(`\n${link}`) && told.includes('It works once') && !told.includes('password'));
});

test('the reasons for deleting or keeping somebody\'s data are sentences', () => {
    const none = erasing({ goes: { conversations: 0, questions: 0 }, stays: [], erasure: null });
    assert.equal(none.goes[0], 'There are no conversations and questions that can go now');
    assert.equal(none.goes[2], 'Their name and e-mail address');
    const some = erasing({
        goes: { conversations: 1, questions: 2 },
        stays: [
            { what: 'conversations', count: 3, why: 'hold', holds: ['Case 7', 'Case 8'] },
            { what: 'conversations', count: 1, why: 'rule', until: '2027-01-06' },
        ],
        erasure: { deleted: { conversations: 4, ratings: 9 } },
    });
    assert.equal(some.goes[0], '5 conversations and 2 questions to experts');
    assert.match(some.goes[2], /as soon as nothing of the list below is kept/);
    assert.equal(some.stays[0], '3 conversations, because of a hold: Case 7, Case 8');
    assert.match(some.stays[1], /^1 conversation, because your rules keep them\. The last goes on .*2027/);
    assert.ok(some.always.some((line) => line.startsWith('Backups')));
});

test('every role of the Coordinator is there, with what it is for', () => {
    const tenancy = fs.readFileSync(path.join(__dirname, '../../src/core/tenancy.py'), 'utf8');
    const known = tenancy.match(/^TENANT_ROLES = \(([^)]*)\)/m)[1].match(/\w+/g);
    assert.deepEqual(ROLES.map(([r]) => r).sort(), known.sort());
    assert.ok(ROLES.every(([, name, about]) => name && about.endsWith('.')));
});

test('an invitation by e-mail says that nobody has to pass a password on', () => {
    const said = mailedText('mia@example.org');
    assert.ok(said.includes('mia@example.org') && said.includes('three days') && said.includes('Nobody has to give them a password'));
});
