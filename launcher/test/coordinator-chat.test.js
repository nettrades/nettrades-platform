// =============================================================================
// FILE: launcher/test/coordinator-chat.test.js
// PURPOSE:
//   A chat with the organisation's models (#620): main/coordinator-chat.js
//   and main/chat-streams.js with a real server in place of the Coordinator.
//   test-e2e/chat-box.js looks at the screen.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const test = require('node:test');
const assert = require('node:assert');
const http = require('node:http');
const path = require('node:path');
const Module = require('node:module');
const { EventEmitter } = require('node:events');

const KEY = 'service-key-of-the-coordinator';
const handlers = {};
const deps = { baseUrl: '', apiKey: KEY, person: 'Zoë', fetch };
const main = (name) => path.join(__dirname, '..', 'main', name);
const stand = {
    [main('context.js')]: { registerSafe: (channel, handler) => { handlers[channel] = handler; }, logInfo: () => {} },
    [main('coordinator.js')]: { coordinatorDeps: () => deps },
};
const load = Module._load;
Module._load = (name, parent, ...rest) => {
    const file = name.startsWith('.') ? `${path.resolve(path.dirname(parent.filename), name)}.js` : '';
    return stand[file] || load(name, parent, ...rest);
};
require('../main/coordinator-chat');
Module._load = load;

const event = (o) => `data: ${typeof o === 'string' ? o : JSON.stringify(o)}\n\n`;
const word = (content, more = {}) => event({ model: 'engine-name.gguf', choices: [{ index: 0, delta: { content }, ...more }] });
const BY = event({ choices: [], nettrades: { answered_by: { model: 'big', where: 'own_computers' } } });
const END = event({ choices: [{ index: 0, delta: {}, finish_reason: 'stop' }] }) + event('[DONE]');
let count = 0;
const newId = () => `00000000-0000-4000-8000-${String(++count).padStart(12, '0')}`;

/** Runs fn with a Coordinator that answers like this. fn gets what it was asked and the page's window. */
async function withCoordinator(answer, fn) {
    const seen = [];
    const server = http.createServer((req, res) => {
        let body = '';
        req.on('data', (c) => { body += c; });
        req.on('end', () => { seen.push({ url: req.url, headers: req.headers, body: body && JSON.parse(body) }); answer(res, req); });
    });
    await new Promise((r) => { server.listen(0, '127.0.0.1', r); });
    deps.baseUrl = `http://127.0.0.1:${server.address().port}/api`;
    const sender = Object.assign(new EventEmitter(), { id: 7, isDestroyed: () => false, got: [], send(channel, data) { this.got.push([channel, data]); } });
    try { await fn(seen, sender); } finally { server.closeAllConnections(); await new Promise((r) => { server.close(r); }); }
}
const asked = { model: 'big', messages: [{ role: 'user', content: 'hi' }] };

test('an answer comes as it is written, with who wrote it', async () => {
    await withCoordinator((res) => {
        res.writeHead(200, { 'Content-Type': 'text/event-stream' });
        res.write(`: waiting for the model\n\n${BY}${word('Hel')}`);
        setTimeout(() => res.end(word('lo') + END), 120);
    }, async (seen, sender) => {
        const id = newId();
        const r = await handlers['coordinator-chat-stream']({ sender }, id, { ...asked, temperature: 0.2, tools: ['x'], nettrades: { conversation: {} } });
        assert.deepStrictEqual({ ...r }, { success: true, finishReason: 'stop', speed: undefined, by: { model: 'big', where: 'own_computers' }, content: 'Hello', reasoning: '' });
        assert.deepStrictEqual(sender.got, [['chat-text', { id, text: 'Hel', reasoning: '' }], ['chat-text', { id, text: 'lo', reasoning: '' }]]);
        const [{ url, headers, body }] = seen;
        assert.strictEqual(url, '/api/v1/chat/completions');
        assert.strictEqual(headers['x-api-key'], KEY);
        assert.strictEqual(headers['x-nettrades-on-behalf-of'], 'Zo%C3%AB');
        // Only what a chat has is passed on, whatever the page sends.
        assert.deepStrictEqual(body, { ...asked, temperature: 0.2, stream: true, nettrades: { answered_by: true } });
        assert.ok(!JSON.stringify([r, sender.got]).includes(KEY), 'the key stays in the main process');
        assert.strictEqual(sender.eventNames().length, 0, 'nothing listens to the window afterwards');
    });
});

