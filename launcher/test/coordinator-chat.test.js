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
let session = null; // who is signed in
const deps = { baseUrl: '', apiKey: KEY, person: 'Zoë', fetch };
const main = (name) => path.join(__dirname, '..', 'main', name);
const stand = {
    [main('context.js')]: { registerSafe: (channel, handler) => { handlers[channel] = handler; }, logInfo: () => {} },
    [main('coordinator.js')]: { coordinatorDeps: () => (session ? { fetch, baseUrl: deps.baseUrl, session } : deps) },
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
async function withCoordinator(answer, fn, log = {}) {
    const seen = log.all = [];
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
        assert.deepStrictEqual(await handlers['coordinator-models'](), { success: true, models: ['auto', 'big'], standard: 'big', signedIn: false, workspaces: [], workspace: '' });
        assert.strictEqual(seen[0].url, '/api/v1/models');
        deps.apiKey = '';
        try { assert.strictEqual((await handlers['coordinator-models']()).success, false); } finally { deps.apiKey = KEY; }
        assert.strictEqual(seen.length, 1, 'without a key nothing is asked');
    });
});

// ─── Somebody who is signed in (organisation-chats.js) ───────────────────────

const CHAT = `cnv_${'0'.repeat(25)}1`;
const HOME = `wsp_${'0'.repeat(25)}1`;
const LAB = `wsp_${'0'.repeat(25)}2`;

/** As withCoordinator, for a person. answers: "GET /path" -> body, [status, body], or a function of (res, seen). */
async function signedIn(answers, fn) {
    const tokens = [];
    session = { token: async (again) => { tokens.push(again); return `token-${tokens.filter(Boolean).length}`; } };
    const seen = [];
    try {
        await withCoordinator((res, req) => {
            const { url, body, headers } = seen.all[seen.all.length - 1];
            const what = `${req.method} ${url.replace(/^\/api/, '')}`;
            seen.push([what, body, headers]);
            const answer = answers[what];
            assert.ok(answer, `asked ${what}`);
            if (typeof answer === 'function') { answer(res, seen); return; }
            const [status, said] = Array.isArray(answer) ? answer : [200, answer];
            res.writeHead(status, { 'Content-Type': 'application/json' });
            res.end(JSON.stringify(said));
        }, async (all, sender) => { await fn(seen, sender, tokens); }, seen);
    } finally { session = null; }
}
const stream = (...parts) => (res) => { res.writeHead(200, { 'Content-Type': 'text/event-stream' }); res.end(parts.join('')); };
const place = (question, answer, more) => event({ choices: [], nettrades: { conversation: { id: CHAT, question, answer, ...more } } });
const user = (content, number) => ({ role: 'user', content, ...(number && { number }) });
const model = (content, number) => ({ role: 'assistant', content, ...(number && { number }) });
const chatStream = (sender, body) => handlers['coordinator-chat-stream']({ sender }, newId(), { model: 'big', ...body });
const last = (seen) => seen[seen.length - 1];

test('the first question makes the chat at the Coordinator, and only what is new is sent', async () => {
    await signedIn({
        'POST /conversations': [201, { conversation_id: CHAT, workspace_id: LAB }],
        'POST /v1/chat/completions': stream(place(1, 2), BY, word('Hello'), place(1, 2, { kept: true }), END),
    }, async (seen, sender) => {
        const r = await chatStream(sender, { messages: [user('hi')], chat: { id: '', workspace: LAB } });
        assert.deepStrictEqual([r.success, r.content, r.by.model], [true, 'Hello', 'big']);
        assert.deepStrictEqual(r.chat, { id: CHAT, workspace: LAB, brought: 0, question: 1, answer: 2, kept: true });
        const [, body, headers] = last(seen);
        assert.deepStrictEqual(body.messages, [user('hi')]);
        assert.deepStrictEqual(body.nettrades, { answered_by: true, conversation: { id: CHAT, parent: 0 } });
        assert.strictEqual(headers.authorization, 'Bearer token-0');
        assert.ok(seen.every(([, , h]) => h['x-nettrades-workspace'] === LAB && !h['x-api-key']));
        assert.ok(!JSON.stringify([r, sender.got]).includes('token-'), 'the sign-in stays in the main process');
    });
});

