// =============================================================================
// FILE: launcher/test/organisation-chats.test.js
// PURPOSE:
//   What the chat screen makes of a chat that the organisation keeps
//   (page/organisation-chats.js, #620). coordinator-chat.test.js has the
//   requests, test-e2e/organisation-chats.js the screen.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const test = require('node:test');
const assert = require('node:assert');
const { fromStored, deleting, said, goingHome, placed } = require('../page/organisation-chats');

const answer = (more) => fromStored({ role: 'assistant', number: 2, state: 'complete', created_at: '2026-01-02T10:00:00Z', content: 'x', model: 'big', ...more });

test('a stored answer says who wrote it and how it ended', () => {
    assert.deepStrictEqual([answer().by, answer().note, answer().number], [{ model: 'big', where: 'organisation' }, undefined, 2]);
    assert.deepStrictEqual(answer({ model: 'Agents' }).by, { agents: true });
    for (const [more, note] of [
        [{ state: 'writing', content: undefined }, /still being written/], [{ state: 'stopped' }, /^Stopped$/],
        [{ state: 'failed' }, /stopped here/], [{ state: 'failed', content: undefined }, /^No answer/],
        [{ finish_reason: 'length' }, /cut off/], [{ sources: [{ name: 'a' }, { name: 'b' }, { name: 'a' }] }, /^From: a, b$/]]) {
        assert.match(answer(more).note, note);
    }
    assert.strictEqual(answer({ state: 'writing', content: undefined }).content, '');
});

test('a question names the files that were with it', () => {
    const m = fromStored({ role: 'user', number: 1, state: 'complete', created_at: '2026-01-02T10:00:00Z', content: 'x', files: ['a.pdf', 'b.png'] });
    assert.strictEqual(m.note, 'With: a.pdf, b.png');
    assert.ok(!('by' in m));
    assert.deepStrictEqual(m.files, [{ name: 'a.pdf' }, { name: 'b.png' }]);
    assert.deepStrictEqual(said([{ ...m, content: '' }]).length, 1, 'files alone are a question');
});

test('on this computer a chat goes on without the numbers and the files', () => {
    assert.deepStrictEqual(goingHome({ role: 'user', content: '', number: 3, note: 'With: a.pdf', files: [{ name: 'a.pdf' }] }), { role: 'user', content: 'With: a.pdf', note: 'With: a.pdf' });
    assert.deepStrictEqual(goingHome({ role: 'user', content: 'x', number: 3 }), { role: 'user', content: 'x' });
});

test('deleting says what the organisation keeps', () => {
    assert.match(deleting({ people_delete: 'list', delete_days: 30 }), /leaves your list.*until 30 days/);
    assert.match(deleting({ people_delete: 'list', delete_days: null }), /organisation keeps it\.$/);
    assert.match(deleting({ people_delete: 'yes', keep_days: 1 }), /until one day after/);
    assert.match(deleting({}), /can't be brought back/);
});

test('the messages get the numbers that they have there', () => {
    const wrong = { role: 'assistant', content: '❌ no', isError: true };
    const messages = [{ role: 'user', content: 'a' }, { role: 'assistant', content: 'b' }, wrong, { role: 'user', content: 'c' }];
    const sent = said(messages);
    const msg = {};
    const talk = {};
    placed(talk, sent, msg, { id: 'cnv_1', workspace: 'wsp_1', brought: 2, question: 3, answer: 4, kept: true });
    assert.deepStrictEqual(messages.map((m) => m.number), [1, 2, undefined, 3]);
    assert.deepStrictEqual([msg, talk], [{ number: 4 }, { conversation: 'cnv_1', workspace: 'wsp_1' }]);
    // It was made there, and then nothing answered: the next question still finds it.
    const other = {};
    placed(other, said([{ role: 'user', content: 'd' }]), {}, { id: 'cnv_2', workspace: 'wsp_1', brought: 0 });
    assert.strictEqual(other.conversation, 'cnv_2');
    placed(other, [], {}, undefined);
    assert.strictEqual(other.conversation, 'cnv_2');
});
