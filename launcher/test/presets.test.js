// =============================================================================
// FILE: launcher/test/presets.test.js
// PURPOSE:
//   Saved instructions for the models on this computer (#296): the menu and
//   what a model is sent (page/presets.js), what the main process accepts from
//   the page (main/node-presets.js, main/node-chats.js), and the requests to
//   the NODE (node-daemon.js). test-e2e/presets.js looks at the screen.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const test = require('node:test');
const assert = require('node:assert');
const http = require('node:http');
const Module = require('node:module');
const path = require('node:path');
const { NodeClient } = require('../node-daemon');
const { menuOf, withInstructions } = require('../page/presets');

const ID = '00000000-0000-4000-8000-000000000001';
const short = { id: ID, name: 'Short', text: 'Be short.' };

// The main process, with a stand-in for the NODE.
const handlers = {};
const calls = [];
const client = Object.fromEntries(['presets', 'presetPut', 'presetDelete', 'conversationSave'].map((name) => [name, (...a) => { calls.push([name, ...a]); return { success: true }; }]));
const main = (name) => path.join(__dirname, '..', 'main', name);
const stand = {
    [main('context.js')]: { registerSafe: (channel, handler) => { handlers[channel] = (...a) => handler({}, ...a); } },
    [main('node.js')]: { nodeCall: async (f) => f(client) },
};
const load = Module._load;
Module._load = (name, parent, ...rest) => stand[name.startsWith('.') ? `${path.resolve(path.dirname(parent.filename), name)}.js` : name] || load(name, parent, ...rest);
require('../main/node-presets');
require('../main/node-chats');
Module._load = load;

test('the menu has the saved ones, and what this chat has', () => {
    const names = (m) => m.options.map(([, name]) => name);
    assert.deepStrictEqual(menuOf([], null), { value: '', options: [['', 'None'], ['new', 'New…']] });
    const chosen = menuOf([short], { name: 'Short', text: 'Be short.' });
    assert.deepStrictEqual([chosen.value, names(chosen)], [ID, ['None', 'Short', 'New…']]);
    // Changed since: the chat keeps what it was told.
    const before = menuOf([short], { name: 'Short', text: 'Be very short.' });
    assert.deepStrictEqual([before.value, names(before)], ['own', ['None', 'Short (only in this chat)', 'Short', 'New…']]);
});

test('the model is told first, and a chat without instructions is sent as it is', () => {
    const said = [{ role: 'user', content: 'Hi' }];
    assert.deepStrictEqual(withInstructions(said, short), [{ role: 'system', content: 'Be short.' }, ...said]);
    assert.strictEqual(withInstructions(said, null), said);
    assert.strictEqual(withInstructions(said, undefined), said);
});

test('the main process passes on what has the right form, and nothing else', async () => {
    const save = handlers['node-preset-save'];
    for (const [id, what] of [['../keys', short], [7, short], [ID, null], [ID, 'x'], [ID, { name: 'a' }], [ID, { name: 'a', text: 7 }]]) {
        assert.strictEqual((await save(id, what)).success, false, JSON.stringify([id, what]));
    }
    assert.strictEqual((await handlers['node-preset-delete']('../keys')).success, false);
    const chat = { from: 0, title: 'A', messages: [] };
    assert.strictEqual((await handlers['node-conversation-save'](ID, { ...chat, instructions: { name: 'a' } })).success, false);
    assert.deepStrictEqual(calls, []);
    await save(ID, { ...short, more: 1 });
    await handlers['node-preset-delete'](ID);
    await handlers['node-conversation-save'](ID, { ...chat, instructions: { ...short, more: 1 } });
    await handlers['node-conversation-save'](ID, chat);
    const told = { name: 'Short', text: 'Be short.' };
    assert.deepStrictEqual(calls, [['presetPut', ID, told], ['presetDelete', ID], ['conversationSave', ID, { ...chat, instructions: told }], ['conversationSave', ID, chat]]);
});

test('the requests to the NODE', async (t) => {
    const seen = [];
    const server = http.createServer((req, res) => {
        let body = '';
        req.on('data', (c) => { body += c; });
        req.on('end', () => { seen.push([req.method, req.url, body && JSON.parse(body)]); res.end('{}'); });
    });
    await new Promise((r) => { server.listen(0, '127.0.0.1', r); });
    t.after(() => server.close());
    const c = new NodeClient(`127.0.0.1:${server.address().port}`, 'a'.repeat(64));
    await c.presets();
    await c.presetPut(ID, { name: 'a', text: 'b' });
    await c.presetDelete(ID);
    assert.deepStrictEqual(seen, [['GET', '/v1/presets', ''], ['PUT', `/v1/presets/${ID}`, { name: 'a', text: 'b' }], ['DELETE', `/v1/presets/${ID}`, '']]);
});