test('the next question follows the last answer, also after one that failed; again and another one take its place', async () => {
    await signedIn({ 'POST /v1/chat/completions': stream(place(7, 8), word('x'), END) }, async (seen, sender) => {
        const chat = { id: CHAT, workspace: HOME };
        for (const [messages, parent, sent] of [
            [[user('a', 1), model('b', 2), user('c')], 2, [user('c')]],
            [[user('a', 1), model('b', 2), user('never sent'), user('c')], 2, [user('c')]],
            [[user('a', 1), model('b', 2), user('c', 3)], 3, []],
            [[user('another')], 0, [user('another')]]]) {
            const r = await chatStream(sender, { messages, chat });
            assert.strictEqual(r.chat.answer, 8);
            assert.deepStrictEqual([last(seen)[1].nettrades.conversation.parent, last(seen)[1].messages], [parent, sent]);
        }
    });
});

test('a chat that began on this computer goes there first', async () => {
    await signedIn({
        'POST /conversations/upload': [201, { conversation_id: CHAT, workspace_id: HOME }],
        'POST /v1/chat/completions': stream(place(3, 4), word('x'), END),
    }, async (seen, sender) => {
        const r = await chatStream(sender, { messages: [user('a'), model('b'), user('c')], chat: { id: '', workspace: HOME, title: 'a', begun: '2026-12-31T10:00:00Z' } });
        assert.deepStrictEqual(seen[0][1], { title: 'a', created_at: '2026-12-31T10:00:00Z', messages: [user('a'), model('b')] });
        assert.strictEqual(last(seen)[1].nettrades.conversation.parent, 2);
        assert.strictEqual(r.chat.brought, 2);
    });
});

test('a token that was refused is replaced once, and a refusal says where the question is', async () => {
    let times = 0;
    await signedIn({
        'POST /v1/chat/completions': (res) => {
            times += 1;
            res.writeHead(times === 1 ? 401 : 403);
            res.end(JSON.stringify(times === 1 ? { detail: 'expired' } : { error: { message: 'not this model' }, nettrades: { conversation: { id: CHAT, question: 5, answer: 6 } } }));
        },
    }, async (seen, sender, tokens) => {
        const r = await chatStream(sender, { messages: [user('c')], chat: { id: CHAT, workspace: HOME } });
        assert.deepStrictEqual([r.success, r.error, r.chat.question, r.chat.answer], [false, 'not this model', 5, 6]);
        assert.deepStrictEqual([times, tokens], [2, [false, true]]);
    });
});

test('what is too long for the agents is said in words that help', async () => {
    await signedIn({ 'POST /runs': [413, { detail: 'Request body too large' }], [`GET /conversations/${CHAT}?limit=2`]: { messages: [] } }, async (seen, sender) => {
        const r = await chatStream(sender, { agents: true, messages: [user('c')], chat: { id: CHAT, workspace: HOME } });
        assert.deepStrictEqual([r.success, r.status], [false, 413]);
        assert.match(r.error, /too long for the agents\. Choose a model/);
    });
});

test('without numbers in a failure, the Coordinator is asked for them', async () => {
    const stored = (content) => ({ messages: [{ ...user(content), number: 3 }, { ...model(''), number: 4 }] });
    for (const [content, question] of [['c', 3], ['what somebody asked elsewhere', undefined]]) {
        await signedIn({ 'POST /runs': [500, { detail: 'the agents could not finish it' }], [`GET /conversations/${CHAT}?limit=2`]: stored(content) }, async (seen, sender) => {
            const r = await chatStream(sender, { agents: true, messages: [user('c')], chat: { id: CHAT, workspace: HOME } });
            assert.deepStrictEqual([r.success, r.error, r.chat.question], [false, 'the agents could not finish it', question]);
        });
    }
});