test("without a name the organisation's default answers, and the engine says which", async () => {
    await withCoordinator((res) => {
        res.writeHead(200);
        res.end(event({ choices: [], nettrades: { answered_by: { model: null, where: 'registered_engine' } } }) + word('x') + END);
    }, async (seen, sender) => {
        const r = await handlers['coordinator-chat-stream']({ sender }, newId(), { model: '', messages: asked.messages });
        assert.deepStrictEqual(r.by, { model: 'engine-name.gguf', where: 'registered_engine' });
        assert.ok(!('model' in seen[0].body));
    });
});

test('Stop ends the request, so the model stops writing', async () => {
    let closed;
    const gone = new Promise((r) => { closed = r; });
    await withCoordinator((res, req) => {
        res.writeHead(200);
        res.write(word('part'));
        req.socket.on('close', closed);
    }, async (seen, sender) => {
        const id = newId();
        const send = sender.send;
        sender.send = (...a) => { send.apply(sender, a); handlers['chat-stop']({ sender }, id); };
        const r = await handlers['coordinator-chat-stream']({ sender }, id, asked);
        assert.strictEqual(r.stopped, true);
        assert.strictEqual(r.content, 'part');
        await gone;
        assert.strictEqual((await handlers['chat-stop']({ sender }, id)).success, false, 'it has ended');
    });
});

test('an answer that breaks off is not taken for a whole one', async () => {
    await withCoordinator((res) => { res.writeHead(200); res.end(word('half')); }, async (seen, sender) => {
        const r = await handlers['coordinator-chat-stream']({ sender }, newId(), asked);
        assert.deepStrictEqual([r.success, r.error, r.content], [false, 'the connection was lost', 'half']);
    });
});

test("a refusal is told in the Coordinator's words", async () => {
    for (const [status, body, said] of [
        [503, { error: { message: 'the cluster is loading the model' } }, 'the cluster is loading the model'],
        [401, { detail: 'Invalid API key' }, 'Invalid API key'],
        [502, 'no JSON', 'HTTP 502']]) {
        await withCoordinator((res) => { res.writeHead(status); res.end(typeof body === 'string' ? body : JSON.stringify(body)); }, async (seen, sender) => {
            const r = await handlers['coordinator-chat-stream']({ sender }, newId(), asked);
            assert.deepStrictEqual([r.success, r.status, r.error], [false, status, said]);
        });
    }
});

test('a stream needs an id of its own', async () => {
    await withCoordinator(() => assert.fail('nothing is asked'), async (seen, sender) => {
        for (const id of [undefined, 'x', { }]) assert.strictEqual((await handlers['coordinator-chat-stream']({ sender }, id, asked)).success, false);
    });
});

test('the models that the Coordinator offers', async () => {
    const list = { default_model: 'big', data: [{ id: 'auto' }, { id: 'big' }, { nothing: 1 }] };
    await withCoordinator((res) => { res.writeHead(200, { 'Content-Type': 'application/json' }); res.end(JSON.stringify(list)); }, async (seen) => {
        assert.deepStrictEqual(await handlers['coordinator-models'](), { success: true, models: ['auto', 'big'], standard: 'big' });
        assert.strictEqual(seen[0].url, '/api/v1/models');
        deps.apiKey = '';
        try { assert.strictEqual((await handlers['coordinator-models']()).success, false); } finally { deps.apiKey = KEY; }
        assert.strictEqual(seen.length, 1, 'without a key nothing is asked');
    });
});
