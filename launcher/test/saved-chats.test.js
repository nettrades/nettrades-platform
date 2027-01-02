// =============================================================================
// FILE: launcher/test/saved-chats.test.js
// PURPOSE:
//   How a chat is saved and read again (launcher/page/saved-chats.js), its
//   name and its day in the list, and what the NODE's client asks for.
//   test-e2e/saved-chats.js looks at the screen.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const test = require('node:test');
const assert = require('node:assert');
const http = require('node:http');
const { toSave, fromSaved, titleOf, dayOf, timeText, deleting, deletedText } = require('../page/saved-chats');

test('a message is the same after it was saved', () => {
    const at = '2026-12-01T09:00:00.000Z';
    const answer = { role: 'assistant', content: '24 h', reasoning: 'Mars…', at, time: timeText(at), by: { model: 'Small' }, note: 'Stopped', speed: { tokens: 9, perSecond: 21.5 } };
    const wrong = { role: 'assistant', content: '❌ no', reasoning: '', at, time: timeText(at), isError: true };
    const question = { role: 'user', content: 'How long?', at, time: timeText(at) };
    const withFiles = { role: 'user', content: '', at, time: timeText(at), files: [{ name: 'lease.pdf', text: 'Three months.' }], note: 'With: lease.pdf' };
    const withPicture = { ...withFiles, files: [{ name: 'photo.png', dataUrl: 'data:image/png;base64,AA==' }] };
    for (const m of [answer, wrong, question, withFiles, withPicture]) assert.deepStrictEqual(fromSaved(JSON.parse(JSON.stringify(toSave(m)))), m);
    assert.ok(!('time' in toSave(question)), 'the time as text is for the screen only');
});

test('the name of a chat is what was asked first', () => {
    assert.strictEqual(titleOf([{ role: 'user', content: '  How long\nis a day? ' }, { role: 'user', content: 'x' }]), 'How long is a day?');
    assert.strictEqual(titleOf([{ role: 'user', content: '', files: [{ name: 'lease.pdf', text: 'x' }] }]), 'lease.pdf');
    const long = titleOf([{ role: 'user', content: 'word '.repeat(40) }]);
    assert.ok(long.length <= 61 && /word…$/.test(long), long);
    assert.strictEqual([...titleOf([{ role: 'user', content: '😀'.repeat(80) }])].length, 61, 'no half character');
});

test('the days of the list', () => {
    const now = new Date(2026, 11, 26, 0, 30);
    const at = (...d) => dayOf(new Date(...d).toISOString(), now);
    assert.strictEqual(at(2026, 11, 26, 0, 1), 'Today');
    assert.strictEqual(at(2026, 11, 25, 23, 59), 'Yesterday');
    assert.strictEqual(at(2026, 11, 20), 'The last 7 days');
    assert.strictEqual(at(2026, 11, 1), 'The last 30 days');
    assert.strictEqual(at(2026, 5, 1), 'Older');
    assert.match(timeText(new Date(2026, 5, 1, 9, 0).toISOString(), now), /2026/);
});

test('what deleting does is said before and after (#644)', () => {
    const some = (...kinds) => kinds.map((k) => ({ delete: k }));
    assert.strictEqual(deleting([{}]), 'It is deleted from this computer for good.');
    assert.strictEqual(deleting(some('yes', 'yes')), 'They are deleted from this computer for good.');
    assert.match(deleting(some('kept')), /^It leaves your list\. Your organisation keeps it/);
    assert.match(deleting(some('yes', 'kept', 'kept', 'no')), /^One chat is deleted .* 2 chats leave your list\. .* One chat stays: your organisation doesn't allow deleting it\.$/);
    assert.strictEqual(deletedText({ deleted: 1 }), 'One chat is deleted for good.');
    assert.strictEqual(deletedText({ deleted: 0 }), '0 chats are deleted for good.');
    assert.match(deletedText({ deleted: 0, kept: 2, refused: 1 }), /^2 chats are off your list.*One chat stays/);
});

test('what the client asks the NODE for', async (t) => {
    const asked = [];
    const server = http.createServer((req, res) => {
        let body = '';
        req.on('data', (d) => { body += d; });
        req.on('end', () => { asked.push([req.method, req.url, body]); res.setHeader('Content-Type', 'application/json'); res.end('{}'); });
    });
    await new Promise((r) => server.listen(0, '127.0.0.1', r));
    t.after(() => server.close());
    const { NodeClient } = require('../node-daemon');
    const c = new NodeClient(`127.0.0.1:${server.address().port}`, 'a'.repeat(64));
    await c.conversations({ before: undefined, id: undefined, limit: 100 });
    await c.conversations({ before: '2026-12-01T09:00:00.5Z', id: 'x', limit: 100 });
    await c.conversation('x');
    await c.conversationSave('x', { from: 0 });
    await c.conversationDelete('x');
    await c.conversationsDelete();
    assert.deepStrictEqual(asked, [
        ['GET', '/v1/conversations?limit=100', ''],
        ['GET', '/v1/conversations?before=2026-12-01T09%3A00%3A00.5Z&id=x&limit=100', ''],
        ['GET', '/v1/conversations/x', ''],
        ['PUT', '/v1/conversations/x', '{"from":0}'],
        ['DELETE', '/v1/conversations/x', ''],
        ['DELETE', '/v1/conversations', ''],
    ]);
});