test('the agents answer as a whole, and Stop ends the request', async () => {
    let answer = (res) => { res.writeHead(200); res.end(JSON.stringify({ messages: [model('Done.')], nettrades: { conversation: { id: CHAT, question: 1, answer: 2, kept: true } } })); };
    await signedIn({ 'POST /runs': (res) => answer(res), [`GET /conversations/${CHAT}?limit=2`]: { messages: [] } }, async (seen, sender) => {
        const asking = { agents: true, messages: [user('go')], chat: { id: CHAT, workspace: HOME } };
        const r = await chatStream(sender, asking);
        assert.deepStrictEqual([r.success, r.content, r.by, r.chat.answer], [true, 'Done.', { agents: true }, 2]);
        assert.deepStrictEqual(seen[0][1], { messages: [user('go')], nettrades: { conversation: { id: CHAT, parent: 0 } } });
        const id = newId();
        answer = () => { setTimeout(() => handlers['chat-stop']({ sender }, id), 20); };
        assert.strictEqual((await handlers['coordinator-chat-stream']({ sender }, id, asking)).stopped, true);
    });
});

test('a chat that nobody keeps is sent as a whole, and belongs to no conversation', async () => {
    await signedIn({ 'POST /v1/chat/completions': stream(word('x'), END) }, async (seen, sender) => {
        const r = await chatStream(sender, { messages: [user('a'), model('b'), user('c')], chat: null });
        assert.deepStrictEqual([r.success, 'chat' in r], [true, false]);
        assert.deepStrictEqual([seen[0][1].messages.length, seen[0][1].nettrades], [3, { answered_by: true }]);
    });
});

const PNG = 'data:image/png;base64,iVBORw0KGgo=';
const withFiles = (content, files, number) => ({ ...user(content, number), files });

test('files go with a question, after its words, and their names beside it', async () => {
    await signedIn({
        'POST /conversations/upload': [201, { conversation_id: CHAT, workspace_id: HOME }],
        'POST /v1/chat/completions': stream(place(3, 4), word('x'), END),
        'POST /runs': { messages: [model('Done.')], nettrades: { conversation: { id: CHAT, question: 3, answer: 4, kept: true } } },
    }, async (seen, sender) => {
        const chat = { id: CHAT, workspace: HOME };
        const files = [{ name: 'a.png', dataUrl: PNG }, { name: 'b.txt', text: 'two' }, { name: 'only its name' }, { name: 'c.png', dataUrl: 'https://elsewhere/c.png' }, null];
        const parts = [{ type: 'image_url', image_url: { url: PNG } }, { type: 'text', text: 'File: b.txt\ntwo' }];
        for (const [content, agents] of [['look', false], ['', false], ['look', true]]) {
            await chatStream(sender, { agents, messages: [user('a', 1), model('b', 2), withFiles(content, files)], chat });
            const { messages, nettrades } = last(seen)[1];
            assert.deepStrictEqual(messages, [{ role: 'user', content: content ? [{ type: 'text', text: content }, ...parts] : parts }]);
            assert.deepStrictEqual(nettrades.conversation, { id: CHAT, parent: 2, files: ['a.png', 'b.txt'] });
        }
        // Answered again: the Coordinator has the files.
        await chatStream(sender, { messages: [withFiles('', files, 1)], chat });
        assert.deepStrictEqual([last(seen)[1].messages, last(seen)[1].nettrades.conversation], [[], { id: CHAT, parent: 1 }]);
        // A question before it that never reached the Coordinator comes as text.
        await chatStream(sender, { messages: [withFiles('a', files), user('c')], chat: { id: '', workspace: HOME, title: 'a' } });
        assert.strictEqual(seen.find(([what]) => what.endsWith('/upload'))[1].messages[0].content, 'a\n\n(picture: a.png)\n\nFile: b.txt\ntwo');
    });
});

test('a chat that nobody keeps takes its files along, also of a question without an answer', async () => {
    await signedIn({ 'POST /v1/chat/completions': stream(word('x'), END) }, async (seen, sender) => {
        const b = [{ name: 'b.txt', text: 'two' }];
        await chatStream(sender, { messages: [withFiles('a', b), user('c'), model('d'), user('e'), user('f')], chat: null });
        const text = (words) => ({ type: 'text', text: words });
        assert.deepStrictEqual(last(seen)[1].messages, [{ role: 'user', content: [text('a'), text('File: b.txt\ntwo'), text('c')] }, model('d'), user('e\n\nf')]);
        assert.ok(!('files' in last(seen)[1]));
    });
});

