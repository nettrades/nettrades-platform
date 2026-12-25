// =============================================================================
// FILE: launcher/test/chat-view.test.js
// PURPOSE:
//   What the chat (launcher/chat-view.js) sends to a model and says about an
//   answer. test-e2e/chat-stream.js and test-e2e/chat-box.js look at the
//   screen itself.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const test = require('node:test');
const assert = require('node:assert');
const { toSend, finish, sends, whereText } = require('../chat-view');

const user = (content) => ({ role: 'user', content, time: '10:00' });
const answer = (content, more = {}) => ({ role: 'assistant', content, reasoning: '', time: '10:01', ...more });

test('only what was said goes to the model', () => {
    const chat = [user('one'), answer('1', { reasoning: 'hm', note: 'Stopped', by: { model: 'm' } }), user('two')];
    assert.deepStrictEqual(toSend(chat), [
        { role: 'user', content: 'one' }, { role: 'assistant', content: '1' }, { role: 'user', content: 'two' }]);
    assert.strictEqual(chat[0].time, '10:00', 'the conversation itself is not changed');
});

test('error messages and empty answers are left out, and the two sides still take turns', () => {
    const chat = [user('one'), answer('❌ no answer', { isError: true }), user('two'), answer(''), user('three'), answer('3'), user('four')];
    assert.deepStrictEqual(toSend(chat), [
        { role: 'user', content: 'one\n\ntwo\n\nthree' }, { role: 'assistant', content: '3' }, { role: 'user', content: 'four' }]);
    assert.strictEqual(chat[0].content, 'one');
});

test('a finished answer: the whole text, its speed, and no note', () => {
    const m = finish(answer('Hel', { writing: true, waiting: 'x' }), { success: true, content: 'Hello', reasoning: 'hm', finishReason: 'stop', speed: { tokens: 2, perSecond: 30 } });
    assert.deepStrictEqual({ ...m, time: 0 }, { role: 'assistant', content: 'Hello', reasoning: 'hm', time: 0, writing: false, waiting: '', speed: { tokens: 2, perSecond: 30 } });
});

test('what is said when an answer does not end as it should', () => {
    const end = (content, r, more) => finish(answer(content, { writing: true, ...more }), r);
    assert.strictEqual(end('some', { success: false, stopped: true }).note, 'Stopped');
    assert.match(end('some', { success: true, finishReason: 'length' }).note, /cut off here/);
    assert.match(end('', { success: true, finishReason: 'length' }, { reasoning: 'hm' }).note, /used all its room thinking/);
    assert.match(end('', { success: true, finishReason: 'stop' }).note, /gave no answer/);
    const broken = end('some', { success: false, error: 'the engine ended' });
    assert.strictEqual(broken.note, '❌ The answer stopped: the engine ended');
    assert.ok(!broken.isError, 'the text so far is still an answer');
    const none = end('', { success: false, status: 503 });
    assert.strictEqual(none.content, '❌ The model on this computer did not answer: HTTP 503');
    assert.strictEqual(none.isError, true);
    assert.match(end('', {}).content, /no answer/);
});

test('Enter sends; Shift+Enter and choosing a word while composing do not', () => {
    const key = (more) => ({ key: 'Enter', keyCode: 13, ...more });
    assert.strictEqual(sends(key()), true);
    for (const more of [{ shiftKey: true }, { ctrlKey: true }, { altKey: true }, { metaKey: true }, { isComposing: true }, { keyCode: 229 }, { key: 'a' }]) {
        assert.strictEqual(sends(key(more)), false, JSON.stringify(more));
    }
});

test('the chat says where the words go', () => {
    assert.match(whereText('node:a.gguf'), /on this computer. What you write stays here/);
    assert.match(whereText('coordinator'), /organisation's Coordinator. What you write goes there/);
    assert.strictEqual(whereText(''), '');
});
