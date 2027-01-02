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
const { requestOf } = require('../agent-view');
const { toSend, finish, sends, whereText, byText, organisationsModels, choice } = require('../chat-view');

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

test('the text of files is behind the question (#296)', () => {
    const files = [{ name: 'lease.pdf', text: '[Page 1]\nThree months.' }, { name: 'photo.png', dataUrl: 'data:image/png;base64,AA==' }, { name: 'only-a-name.pdf' }];
    assert.deepStrictEqual(toSend([{ ...user('When?'), files: files.filter((f) => !f.dataUrl) }, answer('Soon'), { ...user(''), files: [{ name: 'a.txt', text: 'x' }] }]), [
        { role: 'user', content: 'When?\n\nFile: lease.pdf\n[Page 1]\nThree months.' }, { role: 'assistant', content: 'Soon' }, { role: 'user', content: 'File: a.txt\nx' }]);
});

test('a model that sees gets the pictures, and another one their names (#933)', () => {
    const url = 'data:image/png;base64,AA==';
    const files = [{ name: 'a.txt', text: 'x' }, { name: 'photo.png', dataUrl: url }];
    const chat = [{ ...user('What?'), files }, user('And now?')];
    assert.deepStrictEqual(toSend(chat, true), [{ role: 'user', content: [{ type: 'text', text: 'What?\n\nFile: a.txt\nx' }, { type: 'image_url', image_url: { url } }, { type: 'text', text: 'And now?' }] }]);
    assert.deepStrictEqual(toSend(chat), [{ role: 'user', content: 'What?\n\nFile: a.txt\nx\n\n(a picture: photo.png)\n\nAnd now?' }]);
    assert.deepStrictEqual(toSend([{ ...user(''), files: files.slice(1) }], true), [{ role: 'user', content: [{ type: 'image_url', image_url: { url } }] }]);
    const { input } = requestOf({ messages: toSend([{ ...user('What?'), files: files.slice(1) }, answer('That')], true) }, { files: true });
    assert.deepStrictEqual(input, [{ role: 'user', content: [{ type: 'input_text', text: 'What?' }, { type: 'input_image', image_url: url }] }, { role: 'assistant', content: 'That' }]);
});

test('too much for the model is said in words', () => {
    const m = finish(answer('', { writing: true }), { success: false, error: 'request (9000 tokens) exceeds the available context size (4096 tokens), try increasing it' });
    assert.ok(m.isError && /more than the model can hold/.test(m.content) && !/tokens/.test(m.content));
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
    assert.strictEqual(finish(answer(''), { success: false, error: 'no engine is free' }, 'The Coordinator').content, '❌ The Coordinator did not answer: no engine is free');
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
    for (const there of ['coordinator', 'org:', 'org:big']) assert.match(whereText(there), /organisation's Coordinator. What you write goes there/);
    assert.strictEqual(whereText(''), '');
    assert.match(whereText('node:a.gguf', true), /on this computer. What the model looks up goes to your organisation's Coordinator/);
});

test('an answer says which model wrote it, and where (#620)', () => {
    assert.strictEqual(byText({ model: 'Small' }), 'Written on this computer by Small');
    assert.strictEqual(byText({ model: 'big', where: 'own_computers' }), "Written by big on your organisation's computers");
    assert.strictEqual(byText({ model: 'big', where: 'registered_engine' }), 'Written by big in a data centre that your administrator added');
    assert.strictEqual(byText({ model: '', where: 'a newer kind' }), 'Written by a model through your Coordinator');
    assert.strictEqual(byText({ track: 'rpc', intent: 'general' }), 'Coordinator, track: rpc, intent: general');
});

test("the organisation's models in the menu, its default first (#620)", () => {
    assert.deepStrictEqual(organisationsModels({ success: true, models: ['a', 'auto', 'big'], standard: 'big' }),
        [['org:', "🏢 big (your organisation's default)"], ['org:a', '🏢 a'], ['org:auto', '🏢 Automatic']]);
    assert.deepStrictEqual(organisationsModels({ success: true, models: ['a'], standard: '' }), [['org:a', '🏢 a']]);
    assert.deepStrictEqual(organisationsModels({ success: false, error: 'no key' }), []);
});

test('a chat on this computer never moves to the organisation by itself (#620)', () => {
    assert.strictEqual(choice(['node:a', 'node:b', 'org:'], '', 'b'), 'node:b');
    assert.strictEqual(choice(['node:a', 'org:'], 'org:', 'a'), 'org:', 'what the person chose stays');
    assert.strictEqual(choice(['node:a', 'org:'], 'node:gone', null), 'node:a');
    assert.strictEqual(choice(['org:', 'coordinator'], 'node:gone', null), '');
    assert.strictEqual(choice(['org:', 'coordinator'], '', null), 'org:', 'there was nothing here from the beginning');
    assert.strictEqual(choice([], '', null), '');
});