test('the files of a question that is kept, to ask it in other words', async () => {
    const at3 = `GET /conversations/${CHAT}/messages/3`;
    const text = { type: 'text', text: 'File: b.txt\ntwo' };
    for (const [answer, files] of [
        [{ files: ['a.png', 'b.txt'], content: [{ type: 'text', text: 'look' }, { type: 'image_url', image_url: { url: PNG } }, text] }, [{ name: 'a.png', dataUrl: PNG }, { name: 'b.txt', text: 'two' }]],
        [{ content: 'only words' }, []], [[404, { detail: 'no such message' }], undefined]]) {
        await signedIn({ [at3]: answer }, async () => {
            const r = await handlers['organisation-chat-files']({}, CHAT, 3);
            assert.deepStrictEqual([r.success, r.files], [!!files, files]);
            for (const [id, number] of [['../x', 3], [CHAT, '3/../4']]) assert.strictEqual((await handlers['organisation-chat-files']({}, id, number)).success, false);
        });
    }
});

test("the list, a long chat in pages, and only the person's own", async () => {
    const one = { conversation_id: CHAT, workspace_id: HOME, title: 'Plan', changed_at: '2026-12-31T10:00:00Z', agents: false };
    const mine = { id: CHAT, workspace: HOME, title: 'Plan', changed_at: one.changed_at, agents: false };
    await signedIn({
        'GET /conversations?limit=50': { conversations: [one], next: 'n/1' },
        'GET /conversations?limit=50&before=n%2F1': { conversations: [], next: null },
        'GET /conversations/rules': { workspaces: [{ workspace_id: HOME }] },
        'GET /conversations/search?text=two%20words': { found: [{ ...one, excerpt: 'two' }] },
        [`GET /conversations/${CHAT}`]: { ...one, messages: [{ ...user('b'), number: 3 }], earlier: true },
        [`GET /conversations/${CHAT}?before=3`]: { ...one, messages: [{ ...user('a'), number: 1 }], earlier: false },
        [`DELETE /conversations/${CHAT}`]: [404, { detail: 'no such conversation' }],
    }, async () => {
        assert.deepStrictEqual(await handlers['organisation-chats'](), { success: true, chats: [mine], next: 'n/1', rules: [{ workspace_id: HOME }] });
        assert.deepStrictEqual(await handlers['organisation-chats']({}, 'n/1'), { success: true, chats: [], next: '' });
        assert.strictEqual((await handlers['organisation-chats-search']({}, 'two words')).chats[0].excerpt, 'two');
        const r = await handlers['organisation-chat']({}, CHAT);
        assert.deepStrictEqual([r.messages.map((m) => m.content), r.earlier, r.chat], [['a', 'b'], false, mine]);
        assert.deepStrictEqual(await handlers['organisation-chat-delete']({}, CHAT), { success: false, status: 404, error: 'no such conversation' });
        for (const id of ['../nodes', undefined, `${CHAT}/download`]) assert.strictEqual((await handlers['organisation-chat']({}, id)).success, false);
    });
    assert.strictEqual((await handlers['organisation-chats']()).success, false, 'a key has no chats');
});

test('the models of the workspace that the person asks in', async () => {
    const me = { workspace_names: { [HOME]: 'Home', [LAB]: 'Lab', other: 'x' }, default_workspace_id: HOME };
    await signedIn({ 'GET /identity/me': me, 'GET /v1/models': { data: [{ id: 'big' }], default_model: 'big' } }, async (seen) => {
        for (const [asks, gets] of [[undefined, HOME], [LAB, LAB], ['wsp_x', HOME]]) {
            const r = await handlers['coordinator-models']({}, asks);
            assert.deepStrictEqual([r.signedIn, r.workspace, r.workspaces], [true, gets, [{ id: HOME, name: 'Home' }, { id: LAB, name: 'Lab' }]]);
            assert.strictEqual(last(seen)[2]['x-nettrades-workspace'], gets);
        }
    });
});
